"""D-4 step 8: declared dependencies (F01-R4 to R7; Q2, Q3, Q4).

Every constant the proof depends on is classified by the module it came from. Library and
``defs/`` constants are free; a constant from another node's module must be one of the node's
declared deps (R5). The repo's ``Context.lean`` must carry, for each declared dep, a signature
hash-equal to that dep's ``Statement.lean`` signature (R6) — the guarantee that makes the
gate-time Context substitution (Q4) sound. A declared dep the proof never touches is a warning,
never a failure (R7, Q3).

F02-T12: the footprint is read from the compiled ``Proof`` module step 4 replayed, in the judging
directory, read-only, by ``opn-used-constants`` with initializers off: nothing of the proof runs
in the process that reports what it depends on.
"""

from __future__ import annotations

import logging
import re
import subprocess
from pathlib import Path

from opn_gate import graph as graphmod
from opn_gate import judging, layout, node_imports, schemas, uses
from opn_gate.steps.base import RunContext, StepResult
from opn_gate.steps.replay import PROOF_MODULE
from opn_gate.steps.witness import metaprogram_failure
from opn_gate.toolchain import ResolvedToolchain, UsedConstantsRequest

log = logging.getLogger(__name__)

_DECL_START_RE = re.compile(r"^(?:theorem|lemma)\s+(?P<name>[^\s:({\[]+)", re.M)
# A signature ends at its sorry body, as a Statement's does (``layout.parse_statement``), never at
# the first ``:=``: a ``let x :=`` inside the type is part of the signature (F01-T7).
_SORRY_BODY_RE = re.compile(r":=\s*(?:by\s+)?sorry\b")
_WS = re.compile(r"\s+")


def normalize_signature(text: str) -> str:
    return _WS.sub(" ", text).strip()


def statement_signature(statement: layout.Statement) -> str:
    """The theorem's signature text from ``theorem`` up to (not including) ``:=``."""
    prefix = statement.prefix
    start = _DECL_START_RE.search(prefix)
    if not start:
        return normalize_signature(prefix.rstrip(":= \n"))
    return normalize_signature(prefix[start.start() : len(prefix) - 2])


def context_signatures(text: str) -> dict[str, str]:
    """Every ``theorem NAME <sig> := sorry`` in a Context.lean, keyed by full declaration name.

    A declaration with no sorry body before the next one is left out, so step 8 reports it
    missing rather than reading a signature that runs into its neighbour.
    """
    out: dict[str, str] = {}
    starts = list(_DECL_START_RE.finditer(text))
    for i, m in enumerate(starts):
        end = starts[i + 1].start() if i + 1 < len(starts) else len(text)
        body = _SORRY_BODY_RE.search(text, m.end(), end)
        if body is None:
            continue
        name = m.group("name")
        out[name] = normalize_signature("theorem " + name + text[m.end() : body.start()])
    return out


def signature_hash(sig: str) -> str:
    return schemas.content_hash(sig.encode("utf-8"))


def classify(
    constants: list[dict[str, object]], *, own: str, declared: list[str]
) -> tuple[set[str], list[dict[str, str]]]:
    """R4/R5: the nodes a proof draws on, and every constant of undeclared or unknown origin."""
    used_nodes: set[str] = set()
    offences: list[dict[str, str]] = []
    for c in constants:
        name, module = str(c.get("name")), c.get("module")
        if module is None:
            continue  # declared in the submission itself (R4)
        kind, node_id = layout.module_origin(str(module))
        if kind in ("library", "defs") or (kind == "node" and node_id == own):
            continue
        if kind == "node" and node_id is not None:
            used_nodes.add(node_id)
            if node_id not in declared:
                offences.append({"constant": name, "module": str(module), "node": node_id})
            continue
        offences.append({"constant": name, "module": str(module), "node": "?"})
    return used_nodes, offences


def used_defs_modules(constants: list[dict[str, object]]) -> set[str]:
    """The ``Defs.*`` modules that contribute a constant to the proof term."""
    return {
        str(c.get("module"))
        for c in constants
        if c.get("module") is not None and layout.module_origin(str(c.get("module")))[0] == "defs"
    }


class DepsStep:
    number = 8
    name = "deps"

    def run(self, ctx: RunContext) -> StepResult:
        """The step for the node, then (F32-R3) for each proof its partial carries."""
        from opn_gate.steps import hole_proofs  # noqa: PLC0415 — it runs this step on each

        return hole_proofs.follow(ctx, self, self.check(ctx))

    def check(self, ctx: RunContext) -> StepResult:  # noqa: PLR0911 — one return per rule
        node = ctx.node
        tc: ResolvedToolchain | None = ctx.data.get("toolchain")
        if node is None or tc is None:
            return StepResult.failed("step-order", "step 8 needs steps 1 and 2 to have passed")
        # F08-T10 (D-8 v3.18): the declared deps as they stand now, read through any revision.
        declared = list(graphmod.effective_deps(node.path.parent, node.meta.get("deps")))

        # F07-T77 (D-12 v3.38): the lemmas' signatures are owed too (R6 reaches every signature
        # a proof may name), though a lemma is never a declared dep.
        context_problem = self._check_context(node, required_signatures(node))
        if context_problem is not None:
            return context_problem

        judge = ctx.data.get(judging.KEY)
        if not isinstance(judge, judging.Judge):
            return StepResult.failed("step-order", "step 8 needs step 4 to have passed")
        # F02-T12: the module step 4 compiled and replayed, read from the judging directory and
        # never elaborated here; the proof's source is not an argument.
        req = UsedConstantsRequest(
            file=None,
            module=layout.node_module(node.node_id, PROOF_MODULE),
            decl=node.statement.decl_name,
        )
        reader = judging.confined(ctx.toolchain, read_only=[judge.modules])
        try:
            result = reader.used_constants(tc, req, [judge.modules], timeout_s=ctx.wallclock_s)
        except subprocess.TimeoutExpired:
            return StepResult.failed(
                "timeout", f"step 8 exceeded the {ctx.wallclock_s:g}s wall-clock cap"
            )
        if not result.ok and not result.doc:
            return metaprogram_failure(self.number, result)
        if not result.ok:
            return StepResult.failed(
                "deps-unreadable",
                result.error or "could not determine the proof's dependencies",
                messages=[m.as_dict() for m in result.messages],
            )

        # F08-R18: a declared node use is taken as a declared dep is; what is not declared in
        # either place is still refused, whatever the imports happen to make reachable.
        declared_uses = ctx.data.get(uses.USES_KEY)
        node_uses = (
            [str(n) for n in declared_uses.get("nodes") or []]
            if isinstance(declared_uses, dict)
            else []
        )
        # F08-T41 (D-12 v3.38): a proved lemma was staged and imported as a proved hole is, so
        # its constants are a proved lemma's and accepted; an unproved lemma was not staged, so
        # a constant of its module is still undeclared — it could only have come from somewhere
        # the record does not vouch for. A lemma the proof never touches is not an unused dep.
        lemmas = [
            lm
            for lm in graphmod.proved_lemmas(node.path.parent, node.meta.get("lemmas"))
            if lm not in declared
        ]
        # F35-R6 (D-4 v3.53): a constant of a module an import's attestation names is a use of
        # that import and of nothing else; every other constant is classified as it always was.
        held = node_imports.held_in(ctx.data)
        import_uses, constants = node_imports.split_constants(
            result.doc.get("constants") or [], held
        )
        used_nodes, offences = classify(
            constants,
            own=node.node_id,
            declared=[*declared, *node_uses, *lemmas],
        )
        unused = [d for d in declared if d not in used_nodes]
        ctx.data["deps"] = {
            "declared": declared,
            "used": sorted(used_nodes),
            "unused": unused,
            "lemmas": lemmas,
            "warnings": [
                f"declared dep {d!r} contributes no constant to the proof" for d in unused
            ],
        }
        if held:  # absent for a node that lists no import: the record is what it was
            ctx.data["deps"]["imports"] = import_uses
            ctx.data["deps"]["warnings"].extend(
                f"import {name!r} contributes no constant to the proof"
                for name, found in import_uses.items()
                if not found
            )
        # F08-R18: what the declared uses came to, beside what the node already depended on. A
        # definition module that contributes no constant may still be needed (a notation, an
        # instance the proof elaborates through), so it is recorded and never refused.
        if isinstance(declared_uses, dict):
            used_defs = used_defs_modules(result.doc.get("constants") or [])
            idle = [m for m in declared_uses.get("defs") or [] if m not in used_defs]
            ctx.data["deps"]["uses"] = {
                "defs": list(declared_uses.get("defs") or []),
                "idle": idle,
                "nodes": node_uses,
            }
            ctx.data["deps"]["warnings"].extend(
                f"declared use {m} contributes no constant to the proof" for m in idle
            )
        if offences:
            first = offences[0]
            return StepResult.failed(
                "undeclared-dependency",
                f"the proof depends on {first['constant']} from {first['module']} "
                f"(node {first['node']}), which META.yaml does not declare",
                offences=offences,
                declared=declared,
            )
        # F08-R18: the use lines of a merged proof are the graph's record of what it rests on
        # beyond its deps, so they are held to the kernel term: a line the term does not bear
        # out would draw an edge, and later credit, that the proof never earned.
        unused_uses = [n for n in node_uses if n not in used_nodes]
        if unused_uses:
            return StepResult.failed(
                "use-unused",
                "the header declares a use the proof term does not make: "
                + ", ".join(layout.node_module(n, layout.USED_STEM) for n in unused_uses)
                + ". Remove the line; a use line is a record of what the proof rests on",
                unused=unused_uses,
                used=sorted(used_nodes),
            )
        for warning in ctx.data["deps"]["warnings"]:
            log.warning("step 8: %s", warning)
        return StepResult.passed()

    def _check_context(self, node: layout.Node, declared: list[str]) -> StepResult | None:
        return check_context(node, declared)


def required_signatures(node: layout.Node) -> list[str]:
    """The nodes whose signatures ``Context.lean`` must carry, in the file's order: the declared
    deps, then the lemmas (D-12 v3.38, F07-T77), each read through any revision (F08-T10). One
    list, read by step 8, by admission's context check and by the post-merge pass that mends a
    stale context, so the three cannot disagree about what a Context owes."""
    nodes_dir = node.path.parent
    deps = list(graphmod.effective_deps(nodes_dir, node.meta.get("deps")))
    lemmas = [
        lm.node
        for lm in graphmod.effective_lemmas(nodes_dir, node.meta.get("lemmas"))
        if lm.node not in deps
    ]
    return [*deps, *lemmas]


def check_context(node: layout.Node, declared: list[str]) -> StepResult | None:
    """R6: Context.lean's signature for each dep hash-equals the dep's Statement.lean.

    Step 8 asks this of a proof; admission asks it of a proposed node, which has none (F08-R1),
    so the rule lives here as a function and the step delegates to it.
    """
    context_path = node.path / "Context.lean"
    present = context_signatures(context_path.read_text(encoding="utf-8"))
    for dep in declared:
        dep_dir: Path = node.path.parent / dep
        parsed = layout.parse_statement((dep_dir / "Statement.lean").read_text("utf-8"))
        if not isinstance(parsed, layout.Statement):
            return StepResult.failed("dep-statement", f"dep {dep!r}: {parsed.message}", dep=dep)
        expected = statement_signature(parsed)
        actual = present.get(parsed.decl_name)
        if actual is None:
            return StepResult.failed(
                "context-missing-dep",
                f"Context.lean has no signature for dep {dep!r} ({parsed.decl_name}); "
                "Context.lean is not a submission path (D-3), so this is a graph defect",
                dep=dep,
                decl=parsed.decl_name,
            )
        if signature_hash(actual) != signature_hash(expected):
            return StepResult.failed(
                "context-signature-mismatch",
                f"Context.lean's signature for dep {dep!r} differs from its Statement.lean; "
                "Context.lean is not a submission path (D-3), so this is a graph defect",
                dep=dep,
                context_hash=signature_hash(actual),
                statement_hash=signature_hash(expected),
            )
    return None
