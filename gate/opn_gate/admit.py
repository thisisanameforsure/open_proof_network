"""Mechanical admission: may this node directory enter the graph? (F08-R1, R4; D-29, D-30)

D-29's rule is that structure needs no human approval — a proposed node is admitted if it passes
the same checks the gate already applies to statements, and refused otherwise. No curator signs
off on a well-formed node, and no reviewer can wave a malformed one through. So admission is not
a new kind of check: it is F00's layout rule, F01's witness and context rules, F02's hazard
checkers and F03's acyclicity, run in one order over a node that has no proof yet.

The order is R1's, and it is chosen so the first failure is the most useful one: a statement that
does not elaborate makes every later question meaningless, a witness that does not typecheck
makes the hazards moot. Each check runs only if the ones before it passed, and the verdict names
the first failure, in the shape a gate verdict has (F00-R7).

What is *not* here: any judgment about whether the statement is worth having. That is the
frontier's business and the curator's (D-25, D-14), and admission has no opinion.
"""

from __future__ import annotations

import logging
import shutil
import subprocess
import traceback
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from opn_gate import graph as graphmod
from opn_gate import judging, layout, records, schemas
from opn_gate.diagnostic import Diagnostic
from opn_gate.scaffold import LABELS_NEEDING_PROOF, RELATION_DECL, RELATION_FILE
from opn_gate.steps.base import RunContext, Step, StepResult
from opn_gate.steps.deps import check_context, required_signatures
from opn_gate.steps.hazards import HazardsStep, StatementStep
from opn_gate.steps.toolchain_step import ToolchainStep
from opn_gate.steps.witness import WitnessStep
from opn_gate.toolchain import MetaprogramResult, RelationRequest, ResolvedToolchain

log = logging.getLogger(__name__)

STATEMENT_MODULE = "Statement"
#: The one axiom a statement is expected to rest on: its own ``sorry`` body (D-3).
SORRY_AXIOM = "sorryAx"


@dataclass(frozen=True)
class CheckRecord:
    name: str
    result: str  # pass | fail | skipped
    diagnostic: Diagnostic | None = None

    def as_dict(self, max_bytes: int | None = None) -> dict[str, Any]:
        return {
            "check": self.name,
            "result": self.result,
            "diagnostic": None if self.diagnostic is None else self.diagnostic.as_dict(max_bytes),
        }


@dataclass(frozen=True)
class Admission:
    """The verdict, in the gate's shape but keyed by check name rather than D-4 step number."""

    admitted: bool
    checks: tuple[CheckRecord, ...]
    first_failing_check: str | None = None
    diagnostic: Diagnostic | None = None
    data: dict[str, Any] = field(default_factory=dict)

    def as_dict(self, max_bytes: int | None = None) -> dict[str, Any]:
        return {
            "verdict": "pass" if self.admitted else "fail",
            "first_failing_check": self.first_failing_check,
            "diagnostic": None if self.diagnostic is None else self.diagnostic.as_dict(max_bytes),
            "checks": [c.as_dict(max_bytes) for c in self.checks],
        }


# --- the checks admission adds to the ones the steps already are --------------------------------


class StatementAxiomsCheck:
    """R1: ``Statement.lean`` elaborates, and rests on nothing but its own ``sorry``.

    A statement that quietly leans on an axiom outside the graph's allowlist is a statement about
    a different mathematics than the one the target claims, and it would be inherited by every
    proof of it — so it is refused at admission, where it costs one person a rewrite, rather than
    at the first submission, where it costs everyone who tried.
    """

    number = 5
    name = "statement-axioms"

    def run(self, ctx: RunContext) -> StepResult:  # noqa: PLR0911 — one return per rule
        node = ctx.node
        tc: ResolvedToolchain | None = ctx.data.get("toolchain")
        if node is None or tc is None:
            return StepResult.failed("check-order", "the axiom check needs the earlier checks")
        module = layout.node_module(node.node_id, STATEMENT_MODULE)
        src = ctx.workdir / "src"
        try:
            elab = ctx.toolchain.elaborate(
                tc,
                src / "Nodes" / node.node_id / "Statement.lean",
                module,
                ctx.build_dir,
                root=src,
                timeout_s=ctx.wallclock_s,
            )
        except subprocess.TimeoutExpired:
            return StepResult.failed(
                "timeout", f"the statement exceeded the {ctx.wallclock_s:g}s wall-clock cap"
            )
        if not elab.ok:
            return StepResult.failed(
                "statement-elaboration",
                "Statement.lean does not elaborate",
                module=module,
                messages=[m.as_dict() for m in elab.errors or elab.messages],
            )
        try:
            found = ctx.toolchain.axioms(
                tc,
                module,
                node.statement.decl_name,
                [ctx.build_dir],
                ctx.workdir / "axioms",
                timeout_s=ctx.wallclock_s,
            )
        except subprocess.TimeoutExpired:
            return StepResult.failed("timeout", "the axiom check exceeded the wall-clock cap")
        if not found.ok:
            return StepResult.failed(
                "statement-axioms-unreadable",
                "could not read the statement's axioms",
                output=found.output[-2000:],
            )
        allowed = {*ctx.spec["axiom_allowlist"], SORRY_AXIOM}
        outside = sorted(a for a in found.axioms if a not in allowed)
        ctx.data["statement_axioms"] = sorted(found.axioms)
        if outside:
            return StepResult.failed(
                "statement-axiom",
                f"Statement.lean rests on axioms outside the allowlist: {', '.join(outside)}",
                axioms=outside,
            )
        return StepResult.passed()


class ContextCheck:
    """R1: ``Context.lean`` carries each declared dep's signature (F01-R6), for a node with no
    proof — so this is step 8's first half and nothing else."""

    number = 8
    name = "context"

    def run(self, ctx: RunContext) -> StepResult:
        node = ctx.node
        if node is None:
            return StepResult.failed("check-order", "the context check needs the layout check")
        # F07-T77: deps then lemmas, the one list step 8 reads (a proposal never has lemmas; a
        # revision of a node that has them keeps the same rule).
        problem = check_context(node, required_signatures(node))
        return problem if problem is not None else StepResult.passed()


class GraphCheck:
    """R1: every declared dep is a node of this target, and the graph with this node stays a DAG
    (F03-R3). Read from META alone, because a proposal's siblings need not be loadable for the
    question 'does this create a cycle?' to have an answer."""

    number = 8
    name = "graph"

    def run(self, ctx: RunContext) -> StepResult:
        node = ctx.node
        if node is None:
            return StepResult.failed("check-order", "the graph check needs the layout check")
        nodes_dir = layout.graph_nodes_dir(ctx.graph_root, ctx.claim.target_id)
        try:
            edges = dep_edges(nodes_dir)
        except schemas.SchemaError as exc:
            return StepResult.failed("graph-unreadable", str(exc))
        absent = graphmod.missing_dep(edges)
        if absent is not None:
            owner, dep = absent
            return StepResult.failed(
                "dep-unknown",
                f"node {owner!r} declares dep {dep!r}, which is not a node of this target",
                node=owner,
                dep=dep,
            )
        cycle = graphmod.find_cycle(edges)
        if cycle is not None:
            return StepResult.failed(
                "dependency-cycle",
                "dependency cycle: " + " -> ".join(cycle),
                cycle=cycle,
            )
        ctx.data["graph"] = {"nodes": sorted(edges), "deps": edges.get(node.node_id, ())}
        return StepResult.passed()


class DeclarationCheck:
    """R1: no two nodes of a target declare the same theorem name (F08-Q18).

    Each node's ``Statement.lean`` is its own module, so Lean is perfectly happy to elaborate two
    nodes that declare ``OpnProp.and_swap`` — the clash is invisible until some later node depends
    on both, and then it surfaces in *that* node's ``Context.lean``, where the two signatures
    collide (F01-R6). That is the wrong place and the wrong person: the node that fails is the one
    that did nothing wrong. So the name is checked where it is introduced.

    The exception is a revision (D-8, F08-R9): ``<id>-v<n>`` supersedes ``<id>`` and restates the
    same theorem deliberately, which is the whole point of a revision. A node may therefore share
    its declaration with the node it names in ``supersedes``, and with no other.

    This is a string comparison over sibling statements, so it needs no toolchain and runs before
    anything is elaborated — the cheapest refusal in the order.
    """

    number = 5
    name = "declaration"

    def run(self, ctx: RunContext) -> StepResult:
        node = ctx.node
        if node is None:
            return StepResult.failed("check-order", "the declaration check needs the layout check")
        nodes_dir = layout.graph_nodes_dir(ctx.graph_root, ctx.claim.target_id)
        if not nodes_dir.is_dir():
            return StepResult.passed()
        siblings = (
            (sibling.name, (sibling / "Statement.lean").read_text(encoding="utf-8"))
            for sibling in sorted(p for p in nodes_dir.iterdir() if p.is_dir())
            if (sibling / "Statement.lean").is_file()
        )
        holder = declaration_holder(
            node.statement.decl_name,
            siblings,
            own=node.node_id,
            supersedes=str(node.meta.get("supersedes") or "") or None,
        )
        if holder is not None:
            return StepResult.failed(
                "declaration-clash",
                clash_message(holder, node.statement.decl_name),
                node=holder,
                declaration=node.statement.decl_name,
            )
        return StepResult.passed()


def declaration_holder(
    decl_name: str,
    siblings: Iterable[tuple[str, str]],
    *,
    own: str | None = None,
    supersedes: str | None = None,
) -> str | None:
    """The first of ``siblings`` — ``(node id, Statement.lean text)`` — that declares
    ``decl_name``, or ``None``. The node itself (``own``) and the node it supersedes (D-8) are
    never holders. A sibling whose own statement is malformed is that node's problem, not this
    one's: it cannot have been admitted, and it cannot be collided with either.

    F08-T19: the service asks the same question, through this function, of the merged nodes and
    of the proposals it has open, before it opens another (``proposals.check_declaration_free``).
    """
    for sibling_id, text in siblings:
        if sibling_id in (own, supersedes):
            continue
        parsed = layout.parse_statement(text)
        if isinstance(parsed, layout.Statement) and parsed.decl_name == decl_name:
            return sibling_id
    return None


def clash_message(holder: str, decl_name: str) -> str:
    """The ``declaration-clash`` refusal, as the gate words it and the service repeats it."""
    return (
        f"node {holder!r} already declares {decl_name}; a node may only restate a declaration "
        f"by superseding the node that holds it (D-8)"
    )


class RelationCheck:
    """R4, D-30: a variant's label above ``related`` is a claim, and the claim is kernel-checkable.

    ``resolves`` means the variant implies the root, ``partial`` means the root implies the
    variant. Getting the direction backwards is the failure the label exists to price, so the
    gate derives the expected implication from the label and compares, rather than reading the
    label and believing it.

    The label is the ``-- relation:`` line in ``Relation.lean`` (F03's convention), so a claim
    and its proof are the same file: there is no way to assert ``resolves`` and supply nothing.
    """

    number = 9
    name = "relation"

    def run(self, ctx: RunContext) -> StepResult:  # noqa: PLR0911 — one return per rule
        node = ctx.node
        tc: ResolvedToolchain | None = ctx.data.get("toolchain")
        if node is None or tc is None:
            return StepResult.failed("check-order", "the relation check needs the earlier checks")
        origin = str(node.meta.get("origin"))
        relation_path = node.path / RELATION_FILE
        if origin != "variant":
            if relation_path.is_file():
                return StepResult.failed(
                    "relation-not-a-variant",
                    f"{RELATION_FILE} belongs to variants only (D-3); this node's origin is "
                    f"{origin!r}",
                    origin=origin,
                )
            return StepResult.passed()
        label = graphmod.relation_of(node.path, origin) or "related"
        ctx.data["relation_label"] = label
        if label not in LABELS_NEEDING_PROOF:
            if relation_path.is_file():
                lines = " or ".join(f"`-- relation: {x}`" for x in LABELS_NEEDING_PROOF)
                return StepResult.failed(
                    "relation-unlabelled",
                    f"{RELATION_FILE} is present but claims nothing: add a {lines} line, "
                    "or drop the file (D-30)",
                    label=label,
                )
            return StepResult.passed()
        root_id = root_of(ctx.graph_root, ctx.claim.target_id, exclude=node.node_id)
        if root_id is None or root_id == node.node_id:
            return StepResult.failed(
                "relation-root-unknown",
                "the target's root is not known, so there is nothing to relate the variant to",
            )
        root_dir = node.path.parent / root_id
        root = layout.load_node(root_dir, ctx.claim.target_id)
        if isinstance(root, list):
            return StepResult.failed(
                "relation-root-invalid", f"the root {root_id}: {root[0].message}"
            )
        declared = layout.parse_declaration(
            relation_path.read_text(encoding="utf-8"), RELATION_FILE
        )
        if isinstance(declared, Diagnostic):
            return StepResult(ok=False, diagnostic=declared)
        if declared != RELATION_DECL:
            return StepResult.failed(
                "relation-decl",
                f"{RELATION_FILE} declares {declared}; D-30's relation proof is "
                f"`theorem {RELATION_DECL}`",
                declared=declared,
            )
        try:
            prepared = compiled_relation(ctx, tc, node, root_id, root_dir, relation_path)
            if isinstance(prepared, StepResult):
                return prepared
            req = RelationRequest(
                variant=node.path / "Statement.lean",
                variant_module=layout.node_module(node.node_id, STATEMENT_MODULE),
                variant_decl=node.statement.decl_name,
                root=root_dir / "Statement.lean",
                root_module=layout.node_module(root_id, STATEMENT_MODULE),
                root_decl=root.statement.decl_name,
                label=label,
                relation=relation_path,
                relation_module=layout.node_module(node.node_id, "Relation"),
                relation_decl=RELATION_DECL,
                imports=prepared.imports,
                variant_olean=judging.statement_olean(prepared.build, node.node_id),
                root_olean=judging.statement_olean(prepared.build, root_id),
                relation_olean=prepared.relation,
            )
            # F02-T12: the judging call reads compiled modules only, read-only, nothing writable
            reader = judging.confined(
                ctx.toolchain, read_only=[prepared.build, prepared.relation.parent]
            )
            result = reader.relation_type(tc, req, [prepared.build], timeout_s=ctx.wallclock_s)
        except subprocess.TimeoutExpired:
            return StepResult.failed("timeout", "the relation check exceeded the wall-clock cap")
        return relation_verdict(ctx, label, result)


@dataclass(frozen=True)
class CompiledRelation:
    """F02-T12: what the relation check hands ``opn-relation-type``: the statements' build in
    the judging directory, the relation proof's olean taken from its own compile, and the
    imports the environment is made from."""

    build: Path
    relation: Path
    imports: tuple[str, ...]


def compiled_relation(  # noqa: PLR0913, PLR0917 — one argument per fact the build needs
    ctx: RunContext,
    tc: ResolvedToolchain,
    node: layout.Node,
    root_id: str,
    root_dir: Path,
    relation_path: Path,
) -> CompiledRelation | StepResult:
    """F02-T12: the variant's and the root's statements built from their own files in the judging
    directory (the root's Context failing is named, F08-Q13), then the relation proof compiled in
    a call of its own under the union of the three files' imports, as the elaborating program
    imported them. A graph module the relation proof imports must be one the statements import:
    nothing else is built where it is compiled."""
    target_dir = layout.gate_spec_path(ctx.graph_root, ctx.claim.target_id).parent
    where = judging.area(ctx.workdir, "relation")
    trusted = where / judging.STATEMENT_DIR
    problem = judging.build_statements(
        ctx.toolchain,
        tc,
        target_dir,
        [
            (node.node_id, node.path / "Context.lean", node.path / "Statement.lean"),
            (root_id, root_dir / "Context.lean", root_dir / "Statement.lean"),
        ],
        trusted,
        timeout_s=ctx.wallclock_s,
    )
    if problem is not None:
        module = problem.details.get("module")
        if module == layout.node_module(root_id, "Context"):
            return StepResult.failed(
                "relation-root-context",
                f"{module} does not elaborate, so the root's statement cannot be read",
                module=module,
                messages=list(problem.details.get("messages") or []),
            )
        return StepResult.failed(
            "relation-elaboration",
            f"the statements the relation proof relates do not elaborate: {problem.message}",
            messages=list(problem.details.get("messages") or []),
        )
    text = relation_path.read_text(encoding="utf-8")
    imports: list[str] = []
    for source in (node.path / "Statement.lean", root_dir / "Statement.lean"):
        for module in judging.header_imports(source.read_text(encoding="utf-8")):
            if module not in imports:
                imports.append(module)
    from opn_gate import node_imports  # noqa: PLC0415 — beside its one use here

    developments = node_imports.developments(node.path.parent.parent)
    for module in judging.header_imports(text):
        if module in imports:
            continue
        # F35-R6 (D-38): a relation proof never stands on an imported development.
        borrowed = node_imports.statement_problem(RELATION_FILE, module, developments)
        if borrowed is not None:
            return StepResult(ok=False, diagnostic=borrowed)
        if layout.module_origin(module)[0] in ("node", "defs"):
            return StepResult.failed(
                "relation-elaboration",
                f"{RELATION_FILE}: import {module} is not among the statements' imports",
                messages=[],
            )
        imports.append(module)
    build = trusted / "build"
    elab, olean = judging.compile_contributed(
        ctx.toolchain,
        tc,
        text=judging.with_header(text, imports),
        module=layout.node_module(node.node_id, "Relation"),
        trusted_build=build,
        where=where,
        timeout_s=ctx.wallclock_s,
    )
    if olean is None:
        return StepResult.failed(
            "relation-elaboration",
            "relation does not elaborate",
            messages=[m.as_dict() for m in elab.errors or elab.messages],
        )
    return CompiledRelation(build=build, relation=olean, imports=tuple(imports))


def stage_context(
    ctx: RunContext, tc: ResolvedToolchain, node_id: str, node_dir: Path
) -> StepResult | None:
    """Compile ``node_id``'s ``Context.lean`` into the build directory, or say why not.

    The relation proof and the root's statement import the root's Context, and only the node
    under admission has had its own compiled (by the layout check). Without this the metaprogram
    cannot import what the files it is handed say they need.
    """
    src = ctx.workdir / "src"
    dest = src / "Nodes" / node_id
    dest.mkdir(parents=True, exist_ok=True)
    for name in ("Statement.lean", "Context.lean"):
        source = node_dir / name
        if source.is_file():
            shutil.copy(source, dest / name)
    ctx.build_dir.mkdir(parents=True, exist_ok=True)
    module = layout.node_module(node_id, "Context")
    try:
        elab = ctx.toolchain.elaborate(
            tc, dest / "Context.lean", module, ctx.build_dir, root=src, timeout_s=ctx.wallclock_s
        )
    except subprocess.TimeoutExpired:
        return StepResult.failed("timeout", f"compiling {module} exceeded the wall-clock cap")
    if not elab.ok:
        return StepResult.failed(
            "relation-root-context",
            f"{module} does not elaborate, so the root's statement cannot be read",
            module=module,
            messages=[m.as_dict() for m in elab.errors or elab.messages],
        )
    return None


def root_of(graph_root: Path, target_id: str, *, exclude: str | None = None) -> str | None:
    """The target's root: what the products say, else what the declaration says, else the one
    node nothing depends on (F03-Q5's rule, asked without loading every node).

    ``exclude`` drops the node being admitted from the last of those, because a proposal is
    un-depended-on by construction and would otherwise look like a second root.
    """
    target_dir = graph_root / "targets" / target_id
    rendered = target_dir / "graph.json"
    if rendered.is_file():
        try:
            root = schemas.load_json(rendered).get("root")
        except schemas.SchemaError:
            root = None
        if isinstance(root, str) and root:
            return root
    declaration = records.load_target_status(target_dir)
    if declaration is not None and declaration.doc.get("root"):
        return str(declaration.doc["root"])
    try:
        edges = dep_edges(layout.graph_nodes_dir(graph_root, target_id))
    except (schemas.SchemaError, OSError):
        return None
    depended_on = {dep for deps in edges.values() for dep in deps}
    roots = sorted(set(edges) - depended_on - ({exclude} if exclude else set()))
    return roots[0] if len(roots) == 1 else None


def relation_verdict(ctx: RunContext, label: str, result: MetaprogramResult) -> StepResult:
    """R4: what the relation metaprogram's answer means."""
    ok, doc = result.ok, result.doc
    if not ok and not doc:
        return StepResult.failed(
            "metaprogram-failed",
            f"opn-relation-type exited {result.exit_code} without a JSON verdict",
            exit_code=result.exit_code,
            output=result.output,
        )
    if not ok:
        return StepResult.failed(
            "relation-elaboration",
            str(doc.get("error") or "the relation proof does not elaborate"),
            messages=[m.as_dict() for m in result.messages],
        )
    ctx.data["relation"] = {
        "label": label,
        "expected": doc.get("expected"),
        "declared": doc.get("declared"),
        "axioms": sorted(str(a) for a in doc.get("axioms") or []),
    }
    axioms = ctx.data["relation"]["axioms"]
    if SORRY_AXIOM in axioms:
        return StepResult.failed(
            "relation-sorry",
            f"{RELATION_FILE} depends on sorryAx: the implication is claimed, not proved (D-30)",
            axioms=axioms,
        )
    allowed = set(ctx.spec["axiom_allowlist"])
    outside = [a for a in axioms if a not in allowed]
    if outside:
        return StepResult.failed(
            "relation-axiom",
            f"{RELATION_FILE} depends on axioms outside the allowlist: {', '.join(outside)}",
            axioms=outside,
        )
    if doc.get("matches") is not True:
        return StepResult.failed(
            "relation-direction",
            f"a variant labeled {label!r} must prove {doc.get('expected')}, but "
            f"{RELATION_FILE} proves {doc.get('declared')} (D-30)",
            label=label,
            expected=doc.get("expected"),
            declared=doc.get("declared"),
        )
    return StepResult.passed()


def dep_edges(nodes_dir: Path) -> dict[str, tuple[str, ...]]:
    """Every node of the target and the deps its META declares — ids only (F03-R3's question)."""
    edges: dict[str, tuple[str, ...]] = {}
    for node_dir in sorted(p for p in nodes_dir.iterdir() if p.is_dir()):
        meta_path = node_dir / "META.yaml"
        if not meta_path.is_file():
            msg = f"{node_dir.name} has no META.yaml"
            raise schemas.SchemaError(msg)
        meta = schemas.load_yaml(meta_path)
        edges[node_dir.name] = graphmod.effective_deps(nodes_dir, meta.get("deps"))
    return edges


# --- the order, and running it -------------------------------------------------------------------


def witness_slot_is_open(node: layout.Node, target_id: str) -> bool:
    """R14 (Q21): a hole's D-8 revision carrying the witness slot it inherited, and nothing looser.

    D-29 admits a hole without a witness and leaves it blocked until one is supplied; the
    post-merge job creates such a node with the slot and never passes admission. A revision of
    that hole copies the slot (R9) and *does* pass admission, where step 7 refused it as
    ``witness-sorry``, so a mis-generated hole could not be corrected (2026-09-17: four of five
    calibration corrections refused). Four conditions, each carrying weight: a hole origin; a
    ``supersedes`` naming a node of the target; that node itself a hole; and the witness byte for
    byte the slot the writer writes. The last is what keeps this from weakening step 7: anything a
    curator touched, a hand-written ``sorry`` included, meets D-4 step 7 in full.
    """
    from opn_gate.postmerge import WITNESS_SLOT  # noqa: PLC0415 (postmerge imports admit)

    if str(node.meta.get("origin", "")) not in graphmod.HOLE_ORIGINS:
        return False
    superseded = str(node.meta.get("supersedes") or "")
    if not superseded:
        return False
    old = layout.load_node(node.path.parent / superseded, target_id)
    if not isinstance(old, layout.Node):
        return False
    if str(old.meta.get("origin", "")) not in graphmod.HOLE_ORIGINS:
        return False
    witness = node.path / "Witness.lean"
    return witness.is_file() and witness.read_text(encoding="utf-8") == WITNESS_SLOT.format(
        expected="True"
    )


class WitnessSlotCheck:
    """Step 7 under admission, with D-29's one carve-out (R14, Q21).

    Registered under the stable name ``witness``; the submission pipeline's own step 7 is not
    this class and is untouched. The pass is recorded, never silent (C7): the verdict names the
    hole revised, and the products then derive ``blocked``/``witness-missing`` for the revision
    exactly as they do for the hole (F03-T9), so it stays on the frontier for its witness.
    """

    number = 7
    name = "witness"

    def __init__(self, inner: Step | None = None) -> None:
        self.inner: Step = inner or WitnessStep()

    def run(self, ctx: RunContext) -> StepResult:
        node = ctx.node
        if node is not None and witness_slot_is_open(node, ctx.claim.target_id):
            origin = str(node.meta.get("origin"))
            superseded = str(node.meta.get("supersedes"))
            ctx.data["witness"] = {"slot": "open", "origin": origin, "supersedes": superseded}
            return StepResult.passed_with(
                "witness-slot-open",
                f"{node.node_id} revises hole {superseded} and carries its unfilled witness "
                "slot; admitted blocked until a witness is supplied, as the hole was (D-29, "
                "F08-R14)",
                origin=origin,
                supersedes=superseded,
            )
        return self.inner.run(ctx)


def default_checks() -> list[tuple[str, Step]]:
    """R1's order. The names are the verdict's vocabulary, so they are stable."""
    return [
        ("toolchain", ToolchainStep()),
        ("layout", StatementStep()),
        ("declaration", DeclarationCheck()),
        ("statement", StatementAxiomsCheck()),
        ("witness", WitnessSlotCheck()),
        ("hazards", HazardsStep()),
        ("context", ContextCheck()),
        ("graph", GraphCheck()),
        ("relation", RelationCheck()),
    ]


def run(ctx: RunContext, checks: Sequence[tuple[str, Step]] | None = None) -> Admission:
    """Run the checks in order, stopping at the first failure (F00-R7, R18).

    An unexpected exception inside a check is that check's failure, never a crash: admission runs
    on contributor files, and a malformed one must produce a verdict like any other (C7).
    """
    ordered = list(default_checks() if checks is None else checks)
    records: list[CheckRecord] = []
    failed_at: str | None = None
    diagnostic: Diagnostic | None = None
    for name, step in ordered:
        if failed_at is not None:
            records.append(CheckRecord(name, "skipped"))
            continue
        try:
            result = step.run(ctx)
        except Exception as exc:  # R18: any exception is this check's failure
            log.exception("admission check %s raised", name)
            result = StepResult.failed(
                "unexpected-error",
                f"{type(exc).__name__}: {exc}",
                exception=type(exc).__name__,
                traceback=traceback.format_exc(limit=5),
            )
        if result.ok:
            records.append(CheckRecord(name, "pass", result.diagnostic))
        else:
            failed_at = name
            diagnostic = result.diagnostic or Diagnostic("failed", "check failed without detail")
            records.append(CheckRecord(name, "fail", diagnostic))
            log.info("admission check %s failed: %s", name, diagnostic.code)
    return Admission(
        admitted=failed_at is None,
        checks=tuple(records),
        first_failing_check=failed_at,
        diagnostic=diagnostic,
        data=dict(ctx.data),
    )
