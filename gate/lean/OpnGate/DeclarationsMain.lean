import OpnGate.Frontend
import OpnGate.Compiled

/-!
`opn-declarations --dir <modules dir> --modules <A,B,…>`

Prints `{"ok": true, "declarations": [{"name", "module", "kind", "lines", "statement", "uses"}],
"unprinted": n}`: the declaration index of an imported development (D-38 v3.53; F35-R5).

**Nothing of the development runs here.** Its modules are contributor Lean (D-4), so this program
neither elaborates a source file nor imports a module of the development: each olean under `--dir`
is read as data (`readModuleData`), as `OpnGate.Compiled` describes. What it reads from one:

* the constants (name, kind, type, the constants its type and value name);
* the declaration ranges the elaborator recorded (`declRangeExt`'s entries). A range is what tells
  a declaration somebody wrote from one Lean generated for it: `foo._proof_1`, `T.rec`,
  `T.casesOn`, `T.mk.injEq` and the like have none and are not listed; a `private` declaration has
  one and is listed, under the name the environment gives it;
* which inductive types were declared `structure` or `class` (`structureExt`) and which
  declarations are instances (`instanceExtension`). Constructors and structure fields have ranges
  too; they are parts of their type's declaration and are not listed on their own.

**Printing.** A statement is printed the way `#check` shows it, which needs the notations and
delaborators of the libraries the development stands on. So one environment is imported, with its
extensions, from the modules the development imports from *outside itself* (the toolchain and the
pinned Mathlib on the search path, never `--dir`), and the development's constants are added to it
as data, without re-checking: the import build's kernel replay has already checked every one, and
this program decides no verdict. The development's own notations and delaborators are extension
data that would have to be evaluated to be used, so they are not loaded; a statement that uses
one prints as the application it abbreviates.

**Uses.** For each listed declaration, the listed declarations of the same development that its
type and term reach, through auxiliaries only: a constant with no range of its own (a `_proof_1`,
a `match_1`, a recursor) is looked through, a constructor or a field counts as its type, and the
walk stops at the first listed declaration on each path.

A module compiled with the module system keeps its ranges in a second file; this program reads
the classic single olean only and refuses the other, by name.
-/
open Lean Meta OpnGate

namespace OpnGate.Declarations

/-- One module of the development, as its olean gives it. -/
structure Mod where
  name : Name
  constants : Array ConstantInfo
  imports : Array Name
  ranges : Array (Name × DeclarationRanges)
  structures : Array StructureInfo
  instances : Array Name

/-- Read one module's olean as data. The three extension tables are cast from the untyped entries
the olean stores, each to the entry type this toolchain's own extension declares. -/
unsafe def readMod (dir : System.FilePath) (name : Name) : IO Mod := do
  let path := modToFilePath dir name "olean"
  unless ← path.pathExists do
    throw <| IO.userError s!"no compiled module at {path}"
  let (data, _) ← readModuleData path
  if data.isModule then
    throw <| IO.userError
      s!"{name} is compiled with the module system, which the declaration index does not read"
  let mut ranges : Array (Name × DeclarationRanges) := #[]
  let mut structures : Array StructureInfo := #[]
  let mut instances : Array Name := #[]
  for (ext, entries) in data.entries do
    if ext == declRangeExt.name then
      ranges := unsafeCast entries
    else if privateToUserName ext == `Lean.structureExt then
      structures := unsafeCast entries
    else if ext == Meta.instanceExtension.ext.name then
      let raw : Array (ScopedEnvExtension.Entry Meta.InstanceEntry) := unsafeCast entries
      for e in raw do
        match e with
        | .global i | .scoped _ i =>
          if let some n := i.globalName? then instances := instances.push n
  return {
    name, constants := data.constants, imports := data.imports.map (·.module),
    ranges, structures, instances }

structure AddState where
  env : Environment
  remaining : NameSet
  failed : Nat := 0

/-- Add `name` and, first, what it names, to the environment without re-checking it. A
declaration the environment will not take is counted and left out; its dependants then print
through the fallback. -/
partial def addUnchecked (map : Std.HashMap Name ConstantInfo) (name : Name) :
    StateRefT AddState IO Unit := do
  unless (← get).remaining.contains name do return
  modify fun s => { s with remaining := s.remaining.erase name }
  let some ci := map[name]? | return
  let decl? : Option Declaration ← match ci with
    | .defnInfo info => pure (some (.defnDecl info))
    | .thmInfo info => pure (some (.thmDecl info))
    | .axiomInfo info => pure (some (.axiomDecl info))
    | .opaqueInfo info => pure (some (.opaqueDecl info))
    | .inductInfo info =>
      let all := info.all.filterMap (map[·]?)
      let mut types : List InductiveType := []
      for o in all do
        modify fun s => { s with remaining := s.remaining.erase o.name }
        for n in o.type.getUsedConstantsAsSet do addUnchecked map n
        let ctors := o.inductiveVal!.ctors.filterMap (map[·]?)
        for c in ctors do
          for n in c.type.getUsedConstantsAsSet do
            unless info.all.contains n do addUnchecked map n
        types := types ++ [{ name := o.name, type := o.type,
                             ctors := ctors.map fun c => { name := c.name, type := c.type } }]
      pure (some (.inductDecl info.levelParams info.numParams types info.isUnsafe))
    | _ => pure none  -- a constructor or a recursor comes with its type; the quotient is core's
  let some decl := decl? | return
  unless ci.isInductive do
    for n in ci.getUsedConstantsAsSet do addUnchecked map n
  if (← get).env.contains name then return
  match (← get).env.addDeclCore 0 0 decl none (doCheck := false) with
  | .ok env => modify fun s => { s with env }
  | .error _ => modify fun s => { s with failed := s.failed + 1 }

def kindOf (ci : ConstantInfo) (structures instances : NameSet) : String :=
  if instances.contains ci.name then "instance" else
  match ci with
  | .thmInfo _ => "theorem"
  | .axiomInfo _ => "axiom"
  | .opaqueInfo _ => "opaque"
  | .inductInfo _ => if structures.contains ci.name then "structure" else "inductive"
  | .defnInfo info => if info.hints.isAbbrev then "abbrev" else "definition"
  | _ => "other"

/-- The listed declarations `start` reaches through unlisted constants of the development. -/
partial def usesOf (map : Std.HashMap Name ConstantInfo) (listed : NameSet)
    (owner : Std.HashMap Name Name) (start : Name) : Array String := Id.run do
  let mut seen : NameSet := ({} : NameSet).insert start
  let mut out : NameSet := {}
  let some first := map[start]? | return #[]
  let mut todo : List Name := first.getUsedConstantsAsSet.toList
  while true do
    match todo with
    | [] => break
    | n :: rest =>
      todo := rest
      let n := owner.getD n n
      if seen.contains n then continue
      seen := seen.insert n
      let some info := map[n]? | continue
      if listed.contains n then
        out := out.insert n
      else
        for c in info.getUsedConstantsAsSet.toList do todo := c :: todo
  return (out.toArray.map (·.toString)).qsort (· < ·)

def printType (env : Environment) (type : Expr) : IO (String × Bool) := do
  let ctx : Core.Context := { fileName := "<opn-declarations>", fileMap := default }
  try
    let (s, _, _) ← (do return toString (← ppExpr type) : MetaM String).toIO ctx { env }
    return (s, true)
  catch _ =>
    return (toString type, false)

unsafe def run (dir : System.FilePath) (names : Array Name) : IO UInt32 := do
  let mods ← names.mapM (readMod dir)
  let own : NameSet := names.foldl (·.insert ·) {}
  let mut external : Array Name := #[`Init]
  for m in mods do
    for i in m.imports do
      unless own.contains i || external.contains i do external := external.push i
  let base ← importModules (external.map fun m => ({ module := m } : Import)) {} (loadExts := true)
  let mut map : Std.HashMap Name ConstantInfo := {}
  let mut remaining : NameSet := {}
  for m in mods do
    for c in m.constants do
      map := map.insert c.name c
      remaining := remaining.insert c.name
  let ((), added) ← (do for n in remaining do addUnchecked map n
      : StateRefT AddState IO Unit).run { env := base, remaining }
  let env := added.env
  -- What is listed, and what a constructor or a field stands for.
  let mut structures : NameSet := {}
  let mut instances : NameSet := {}
  let mut owner : Std.HashMap Name Name := {}
  for m in mods do
    for s in m.structures do
      structures := structures.insert s.structName
      for f in s.fieldNames do owner := owner.insert (s.structName ++ f) s.structName
    for i in m.instances do instances := instances.insert i
    for c in m.constants do
      match c with
      | .ctorInfo info => owner := owner.insert info.name info.induct
      | .recInfo info =>
        if let some first := info.all.head? then owner := owner.insert info.name first
      | _ => pure ()
  let mut listed : NameSet := {}
  let mut rows : Array (Name × Name × DeclarationRanges) := #[]
  for m in mods do
    for (n, r) in m.ranges do
      if owner.contains n then continue
      if map.contains n && !listed.contains n then
        listed := listed.insert n
        rows := rows.push (n, m.name, r)
  let mut out : Array Json := #[]
  let mut unprinted := 0
  for (n, modName, r) in rows do
    let some ci := map[n]? | continue
    let (statement, printed) ← printType env ci.type
    unless printed do unprinted := unprinted + 1
    out := out.push <| Json.mkObj [
      ("name", Json.str n.toString),
      ("module", Json.str modName.toString),
      ("kind", Json.str (kindOf ci structures instances)),
      ("lines", Json.arr #[toJson r.range.pos.line, toJson r.range.endPos.line]),
      ("statement", Json.str statement),
      ("uses", toJson (usesOf map listed owner n))]
  printJson <| Json.mkObj [
    ("ok", Json.bool true), ("declarations", Json.arr out),
    ("unprinted", toJson unprinted), ("unadded", toJson added.failed)]
  return 0

end OpnGate.Declarations

unsafe def main (args : List String) : IO UInt32 := runMain args do
  let (kv, _) := parseArgs args
  let some dir := getArg kv "dir" | fail "missing --dir"
  let some modules := getArg kv "modules" | fail "missing --modules"
  let names := ((modules.splitOn ",").filter (· ≠ "")).toArray.map (·.toName)
  if names.isEmpty then return ← fail "no module named"
  OpnGate.Declarations.run dir names
