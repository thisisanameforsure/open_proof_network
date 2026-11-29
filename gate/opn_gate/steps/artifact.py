"""D-12's five resolution artifacts, and what the gate demands of each (F07-R4, R5).

Until F07 a submission was a proof: ``Proof.lean`` is ``Statement.lean`` with the ``sorry``
replaced (F00-R19), and step 2's textual check is the whole shape rule. D-12's other four
artifacts declare something else, so step 2 needs a second shape rule, and it is a *type* rule
rather than a textual one:

===============  ===========================  ============================================
artifact         declares                     the gate checks
===============  ===========================  ============================================
proof            ``<decl> : S``               F00-R19, textually
counterexample   ``<decl>_refuted : ¬ S``     the declared type against ``¬ S``
vacuity          ``<decl>_vacuous : ¬ W``     against the negation of F01's witness type
partial          ``<decl> : S``, holes open   the type, and the holes, against D-12's offload rule
reduction        as a partial with one hole   the same; the count is what makes it a reduction
===============  ===========================  ============================================

**Which artifact this is comes from the file, not from the submitter.** The declared name says
it: a proof keeps the statement's name, a counterexample adds ``_refuted``, a vacuity certificate
adds ``_vacuous``. The ``opn-submission`` block declares the same thing, but the block is not
evidentiary (F07-Q9) and a submitter who mislabels would otherwise choose which checks run.

The type work itself is the Lake package's ``opn-artifact-type``; everything here is the decision
taken on what it reports.
"""

from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Literal

from opn_gate import graph as graphmod
from opn_gate import judging, labels, layout, records, schemas
from opn_gate.diagnostic import Diagnostic
from opn_gate.steps.base import RunContext, StepResult
from opn_gate.toolchain import (
    ArtifactRequest,
    MetaprogramResult,
    ResolvedToolchain,
    Toolchain,
    module_output_path,
)

Kind = Literal["proof", "counterexample", "vacuity", "partial", "reduction"]

#: The suffix each non-proof artifact adds to the statement's declaration name (R4).
REFUTED_SUFFIX = "_refuted"
VACUOUS_SUFFIX = "_vacuous"

#: F07 §6: beyond this a partial is a decomposition dump, not a decomposition.
MAX_HOLES = 20

#: Kinds whose file is the node's ``Proof.lean``; ``partial`` lives under ``attempts/`` (D-12 #5).
PROOF_FILE_KINDS: tuple[Kind, ...] = ("proof", "counterexample", "vacuity")


def proved_indices(raw: object) -> tuple[int, ...]:
    """F07-T44: a list of binder indices as the extractor or a ``META.yaml`` gives it; anything
    that is not a list of non-negative integers reads as no record, whose type is today's."""
    if not isinstance(raw, list) or not all(
        isinstance(i, int) and not isinstance(i, bool) and i >= 0 for i in raw
    ):
        return ()
    return tuple(sorted(set(raw)))


@dataclass(frozen=True)
class Hole:
    """One ``have``-bound hole in a partial proof — a candidate child node (D-29, F07-R6)."""

    name: str
    type: str
    #: The same obligation closed over the binders it sat under — what a child node's
    #: ``Statement.lean`` declares, because a hole's own type is rarely a closed proposition.
    closed_type: str
    defeq_goal: bool
    #: F07-T7: the node of the target whose statement the closed type is, definitionally — the
    #: post-merge job makes it a dependency edge instead of a new node. ``None`` when there is none
    #: or when the extractor was not asked (an older pin reports no field).
    defeq_sibling: str | None = None
    #: F07-T34: the ancestor of the node — a node that depends on it, however indirectly — whose
    #: statement the hole is, definitionally. A hole that restates one closes a cycle in the
    #: statement graph, and D-12's offload rule refuses it (``offload-restates-ancestor``).
    #: ``None`` when there is none, or from an older pin that was not asked.
    defeq_ancestor: str | None = None
    #: F07-R19: whether ``closed_type`` elaborates back to the hole's own obligation. A pinned
    #: extractor that predates the check reports no field, and its holes are taken as round-trips:
    #: the guard arrives with the re-pin that carries it, as every gate rule does (D-35).
    closed_roundtrip: bool = True
    #: F07-T20 (R21): step 7's expected witness type for the node this hole becomes — exists over
    #: the closed obligation's variables of the conjunction of its hypotheses — printed the way
    #: ``closed_type`` is, and reported only when that text reads back to the same type. ``None``
    #: from an older pin, or when it does not survive printing: the slot then claims nothing.
    expected_witness: str | None = None
    #: F07-T44 (D-29 v3.22): the indices, into ``closed_type``'s leading ``∀`` binders, of the
    #: binders the assembly proved rather than left as holes: step 7 does not ask the child's
    #: witness to exhibit them. Empty from an older pin, which marks none.
    proved_binders: tuple[int, ...] = ()

    @classmethod
    def of(cls, doc: dict[str, Any]) -> Hole:
        local = str(doc.get("type", ""))
        sibling = doc.get("defeq_sibling")
        ancestor = doc.get("defeq_ancestor")
        roundtrip = doc.get("closed_roundtrip")
        expected = doc.get("expected_witness")
        return cls(
            name=str(doc.get("name", "")),
            type=local,
            closed_type=str(doc.get("closed_type") or local),
            defeq_goal=bool(doc.get("defeq_goal")),
            defeq_sibling=str(sibling) if sibling else None,
            defeq_ancestor=str(ancestor) if ancestor else None,
            closed_roundtrip=True if roundtrip is None else bool(roundtrip),
            expected_witness=str(expected) if isinstance(expected, str) and expected else None,
            proved_binders=proved_indices(doc.get("proved_binders")),
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "type": self.type,
            "closed_type": self.closed_type,
            "defeq_goal": self.defeq_goal,
            "defeq_sibling": self.defeq_sibling,
            "defeq_ancestor": self.defeq_ancestor,
            "closed_roundtrip": self.closed_roundtrip,
            "expected_witness": self.expected_witness,
            "proved_binders": list(self.proved_binders),
        }


@dataclass(frozen=True)
class Artifact:
    """What ``opn-artifact-type`` reported, as data the rest of the gate reads."""

    kind: Kind
    decl: str
    expected: str
    declared: str
    matches: bool
    holes: tuple[Hole, ...] = ()
    unnamed: int = 0
    body_is_hole: bool = False
    axioms: tuple[str, ...] = ()

    @classmethod
    def of(cls, kind: Kind, doc: dict[str, Any]) -> Artifact:
        return cls(
            kind=kind,
            decl=str(doc.get("decl", "")),
            expected=str(doc.get("expected", "")),
            declared=str(doc.get("declared", "")),
            matches=bool(doc.get("matches")),
            holes=tuple(Hole.of(h) for h in doc.get("holes") or [] if isinstance(h, dict)),
            unnamed=int(doc.get("unnamed") or 0),
            body_is_hole=bool(doc.get("body_is_hole")),
            axioms=tuple(str(a) for a in doc.get("axioms") or []),
        )

    @property
    def is_reduction(self) -> bool:
        """Q1: a reduction is a partial with exactly one hole; one code path serves both."""
        return self.kind in ("partial", "reduction") and len(self.holes) == 1

    def as_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "decl": self.decl,
            "expected": self.expected,
            "declared": self.declared,
            "matches": self.matches,
            "holes": [h.as_dict() for h in self.holes],
            "unnamed": self.unnamed,
            "body_is_hole": self.body_is_hole,
            "reduction": self.is_reduction,
        }


# --- which artifact is this? --------------------------------------------------------------------


def expected_decl(kind: Kind, statement_decl: str) -> str:
    """R4: the name each artifact must declare, derived from the statement's."""
    if kind == "counterexample":
        return statement_decl + REFUTED_SUFFIX
    if kind == "vacuity":
        return statement_decl + VACUOUS_SUFFIX
    return statement_decl


def kind_of(statement_decl: str, declared: str) -> Kind | None:
    """The artifact a ``Proof.lean`` declaring ``declared`` is, or ``None`` if it is none of them.

    Only the three proof-file kinds are reachable here: a partial never touches ``Proof.lean``
    (D-12 #5), so its mode is decided by the path instead (``opn_gate.modes``).
    """
    for kind in PROOF_FILE_KINDS:
        if declared == expected_decl(kind, statement_decl):
            return kind
    return None


def declared_kind(statement_decl: str, proof_text: str) -> tuple[Kind | None, Diagnostic | None]:
    """Read ``Proof.lean``'s own declaration and say which artifact it is (R4)."""
    parsed = layout.parse_declaration(proof_text, "Proof.lean")
    if isinstance(parsed, Diagnostic):
        return None, parsed
    kind = kind_of(statement_decl, parsed)
    if kind is None:
        permitted = ", ".join(expected_decl(k, statement_decl) for k in PROOF_FILE_KINDS)
        return None, Diagnostic(
            "artifact-decl-unknown",
            f"Proof.lean declares {parsed}; a submission declares one of: {permitted} "
            "(D-12: a proof, a counterexample, or a vacuity certificate)",
            {"declared": parsed, "permitted": permitted},
        )
    return kind, None


# --- what the report has to say -------------------------------------------------------------------


def check(
    artifact: Artifact, *, max_holes: int = MAX_HOLES, partial_text: str | None = None
) -> list[Diagnostic]:
    """R4, R5: every reason this artifact is not what it claims to be. ``partial_text`` is the
    assembly's own text when the caller has it (step 4 does): what a partial declares in its
    comments is read from it (F29-R5)."""
    problems: list[Diagnostic] = []
    if not artifact.matches:
        problems.append(
            Diagnostic(
                "artifact-type-mismatch",
                f"{artifact.decl} has type {artifact.declared}, but a {artifact.kind} of this "
                f"node must have type {artifact.expected}",
                {
                    "kind": artifact.kind,
                    "expected": artifact.expected,
                    "declared": artifact.declared,
                },
            )
        )
    if artifact.kind in PROOF_FILE_KINDS:
        return problems
    problems.extend(_partial_problems(artifact, max_holes, partial_text))
    return problems


def _partial_problems(
    artifact: Artifact, max_holes: int, partial_text: str | None = None
) -> list[Diagnostic]:
    """D-12's offload rule and the rest of what a partial has to be (R5), and — given the
    assembly's text — what it declares about its work (F29-R5; D-12 v3.44)."""
    problems: list[Diagnostic] = []
    if artifact.body_is_hole:
        problems.append(
            Diagnostic(
                "offload-whole-goal",
                "the assembly is a single hole: nothing has been decomposed (D-12 offload rule)",
                {},
            )
        )
    restated = [h for h in artifact.holes if h.defeq_goal]
    if restated:
        problems.append(
            Diagnostic(
                "offload-restated-goal",
                "a hole is the node's own goal under a new name: "
                + ", ".join(f"{h.name} : {h.type}" for h in restated)
                + " (D-12 offload rule)",
                {"holes": [h.name for h in restated]},
            )
        )
    # F07-T34: a hole that is the statement of a node above this one — the parent, the root, any
    # node that depends on this one however indirectly — hands that node's question back down,
    # and the statement graph would wait on itself. The goal check above sees only this node's
    # own goal; the extractor compares each hole with every ancestor staged for it.
    cyclic = [h for h in artifact.holes if h.defeq_ancestor]
    if cyclic:
        problems.append(
            Diagnostic(
                "offload-restates-ancestor",
                "a hole is the statement of a node this one decomposes, so the statement graph "
                "would wait on itself: "
                + ", ".join(f"{h.name} restates {h.defeq_ancestor}" for h in cyclic)
                + " (D-12 offload rule: a hole must be new work, not an ancestor restated)",
                {
                    "holes": [h.name for h in cyclic],
                    "restated": [{"hole": h.name, "ancestor": h.defeq_ancestor} for h in cyclic],
                },
            )
        )
    # R20: a hole whose printed closed type does not elaborate back to its obligation would be
    # written into a child that states a different proposition (found live 2026-09-17: two holes
    # published over the naturals that the assembly discharged over the reals, one that did not
    # typecheck at all). Refused here, before the merge, in every pre-merge caller; the post-merge
    # writer's refusal (R19) is the backstop for a partial merged under an older pin.
    unwritable = [h for h in artifact.holes if not h.closed_roundtrip]
    if unwritable:
        problems.append(
            Diagnostic(
                "hole-not-roundtrip",
                "the printed type of "
                + ", ".join(h.name for h in unwritable)
                + " does not elaborate back to the obligation it came from, so the child node "
                "written from it would state a different proposition. What usually cures it: "
                "ascribe the type where a bound variable or a numeral is used, so it does not "
                "depend on what surrounds it, or restate the hole over one type. The text as "
                "printed is in details.unwritable (F07-R19; refused before the merge, F07-R20)",
                # F07-T30: each hole's text once. The local type rides only when it differs from
                # the closed one, which it does for a hole under binders.
                {
                    "holes": [h.name for h in unwritable],
                    "unwritable": [
                        {"name": h.name, "closed_type": h.closed_type}
                        | ({"type": h.type} if h.type != h.closed_type else {})
                        for h in unwritable
                    ],
                },
            )
        )
    if artifact.unnamed:
        problems.append(
            Diagnostic(
                "hole-unnamed",
                f"{artifact.unnamed} sorry(s) are not bound by a `have`, so they name no child "
                "node; every hole in a partial is `have <name> : <type> := sorry`. A hole whose "
                "type opens with implicit or instance binders (`∀ {x} [inst], …`) is elaborated "
                "under their lambdas, so its bare `sorry` is unbound even under a `have`: write "
                "`:= no_implicit_lambda% sorry` there",
                {"unnamed": artifact.unnamed},
            )
        )
    # F29-R5 (D-12 v3.44): a partial names its approach, its licence and each hole's label and
    # claim in its own comments, so the decomposition is legible to the next reader without a
    # second submission. The service refuses one that does not before any precheck (F29-T3);
    # here the same rule meets a hand-opened pull request, held to the *extractor's* hole names
    # rather than the text scan's, so a hole the scan missed is still asked for its words. A
    # reduction is not asked: its one hole is the node restated under another name.
    if artifact.kind == "partial" and partial_text is not None:
        found = labels.problems(partial_text, hole_names=[h.name for h in artifact.holes])
        if found:
            problems.append(
                Diagnostic(
                    "partial-unlabelled",
                    "a partial names its approach, its licence and each hole's label and claim "
                    "in its comments (D-12 v3.44): one `-- approach:` line and one `-- licence:` "
                    "line before the first hole, and a `-- label:` line and a `-- claim: $…$` "
                    "line in the comment block directly above each hole's `have`. Missing or "
                    "malformed: " + "; ".join(p.message for p in found),
                    # ``missing``, not ``problems``: the step's own ``problems`` is every
                    # diagnostic's message (``run``), and a details key may not shadow it.
                    {"missing": [p.as_dict() for p in found]},
                )
            )
    if not artifact.holes and not artifact.body_is_hole:
        problems.append(
            Diagnostic(
                "partial-without-holes",
                "a partial proof has at least one hole; a proof with none is a proof (D-12)",
                {},
            )
        )
    if len(artifact.holes) > max_holes:
        problems.append(
            Diagnostic(
                "too-many-holes",
                f"{len(artifact.holes)} holes; a partial carries at most {max_holes} before it "
                "is a decomposition dump rather than a decomposition",
                {"holes": len(artifact.holes), "cap": max_holes},
            )
        )
    return problems


# --- the target's other statements, for a hole to be named against (F07-T7) --------------------

#: Where the probes and their manifest go, under the work directory: the sandbox sees the node
#: under check and the work directory and nothing else, so a sibling is read only once staged.
SIBLINGS_DIR = "siblings"
SIBLINGS_MANIFEST = "siblings.json"
#: F07-T34: the node's ancestors, staged the same way for the offload rule's cycle check.
ANCESTORS_DIR = "ancestors"
ANCESTORS_MANIFEST = "ancestors.json"
#: A probe's own declaration name. Elaborated on the artifact's imports, a sibling's statement
#: under its own name could redeclare what those imports hold — a dep's statement, reached
#: through the parent's Context — so every probe is renamed (the consolidation probe's lesson).
SIBLING_PROBE_NAME = "OpnSibling.probe"
_THEOREM_NAME_RE = re.compile(r"^(?P<kw>theorem|lemma)\s+[^\s:({\[]+", re.M)
_IMPORT_LINE_RE = re.compile(r"^import\s+\S+[ \t]*(?:\n|$)", re.M)


def _effective_deps(nodes_dir: Path) -> dict[str, list[str]]:
    """Every node's deps as they are now (``graph.effective_deps``), keyed in id order. A node
    whose ``META.yaml`` does not load is left out: naming a hole against it would be a guess."""
    deps: dict[str, list[str]] = {}
    for node_dir in sorted(p for p in nodes_dir.iterdir() if p.is_dir()):
        try:
            meta = schemas.load_yaml(node_dir / "META.yaml")
        except (OSError, schemas.SchemaError):
            continue
        deps[node_dir.name] = list(graphmod.effective_deps(nodes_dir, meta.get("deps")))
    return deps


def _dependents(deps: dict[str, list[str]], node_id: str) -> list[str]:
    """Every node that depends on ``node_id`` however indirectly, nearest first and in id order
    within a level, each once; never ``node_id`` itself, even when the record already loops."""
    seen = {node_id}
    level = [node_id]
    out: list[str] = []
    while level:
        reached = [
            other
            for other, its_deps in deps.items()
            if other not in seen and any(current in its_deps for current in level)
        ]
        seen.update(reached)
        out.extend(reached)
        level = reached
    return out


def _superseded(node_dir: Path) -> bool | None:
    """Whether a status record has replaced the node; ``None`` when its records do not load."""
    try:
        override = records.load_node_status(node_dir)
    except (OSError, schemas.SchemaError):
        return None
    return override is not None and override.status == "superseded"


def sibling_candidates(nodes_dir: Path, node_id: str) -> list[str]:
    """The nodes a hole of ``node_id`` may restate, in id order (F07-T7, D-29).

    Every other node of the target, except one that depends on ``node_id`` however indirectly —
    an edge from the parent to it would close a cycle, which is F07-T34's refusal instead
    (``ancestor_candidates``) — and a superseded one, whose statement lives on in the node that
    superseded it. A node whose ``META.yaml`` or status records do not load is left out: naming
    a hole against it would be a guess.
    """
    deps = _effective_deps(nodes_dir)
    dependents = set(_dependents(deps, node_id))
    return [
        other
        for other in deps
        if other != node_id and other not in dependents and _superseded(nodes_dir / other) is False
    ]


def ancestor_candidates(nodes_dir: Path, node_id: str) -> list[str]:
    """The nodes a hole of ``node_id`` must not restate, nearest first (F07-T34, D-12).

    Every node that depends on ``node_id`` however indirectly, over each node's deps read through
    its revision chain. A superseded node is neither asked about nor climbed through: the graph
    means its successor now, which is reached through the revised deps of the nodes above it. A
    node whose status records do not load is still climbed and asked about, because leaving out
    a node that may be an ancestor would let the cycle through. The node itself is not its own
    ancestor: its goal is ``defeq_goal``'s question.
    """
    deps = {
        other: its_deps
        for other, its_deps in _effective_deps(nodes_dir).items()
        if other == node_id or _superseded(nodes_dir / other) is not True
    }
    return _dependents(deps, node_id)


def sibling_probe(statement_text: str) -> str:
    """A sibling's statement as a probe: imports removed (the artifact's are the environment) and
    the theorem renamed to ``SIBLING_PROBE_NAME``."""
    body = _IMPORT_LINE_RE.sub("", statement_text)
    return _THEOREM_NAME_RE.sub(rf"\g<kw> {SIBLING_PROBE_NAME}", body, count=1)


def _stage_probes(
    nodes_dir: Path, candidates: list[str], dest: Path, manifest_name: str, stem: str
) -> Path | None:
    """Each candidate's statement as a probe under ``dest``, and the manifest naming them in
    order; ``None`` when no candidate has a statement to stage."""
    entries: list[dict[str, str]] = []
    for index, other in enumerate(candidates):
        try:
            text = (nodes_dir / other / "Statement.lean").read_text(encoding="utf-8")
        except OSError:
            continue
        probe = sibling_probe(text)
        decl = layout.parse_declaration(probe, f"{other}/Statement.lean")
        if isinstance(decl, Diagnostic):
            continue
        name = f"{stem}{index}.lean"
        dest.mkdir(parents=True, exist_ok=True)
        (dest / name).write_text(probe, encoding="utf-8")
        entries.append({"node": other, "file": name, "decl": decl})
    if not entries:
        return None
    manifest = dest / manifest_name
    manifest.write_text(json.dumps(entries, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return manifest


def stage_siblings(workdir: Path, node: layout.Node) -> Path | None:
    """Stage each candidate's probe in ``workdir`` and write the manifest ``opn-artifact-type
    --siblings`` reads; ``None`` when there is no sibling to ask about."""
    nodes_dir = node.path.parent
    candidates = sibling_candidates(nodes_dir, node.node_id)
    return _stage_probes(
        nodes_dir, candidates, workdir / SIBLINGS_DIR, SIBLINGS_MANIFEST, "Sibling"
    )


def stage_ancestors(workdir: Path, node: layout.Node) -> Path | None:
    """F07-T34: stage each ancestor's probe in ``workdir`` (the sandbox sees nothing else) and
    write the manifest ``opn-artifact-type --ancestors`` reads; ``None`` for a node nothing
    depends on."""
    nodes_dir = node.path.parent
    candidates = ancestor_candidates(nodes_dir, node.node_id)
    return _stage_probes(
        nodes_dir, candidates, workdir / ANCESTORS_DIR, ANCESTORS_MANIFEST, "Ancestor"
    )


# --- running it ----------------------------------------------------------------------------------


def request(  # noqa: PLR0913 — the request's inputs, each named
    ctx: RunContext,
    kind: Kind,
    *,
    node_dir: Path,
    artifact: Path,
    artifact_module: str,
    siblings: Path | None = None,
    ancestors: Path | None = None,
) -> ArtifactRequest:
    node = ctx.node
    assert node is not None
    return ArtifactRequest(
        statement=node_dir / "Statement.lean",
        statement_module=layout.node_module(node.node_id, "Statement"),
        decl=node.statement.decl_name,
        artifact=artifact,
        artifact_module=artifact_module,
        artifact_decl=expected_decl(kind, node.statement.decl_name),
        kind=kind,
        siblings=siblings,
        ancestors=ancestors,
    )


def run(  # noqa: PLR0913 — the request, and where it is read from
    ctx: RunContext,
    tc: ResolvedToolchain,
    req: ArtifactRequest,
    kind: Kind,
    *,
    seam: Toolchain | None = None,
    search_path: Sequence[Path] | None = None,
) -> tuple[Artifact | None, StepResult | None]:
    """Call the metaprogram and turn its answer into an ``Artifact`` or a step failure. ``seam``
    and ``search_path`` are the judging directory's when the request is the compiled form
    (F02-T12); by default the elaborating form's, over the build."""
    reader = seam if seam is not None else ctx.toolchain
    where = list(search_path) if search_path is not None else [ctx.build_dir]
    try:
        result = reader.artifact_type(tc, req, where, timeout_s=ctx.wallclock_s)
    except subprocess.TimeoutExpired:
        return None, StepResult.failed(
            "timeout", f"the artifact-type check exceeded the {ctx.wallclock_s:g}s cap"
        )
    failure = _metaprogram_failure(result)
    if failure is not None:
        return None, failure
    artifact = Artifact.of(kind, result.doc)
    problems = check(artifact, partial_text=_partial_text(ctx) if kind == "partial" else None)
    ctx.data["artifact"] = artifact.as_dict()
    if problems:
        first = problems[0]
        return artifact, StepResult.failed(
            first.code,
            first.message,
            **first.details,
            problems=[d.message for d in problems],
        )
    return artifact, None


def _metaprogram_failure(result: MetaprogramResult) -> StepResult | None:
    if result.ok:
        return None
    if not result.doc:
        return StepResult.failed(
            "metaprogram-failed",
            f"opn-artifact-type exited {result.exit_code} without a JSON verdict",
            exit_code=result.exit_code,
            output=result.output,
        )
    return StepResult.failed(
        "artifact-elaboration",
        result.error or "the artifact does not elaborate",
        messages=[m.as_dict() for m in result.messages],
    )


# --- the judgment, from step 4 (F07-R4, R5 dispatched; F11-T4) ----------------------------------

#: What step 2 records when the submission is a partial: where the assembly is, relative to the
#: node, and the file itself (F07-R3's partial mode, D-12 #5).
PARTIAL_KEY = "partial"
#: D-25 v3.13: step 2 records a proved node's alternate here; step 4 stages it as the Proof module.
ALTERNATE_KEY = "alternate"
ARTIFACT_KEY = "artifact"


def _partial_text(ctx: RunContext) -> str | None:
    """The assembly step 2 took (``ctx.data['partial']['file']``), as text; ``None`` when step 2
    recorded no assembly — a caller driving the extractor alone, which then asks nothing of the
    words (F29-R5)."""
    chosen = ctx.data.get(PARTIAL_KEY)
    if not isinstance(chosen, dict) or not chosen.get("file"):
        return None
    return Path(str(chosen["file"])).read_text(encoding="utf-8")


def _annex_steps_problem(ctx: RunContext, node_dir: Path, artifact: Artifact) -> Diagnostic | None:
    """F18-R6: ``postmerge.check_annex_steps`` over the assembly step 2 took and the holes the
    extractor just named; ``None`` when step 2 recorded no assembly."""
    from opn_gate import postmerge  # noqa: PLC0415 — postmerge imports the steps

    text = _partial_text(ctx)
    if text is None:
        return None
    return postmerge.check_annex_steps(node_dir, text, [h.name for h in artifact.holes])


#: F02-T12, F08-T29b: the artifacts with no holes, judged from compiled modules only.
COMPILED_KINDS: tuple[Kind, ...] = ("counterexample", "vacuity")
#: F02-T13: the artifacts with holes, whose assembly is read from compiled modules too: its olean
#: (the one step 4 replayed) is added through the kernel into an environment imported only from
#: modules of record, and the holes are extracted from that.
HOLE_KINDS: tuple[Kind, ...] = ("partial", "reduction")
#: F02-T13: the judging area a partial's probes are staged in, beside the judging directory's
#: other inputs and never in the work directory.
HOLES_AREA = "holes"


def _run_compiled(
    ctx: RunContext, tc: ResolvedToolchain, req: ArtifactRequest, kind: Kind
) -> tuple[Artifact | None, StepResult | None]:
    """F02-T12, F08-T29b: the statement built from the node's own files in the judging directory,
    the artifact read from the module step 4 replayed there; both mounted read-only, nothing
    writable, and no source an argument.

    F02-T13: a partial's (or a reduction's) assembly too. Its olean and the graph modules it
    imports (the deps' and uses' ``Proof`` modules, the generated ``Context``s) are read by path
    from ``modules/``, which is not on the program's ``LEAN_PATH``: only the statement's own
    build is, so every module the program imports with its extensions is one the gate built from
    the record (the target's definitions, the node's ``Context`` and ``Statement``) or the
    toolchain's and Mathlib's. The sibling and ancestor probes are staged in a judging area."""
    node = ctx.node
    judge = ctx.data.get(judging.KEY)
    if node is None or not isinstance(judge, judging.Judge):
        return None, StepResult.failed("step-order", "the artifact check needs step 4's build")
    target_dir = layout.gate_spec_path(ctx.graph_root, ctx.claim.target_id).parent
    problem = judging.node_statement(
        ctx.toolchain, tc, target_dir, node, judge, timeout_s=ctx.wallclock_s
    )
    if problem is not None:
        return None, StepResult(ok=False, diagnostic=problem)
    build = judge.statement / "build"
    compiled = replace(req, statement_olean=judging.statement_olean(build, node.node_id))
    if kind not in HOLE_KINDS:
        seam = judging.confined(ctx.toolchain, read_only=[judge.modules, build])
        return run(ctx, tc, compiled, kind, seam=seam, search_path=[judge.modules])
    probes = judging.area(ctx.workdir, HOLES_AREA)
    compiled = replace(
        compiled,
        artifact_olean=judge.modules / module_output_path(req.artifact_module, ".olean"),
        modules=judge.modules,
        siblings=stage_siblings(probes, node),
        ancestors=stage_ancestors(probes, node),
    )
    # F35-R6: an assembly that imports a listed development finds its modules on the search
    # path, as it finds Mathlib's: from the verified copies, which no compile could write.
    from opn_gate import node_imports  # noqa: PLC0415 — beside its one use here

    held = [item.directory for item in node_imports.held_in(ctx.data)]
    seam = judging.confined(ctx.toolchain, read_only=[judge.modules, build, probes, *held])
    return run(ctx, tc, compiled, kind, seam=seam, search_path=[build, *held])


def judge(ctx: RunContext, tc: ResolvedToolchain) -> StepResult:
    """D-12's shape rule, at the end of step 4 where the build it needs exists (F07-R4, R5;
    dispatched in F11-T4). Not a step of its own: the verdict's steps are D-4's numbering,
    which the attestation carries and every consumer reads, so this is step 4's last word.

    A plain proof needs nothing here — F00-R19's textual rule already made it the statement with
    the ``sorry`` replaced. A counterexample or a vacuity certificate declares a different type,
    checked by the metaprogram against ``¬ S`` or ``¬ W`` (R4). A partial is the statement's
    declaration with holes; the metaprogram extracts them and applies the offload rule (R5),
    and the record it leaves in ``ctx.data`` is what the post-merge job turns into children.
    """
    node = ctx.node
    assert node is not None
    staged_dir = ctx.workdir / "src" / "Nodes" / node.node_id
    proof = staged_dir / "Proof.lean"
    if ctx.data.get(PARTIAL_KEY) is not None:
        kind: Kind = "partial"
    else:
        declared, problem = declared_kind(
            node.statement.decl_name, proof.read_text(encoding="utf-8")
        )
        if problem is not None:
            return StepResult(ok=False, diagnostic=problem)
        assert declared is not None
        if declared == "proof":
            ctx.data[ARTIFACT_KEY] = {"kind": "proof", "decl": node.statement.decl_name}
            return StepResult.passed()
        kind = declared
    req = request(
        ctx,
        kind,
        node_dir=staged_dir,
        artifact=proof,
        artifact_module=layout.node_module(node.node_id, "Proof"),
    )
    # F02-T12, T13: every artifact that reaches here is judged from compiled modules. F07-T7,
    # F07-T34: only a partial's holes become nodes or can close a cycle, so only a partial asks
    # about siblings and ancestors; ``_run_compiled`` stages both in the judging directory.
    artifact, failure = _run_compiled(ctx, tc, req, kind)
    if failure is not None:
        return failure
    assert artifact is not None
    if kind == "partial":
        # F18-R6 (D-31 v3.26): a skeleton that cites a stepped annex names each hole after one of
        # its steps. The names are the extractor's, known only now, so the refusal is step 4's
        # last word and comes before the merge; the post-merge writer repeats it as a backstop.
        stepped = _annex_steps_problem(ctx, node.path, artifact)
        if stepped is not None:
            return StepResult(ok=False, diagnostic=stepped)
    return StepResult.passed_with(
        "artifact-" + ("reduction" if artifact.is_reduction else artifact.kind),
        f"{artifact.kind}: {artifact.decl} declares {artifact.declared}"
        + (f"; {len(artifact.holes)} hole(s)" if artifact.holes else ""),
        kind=artifact.kind,
        holes=[h.name for h in artifact.holes],
    )
