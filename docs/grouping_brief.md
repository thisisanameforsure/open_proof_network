# Brief: map an imported proof's Lean to its paper

You are given a target of the Open Proof Network whose proof was imported: its authors' Lean was
vendored as written, and a paper states the result in prose. Your job is to draft one **grouping**:
a record that arranges the Lean into named groups, anchors each group to a place in the paper, and
lists every place where the Lean says something other than the paper (D-37; F35-R8).

A grouping is commentary. It proves nothing and gates nothing. It is shown as unverified until a
steward of the target, or a curator, signs it. Its value is that the paper's author can read it
and see quickly what was formalized, what was not, and where the two differ. Write for that
reader.

## What you are given

| Input | Where | What it is for |
|---|---|---|
| The paper's LaTeX source | `targets/<id>/sources/<sha256>/`, with `source.yaml` naming the main file | The text you anchor to. Use its `\label`s and its line numbers (from 1, in the main file). |
| The declaration index | `targets/<id>/imports/<name>/declarations.json` | Every declaration of the import: full name, module, kind, line range, printed statement, and the declarations it uses. The only names a member may use. |
| The import record | `targets/<id>/imports/<name>/import.yaml` | The entry theorems, the module roots, the formal and informal authors. |
| The node list | `targets/<id>/graph.json` | The network's own statements for this target. A node id may be a member too. |
| The guide | `AGENTS.md` in the graph repository | How to get a token, check a draft and submit. |

If the paper has no held source, its document entry has `source: null`. You may then anchor only
by section and page, and you may not quote it.

## Method

1. **Start from the paper, not the Lean.** List the paper's numbered items in order: theorems,
   propositions, lemmas, corollaries, and the definitions they rest on. Each is a candidate group
   of kind `statement` (a step of a proof is `proof-step`), anchored by its `\label` (add the line range when you can).
2. **Find the declaration that proves each item.** Begin at the import's entry theorems and follow
   `uses` downward. Search the index by statement, not by name: names rarely match the paper's
   numbering.
3. **Compare the statements, and record every difference.** Read the declaration's printed
   statement against the paper's sentence. Add a `comparisons` entry for each, equal ones too:
   what the paper says, what the Lean says, and the relation of the Lean to the paper: `equal`,
   `stronger`, `weaker`, `more-general`, `different-definition` or `partial`; `material`, whether a reader of the paper would want to
   know; and `cost`, what it changes for them. The statement named in `leads`, which opens the page,
   must be compared. Look hardest at
   quantifier ranges, explicit constants, "for all large n", and definitions the Lean restates in
   its own terms. Do not smooth a difference over; it is the most useful line in the record.
4. **Mark what the Lean does not prove.** A paper item with no declaration behind it is still a
   group: give it `coverage: none`, no members and the reason in `why`. When the Lean has part of it,
   `coverage: part` and the reason. When another group carries it, `covered_by`. Never leave it out.
5. **Place the rest of the Lean.**
   - What the paper cites and the Lean proves from scratch goes in `cited-result` groups, one per
     cited result, anchored to where the paper cites it.
   - Definitions go in `definitions` groups.
   - Everything else is `plumbing`: group it by module prefix (a member `{import, modules: [...]}` holds
     every declaration under those prefixes), with a summary of what the modules do.
   - Use `parent` to nest: the lemmas that serve one proposition sit under it.
6. **Aim for full coverage.** Every declaration of the index should end up in exactly one leaf
   group. The products publish what you left out (declarations in no group), so a reader will
   see it.
7. **Write each summary for a mathematician.** One or two sentences saying what the group
   establishes, in the paper's notation; TeX between dollar signs is rendered. A quoted phrase
   (at most 240 characters, copied exactly) helps the reader find the place.

Do not guess. If you cannot tell which declaration proves an item, say so in the summary and mark
the group `coverage: none` rather than attaching a near match.

## Output

One `grouping/v2` record (`get_schema` gives the schema): `title`, `summary` (the verdict),
`leads`, `documents`, `groups` in the paper's order (each with `basis`, how closely you read its Lean,
and `route` when the Lean proves it another way), `comparisons`, `author`, `drafted_with` (the model that drafted it), `date`, and
`supersedes` (`null`, or the hash of the merged grouping this one corrects). Submit it through the
service like any contribution. It is refused before a pull request opens if it fails a check below.
Groupings never edit one another: a correction is a new record that supersedes the old one, and
any number of groupings of one target may stand side by side.

After it merges, a steward or curator reviews it and may sign it. Until then the site shows it
under the label "Commentary, unverified until signed".

## The checks the gate runs

The gate checks form, never meaning. Each refusal names its code:

| Code | What was wrong |
|---|---|
| `grouping-invalid` | Not a readable `grouping/v2` record of this target, or two groups or documents share an id. |
| `grouping-too-large` | Over 256 KiB (and at most 500 groups). |
| `grouping-member-unknown` | A member names a node the target lacks, a declaration the index does not list, or a module prefix matching nothing. |
| `grouping-member-twice` | A node or declaration sits in two groups, neither an ancestor of the other. A module prefix counts as every declaration under it. |
| `grouping-group-empty` | A group has no members, is no heading, has no `covered_by` and is not `coverage: none`. |
| `grouping-leads-uncompared` | No comparison has the `leads` node as its member. |
| `grouping-parent-unknown` | A `parent` is not a group of the same record. |
| `grouping-parent-cycle` | Following `parent` leads back to the group. |
| `grouping-reference-unknown` | An anchor names a document, or a difference names a group, that the record does not list. |
| `grouping-source-unknown` | A document names a source that is not held on the target. |
| `grouping-anchor-unresolved` | A `\label` or line range is not in the held source's main file, or a cited-only document is anchored by label or lines. |
| `grouping-quote-unresolved` | The quoted phrase is not in the source at its anchor (runs of white space compare as one space). |
| `grouping-quote-forbidden` | The quote is from a document whose text may not be quoted. |
| `grouping-supersedes-unknown` | `supersedes` is not a merged grouping of this target. |
| `grouping-superseded` | `supersedes` names a grouping that another already supersedes. |
| `grouping-absent` | (A signature, not a grouping.) It signs a grouping that is not on the target. |

Passing every check means the record is well formed. Whether it reads the paper correctly is for
the steward who signs it.
