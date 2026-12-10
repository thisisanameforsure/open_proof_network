"""The merge products (F03-T3; R4-R7, R9-R11; D-25, D-28, D-35).

``generate`` derives every target (``graph.py``), builds the four documents — each target's
``graph.json``, the graph-wide ``frontier.json``, ``targets/index.json`` and ``info.json`` —
plus every node's ``CONTEXT.json`` (F10-R3, ``context.py``),
validates each against its schema, and only then writes them all, canonically (sorted keys,
two-space indent, LF, trailing newline), so two runs over one commit are byte-identical (R11)
and a defective graph leaves the tree untouched (R3, C7). It also writes each node's derived
status into ``META.yaml`` (R2).

Library tags (R6) come from ``opn-used-constants`` over ``Statement.lean`` through the
``Toolchain`` seam and are cached per statement hash in ``targets/<id>/.tags-cache.json``. A
Mathlib-free graph (``mathlib_sha: null``) has no Mathlib namespaces to reference, so its tags
are ``[]`` without a scan.
"""

from __future__ import annotations

import datetime as dt
import functools
import json
import logging
import shutil
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from opn_gate import annex as annexmod
from opn_gate import (
    closure,
    context,
    defs,
    evidence,
    explainers,
    formalizations,
    glosses,
    groupings,
    intake,
    labels,
    layout,
    panel,
    paths,
    postmerge,
    qa,
    records,
    registrations,
    routes,
    schemas,
    sections,
    signed,
    steward,
    watch,
    writeup,
)
from opn_gate import fidelity as fidelitymod
from opn_gate import graph as graphmod
from opn_gate import literature as literaturemod
from opn_gate import policy as policymod
from opn_gate import (
    review as reviewmod,
)
from opn_gate.graph import GraphError, NodeFacts, TargetGraph
from opn_gate.signer import Signer
from opn_gate.toolchain import ResolvedToolchain, Toolchain, UsedConstantsRequest

log = logging.getLogger(__name__)

#: docs/architecture_decisions.html (v3.43: circularity retired; v3.42: proved by closure)
PROTOCOL_VERSION = "3.58"
#: F08-T42 (D-12 v3.43): graph/v11 drops ``circular``, the retired circularity label.
#: F03-T20 (D-12 v3.38): graph/v8 carries ``lemmas``, the nodes under other branches a merged
#: partial restated as holes, and a decomposition's hole may resolve to one. v7 (F25-R7, D-10
#: v3.37): registrations. F08-T39 (D-12 v3.35): v6 carries ``circular`` (the label),
#: ``literature`` and ``literature_proposed`` (F08-T40); v5: every defect claim (F08-T36); v4:
#: F08-T27, F18; v3: F12-R13.
#: v11 (F08-T42, D-12 v3.43): no circular; v10 (F28-T8, D-12 v3.42): closure; v9 (F26-R17):
#: review state and open pairs; v8: lemmas
#: v12 (F29-T1, D-25 v3.44): label, label_source, claim; approach
#: v15 (F31-T1, D-14 v3.47): each row's shelved
GRAPH_SCHEMA = "graph/v16"  # F32-T6 (D-12 v3.49): a born-proved hole's own record names its proof
#: F03-T18 (D-12 v3.35): frontier/v5 repeats graph/v6's three fields on every entry, and a node
#: under a circularity claim is an entry on its status alone; v4 (T16): status, cause, needs;
#: v3 (T7): partials; v2: D-33 dormancy. F08-T42 (D-12 v3.43): frontier/v6 drops ``circular``.
FRONTIER_SCHEMA = "frontier/v8"  # F08-T44 (D-30 v3.46): relation refutes
#: F11-R12 renames D-9's second rung and F11-R3/R4 add the derived fields. v2 was already spent
#: on F07-R8's node counts and D-34 forbids editing it, so the rename lands at v3 (F11-Q9).
#: F12-R14 adds the QA pass state per subject, the counted attempts and the drift flag: v4.
#: F14-R1, R9: claimable while listed; the statement evidence, the step-9 basis and the
#: formalizations: v5.
#: F15-R9: the policy state at the top; per target the active stewards, the digestion state with
#: its counts, the calibration flag, and `no-steward` among the reasons: v6.
#: v8 (F23-R14): stewards carry admitted_by, via; link nullable. v9 (F24-R6, R7): the panel
#: settings, each steward's last act and lapse, each target's panel and write-ups.
INDEX_SCHEMA = "targets-index/v11"  # v11 (F26-R17): review; v10 (F25-R7): registrations
INFO_SCHEMA = "info/v2"  # F05-T25: guide_url, errors_url (null here; the service fills them)
CLAIMS_SCHEMA = "claims/v1"
CLAIMS_FILE = "claims.json"
TAGS_CACHE = ".tags-cache.json"
MATHLIB_PREFIX = "Mathlib"
DEFAULT_FIDELITY = fidelitymod.DEFAULT_GRADE
KEEP_FILE = ".gitkeep"

Scanner = Callable[[NodeFacts], list[str]]


# --- library tags (R6) ---------------------------------------------------------------------------


def library_tags_from_modules(modules: list[str | None]) -> list[str]:
    """``Mathlib.Order.Basic`` -> ``Order``: the sorted set of top-level Mathlib namespaces."""
    tags: set[str] = set()
    for module in modules:
        if not module:
            continue
        parts = module.split(".")
        if parts[0] == MATHLIB_PREFIX and len(parts) > 1:
            tags.add(parts[1])
    return sorted(tags)


def scan_statement(
    toolchain: Toolchain, tc: ResolvedToolchain, node: NodeFacts, workdir: Path
) -> list[str]:
    """R6 through the seam: compile the node's repo Context, then read the statement's
    constants. Runs only where contributor Lean may run (C9): the caller picks the sandbox."""
    root = workdir / "src"
    build = workdir / "build"
    dest = root / "Nodes" / node.node_id
    dest.mkdir(parents=True, exist_ok=True)
    build.mkdir(parents=True, exist_ok=True)
    for name in ("Statement.lean", "Context.lean"):
        shutil.copy(node.path / name, dest / name)
    # F11-R2, F01-Q2: the target's definitions first; the Context may import them.
    problem = defs.compile_all(toolchain, tc, node.path.parents[1], workdir)
    if problem is not None:
        msg = f"{node.target_id}: {problem.message}; cannot tag {node.node_id}"
        raise GraphError(msg)
    context = layout.node_module(node.node_id, "Context")
    elab = toolchain.elaborate(tc, dest / "Context.lean", context, build, root=root)
    if not elab.ok:
        msg = f"{context} does not elaborate; cannot tag {node.node_id}"
        raise GraphError(msg)
    statement = layout.load_node(node.path, node.target_id)
    if isinstance(statement, list):
        msg = f"node {node.node_id}: " + "; ".join(d.message for d in statement)
        raise GraphError(msg)
    result = toolchain.used_constants(
        tc,
        UsedConstantsRequest(
            dest / "Statement.lean",
            layout.node_module(node.node_id, "Statement"),
            statement.statement.decl_name,
        ),
        [build],
    )
    if not result.ok:
        msg = f"opn-used-constants failed on {node.node_id}: {result.error or result.output}"
        raise GraphError(msg)
    modules = [c.get("module") for c in result.doc.get("constants") or [] if isinstance(c, dict)]
    return library_tags_from_modules([str(m) if m is not None else None for m in modules])


class TagCache:
    """``targets/<id>/.tags-cache.json``: statement hash -> tags; bot-owned, sorted."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.entries: dict[str, list[str]] = {}
        if path.is_file():
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                self.entries = {str(k): [str(t) for t in v] for k, v in raw.items()}
        self.dirty = False
        #: R13: node ids whose scan raised this run. No tags, no entry, not on the frontier, and
        #: never written: a cached failure would hide a transient toolchain fault forever (C7).
        self.failed: set[str] = set()

    def tags(self, node: NodeFacts, scanner: Scanner | None) -> list[str]:
        if node.statement_hash in self.entries:
            return list(self.entries[node.statement_hash])
        if scanner is None:
            found: list[str] = []
        else:
            try:
                found = scanner(node)
            except GraphError as exc:
                # One node's statement failing to elaborate is that node's defect, not a reason
                # to publish no products for the whole graph: the post-merge job stopped on the
                # first hole on erdos-412 (its statement lacked its parent's ``open`` line,
                # 2026-09-17) and every merge after it would have lost its bot commit. The node
                # gets no tags, the cache keeps no entry, and the log names it; ``failed`` names
                # it too, so the frontier leaves it out (R13).
                log.warning("library tags skipped for %s: %s", node.node_id, exc)
                self.failed.add(node.node_id)
                return []
        self.entries[node.statement_hash] = sorted(found)
        self.dirty = True
        return list(self.entries[node.statement_hash])

    def rendered(self) -> bytes:
        return schemas.canonical_json(dict(sorted(self.entries.items())))


def load_claims(graph_root: Path) -> dict[str, dict[str, Any]]:
    """The committed ``claims.json`` snapshot the service produced (F05-R10, Q3).

    Absent or defective, the frontier's claim fields are empty: a claim registry is
    operational, never evidentiary, so it never blocks or corrupts a merge (C7, C9).
    """
    path = graph_root / CLAIMS_FILE
    if not path.is_file():
        return {}
    try:
        doc = schemas.load_json(path, CLAIMS_SCHEMA)
    except schemas.SchemaError as exc:
        log.warning("%s does not validate; the frontier carries no claims: %s", CLAIMS_FILE, exc)
        return {}
    nodes = doc.get("nodes") or {}
    return {str(k): dict(v) for k, v in nodes.items() if isinstance(v, dict)}


# --- documents ---------------------------------------------------------------------------------


def annex_present(node_dir: Path) -> bool:
    annex = node_dir / "annex"
    return annex.is_dir() and any(p.name != KEEP_FILE for p in annex.iterdir())


@dataclass(frozen=True)
class TargetFacts:
    """What the index publishes about a target, all of it derived (F03-R9; F11-R3, R4)."""

    status: str
    claimable: bool
    fidelity: str
    reasons: tuple[str, ...] = ()
    subjects: tuple[fidelitymod.SubjectGrade, ...] = ()
    posting: dict[str, Any] | None = None
    track: str | None = None
    qa: dict[str, dict[str, Any]] = field(default_factory=dict)  # subject -> pass state (F12)
    attempts: dict[str, int] = field(default_factory=lambda: {"counted": 0, "recorded": 0})
    drift: dict[str, Any] | None = None
    #: F15-R1, R7, R13: the active stewards, the digestion state with its counts, and whether
    #: the target is a calibration target — derived for every target, curated or not.
    stewards: tuple[steward.Steward, ...] = ()
    digestion: dict[str, Any] = field(default_factory=lambda: dict(NO_DIGESTION))
    calibration: bool = False
    #: F24-R4, R6, R7 (targets-index/v9): the steward rows with ``last_act`` and ``lapsed``, the
    #: panel (unlapsed stewards and every motion's tally), and the write-ups with the official one.
    steward_rows: tuple[dict[str, Any], ...] = ()
    panel: dict[str, Any] = field(default_factory=lambda: {"members": [], "motions": []})
    writeups: dict[str, Any] = field(default_factory=lambda: {"official": None, "items": []})
    #: F25-R7 (D-10 v3.37, targets-index/v10): the target's registrations in public registries.
    registrations: tuple[dict[str, Any], ...] = ()
    #: F26-R17 (D-9 v3.39, targets-index/v11): the formalization review's derived state.
    review: dict[str, Any] = field(default_factory=lambda: reviewmod.state_of(Path("")))

    @property
    def dormant(self) -> bool:
        return self.status == intake.DORMANT


#: F15-R7: what a target in any status but ``resolved`` carries — no state, and the counts.
NO_DIGESTION: dict[str, Any] = {
    "state": None,
    "closure": 0,
    "closure_explained": 0,
    "proved": 0,
    "proved_explained": 0,
}
UNDIGESTED = "undigested"
EXPLAINED = "explained"
WRITTEN_UP = "written-up"


#: F24-T4 (D-5): the day a product is rendered on when nothing names the rendered commit and the
#: target carries no signed act to date it by. Fixed, so two runs agree.
EPOCH_DAY = dt.date(1970, 1, 1)


def render_day(
    commit_time: str | None, *, acts: Mapping[str, list[dt.date]] | None = None
) -> dt.date:
    """F24-T4 (D-5): "today" for a target's panel (lapse, a motion's window); never the clock.

    The later of the rendered commit's committer day (UTC; ``generate`` always knows it, the CLI
    passing ``graph.commit_timestamp``) and the target's latest signed act (``acts``, by login).
    A tree cannot be read on a day before a record it holds: a record dated ahead of the commit
    (a signer's timezone, a hand-made fixture) moves the day forward rather than dropping its
    signer from the panel. With neither, ``EPOCH_DAY``. A pure function of the tree and the
    commit, so two runs anywhere agree byte for byte."""
    days = [d for found in (acts or {}).values() for d in found]
    if commit_time is not None:
        days.append(dt.datetime.fromisoformat(commit_time).astimezone(dt.UTC).date())
    return max(days, default=EPOCH_DAY)


#: D-30: the variant labels whose proof settles the root — ``resolves`` proves it, ``refutes``
#: (v3.46, F28-T10) refutes it. ``partial`` and ``related`` settle nothing.
SETTLING_RELATIONS: tuple[str, ...] = ("resolves", "refutes")


def closing_node(tg: TargetGraph) -> str | None:
    """F15-Q11: the node whose proof closed the target — the root, or the ``resolves`` variant
    where the target resolved by variant (D-30), or (v3.46) the ``refutes`` variant whose proof
    refutes it; ``None`` while nothing has. A ``partial`` variant closes nothing and starts no
    digestion state. F03-T17: a root settled by any root-level D-12 artifact (proof,
    counterexample, vacuity certificate) is the closing node."""
    if tg.statuses[tg.root] in graphmod.RESOLVED_STATUSES:
        return tg.root
    for node_id in tg.order:
        n = tg.nodes[node_id]
        if n.relation in SETTLING_RELATIONS and tg.statuses[node_id] == "proved":
            return node_id
    return None


def dependency_closure(tg: TargetGraph, node_id: str) -> list[str]:
    """``node_id`` and every node it rests on, transitively, in id order. A node with a measured
    first proof rests on what that proof's term used (F08-T27); any other node on its
    dependencies and (F08-R19) the nodes its merged proof uses, the most it could rest on."""
    seen: set[str] = set()
    stack = [node_id]
    while stack:
        current = stack.pop()
        if current in seen or current not in tg.nodes:
            continue
        seen.add(current)
        # F08-T27 (Q38): what the node's proof term used, where the record measured it.
        stack.extend(tg.nodes[current].rests_on)
    return sorted(seen)


def digestion(
    tg: TargetGraph, *, status: str, signer: Signer, curators: frozenset[str] = frozenset()
) -> dict[str, Any]:
    """F15-R7 (D-33 v3.17): the digestion state of a resolved target and the counts behind it.

    ``written-up`` when a valid ``paper`` write-up record exists; else ``explained`` when every
    proved node in the closing artifact's dependency closure has an explainer chain on its first
    proof whose current version carries a valid signature (D-33 v3.30); else ``undigested``. A
    target in any other status carries ``null``, with the proved-node counts still filled in,
    because the home page's coverage count ("explained: n of m proved nodes") sums over every
    target, resolved or not (F15-R10, Q10).
    """
    proved = [n for n in tg.order if tg.statuses[n] == "proved"]
    # D-33 v3.30 (F20-R9): a node counts while the current version of an explainer chain on its
    # first proof is signed, so a revision after a signature must be signed again.
    explained = {n for n in proved if explainers.explained(tg.nodes[n].path, signer)}
    out: dict[str, Any] = {
        **NO_DIGESTION,
        "proved": len(proved),
        "proved_explained": len(explained),
    }
    if status != "resolved":
        return out
    closing = closing_node(tg)
    closure = dependency_closure(tg, closing) if closing is not None else []
    # F03-T17: the closing artifact may be a counterexample or a vacuity certificate, whose node
    # is settled but not ``proved``; it is in the closure all the same, and needs its explainer.
    closure_proved = [n for n in closure if tg.statuses[n] in graphmod.RESOLVED_STATUSES]
    closure_explained = [
        n
        for n in closure_proved
        if n in explained or (n not in proved and explainers.explained(tg.nodes[n].path, signer))
    ]
    out["closure"] = len(closure_proved)
    out["closure_explained"] = len(closure_explained)
    # F24-R5: a paper at steward-signed or above, a curator's signature counting (F24-T4).
    if writeup.has_paper(tg.path, signer, curators=curators):
        out["state"] = WRITTEN_UP
    elif closure_proved and len(closure_explained) == len(closure_proved):
        out["state"] = EXPLAINED
    else:
        out["state"] = UNDIGESTED
    return out


@dataclass(frozen=True)
class PanelFacts:
    """F24-R4, R6, R7: a target's panel as the index publishes it, read on one day."""

    steward_rows: tuple[dict[str, Any], ...]
    members: tuple[str, ...]
    panel: dict[str, Any]
    writeups: dict[str, Any]


def panel_facts(
    tg: TargetGraph,
    stewards: tuple[steward.Steward, ...],
    *,
    commit_time: str | None,
    signer: Signer,
    settings: panel.Settings,
    curators: frozenset[str],
) -> PanelFacts:
    """The panel of ``tg`` read on ``render_day`` of ``commit_time`` and the target's acts."""
    graph_root = tg.path.parents[1]
    last = panel.last_acts(graph_root, tg.target_id, signer=signer)
    on = render_day(commit_time, acts={k: [v] for k, v in last.items()})
    rows = tuple(
        {
            **s.as_dict(),
            # A counting commit is itself an act, so every active steward has a last act.
            "last_act": last[s.login].isoformat(),
            "lapsed": panel.lapsed(last.get(s.login), on, settings),
        }
        for s in stewards
    )
    members = panel.members(graph_root, tg.target_id, on, settings=settings, signer=signer)
    tallies = panel.tallies(graph_root, tg.target_id, today=on, signer=signer, curators=curators)
    found = writeup.views(graph_root, tg.target_id, today=on, signer=signer, curators=curators)
    return PanelFacts(
        steward_rows=rows,
        members=members,
        panel={"members": list(members), "motions": [t.as_dict() for t in tallies]},
        writeups={"official": writeup.official(found), "items": [v.as_dict() for v in found]},
    )


def target_facts(
    tg: TargetGraph,
    *,
    signer: Signer | None = None,
    policy: policymod.Policy | None = None,
    commit_time: str | None = None,
) -> TargetFacts:
    """(status, claimable, fidelity) and the rest, for the index (R9; Q4, Q5; F11-R3, R4).

    Two eras meet here. A target with no ``target.yaml`` predates F11: its declaration says
    whether it is claimable and at what grade, which is F03-Q4/Q5 and is what the tutorial graph
    still runs on. A curated target derives all three — the grade from its fidelity certificates
    (F11-R3), claimability from status, grade and posting (F11-R4) — and the declaration's own
    ``claimable`` and ``fidelity`` fields are ignored, because a derived value with a second
    writable home is a value that will disagree with itself.

    ``signer`` verifies the F15 records (stewards, explainer signatures, write-ups); the default
    is the platform's ssh-keygen, which is where the products are generated (F15 §7). ``policy``
    is the graph's ``policy.json`` (F15-R3), read from the target's graph root when not given.
    ``commit_time`` is the rendered commit's, which dates the panel (``render_day``; D-5).
    """
    verifier = signer if signer is not None else signed.default_signer()
    rule = policy if policy is not None else policymod.load(tg.path.parents[1])
    decl = tg.declaration.doc if tg.declaration is not None else {}
    doc = intake.load_doc(tg.path)
    subjects = tuple(fidelitymod.subject_grades(tg.path))
    derived_grade = fidelitymod.target_grade(tg.path)
    fallback = str(decl.get("fidelity", DEFAULT_FIDELITY))
    grade = derived_grade if derived_grade is not None else fallback
    legacy_claimable = bool(decl.get("claimable", tg.nodes[tg.root].tutorial))
    # F03-T17 (D-33 as written, decisions v3.28): "resolved (root closed by a root-level D-12
    # artifact ...)" — a merged counterexample or vacuity certificate closes the root as a proof
    # does, so a refuted or defective root resolves its target. ``abandoned`` is a curator's
    # record (D-14), not a D-12 artifact, and keeps the declared status (``root-abandoned``).
    if tg.statuses[tg.root] in graphmod.RESOLVED_STATUSES:
        status = "resolved"
    elif "status" in decl:
        status = str(decl["status"])
    elif doc is not None:
        status = intake.LISTED
    else:
        status = "active" if legacy_claimable else "listed"
    stewards = tuple(steward.active(tg.path, verifier))
    from opn_gate import modes  # noqa: PLC0415 — modes imports this module's neighbours

    curators = modes.load_curators(tg.path.parents[1]).logins
    seated = panel_facts(
        tg,
        stewards,
        commit_time=commit_time,
        signer=verifier,
        settings=rule.panel,
        curators=curators,
    )
    digested = digestion(tg, status=status, signer=verifier, curators=curators)
    on_panel: dict[str, Any] = {
        "steward_rows": seated.steward_rows,
        "panel": seated.panel,
        "writeups": seated.writeups,
        "registrations": tuple(registrations.derive(tg.path)),
        "review": reviewmod.state_of(tg.path),
    }
    root_status = tg.statuses[tg.root]
    if doc is None:
        # F03-T14: a closed root closes a pre-F11 target too, whatever its declaration says. Only
        # a declaration that says yes gets reasons: one that says no keeps its silence (Q4), so
        # ``open_beneath`` does not reopen the nodes beneath a target declared closed.
        legacy_reasons: tuple[str, ...] = ()
        if legacy_claimable:
            legacy_reasons = (
                (ROOT_SETTLED_REASON,) if status == "resolved" else ()
            ) + intake.root_reasons(root_status)
        return TargetFacts(
            status=status,
            claimable=legacy_claimable and not legacy_reasons,
            reasons=legacy_reasons,
            fidelity=grade,
            stewards=stewards,
            digestion=digested,
            **on_panel,
        )
    # F12-R11: an upstream edit that stands on the root as it is freezes proving compute.
    root_hash = tg.nodes[tg.root].statement_hash
    drift = watch.drift_state(tg.path, root_hash)
    claimable, reasons = intake.claimability(
        doc,
        status=status,
        grade=grade,
        drifted=drift.frozen,
        steward_rule=rule.enforced,  # F15-R4: only while the switch is on
        # F24-R4 (Q5): a lapsed steward is not on the panel and does not count as a steward.
        stewards=seated.members,
        root_status=root_status,
    )
    # F12-R14: the pass state per subject, the counted attempts and the flag, all derived.
    routed = qa.routed_by_claims(tg.path, tg.root)
    pass_states = {
        row.subject: qa.pass_state(tg.path, row.subject, spec=tg.spec, routed=routed).as_dict()
        for row in subjects
        if row.subject in fidelitymod.subjects_of(tg.path)
    }
    attempts = qa.attempts_state(tg.path, root_hash)
    return TargetFacts(
        status=status,
        claimable=claimable,
        fidelity=grade,
        reasons=reasons,
        subjects=subjects,
        posting=doc.get("posting"),
        track=str(doc["track"]),
        qa=pass_states,
        attempts={"counted": attempts.m, "recorded": attempts.m + len(attempts.stale)},
        drift=drift.as_dict(),
        stewards=stewards,
        digestion=digested,
        calibration=intake.is_calibration(doc),
        **on_panel,
    )


def route_holes(
    nodes: Mapping[str, graphmod.NodeFacts], node_id: str
) -> list[tuple[graphmod.PartialRecord, list[tuple[str, str | None]]]]:
    """F18-R4's assignment of a node's partials' holes to its nodes, on its own so the shelving
    derivation (F31-T3, ``shelving.derive``) reads the same routes ``decompositions_of``
    publishes: each merged partial with ``(hole name, node or None)`` per hole. A hole is matched
    to the first of the node's hole children (its holes, read through revisions, in the order the
    post-merge job recorded them) that carries its name and no earlier hole took; failing that, to
    the node a lemma of the same hole name restated (D-12 v3.38, ``NodeFacts.lemmas``, read
    through revisions too); one the tree does not hold is named with no node (C7). Before both,
    a hole the record says this partial restated from the node's own holes (F07-T78, R22,
    ``NodeFacts.restated``) is that hole, whichever route's child it is."""
    node = nodes[node_id]
    names: dict[str, str | None] = {}
    for child in node.holes:
        text = (nodes[child].path / "Statement.lean").read_text(encoding="utf-8")
        names[child] = postmerge.hole_name(text)
    taken: set[str] = set()
    out: list[tuple[graphmod.PartialRecord, list[tuple[str, str | None]]]] = []
    for partial in node.partials:
        holes: list[tuple[str, str | None]] = []
        restated = {r.hole: r.node for r in node.restated if r.partial == partial.path}
        for hole in partial.holes:
            if hole in restated:  # an own hole again: the earlier route keeps it too
                holes.append((hole, restated[hole]))
                continue
            found = next((c for c in node.holes if names.get(c) == hole and c not in taken), None)
            if found is not None:
                taken.add(found)
            else:
                # A lemma is the same node whichever partial restated it, so it is never taken.
                found = next((x.node for x in node.lemmas if x.hole == hole), None)
            holes.append((hole, found))
        out.append((partial, holes))
    return out


def decompositions_of(tg: TargetGraph, node_id: str) -> list[dict[str, Any]]:
    """F18-R4: each merged partial of the node, the annex it cites and the holes it made.

    Three records, kept apart until now: the attestation names the file and the holes (step 2,
    step 4), the file names its annex (D-31 v3.12, ``postmerge.annex_citation``), and each hole
    child's header names its hole (``postmerge.hole_name``); ``route_holes`` matches the holes
    to the tree's nodes."""
    out: list[dict[str, Any]] = []
    for partial, matched in route_holes(tg.nodes, node_id):
        # F08-T46 (D-8 v3.46): a partial a revision inherits stays in the superseded node's
        # directory, with its annex and its glosses; the record's holder says which.
        holder = tg.nodes.get(partial.holder, tg.nodes[node_id])
        file = holder.path / partial.path
        try:
            annex = (
                postmerge.annex_citation(file.read_text(encoding="utf-8"))
                if file.is_file()
                else None
            )
        except postmerge.MalformedCitationError:
            annex = None  # step 2 refuses one, so a merged partial cannot carry it
        # F29-R4 (D-12 v3.44): the route's approach — the partial's own line, else the words of
        # its current partial gloss (F29-T9: the one thing about a merged partial's route a
        # contributor can still write), else what an older partial's leading comment or its
        # annex says.
        annex_text: str | None = None
        if annex is not None and (holder.path / "annex" / f"{annex}.md").is_file():
            annex_text = (holder.path / "annex" / f"{annex}.md").read_text(encoding="utf-8")
        approach = (
            labels.approach_of(
                file.read_text(encoding="utf-8"),
                gloss=partial_gloss_words(holder.path, holder.node_id, partial.path),
                annex=annex_text,
            )
            if file.is_file()
            else None
        )
        holes = [{"name": hole, "node": found} for hole, found in matched]
        out.append({"partial": partial.path, "annex": annex, "holes": holes, "approach": approach})
    return out


def partial_gloss_words(node_path: Path, node_id: str, partial: str) -> str | None:
    """F29-T9 (R4): the body of the current version of the first gloss chain filed on the
    node's merged partial at ``partial`` (a ``gloss/v3`` of kind ``partial``, keyed by that
    path), in record order as ``node_words`` reads a statement gloss; ``None`` when none."""
    versions = [
        v
        for v in glosses.load_versions(node_path)
        if v.subject == (glosses.PARTIAL, node_id, partial)
    ]
    if not versions:
        return None
    withdrawn = glosses.withdrawn_versions(node_path, glosses.GLOSS_DIR)
    found = glosses.chains(versions, withdrawn)
    current = found[0].current if found else None
    if current is None:
        return None
    try:
        _, body = glosses.split_front_matter(current.path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return None
    return body


def node_words(n: Any, node_id: str, *, title: str | None) -> dict[str, Any]:
    """F29-R3 (D-3 v3.44): a node's ``label``, ``label_source`` and ``claim`` from the record:
    the current version of the first statement gloss chain filed on it (record order, as the
    site reads it, F20-Q4), else the name its hole bore (the child's own header, which
    ``decompositions_of`` matches holes by), else the target's title for a root, else its id."""
    gloss_label: str | None = None
    claim: str | None = None
    versions = [
        v for v in glosses.load_versions(n.path) if v.subject == ("statement", node_id, None)
    ]
    if versions:
        withdrawn = glosses.withdrawn_versions(n.path, glosses.GLOSS_DIR)
        found = glosses.chains(versions, withdrawn)
        current = found[0].current if found else None
        if current is not None:
            gloss_label = current.label
            try:
                _, body = glosses.split_front_matter(current.path.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, ValueError):
                body = ""
            claim = labels.claim_of(body)
    hole_name: str | None = None
    if n.origin in graphmod.HOLE_ORIGINS:
        statement = n.path / "Statement.lean"
        if statement.is_file():
            hole_name = postmerge.hole_name(statement.read_text(encoding="utf-8"))
    label, source = labels.label_of(
        node_id, gloss_label=gloss_label, hole_name=hole_name, title=title
    )
    return {"label": label, "label_source": source, "claim": claim}


def outline_doc(tg: TargetGraph, node_id: str) -> dict[str, Any] | None:
    """F18-R7 as ``graph.json`` carries it: ``outline_of``'s steps with the annex they come from
    and the partial that followed it, so the page can say which outline is being tracked."""
    steps = outline_of(tg, node_id)
    if steps is None:
        return None
    node = tg.nodes[node_id]
    for d in reversed(decompositions_of(tg, node_id)):
        if d["annex"] and annexmod.steps_at(node.path, d["annex"]) is not None:
            return {"annex": d["annex"], "partial": d["partial"], "steps": steps}
    return None


def outline_of(tg: TargetGraph, node_id: str) -> list[dict[str, Any]] | None:
    """F18-R7 (D-31 v3.26): the outline the node's most recent stepped decomposition followed.

    One list, for the node's most recent decomposition (the last in ``decompositions_of``'s
    record order) whose cited annex names its steps: each step in the annex's order, with the
    hole child the skeleton named after it and that node's derived status, or ``None`` for both
    when the assembly carries the step itself (no hole). ``None`` when no decomposition of the
    node cites a stepped annex. A summary is the annex author's text, carried as data and acted
    on by nothing (C9); the page escapes it."""
    node = tg.nodes[node_id]
    for d in reversed(decompositions_of(tg, node_id)):
        digest = d["annex"]
        steps = annexmod.steps_at(node.path, digest) if digest else None
        if steps is None:
            continue
        by_name = {h["name"]: h["node"] for h in d["holes"]}
        out: list[dict[str, Any]] = []
        for step in steps:
            child = by_name.get(step.id)
            out.append(
                {
                    "step": step.id,
                    "summary": step.summary,
                    "node": child,
                    "status": tg.statuses.get(child) if child is not None else None,
                }
            )
        return out
    return None


def target_proofs(tg: TargetGraph) -> list[dict[str, Any]]:
    """F18-R1, R2: every way the target is proved, each with its closure by use.

    The root's merged proofs come first (``Proof.lean``, then its alternates), then each proved
    ``resolves`` variant's, the variants in the order their proofs were attested — the record's
    order, which ranks nothing (D-25). A ``partial`` or ``related`` variant proves no target.
    v3.46 (D-30, F28-T10): every way the target is *settled* — a proved ``refutes`` variant is
    listed the same way, with ``relation: refutes``, since its proof refutes the root.
    """
    sources: list[tuple[str, str | None]] = []
    if tg.statuses[tg.root] == "proved":
        sources.append((tg.root, None))
    variants = [
        n
        for n in tg.order
        if tg.nodes[n].relation in SETTLING_RELATIONS
        and tg.statuses[n] == "proved"
        and tg.nodes[n].proofs
    ]
    variants.sort(key=lambda n: (tg.nodes[n].proofs[0].attestation, n))
    sources.extend((v, tg.nodes[v].relation) for v in variants)
    out: list[dict[str, Any]] = []
    for node_id, relation in sources:
        for proof in tg.nodes[node_id].proofs:
            closure, unmeasured = proof_closure(tg, node_id, proof)
            out.append(
                {
                    "node_id": node_id,
                    "relation": relation,
                    "kind": proof.kind,
                    "path": proof.path,
                    "artifact_hash": proof.artifact_hash,
                    "merge_commit": proof.merge_commit,
                    "submitter": proof.submitter,
                    "closure": closure,
                    "unmeasured": unmeasured,
                }
            )
    return out


def proof_closure(
    tg: TargetGraph, node_id: str, proof: graphmod.ProofRecord
) -> tuple[list[str], list[str]]:
    """F18-R2: ``proof``'s node and every node its term rests on — this proof's ``used`` first,
    then each node's first proof's (``NodeFacts.rests_on``) — and the nodes of it whose reading
    nothing measured, where the closure followed declared dependencies instead."""
    node = tg.nodes[node_id]
    seen = {node_id}
    unmeasured: set[str] = set()
    if proof.used is None:
        unmeasured.add(node_id)
        stack = [*node.deps, *node.uses]
    else:
        stack = list(proof.used)
    while stack:
        current = stack.pop()
        if current in seen or current not in tg.nodes:
            continue
        seen.add(current)
        facts = tg.nodes[current]
        if facts.proofs and facts.proofs[0].used is None:
            unmeasured.add(current)
        stack.extend(facts.rests_on)
    return sorted(seen), sorted(unmeasured)


GLOSSES_SCHEMA = "glosses/v3"  # v3 (F29-T1): gloss/v3 versions, each with its label; v2: F21
GLOSSES_FILE = "glosses.json"


@dataclass(frozen=True)
class GlossScope:
    """What ``glosses_doc`` reads of a target: its directory and its nodes' directories. A
    checkout supplies the whole target (``of``); the service supplies the one node it read from
    the host into a scratch tree (F20-T6, F10-Q7's toolchain-free twin), and gets the same
    subjects and chains for that node as the committed product carries."""

    target_id: str
    path: Path
    nodes: Mapping[str, Path]

    @classmethod
    def of(cls, tg: TargetGraph) -> GlossScope:
        return cls(tg.target_id, tg.path, {n: tg.nodes[n].path for n in tg.order})

    @property
    def order(self) -> list[str]:
        return sorted(self.nodes)


def lean_subjects(tg: GlossScope) -> list[dict[str, Any]]:
    """F20-R9: every Lean file of the target that takes a gloss and every merged proof artifact
    that takes an explainer, in the target's structural order — each node's statement, witness
    and relation, then its artifacts (``Proof.lean``, then ``attempts/`` by name), node by node;
    then the definition modules by path. Ranked by nothing (D-25)."""
    out: list[dict[str, Any]] = []
    for node_id in tg.order:
        node_dir = tg.nodes[node_id]
        for kind, name in glosses.KIND_FILES.items():
            if (node_dir / name).is_file():
                out.append(
                    _subject(
                        tg, kind, "gloss", node=node_id, module=None, file=f"nodes/{node_id}/{name}"
                    )
                )
        for digest, rel in explainers.merged_artifacts(node_dir).items():
            kind = (
                "proof"
                if rel == "Proof.lean"
                else "alternate"
                if rel.endswith(paths.ALTERNATE_SUFFIX)
                else "partial"
            )
            subject = _subject(
                tg, kind, "explainer", node=node_id, module=None, file=f"nodes/{node_id}/{rel}"
            )
            subject["lean_hash"] = digest
            out.append(subject)
            if kind == glosses.PARTIAL:
                # F29-T9 (R4): a merged partial takes a gloss too — its route's approach words
                # — listed beside its explainer subject, keyed by the partial's path.
                words = _subject(
                    tg,
                    glosses.PARTIAL,
                    "gloss",
                    node=node_id,
                    module=rel,
                    file=f"nodes/{node_id}/{rel}",
                )
                words["lean_hash"] = digest
                out.append(words)
    defs_dir = tg.path / glosses.DEFS_DIR
    if defs_dir.is_dir():
        for path in sorted(p for p in defs_dir.rglob("*.lean") if p.is_file()):
            module = path.relative_to(defs_dir).as_posix()
            out.append(
                _subject(tg, "definition", "gloss", node=None, module=module, file=f"defs/{module}")
            )
    return out


def _subject(
    tg: GlossScope, kind: str, record: str, *, node: str | None, module: str | None, file: str
) -> dict[str, Any]:
    path = tg.path / file
    return {
        "kind": kind,
        "record": record,
        "node": node,
        "module": module,
        "file": file,
        "lean_hash": schemas.content_hash(path.read_bytes()) if path.is_file() else None,
        "chains": [],
    }


def glosses_doc(
    target: TargetGraph | GlossScope, rendered_from: str | None, *, signer: Signer
) -> dict[str, Any]:
    """F20-R9: ``targets/<id>/glosses.json`` — every subject with the chains filed on it, each
    version with its author or drafter, date, valid signatures, withdrawn flag and, for a gloss,
    whether it describes the file as it stands; and each chain's current version, its latest not
    withdrawn. A version naming a file not in the tree is listed under that subject all the same,
    so nothing filed is hidden."""
    tg = target if isinstance(target, GlossScope) else GlossScope.of(target)
    subjects = lean_subjects(tg)
    by_key: dict[tuple[Any, ...], dict[str, Any]] = {}
    for s in subjects:
        if s["record"] == "gloss":
            by_key[("gloss", s["node"], s["module"], s["kind"])] = s
        else:
            by_key[("explainer", s["node"], s["lean_hash"])] = s
    parents: list[tuple[Path, str | None]] = [(tg.nodes[n], n) for n in tg.order]
    parents.append((tg.path, None))
    for parent, node_id in parents:
        _gloss_chains(tg, parent, node_id, by_key=by_key, subjects=subjects, signer=signer)
        if node_id is not None:
            _explainer_chains(tg, parent, node_id, by_key=by_key, subjects=subjects, signer=signer)
    return {
        "schema": GLOSSES_SCHEMA,
        "target": tg.target_id,
        "rendered_from": rendered_from,
        "subjects": subjects,
    }


def _gloss_chains(
    tg: GlossScope,
    parent: Path,
    node_id: str | None,
    *,
    by_key: dict[tuple[Any, ...], dict[str, Any]],
    subjects: list[dict[str, Any]],
    signer: Signer,
) -> None:
    """The gloss chains under one node (or, ``node_id`` None, the target), onto their subjects."""
    withdrawn = glosses.withdrawn_versions(parent, glosses.GLOSS_DIR)
    sigs = {
        h: [s.as_dict() for s in found]
        for h, found in glosses.valid_signatures(parent, signer).items()
    }
    groups: dict[tuple[Any, ...], list[glosses.Version]] = {}
    for v in glosses.load_versions(parent):
        kind, node, module = v.subject
        if node != node_id or (node_id is None) != (kind == glosses.DEFINITION):
            log.warning("%s glosses a file it does not sit beside; passed over", v.path)
            continue
        groups.setdefault(("gloss", node, module, kind), []).append(v)
    for key, found in groups.items():
        subject = by_key.get(key)
        if subject is None:
            _, node, module, kind = key
            file = (
                f"{glosses.DEFS_DIR}/{module}"
                if kind == glosses.DEFINITION
                else f"nodes/{node}/{module}"
                if kind == glosses.PARTIAL
                else f"nodes/{node}/{glosses.KIND_FILES[kind]}"
            )
            subject = by_key[key] = _subject(tg, kind, "gloss", node=node, module=module, file=file)
            subjects.append(subject)
        subject["chains"] = _chains_doc(tg, found, withdrawn, sigs, subject["lean_hash"])


def _explainer_chains(
    tg: GlossScope,
    parent: Path,
    node_id: str,
    *,
    by_key: dict[tuple[Any, ...], dict[str, Any]],
    subjects: list[dict[str, Any]],
    signer: Signer,
) -> None:
    """The explainer chains of one node, each onto the merged artifact it names — or onto an
    ``absent`` subject when that artifact is not in the tree, so nothing filed is hidden."""
    withdrawn = glosses.withdrawn_versions(parent, explainers.EXPLAINER_DIR)
    sigs: dict[str, list[dict[str, Any]]] = {}
    for sig in explainers.valid(parent, signer):
        sigs.setdefault(sig.explainer, []).append(
            {"signer": sig.signer, "date": sig.date, "sections": sig.sections}
        )
    by_proof: dict[str | None, list[glosses.Version]] = {}
    for v in explainers.versions(parent):
        by_proof.setdefault(v.subject[2], []).append(v)
    for proof, found in by_proof.items():
        key = ("explainer", node_id, proof)
        subject = by_key.get(key)
        if subject is None:
            subject = by_key[key] = {
                "kind": "absent",
                "record": "explainer",
                "node": node_id,
                "module": None,
                "file": None,
                "lean_hash": proof,
                "chains": [],
            }
            subjects.append(subject)
        subject["chains"] = _chains_doc(tg, found, withdrawn, sigs, None)


def _chains_doc(
    tg: GlossScope,
    found: list[glosses.Version],
    withdrawn: frozenset[str],
    sigs: Mapping[str, list[dict[str, Any]]],
    current_text: str | None,
) -> list[dict[str, Any]]:
    """One subject's chains as ``glosses/v2`` publishes them. ``current_text`` is the subject
    file's hash for a gloss (``describes_current``), ``None`` for an explainer. Each version
    carries its sections with their states and each chain the words it shows, section by
    section, and the pending sections (F21-R11, R14; ``opn_gate.sections``)."""
    approvals = {
        h: [None if s["sections"] is None else frozenset(s["sections"]) for s in found]
        for h, found in sigs.items()
    }
    out: list[dict[str, Any]] = []
    for chain in glosses.chains(found, withdrawn):
        current = chain.current
        derived = sections.of_chain(chain, approvals, withdrawn)
        out.append(
            {
                "current": current.hash if current is not None else None,
                "shown": [p.as_dict() for p in derived.shown],
                "pending": [p.as_dict() for p in derived.pending],
                "versions": [
                    {
                        "hash": v.hash,
                        "path": v.path.relative_to(tg.path).as_posix(),
                        "schema": v.schema,
                        "supersedes": v.supersedes,
                        "author": v.author,
                        "drafter": v.drafter,
                        "date": v.date,
                        "lean_hash": v.lean_hash,
                        "describes_current": (
                            None if v.schema not in glosses.SCHEMAS else v.lean_hash == current_text
                        ),
                        "withdrawn": v.hash in withdrawn,
                        "signatures": list(sigs.get(v.hash, [])),
                        "drafted_with": v.drafted_with,
                        # F29-R1 (D-3 v3.44): a statement gloss's label, null elsewhere.
                        "label": v.label,
                        "sections": [
                            {"key": key, "state": state} for key, state in derived.states[v.hash]
                        ],
                    }
                    for v in chain.versions
                ],
            }
        )
    return out


def literature_states(
    tg: TargetGraph, *, signer: Signer | None = None
) -> dict[str, literaturemod.Literature]:
    """F08-T40 (D-25 v3.35): per node, the literature status the products publish — the latest
    counting confirmation and the latest uncovered proposal (``literature.derive``). Who may
    confirm is the target's active stewards and the graph's listed curators
    (``modes.real_identities``), read only when some record is signed, so a graph with no
    literature records costs no signature check."""
    graph_root = tg.path.parents[1]
    loaded = {node_id: literaturemod.load(node.path) for node_id, node in tg.nodes.items()}
    signers: frozenset[str] | None = None
    verifier = signer if signer is not None else signed.default_signer()
    out: dict[str, literaturemod.Literature] = {}
    for node_id, found in loaded.items():
        if signers is None and any(r.signed or r.half_signed for r in found):
            from opn_gate import modes  # noqa: PLC0415 — modes owns the role rule

            signers = modes.real_identities(graph_root, tg.target_id, signer=verifier)
        out[node_id] = literaturemod.derive(
            found,
            signers=signers or frozenset(),
            approval_key=signed.published_key(
                (graph_root / signed.APPROVAL_KEY_PATH).read_bytes()
                if (graph_root / signed.APPROVAL_KEY_PATH).is_file()
                else None
            ),
            verifier=verifier,
        )
    return out


def closure_entry(n: graphmod.NodeFacts) -> dict[str, Any] | None:
    """F28-T8: the node's closure as ``graph/v10`` publishes it — the link, its inputs and the
    record's path under the target's nodes — or None."""
    if n.closure is None:
        return None
    link = n.closure["link"]
    return {
        "kind": link["kind"],
        "id": link["id"],
        "inputs": list(link["inputs"]),
        "record": f"{n.node_id}/{closure.FILE}",
    }


def graph_doc(
    tg: TargetGraph,
    rendered_from: str | None,
    *,
    signer: Signer | None = None,
    literature: Mapping[str, literaturemod.Literature] | None = None,
) -> dict[str, Any]:
    nodes = []
    causes = graphmod.derive_causes(tg.nodes, tg.statuses)
    lit = literature_states(tg, signer=signer) if literature is None else literature
    # F08-T36: the reader CONTEXT.json's builders share, so the two lists cannot disagree.
    reader = context.DiskReader(tg.path.parents[1])
    record = intake.load_doc(tg.path)
    title = str(record["title"]) if record and record.get("title") else None
    for node_id in tg.order:
        n = tg.nodes[node_id]
        # A refuted or defective node has a merged artifact too, and the commit that carries it
        # is as much a fact as a proof's (D-12): record it for all three resolved statuses.
        resolved = tg.statuses[node_id] in graphmod.RESOLVED_STATUSES and n.proof is not None
        nodes.append(
            {
                "node_id": node_id,
                "status": tg.statuses[node_id],
                "cause": causes.get(node_id),
                "deps": list(n.deps),
                "origin": n.origin,
                "statement_hash": n.statement_hash,
                "relation": n.relation,
                "tutorial": n.tutorial,
                "trust_base": n.proof.trust_base if resolved and n.proof else None,
                "proof_commit": n.proof.merge_commit if resolved and n.proof else None,
                # F12-R13: a related variant is pertinent only with its one signature.
                "relevance": qa.relevance_of(n.path, n.relation),
                # F08-T27: what a merged proof's header declares beyond the deps (R19), and
                # each merged proof with the nodes its term used.
                "uses": list(n.uses),
                "proofs": [p.as_dict() for p in n.proofs],
                # F18-R4: each merged partial, the annex it cites and the holes it made.
                "decompositions": decompositions_of(tg, node_id),
                # F18-R8 (D-14 v3.26): the node this one was proposed for, a pointer only.
                "proposed_for": n.proposed_for,
                # F18-R7 (D-31 v3.26): the steps of the stepped outline the node followed.
                "outline": outline_doc(tg, node_id),
                # F08-T36 (D-16 v3.28): every defect claim, standing or withdrawn, and the one
                # a curator's disputed record accepts (D-18 v3.28).
                "defect_claims": context.defect_claims(
                    reader, tg.target_id, node_id, status=tg.statuses[node_id]
                ),
                # F08-T40 (D-25 v3.35): the latest confirmed literature status and the latest
                # proposal awaiting a steward or curator; null when none.
                "literature": lit[node_id].confirmed,
                "literature_proposed": lit[node_id].proposed,
                # F03-T20 (D-12 v3.38): META.yaml's lemmas in the record's order, each node as
                # it is now — a hole's standing, drawn on once proved and never waited on.
                "lemmas": [{"hole": x.hole, "node": x.node} for x in n.lemmas],
                # F28-T8 (D-12 v3.42): the closure the gate joined and signed, or null.
                "closure": closure_entry(n),
                # F31-R3 (D-14 v3.47): the shelving reaching the node, or null; never a status.
                "shelved": n.shelved,
                # F29-R3 (D-3, D-25 v3.44): the statement's short name, where it came from, and
                # its claim in notation; the root alone takes the target's title.
                **node_words(n, node_id, title=title if node_id == tg.root else None),
            }
        )
    return {
        "schema": GRAPH_SCHEMA,
        "target_id": tg.target_id,
        "root": tg.root,
        "rendered_from": rendered_from,
        "nodes": nodes,
        "target_proofs": target_proofs(tg),
        # F25-R7 (D-10 v3.37): the same derivation targets-index/v10 carries on the row.
        "registrations": registrations.derive(tg.path),
        # F26-R17 (D-9 v3.39): the review's state and the pair directions left open as work.
        "review": reviewmod.state_of(tg.path),
        "open_pairs": reviewmod.open_pairs(tg.path),
    }


def status_or_ready(statuses: Mapping[str, str], node_id: str) -> str:
    """A node's derived status, defaulting to ``ready`` for an id the map does not carry — the
    reading :func:`graph.derive_causes` already takes."""
    return statuses.get(node_id, "ready")


def workable(status: str, node: NodeFacts, status_of: Callable[[str], str]) -> bool:
    """R13: what a contributor could work on. A ready or speculative node, or a hole waiting only
    for its witness while ``blocked`` is still its status. (F03-T16: ``claimable`` is narrower —
    a claim reserves a proof, so it keys off :func:`needs_of`; the superseded exclusion below
    holds there too, since ``needs_of`` answers ``None`` for it.) A record status is the
    curator's word over the mechanical reason, the reading ``graph.derive_causes`` takes for
    ``cause`` and the api's witness route keys off; and a superseded node is refused on the fact
    itself (D-8), whatever its slot says. Found live 2026-09-17: ``erdos-69--h2``, replaced by a
    D-8 revision, was still ``claimable: true`` because the hole clause asked only about the
    slot."""
    if graphmod.is_superseded(node):
        return False
    if status in graphmod.FRONTIER_STATUSES:
        return True
    return status == "blocked" and graphmod.awaiting_witness(node, status_of)


#: F03-T16 (frontier/v4 on): what an entry's node needs. A claim reserves a proof, so
#: ``claimable`` is true only where ``needs`` is ``NEEDS_PROOF``.
NEEDS_PROOF = "proof"
NEEDS_WITNESS = "witness"
NEEDS_DEPENDENCIES = "dependencies"


def needs_of(status: str, node: NodeFacts, status_of: Callable[[str], str]) -> str | None:
    """F03-T16: the next action on a frontier node, from the facts :func:`in_frontier` reads.

    ``proof`` for a ready or speculative node; ``witness`` for a hole blocked only by its unfilled
    slot (``POST /proposals/witness`` takes it, D-29); ``dependencies`` for a node blocked on
    dependencies nobody has proved yet (an open variant, which R5 lists whatever it waits on);
    ``None`` when no contributor's submission moves it — a refuted dependency (a curator has to
    act, D-12), a curator's ``stale`` or ``disputed`` record, a superseded node.
    """
    if graphmod.is_superseded(node):
        return None
    if status in graphmod.FRONTIER_STATUSES:
        return NEEDS_PROOF
    if status != "blocked":
        return None
    if graphmod.awaiting_witness(node, status_of):
        return NEEDS_WITNESS
    blocked, cause = graphmod.blocked_because(node, status_of)
    return NEEDS_DEPENDENCIES if blocked and cause is None else None


#: D-14: the curator's status for a dead branch; on the graph with its cause, off the frontier.
ABANDONED = "abandoned"
#: D-18 v3.28: a dispute a curator has accepted; on the graph with its claim, off the frontier.
DISPUTED = "disputed"


def in_frontier(status: str, node: NodeFacts, status_of: Callable[[str], str]) -> bool:
    """R5: ready or speculative, every variant whose question is still open, and every hole
    waiting only for its witness.

    A refuted or defective variant is as settled as a proved one (D-12), and one the curator
    has abandoned is closed by that record (Q16), so each leaves the
    frontier too — the frontier is what is still worth attacking, not what still lacks a proof.

    A hole is ``blocked`` from the moment the post-merge job creates it, because its witness slot
    is a stub; D-29 nevertheless says holes enter the frontier as children with no human
    promotion step, and D-25 publishes ``origin: skeleton-hole`` as a field to filter on. Keying
    membership off status alone hid every hole ever created (found live 2026-09-16, when the
    first hole on an open Erdős target took its whole target off the frontier). The witness is
    work anyone can do — ``POST /proposals/witness`` takes exactly this node — so it belongs
    here, while a node waiting on an unproved dependency does not.
    """
    if graphmod.is_superseded(node):
        return False  # R13: its successor carries the question, variant or not
    if node.shelved is not None:
        # F31-R4 (D-14, D-25 v3.47): a shelved statement is a steward's or curator's judgment
        # that it does not serve the root; off the frontier whatever its status, with the cause
        # on its row. Not a ranking: it is absent, never ordered.
        return False
    if workable(status, node, status_of):
        return True
    # F03-T13: a curator's ``abandoned`` closes a variant as it closes any node (AC4, Q16); and
    # F08-T35 (D-18 v3.28): a disputed node leaves the frontier, a variant too.
    return node.origin == "variant" and status not in (
        *graphmod.RESOLVED_STATUSES,
        ABANDONED,
        DISPUTED,
    )


#: D-33 v3.20: the one reason that closes a target's *root* and nothing beneath it.
ROOT_SETTLED_REASON = "status-resolved"


def open_beneath(reasons: tuple[str, ...]) -> bool:
    """F03-T12 (D-33 v3.20): whether the nodes beneath a target's root take claims, given why the
    target itself does not. ``resolved`` is a fact about the root: a variant or a crux proposed
    beneath a settled root is open work, and the root itself is off the frontier anyway. So is a
    ``root-<status>`` reason (F03-T14: the root refuted, defective or abandoned). Every
    other reason (a frozen upstream, no steward, a listing not yet activated, a known result) is
    about the whole target and still closes every node of it. No reasons at all says nothing: a
    target that predates F11 publishes none, and its own flag decides."""
    return bool(reasons) and all(
        reason == ROOT_SETTLED_REASON or reason.startswith(intake.ROOT_REASON_PREFIX)
        for reason in reasons
    )


def frontier_entry(
    tg: TargetGraph,
    node: NodeFacts,
    *,
    claimable: bool,
    dormant: bool,
    ready_since: str | None,
    tags: list[str],
    claims: dict[str, Any] | None = None,
    literature: literaturemod.Literature | None = None,
) -> dict[str, Any]:
    status = tg.statuses[node.node_id]
    status_of = functools.partial(status_or_ready, tg.statuses)
    needs = needs_of(status, node, status_of)
    # F08-T40: graph.json's literature fields, repeated; derived here when the caller did not.
    lit = literature if literature is not None else literature_states(tg)[node.node_id]
    attempts = records.load_attempts(node.path)
    for name in attempts.invalid_files:
        log.warning(
            "%s/%s: attempt %s does not validate (counted as invalid)",
            tg.target_id,
            node.node_id,
            name,
        )
    return {
        "node_id": node.node_id,
        "target_id": tg.target_id,
        "statement_hash": node.statement_hash,
        "relation": node.relation,
        "origin": node.origin,
        "tags": {"deps": sorted(node.deps), "library": tags},
        **attempts.as_dict(),
        "ready_since": ready_since if status == "ready" else None,
        "claims": claims if claims is not None else {"active": [], "history_count": 0},
        "annex_present": annex_present(node.path),
        "bounty": False,
        # Q4 (T6): the target's claimability and the node's status. An open variant is listed
        # while it waits on its holes (R5), but a claim on it could not be worked. F03-T16
        # (frontier/v4 on): a claim reserves a proof, so a hole waiting only for its witness is
        # listed (D-29, Q11) with ``needs: witness`` and is not claimable — live, three such holes
        # read ``claimable: true`` and every claim on one was answered ``409 node-blocked``.
        "claimable": claimable and needs == NEEDS_PROOF,
        "tutorial": node.tutorial,
        # D-33: a dormancy declaration refuses no claim, so this is a fact and not a gate. It
        # rides on the entry rather than only on the index so an agent choosing work sees it
        # without a second fetch (F11-R4).
        "dormant": dormant,
        # F03-T16: what the entry's node is and what would move it, graph.json's two facts and
        # the next action derived from them, so an agent choosing work needs no second fetch.
        "status": status,
        "cause": graphmod.cause_of(node, status, status_of),
        "needs": needs,
        # F03-T18 (D-25 v3.35): graph/v6's literature status, repeated so an agent filtering
        # the frontier needs no second fetch (F08-T40).
        "literature": lit.confirmed,
        "literature_proposed": lit.proposed,
    }


def qa_summary(state: dict[str, Any] | None) -> dict[str, Any]:
    """F12-R14: the pass state as the index carries it — a subject with no record, or one that
    predates F11, shows every check unrun and the pass incomplete."""
    if state is None:
        return {
            "complete": False,
            "stale": False,
            "checks": dict.fromkeys(qa.CHECKS),
            "unrouted_findings": 0,
            "fresh_records": 0,
        }
    return {
        "complete": bool(state["complete"]),
        "stale": bool(state["stale"]),
        "checks": {c: state["checks"].get(c) for c in qa.CHECKS},
        "unrouted_findings": int(state["unrouted_findings"]),
        "fresh_records": int(state["fresh_records"]),
    }


def step9_basis(tg: TargetGraph) -> str:
    """F14-R9: what a proof or partial on the root needs at merge, as the gate decides it from this
    tree (``modes.with_statement_review``): a counting certificate, recorded evidence, or a
    non-author's review. Rendered with the default minimum, since the products are what the gate
    at this pin decides without configuration (F14-R5)."""
    from opn_gate import intake, modes  # noqa: PLC0415 — modes owns the rule; products reports it
    from opn_gate.steps import review_step  # noqa: PLC0415 — the steps package imports modes

    if intake.is_calibration(intake.load_doc(tg.path)):
        return "calibration"  # D-4 v3.20: a known result asks no review, even of its root
    standing = review_step.standing(tg.path)
    if standing is not None:
        # F26-R12 (D-4 v3.39): with a review, the review complete or the evidence; else it waits
        # for the review, which no person's approval stands in for
        if standing.satisfies:
            return "certificate"
        return "evidence" if modes.step9_evidence(tg.path) is not None else "review"
    if modes.root_certificate(tg.path) is not None:
        return "certificate"
    if modes.step9_evidence(tg.path) is not None:
        return "evidence"
    return "review"


def index_doc(
    targets: list[TargetGraph],
    rendered_from: str | None,
    *,
    policy: policymod.Policy | None = None,
    signer: Signer | None = None,
    commit_time: str | None = None,
) -> dict[str, Any]:
    """``targets/index.json``. ``commit_time`` is the rendered commit's (``render_day``)."""
    out = []
    for tg in targets:
        facts = target_facts(tg, signer=signer, policy=policy, commit_time=commit_time)
        counts = dict.fromkeys(graphmod.ALL_STATUSES, 0)
        for status in tg.statuses.values():
            counts[status] += 1
        out.append(
            {
                "target_id": tg.target_id,
                "root": tg.root,
                "root_statement_hash": tg.nodes[tg.root].statement_hash,
                "fidelity": facts.fidelity,
                "status": facts.status,
                "mathlib_sha": tg.spec["mathlib_sha"],
                "node_counts": counts,
                "claimable": facts.claimable,
                "track": facts.track,
                "subjects": [
                    {**row.as_dict(), "qa": qa_summary(facts.qa.get(row.subject))}
                    for row in facts.subjects
                ],
                "posting": facts.posting,
                "not_claimable": list(facts.reasons),
                "attempts": facts.attempts,
                "drift": facts.drift,
                # F14-R9: the root's catalog evidence (T4); the formalizations arrive with T6.
                "statement_evidence": evidence.summary(tg.path, tg.nodes[tg.root].statement_hash),
                "step9": step9_basis(tg),
                "formalizations": formalizations.summary(tg.path),
                # F15-R9: the active stewards, the digestion state and the calibration flag.
                "stewards": list(facts.steward_rows),
                "digestion": dict(facts.digestion),
                "calibration": facts.calibration,
                # F24-R6, R7: the panel and its motions; the write-ups and the official one.
                "panel": facts.panel,
                "writeups": facts.writeups,
                # F25-R7 (D-10 v3.37): the registrations, derived from the records.
                "registrations": list(facts.registrations),
                # F26-R17 (D-9 v3.39): the review's derived state.
                "review": dict(facts.review),
            }
        )
    return {
        "schema": INDEX_SCHEMA,
        "rendered_from": rendered_from,
        "policy": (policy if policy is not None else policymod.Policy()).as_dict(),
        "targets": out,
    }


def info_doc(
    graph_root: Path, targets: list[TargetGraph], rendered_from: str | None
) -> dict[str, Any]:
    index: dict[str, list[int]] = {}
    for schema_id in schemas.known_schemas():
        name, _, version = schema_id.partition("/v")
        index.setdefault(name, []).append(int(version))
    return {
        "schema": INFO_SCHEMA,
        "protocol_version": PROTOCOL_VERSION,
        "schemas": {k: sorted(v) for k, v in sorted(index.items())},
        "targets": {
            tg.target_id: {
                "gate_spec_hash": schemas.content_hash(
                    layout.gate_spec_path(graph_root, tg.target_id).read_bytes()
                ),
                "network_commit": tg.spec["network_commit"],
            }
            for tg in targets
        },
        "rate_limit_policy": None,
        "rendered_from": rendered_from,
        # F05-T25 (info/v2): where the guide and the errors catalog are deployed is the
        # service's configuration, not a fact of the graph, and the products regenerate byte
        # for byte from the tree (R11); the service fills both on every read.
        "guide_url": None,
        "errors_url": None,
    }


# --- generation --------------------------------------------------------------------------------


@dataclass
class Products:
    """Every file the generator would write, validated, keyed by path relative to the root."""

    files: dict[Path, bytes] = field(default_factory=dict)
    meta_status: dict[Path, str] = field(default_factory=dict)  # node dir -> status
    targets: list[TargetGraph] = field(default_factory=list)

    def write(self, root: Path, *, write_meta: bool = True) -> list[Path]:
        written: list[Path] = []
        for rel, data in sorted(self.files.items()):
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            if not path.is_file() or path.read_bytes() != data:
                path.write_bytes(data)
                written.append(rel)
        if write_meta:
            for node_dir, status in sorted(self.meta_status.items()):
                if graphmod.write_meta_status(root / node_dir, status):
                    written.append(node_dir / "META.yaml")
            # F08-T10 (D-8 v3.18): the other bot-owned file. A revision puts its dependents'
            # generated contexts out of date and no submission may mend one, so the job that
            # renders the products after every merge regenerates them, in both directions.
            for target_id in target_ids(root):
                nodes_dir = layout.graph_nodes_dir(root, target_id)
                written.extend(p.relative_to(root) for p in postmerge.refresh_contexts(nodes_dir))
        return written


def target_ids(graph_root: Path) -> list[str]:
    targets = graph_root / "targets"
    if not targets.is_dir():
        return []
    return sorted(p.name for p in targets.iterdir() if p.is_dir())


def generate(
    graph_root: Path,
    *,
    rendered_from: str | None,
    commit_time: str,
    scanner: Scanner | None = None,
    previous_frontier: dict[str, Any] | None = None,
    claims: dict[str, dict[str, Any]] | None = None,
    signer: Signer | None = None,
) -> Products:
    """Build and validate every product without writing anything (R11; AC5).

    ``signer`` verifies the signed F15 records the index derives from (stewards, explainer
    signatures, write-ups); the default is the platform's ssh-keygen (F15 §7).
    """
    with graphmod.one_load_per_target():  # F03-T24: one load a target, not nine
        return _generate(
            graph_root,
            rendered_from=rendered_from,
            commit_time=commit_time,
            scanner=scanner,
            previous_frontier=previous_frontier,
            claims=claims,
            signer=signer,
        )


def _generate(
    graph_root: Path,
    *,
    rendered_from: str | None,
    commit_time: str,
    scanner: Scanner | None,
    previous_frontier: dict[str, Any] | None,
    claims: dict[str, dict[str, Any]] | None,
    signer: Signer | None,
) -> Products:
    verifier = signer if signer is not None else signed.default_signer()
    policy = policymod.load(graph_root)  # F15-R3: absent means not enforced
    # F03-T8 (R10, D-34): info.json advertises the registry, so the graph must serve every
    # family it lists. Checked first: a cheap refusal before any scan (C7).
    lacking = schemas.unpublished(graph_root)
    if lacking:
        msg = (
            f"schema-unpublished: info.json would advertise {len(lacking)} schema(s) the graph's "
            f"schemas/ does not hold: {', '.join(lacking)}; seed it with opn_gate.schemas.publish"
        )
        raise GraphError(msg)
    if previous_frontier is None:
        committed = graph_root / "frontier.json"
        if committed.is_file():
            previous_frontier = json.loads(committed.read_text(encoding="utf-8"))
    previous = graphmod.previous_ready_since(previous_frontier)
    registry = load_claims(graph_root) if claims is None else claims
    products = Products()
    entries: list[dict[str, Any]] = []
    reader = context.DiskReader(graph_root)
    for target_id in target_ids(graph_root):
        tg = graphmod.load_target(graph_root, target_id)
        products.targets.append(tg)
        lit = literature_states(tg, signer=verifier)
        gdoc = schemas.validate(graph_doc(tg, rendered_from, literature=lit), GRAPH_SCHEMA)
        products.files[Path("targets") / target_id / "graph.json"] = schemas.canonical_json(gdoc)
        # F20-R9: the gloss and explainer chains per subject, beside the graph they describe.
        products.files[Path("targets") / target_id / GLOSSES_FILE] = schemas.canonical_json(
            schemas.validate(glosses_doc(tg, rendered_from, signer=verifier), GLOSSES_SCHEMA)
        )
        # F35-R10 (D-37 v3.53): the target's groupings, which one is shown and its coverage;
        # only for a target that has one, so a target with none gains no file.
        grouped = groupings.product_files(graph_root, target_id, rendered_from, signer=verifier)
        products.files.update(grouped)
        # F10-R3: one context bundle per node, a rendering of the same facts, bot-owned (Q2).
        # F35-R12: each reads the groupings product made a few lines up, not the one the last
        # render left in the tree.
        products.files.update(
            context.render_target(
                reader,
                target_id,
                list(tg.order),
                states=context.graph_states(gdoc),
                rendered_from=rendered_from,
                groupings_product=next(iter(grouped.values()), None),
            )
        )
        facts = target_facts(tg, signer=verifier, policy=policy, commit_time=commit_time)
        ready_since = graphmod.ready_since_map(previous, tg.statuses, commit_time)
        # R6: only a Mathlib-pinned graph has library tags to scan for and a cache to keep.
        cache = TagCache(tg.path / TAGS_CACHE) if tg.spec["mathlib_sha"] is not None else None
        # Bound per target, not per node: a lambda defined in the node loop would close over the
        # loop's ``tg`` and read the last target's statuses (ruff B023).
        statuses = tg.statuses
        status_of = functools.partial(status_or_ready, statuses)
        # F27-R14 (D-25 v3.52): a statement only strictly harder routes reach is not offered,
        # derived from the graph just rendered, so the frontier and the sets cannot disagree.
        not_offered = routes.dominated(gdoc).statements
        for node_id in tg.order:
            node = tg.nodes[node_id]
            products.meta_status[node.path.relative_to(graph_root)] = tg.statuses[node_id]
            if node_id in not_offered or not in_frontier(tg.statuses[node_id], node, status_of):
                continue
            # R6 before R13: the scan is the one place the products elaborate a statement, so a
            # statement the pinned toolchain refuses is learned here, and such a node is not
            # work anyone can take (found live 2026-09-17: a hole the pinned extractor wrote
            # without its ascriptions was published claimable). Loud, never silent (C7): the
            # log names it, and graph.json and META.yaml still carry the derived status.
            tags = cache.tags(node, scanner) if cache is not None else []
            if cache is not None and node_id in cache.failed:
                log.warning(
                    "%s/%s: its statement does not elaborate under the pinned toolchain, so it "
                    "is not on the frontier (F03-R13)",
                    target_id,
                    node_id,
                )
                continue
            entries.append(
                frontier_entry(
                    tg,
                    node,
                    claimable=facts.claimable or open_beneath(facts.reasons),
                    dormant=facts.dormant,
                    ready_since=ready_since[node_id],
                    tags=tags,
                    claims=registry.get(node_id),
                    literature=lit[node_id],
                )
            )
        if cache is not None and cache.dirty:
            products.files[Path("targets") / target_id / TAGS_CACHE] = cache.rendered()
    entries.sort(key=lambda e: (str(e["node_id"]), str(e["target_id"])))
    frontier = {"schema": FRONTIER_SCHEMA, "rendered_from": rendered_from, "entries": entries}
    products.files[Path("frontier.json")] = schemas.canonical_json(
        schemas.validate(frontier, FRONTIER_SCHEMA)
    )
    products.files[Path("targets") / "index.json"] = schemas.canonical_json(
        schemas.validate(
            index_doc(
                products.targets,
                rendered_from,
                policy=policy,
                signer=verifier,
                commit_time=commit_time,
            ),
            INDEX_SCHEMA,
        )
    )
    products.files[Path("info.json")] = schemas.canonical_json(
        schemas.validate(info_doc(graph_root, products.targets, rendered_from), INFO_SCHEMA)
    )
    notices = notices_text(products.targets)
    if notices is not None:
        products.files[Path(intake.NOTICES_FILE)] = notices
    return products


def notices_text(targets: list[TargetGraph]) -> bytes | None:
    """F14-R12: ``THIRD_PARTY_NOTICES.md`` rendered from every target record's licensed sources
    and (F35-Q14) every merged import record's sources, sorted by target id — rebuildable from
    the graph (D-35) instead of appended by an import whose branch could never merge it
    (F11-Q26). ``None`` when nothing was copied in, so a graph with no imports gains no file."""
    entries: list[str] = []
    for tg in sorted(targets, key=lambda t: t.target_id):
        doc = intake.load_doc(tg.path)
        if doc is not None:
            entries.extend(intake.notices_entries(tg.target_id, doc))
        # F35-Q14 (R3): each merged import's sources, read from its record; a target with no
        # imports/ adds nothing, so its file is byte for byte what it was.
        entries.extend(intake.target_import_notices(tg.path))
    if not entries:
        return None
    return intake.render_notices(entries).encode("utf-8")
