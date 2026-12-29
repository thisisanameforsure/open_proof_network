"""Graph derivation (F03-T2; R1, R2, R3, R8; Q1, Q2, Q3, Q5).

From a target's node directories, the graph's attestations and the status records, derive every
node's status, the target's root, and the ``ready_since`` timestamps — deterministically, from
committed facts and git alone (Q2). A dependency cycle, a dep that is not a node, or an
ambiguous root is a graph defect: ``GraphError`` names it and the caller writes nothing (R3, C7).
"""

from __future__ import annotations

import json
import logging
import re
import subprocess
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from opn_gate import closure, config, layout, paths, proposed_for, records, schemas
from opn_gate.bounce import TIMESTAMP_FORMAT
from opn_gate.diagnostic import Diagnostic
from opn_gate.records import StatusRecord

DERIVED_STATUSES: tuple[str, ...] = ("ready", "blocked", "proved", "refuted", "defective")
RECORD_STATUSES: tuple[str, ...] = ("speculative", "superseded", "stale", "disputed", "abandoned")
ALL_STATUSES: tuple[str, ...] = (*DERIVED_STATUSES, *RECORD_STATUSES)
FRONTIER_STATUSES: tuple[str, ...] = ("ready", "speculative")
#: A node whose question is settled either way: nothing depending on it can be proved (F07-R8).
RESOLVED_STATUSES: tuple[str, ...] = ("proved", "refuted", "defective")
#: What a merged artifact makes of the node it was submitted against (D-12 #1, #2, #3).
STATUS_FOR_ARTIFACT: dict[str, str] = {
    "proof": "proved",
    "counterexample": "refuted",
    "vacuity": "defective",
}
CAUSE_DEP_REFUTED = "dep-refuted"  # R8: a dependent of a refuted node, for curator attention
CAUSE_WITNESS_MISSING = "witness-missing"  # R6: a compiler-derived child with a stub witness
#: Origins whose nodes are created by the post-merge job with a witness slot, not a witness.
HOLE_ORIGINS: tuple[str, ...] = ("compiler-derived", "skeleton-hole")
#: A hole child's id is its parent's id, this separator and the hole's number (F07-R6):
#: ``<parent>--h<n>``, and a revision of one keeps the prefix (``<parent>--h<n>-v2``). It is
#: how the derivation tells a hole the parent may draw on from a dependency it waits on.
HOLE_SEPARATOR = "--h"
TRUST_KERNEL = "kernel"
_RELATION_RE = re.compile(
    r"^\s*--\s*relation:\s*(?P<label>resolves|partial|related|refutes)\s*$", re.M
)
_META_STATUS_RE = re.compile(r"^status:[ \t]*[^\n]*$", re.M)


log = logging.getLogger(__name__)


class GraphError(ValueError):
    """The dependency relation or the target's records are defective (R3)."""


#: F08-T27: per target, the footprint of each merge attested before ``attestation/v6``, keyed by
#: artifact hash and written once by ``opn-gate footprints`` (the same reading step 8 makes).
FOOTPRINT_CACHE = ".footprint-cache.json"


@dataclass(frozen=True)
class Proof:
    """What an attestation proves: the merge commit and the trust base (F02-R9)."""

    merge_commit: str
    trust_base: str
    attestation: str  # file name, for the record


@dataclass(frozen=True)
class ProofRecord:
    """F08-T27: one merged proof of a node — its ``Proof.lean`` or an alternate (D-25 v3.13) —
    and the nodes its proof term rests on. ``used`` is ``None`` where no record says (an
    attestation before ``attestation/v6`` with no cache entry): not measured, never empty."""

    kind: str  # "proof" | "alternate"
    path: str  # relative to the node directory
    artifact_hash: str
    attestation: str
    merge_commit: str
    submitter: str | None
    used: tuple[str, ...] | None

    def as_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "path": self.path,
            "artifact_hash": self.artifact_hash,
            "attestation": self.attestation,
            "merge_commit": self.merge_commit,
            "submitter": self.submitter,
            "used": None if self.used is None else list(self.used),
        }


@dataclass(frozen=True)
class PartialRecord:
    """F18-T4: a merged partial of the node, as its attestation names it: the file step 2 took
    (``partial-submission``) and the holes step 4 found (``artifact-partial``)."""

    path: str  # relative to the holder's node directory
    holes: tuple[str, ...]
    attestation: str
    #: F08-T46 (D-8 v3.46): the node whose directory holds the file. The node's own id, except
    #: for a partial a revision reads from the node it supersedes, whose directory keeps it.
    holder: str = ""


@dataclass(frozen=True)
class Lemma:
    """D-12 v3.38: one entry of ``META.yaml``'s ``lemmas`` — the hole's name in the merged
    partial, and the existing node it restated, as that node is *now* (``current_id``)."""

    hole: str
    node: str


@dataclass(frozen=True)
class Restated:
    """F07-T78 (R22): one entry of ``META.yaml``'s ``restated`` — a later merged partial (its
    path under the node) whose hole ``hole`` restated one of the node's own holes, ``node`` as
    that hole is *now* (``current_id``). No edge of its own: the hole is already in ``deps``."""

    partial: str
    hole: str
    node: str


@dataclass(frozen=True)
class NodeFacts:
    node_id: str
    target_id: str
    path: Path
    statement_hash: str
    deps: tuple[str, ...]
    origin: str
    tutorial: bool
    relation: str | None
    proof: Proof | None
    override: StatusRecord | None
    artifact: str | None = None  # which of D-12's artifacts Proof.lean is (F07-R8)
    witness_stub: bool = False  # R6: the witness slot is unfilled, so the node cannot be ready
    supersedes: str | None = None  # F08-R9, D-8: the node this one revises
    #: F08-T10 (D-8 v3.18): ``deps`` is what the node depends on *now* — each recorded dep read
    #: through its revision chain — and this is the record itself, ``META.yaml``'s list, which
    #: nothing rewrites. Every derivation reads ``deps``; the record stays for the reader.
    declared_deps: tuple[str, ...] = ()
    #: A ``stale`` override the gate's own evidence has lifted (see ``stale_lifted``).
    stale_lifted: bool = False
    #: F08-T32 (D-18 v3.27): a ``disputed`` override whose claim a curator has withdrawn (see
    #: ``dispute_withdrawn``). The record itself withdrawn is absent already (F08-T31).
    dispute_withdrawn: bool = False
    #: F28-T8 (D-12 v3.42): the node's closure record (``closure.json``), validated, or None: a
    #: kernel-checked join of its decomposition (or claim, or variant) with its inputs' proofs.
    #: The node derives proved from it while every input is proved (``derive_statuses``).
    closure: dict[str, Any] | None = None
    #: D-12 v3.19 (F07-R22): the entries of ``deps`` that are this node's own hole children —
    #: written there by the post-merge job when a decomposition merged. The node may draw on
    #: one once it is proved; it never waits on one, so they are set aside when the node's
    #: status is derived (``blocked_because``).
    holes: tuple[str, ...] = ()
    #: D-12 v3.38 (F07-R22 revised): ``META.yaml``'s ``lemmas`` — the nodes under other branches
    #: of the target that a merged partial of this node restated as holes, each read through its
    #: revision chain like a dep, with the hole's name. A hole's standing: the node may draw on
    #: one once it is proved (its signature is in ``Context.lean``) and never waits on one, so
    #: they are set aside with ``holes`` when the status is derived (``blocked_because``).
    lemmas: tuple[Lemma, ...] = ()
    #: F07-T78 (R22): ``META.yaml``'s ``restated`` — which of the node's own holes a later merged
    #: partial's hole restated, keyed by that partial, each read through its revision chain. It
    #: only names the hole a route's hole is, for the products (``products.route_holes``).
    restated: tuple[Restated, ...] = ()
    #: F31-T1 (D-14 v3.47): the shelving the products publish for the node — a steward's or
    #: curator's judgment, derived from its own latest ``shelving/`` record or inherited (F31-T3,
    #: ``shelving.derive``) — as ``graph/v15``'s row object, or None. Not a status: ``status`` is
    #: derived without it. Seeded at today's behaviour: always None until T3 fills it.
    shelved: dict[str, Any] | None = None
    #: F08-R19: the nodes this node's merged ``Proof.lean`` uses beyond its deps — its use lines,
    #: which step 8 held to the kernel term when the proof merged. Read from the tree; no record
    #: is written for a use. No status is derived from them (a used node was proved before its
    #: user could merge); they are what a revision marks stale and what a closure follows.
    uses: tuple[str, ...] = ()
    #: F08-T27: the node's merged proofs, ``Proof.lean`` first and then its alternates in the
    #: order their files sort, each with what its term used. Empty for a node with no merged
    #: proof, and for one whose merged artifact is not a proof (a counterexample, a certificate).
    proofs: tuple[ProofRecord, ...] = ()
    #: F18-T4: the node's merged partials, in the order their attestations sort.
    partials: tuple[PartialRecord, ...] = ()
    #: F18-R8 (D-14 v3.26): the node this one was proposed for, from its latest
    #: ``proposed-for/`` record, read through its revision chain as a dep is (D-8 v3.18): a
    #: pointer at a node later superseded points at its successor, and no record is rewritten.
    #: A pointer, not a dependency: no status, frontier entry or dep is derived from it.
    proposed_for: str | None = None

    @property
    def rests_on(self) -> tuple[str, ...]:
        """F08-T27: what a closure follows from this node — its first proof's term where the
        record measured it, else everything it could rest on (its deps and its uses)."""
        first = self.proofs[0] if self.proofs else None
        # F28-T11: a closure's alternate is a proof beside the closure, not what the closure
        # rests on; the closure keeps following the node's deps and uses
        if (
            first is not None
            and first.used is not None
            and not (self.closure is not None and first.kind == "alternate")
        ):
            return first.used
        return (*self.deps, *self.uses)


@dataclass(frozen=True)
class TargetGraph:
    target_id: str
    path: Path
    spec: dict[str, Any]
    nodes: dict[str, NodeFacts]  # by node id, insertion order lexical
    statuses: dict[str, str]
    root: str
    declaration: StatusRecord | None

    @property
    def order(self) -> list[str]:
        return sorted(self.nodes)


# --- loading ----------------------------------------------------------------------------------


#: F14-T28: each attestation as last parsed, by resolved path, with the size and modification time
#: it was parsed at. ``load_target`` runs several times a target and each run read every
#: attestation on the graph, so after the bulk load a render spent 236 of every 244 seconds here.
_ATTESTATIONS: dict[Path, tuple[int, int, dict[str, Any]]] = {}


def load_attestations(graph_root: Path) -> list[tuple[str, dict[str, Any]]]:
    """Every committed attestation, by file name; a malformed one is a graph defect.

    Each file is parsed and validated once per process and again only when its size or
    modification time changes, so a file written, rewritten or removed between calls is seen as
    it is. The documents are shared between callers, which only read them."""
    out: list[tuple[str, dict[str, Any]]] = []
    att_dir = graph_root / "attestations"
    if not att_dir.is_dir():
        return out
    for path in sorted(p for p in att_dir.iterdir() if p.suffix == ".json"):
        key = path.resolve()
        stat = path.stat()
        cached = _ATTESTATIONS.get(key)
        if cached is not None and cached[:2] == (stat.st_size, stat.st_mtime_ns):
            out.append((path.name, cached[2]))
            continue
        try:
            doc = schemas.load_json(path)
        except schemas.SchemaError as exc:
            msg = f"attestation {path} is malformed: {exc}"
            raise GraphError(msg) from exc
        _ATTESTATIONS[key] = (stat.st_size, stat.st_mtime_ns, doc)
        out.append((path.name, doc))
    return out


def proof_for(
    node_id: str,
    statement_hash: str,
    attestations: list[tuple[str, dict[str, Any]]],
    *,
    proof_hash: str | None = None,
    alternate_hashes: frozenset[str] = frozenset(),
) -> Proof | None:
    """R1, F07-R15: the node's proof — a merged passing attestation for its current statement.

    The one whose ``artifact_hash`` is the node's ``Proof.lean`` wins, whatever its number: in a
    race the pull request opened first can land second, as an alternate (D-25 v3.13), and its
    attestation sorts first by name. With no such match (a hand-made attestation), the first one
    that is not an alternate's is taken, which is what this function answered before alternates.
    """
    passing = [
        (name, doc)
        for name, doc in attestations
        if doc.get("node_id") == node_id
        and doc.get("statement_hash") == statement_hash
        and doc.get("verdict") == "pass"
        and doc.get("merge_commit")
    ]
    matching = [(n, d) for n, d in passing if proof_hash and d.get("artifact_hash") == proof_hash]
    others = [(n, d) for n, d in passing if d.get("artifact_hash") not in alternate_hashes]
    for name, doc in (*matching, *others):
        return Proof(
            merge_commit=str(doc["merge_commit"]),
            trust_base=str(doc.get("trust_base") or TRUST_KERNEL),
            attestation=name,
        )
    return None


def load_footprint_cache(target_dir: Path) -> dict[str, tuple[str, ...]]:
    """``.footprint-cache.json``: artifact hash -> the nodes that proof's term used, for merges
    attested before ``attestation/v6``. Absent is empty; a malformed one is a graph defect."""
    path = target_dir / FOOTPRINT_CACHE
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        msg = f"{path} is not JSON: {exc}"
        raise GraphError(msg) from exc
    if not isinstance(raw, dict) or not all(
        isinstance(v, list) and all(isinstance(x, str) for x in v) for v in raw.values()
    ):
        msg = f"{path} must map artifact hashes to lists of node ids"
        raise GraphError(msg)
    return {str(k): tuple(sorted(v)) for k, v in raw.items()}


def footprint_from(
    doc: dict[str, Any], cache: dict[str, tuple[str, ...]]
) -> tuple[str, ...] | None:
    """F08-T27: the nodes an attested proof's term used — the attestation's own footprint
    (``attestation/v6``) where it has one, else the cache's entry for its artifact, else
    ``None``. A v6 record whose footprint is ``null`` was not measured either."""
    if "footprint" in doc:
        found = doc.get("footprint")
        if isinstance(found, dict) and isinstance(found.get("nodes"), list):
            return tuple(sorted(str(n) for n in found["nodes"]))
        return None
    artifact = doc.get("artifact_hash")
    return cache.get(str(artifact)) if artifact else None


def proofs_of(  # noqa: PLR0913 — one argument per fact the record is matched on
    node_dir: Path,
    node_id: str,
    statement_hash: str,
    proof: Proof | None,
    *,
    attestations: list[tuple[str, dict[str, Any]]],
    cache: dict[str, tuple[str, ...]],
) -> tuple[ProofRecord, ...]:
    """F08-T27: the node's merged proofs with their footprints. ``Proof.lean``'s record is the
    attestation ``proof_for`` chose; an alternate's is the merged passing attestation for this
    statement whose ``artifact_hash`` is the alternate file's (F07-R15)."""
    by_name = dict(attestations)
    out: list[ProofRecord] = []
    proof_file = node_dir / "Proof.lean"
    if proof is not None and proof_file.is_file() and proof.attestation in by_name:
        doc = by_name[proof.attestation]
        out.append(
            ProofRecord(
                kind="proof",
                path="Proof.lean",
                artifact_hash=schemas.content_hash(proof_file.read_bytes()),
                attestation=proof.attestation,
                merge_commit=proof.merge_commit,
                submitter=_optional_str(doc.get("submitter")),
                used=footprint_from(doc, cache),
            )
        )
    attempts = node_dir / "attempts"
    alternates = sorted(attempts.glob(f"*{paths.ALTERNATE_SUFFIX}")) if attempts.is_dir() else []
    for alt in (p for p in alternates if p.is_file()):
        digest = schemas.content_hash(alt.read_bytes())
        for name, doc in attestations:
            if (
                doc.get("node_id") == node_id
                and doc.get("statement_hash") == statement_hash
                and doc.get("verdict") == "pass"
                and doc.get("merge_commit")
                and doc.get("artifact_hash") == digest
            ):
                out.append(
                    ProofRecord(
                        kind="alternate",
                        path=f"attempts/{alt.name}",
                        artifact_hash=digest,
                        attestation=name,
                        merge_commit=str(doc["merge_commit"]),
                        submitter=_optional_str(doc.get("submitter")),
                        used=footprint_from(doc, cache),
                    )
                )
                break
    return tuple(out)


def partials_of(
    node_id: str, statement_hash: str, attestations: list[tuple[str, dict[str, Any]]]
) -> tuple[PartialRecord, ...]:
    """F18-T4: each merged partial of the node — a passing, merged attestation for its current
    statement whose step 2 took a partial — with the holes its step 4 reported."""
    out: list[PartialRecord] = []
    for name, doc in attestations:
        if not (
            doc.get("node_id") == node_id
            and doc.get("statement_hash") == statement_hash
            and doc.get("verdict") == "pass"
            and doc.get("merge_commit")
        ):
            continue
        path: str | None = None
        holes: tuple[str, ...] = ()
        for step in doc.get("steps") or []:
            d = step.get("diagnostic") if isinstance(step, dict) else None
            if not isinstance(d, dict) or not isinstance(d.get("details"), dict):
                continue
            details = d["details"]
            if d.get("code") == "partial-submission" and isinstance(details.get("path"), str):
                path = details["path"]
            if details.get("kind") == "partial" and isinstance(details.get("holes"), list):
                holes = tuple(str(h) for h in details["holes"])
        if path is not None:
            out.append(PartialRecord(path=path, holes=holes, attestation=name, holder=node_id))
    return tuple(out)


def statement_identity(text: str, node_id: str) -> str:
    """D-8 v3.46: what "the same statement" means across a revision — the statement's text with
    the one line that names the node, its own ``Context`` import (F08-T13), made id-free, and
    hashed. ``statement_hash`` cannot serve: a revision's Statement.lean names ``<node>-v<n>``'s
    Context, so its bytes always differ from the node's it supersedes."""
    own = f"import {layout.node_module(node_id, 'Context')}"
    return schemas.content_hash(text.replace(own, "import Nodes.«».Context").encode("utf-8"))


def recorded_hashes(node_dir: Path) -> tuple[str | None, frozenset[str]]:
    """The content hash of the node's ``Proof.lean`` (``None`` without one) and of each alternate
    under ``attempts/`` (D-25 v3.13): what ``proof_for`` tells the node's proof from them by."""
    proof = node_dir / "Proof.lean"
    proof_hash = schemas.content_hash(proof.read_bytes()) if proof.is_file() else None
    attempts = node_dir / "attempts"
    alternates = frozenset(
        schemas.content_hash(p.read_bytes())
        for p in (attempts.glob(f"*{paths.ALTERNATE_SUFFIX}") if attempts.is_dir() else ())
        if p.is_file()
    )
    return proof_hash, alternates


def artifact_of(node_dir: Path, statement_decl: str) -> str | None:
    """Which of D-12's artifacts the node's ``Proof.lean`` is, from the name it declares.

    The same rule the gate applies when it checks the artifact (F07-R4, Q11): a proof keeps the
    statement's name, a counterexample adds ``_refuted``, a vacuity certificate ``_vacuous``. So
    the status a merged artifact produces is read off the tree, and no attestation field or
    submission block has to be trusted for it. ``None`` when the node has no proof file, or when
    it declares something the gate would not have accepted.
    """
    from opn_gate.steps import artifact  # noqa: PLC0415 — avoids a cycle through steps.base

    proof = node_dir / "Proof.lean"
    if not proof.is_file():
        return None
    declared = layout.parse_declaration(proof.read_text(encoding="utf-8"), "Proof.lean")
    if isinstance(declared, Diagnostic):
        return None
    return artifact.kind_of(statement_decl, declared)


def witness_is_stub(node_dir: Path) -> bool:
    """R6: a compiler-derived child is created with a witness slot, not a witness. Until someone
    fills it the node cannot pass step 7, so it is blocked and the reason is mechanical."""
    witness = node_dir / "Witness.lean"
    if not witness.is_file():
        return True
    # As a token in code, not as a word: the slot's own header comment says `sorry` (F08-Q18).
    return layout.mentions_sorry(witness.read_text(encoding="utf-8"))


def relation_label(relation_text: str | None, origin: str) -> str | None:
    """D-30 label from the text of ``Relation.lean``: the header names it; no header, or no
    file, means ``related``; a node that is not a variant has no label."""
    if origin != "variant":
        return None
    if relation_text is not None:
        m = _RELATION_RE.search(relation_text)
        if m:
            return m.group("label")
    return "related"


def relation_of(node_dir: Path, origin: str) -> str | None:
    """``relation_label`` over the node directory's ``Relation.lean``."""
    relation = node_dir / "Relation.lean"
    text = relation.read_text(encoding="utf-8") if relation.is_file() else None
    return relation_label(text, origin)


def load_nodes(
    graph_root: Path, target_id: str, attestations: list[tuple[str, dict[str, Any]]]
) -> dict[str, NodeFacts]:
    nodes_dir = layout.graph_nodes_dir(graph_root, target_id)
    footprints = load_footprint_cache(nodes_dir.parent)
    facts: dict[str, NodeFacts] = {}
    identities: dict[str, str] = {}  # D-8 v3.46: the statement's text, id-free (see below)
    for node_dir in sorted(p for p in nodes_dir.iterdir() if p.is_dir()):
        loaded = layout.load_node(node_dir, target_id)
        if isinstance(loaded, list):
            msg = f"node {node_dir.name}: " + "; ".join(d.message for d in loaded)
            raise GraphError(msg)
        raw_deps = loaded.meta.get("deps")
        declared = tuple(str(d) for d in raw_deps) if isinstance(raw_deps, list) else ()
        origin = str(loaded.meta.get("origin", "authored"))
        statement_hash = loaded.statement.statement_hash
        hashes = recorded_hashes(node_dir)
        override = records.load_node_status(node_dir)
        proof = proof_for(
            loaded.node_id,
            statement_hash,
            attestations,
            proof_hash=hashes[0],
            alternate_hashes=hashes[1],
        )
        artifact = artifact_of(node_dir, loaded.statement.decl_name)
        closed = closure.load(node_dir)
        identities[loaded.node_id] = statement_identity(loaded.statement.text, loaded.node_id)
        facts[loaded.node_id] = NodeFacts(
            node_id=loaded.node_id,
            target_id=target_id,
            path=node_dir,
            statement_hash=statement_hash,
            deps=effective_deps(nodes_dir, declared),
            declared_deps=declared,
            stale_lifted=(
                override is not None
                and override.status == "stale"
                and stale_lifted(
                    graph_root, override.path, loaded.node_id, statement_hash, attestations
                )
            ),
            dispute_withdrawn=dispute_withdrawn(nodes_dir, loaded.node_id, override),
            origin=origin,
            tutorial=bool(loaded.meta.get("tutorial", False)),
            relation=relation_of(node_dir, origin),
            proof=proof,
            override=override,
            artifact=artifact,
            witness_stub=witness_is_stub(node_dir),
            closure=closed,
            supersedes=_optional_str(loaded.meta.get("supersedes")),
            lemmas=effective_lemmas(nodes_dir, loaded.meta.get("lemmas")),
            restated=effective_restated(nodes_dir, loaded.meta.get("restated")),
            uses=layout.merged_uses(node_dir),
            proposed_for=proposed_for_of(nodes_dir, node_dir),
            partials=partials_of(loaded.node_id, statement_hash, attestations),
            proofs=(
                proofs_of(
                    node_dir,
                    loaded.node_id,
                    statement_hash,
                    proof,
                    attestations=attestations,
                    cache=footprints,
                )
                # F28-T11: a node proved by closure has no Proof.lean, and its alternates are
                # its merged proofs all the same (D-25 v3.13)
                if artifact == "proof"
                or (
                    artifact is None
                    and closed is not None
                    and closure.verdict_of(closed) == closure.VERDICT_PROVED
                )
                else ()
            ),
        )
    # D-12 v3.19: which of a node's deps are its own holes is a fact about two nodes, so it is
    # read once every node is loaded; a dep that is not a node is left for ``check_dag``.
    for node_id, node in list(facts.items()):
        holes = tuple(
            d for d in node.deps if d in facts and is_hole_of(node_id, d, facts[d].origin)
        )
        if holes:
            facts[node_id] = replace(node, holes=holes)
    # D-8 v3.46 (F08-T46): a revision whose statement is unchanged reads the merged partials and
    # the hole children of the node it supersedes as its own — routes and children it keeps by
    # derivation, with nothing copied or rewritten — through the whole chain while each step's
    # statement is the same. Its own come after what it inherits (the record's order).
    own = {n: (node.partials, node.holes) for n, node in facts.items()}  # before any fold
    inherited: dict[str, tuple[tuple[PartialRecord, ...], tuple[str, ...]]] = {}

    def from_chain(
        node_id: str, seen: frozenset[str]
    ) -> tuple[tuple[PartialRecord, ...], tuple[str, ...]]:
        if node_id in inherited:
            return inherited[node_id]
        prev = facts[node_id].supersedes
        if (
            prev is None
            or prev not in facts
            or prev in seen
            or identities[prev] != identities[node_id]
        ):
            inherited[node_id] = ((), ())
        else:
            older = from_chain(prev, seen | {node_id})
            inherited[node_id] = (
                (*older[0], *own[prev][0]),
                tuple(dict.fromkeys((*older[1], *own[prev][1]))),
            )
        return inherited[node_id]

    for node_id in list(facts):
        partials, holes = from_chain(node_id, frozenset())
        if partials or holes:
            node = facts[node_id]
            facts[node_id] = replace(
                node,
                partials=(*partials, *node.partials),
                holes=tuple(dict.fromkeys((*node.holes, *holes))),
            )
    return facts


def proposed_for_of(nodes_dir: Path, node_dir: Path) -> str | None:
    """F18-R8: the node ``node_dir``'s latest ``proposed-for/`` record names, as it is *now* —
    the end of that node's revision chain (``current_id``), so a pointer written before its node
    was revised shows the revision, the way a dependency does (D-8 v3.18). ``None`` without a
    valid record."""
    doc = proposed_for.latest(node_dir)
    if doc is None:
        return None
    return current_id(nodes_dir, str(doc["for"]))


def is_hole_of(parent: str, node_id: str, origin: str) -> bool:
    """D-12 v3.19: ``node_id`` is a hole the post-merge job wrote for ``parent`` — its id is the
    parent's with :data:`HOLE_SEPARATOR` and a number (a revision keeps the prefix), and its
    origin is a hole's. Only that pair is a child; a dep the author declared, or a sibling a
    hole restated, is a dependency the parent waits on."""
    return node_id.startswith(parent + HOLE_SEPARATOR) and origin in HOLE_ORIGINS


def has_proof(nodes_dir: Path, node_id: str) -> bool:
    """A merged ``Proof.lean`` or a closure record (F28-T8): what staging takes as a proved node
    whose module it can build — compiled from the file, or joined from the record's source."""
    node_dir = nodes_dir / node_id
    return (node_dir / "Proof.lean").is_file() or closure.path_for(node_dir).is_file()


def is_hole_child(nodes_dir: Path, parent: str, node_id: str) -> bool:
    """``is_hole_of`` read from the tree: the candidate's ``META.yaml`` names its origin. A
    directory that is not a node, or a META that does not read, is no hole (C7: the gate then
    treats it as an ordinary dep and says what is wrong with it). D-8 v3.46 (F08-T46): a hole
    of a node the parent supersedes with its statement unchanged is the parent's hole too, as
    ``load_nodes`` derives it — read here through the same chain, from the tree."""
    if not any(
        node_id.startswith(ancestor + HOLE_SEPARATOR)
        for ancestor in same_statement_chain(nodes_dir, parent)
    ):
        return False
    meta = nodes_dir / node_id / "META.yaml"
    if not meta.is_file():
        return False
    try:
        doc = schemas.load_yaml(meta)
    except schemas.SchemaError:
        return False
    return isinstance(doc, dict) and str(doc.get("origin")) in HOLE_ORIGINS


def same_statement_chain(nodes_dir: Path, node_id: str) -> list[str]:
    """``node_id`` and then each node it supersedes, in order, while the statement is the same
    (``statement_identity``); read from ``META.yaml`` and ``Statement.lean``, stopping at the
    first node that is not one, or that loops."""
    chain = [node_id]
    identity = _identity_of(nodes_dir, node_id)
    current = node_id
    while identity is not None:
        prev = _supersedes_of(nodes_dir / current)
        if prev is None or prev in chain or _identity_of(nodes_dir, prev) != identity:
            break
        chain.append(prev)
        current = prev
    return chain


def _identity_of(nodes_dir: Path, node_id: str) -> str | None:
    statement = nodes_dir / node_id / "Statement.lean"
    if not statement.is_file():
        return None
    try:
        return statement_identity(statement.read_text(encoding="utf-8"), node_id)
    except OSError:
        return None


# --- derivation --------------------------------------------------------------------------------


def _optional_str(value: object) -> str | None:
    return str(value) if isinstance(value, str) and value else None


def missing_dep(edges: dict[str, tuple[str, ...]]) -> tuple[str, str] | None:
    """The first (node, dep) pair whose dep is not a node, or ``None``."""
    for node_id in sorted(edges):
        for dep in edges[node_id]:
            if dep not in edges:
                return node_id, dep
    return None


def find_cycle(edges: dict[str, tuple[str, ...]]) -> list[str] | None:
    """The first dependency cycle in ``edges``, as the path that closes it, or ``None``.

    Over ids alone, so admission (F08-R1) can ask the same question of a graph plus one proposed
    node without building the full node records F03 derives statuses from.
    """
    state: dict[str, int] = {}  # 1 = on the current path, 2 = done
    found: list[str] | None = None

    def visit(node_id: str, path: list[str]) -> None:
        nonlocal found
        if found is not None:
            return
        mark = state.get(node_id, 0)
        if mark == 2:
            return
        if mark == 1:
            found = [*path[path.index(node_id) :], node_id]
            return
        state[node_id] = 1
        for dep in edges.get(node_id, ()):
            visit(dep, [*path, node_id])
        state[node_id] = 2

    for node_id in sorted(edges):
        visit(node_id, [])
    return found


def check_dag(nodes: dict[str, NodeFacts]) -> None:
    """R3: every dep exists and the relation is acyclic; the first problem is named."""
    edges = {node_id: nodes[node_id].deps for node_id in nodes}
    absent = missing_dep(edges)
    if absent is not None:
        node_id, dep = absent
        msg = f"node {node_id!r} declares dep {dep!r}, which is not a node"
        raise GraphError(msg)
    cycle = find_cycle(edges)
    if cycle is not None:
        msg = "dependency cycle: " + " -> ".join(cycle)
        raise GraphError(msg)


def derive_statuses(
    nodes: dict[str, NodeFacts], *, root: str | None = None, root_vouched: bool = False
) -> dict[str, str]:
    """R1, F07-R8: resolved > blocked > ready from the facts; a status record overrides all three.

    A merged artifact resolves its node, and *which* resolution it is comes from what the
    artifact declares: a proof proves it, a counterexample refutes it, a vacuity certificate
    marks it defective (D-12). All three are settled, and none of them lets a dependent proceed,
    because only a proof discharges the obligation a dependent inherited. Two records yield to
    the tree's own evidence rather than override it: ``stale`` on a node the gate has re-run
    (``stale_is_void``) and ``speculative`` on a node an artifact has settled
    (``speculative_is_void``, R14). A third yields to the record: ``disputed`` once the claim it
    rests on is withdrawn (``disputed_is_void``, F08-T32).
    """
    check_dag(nodes)
    statuses: dict[str, str] = {}

    def status_of(node_id: str) -> str:
        if node_id in statuses:
            return statuses[node_id]
        statuses[node_id] = (
            "ready"  # a closure that reaches back to a node in progress proves nothing
        )
        node = nodes[node_id]
        if node.override is not None and not any(
            void(node) for void in (stale_is_void, speculative_is_void, disputed_is_void)
        ):
            result = node.override.status
        elif node.proof is not None and node.artifact in STATUS_FOR_ARTIFACT:
            # F03-Q7 (2026-09-12): settled only by an artifact that is *in the tree* — a
            # Proof.lean the gate accepted, whose declared name says which artifact it is — with
            # a merged passing attestation for this statement. The attestation alone is not
            # enough: a merged partial earns one against its parent's statement hash too, and it
            # leaves no Proof.lean behind, so a parent with an attestation and no artifact is
            # blocked on its holes like any other node, not proved (D-12 #5, D-29, D-35).
            result = STATUS_FOR_ARTIFACT[node.artifact]
        elif closure_proves(node, nodes, status_of, root=root, root_vouched=root_vouched):
            # F28-T8 (D-12 v3.42): proved by closure — the gate joined the node's decomposition
            # (or variant) with its inputs' proofs and the kernel accepted the theorem; it stays
            # proved exactly while every input is. F28-T10 (D-12 v3.46): the record's verdict
            # says which theorem that was — the node's own, or through a ``refutes`` variant
            # its negation, which refutes the node; a v1 record is proved (``verdict_of``).
            result = closure.verdict_of(node.closure or {})
        else:
            blocked, _ = blocked_because(node, status_of)
            result = "blocked" if blocked else "ready"
        statuses[node_id] = result
        return result

    for node_id in sorted(nodes):
        status_of(node_id)
    return dict(sorted(statuses.items()))


def closure_proves(
    node: NodeFacts,
    nodes: Mapping[str, NodeFacts],
    status_of: Callable[[str], str],
    *,
    root: str | None,
    root_vouched: bool,
) -> bool:
    """F28-T8 (D-12 v3.42): whether the node's closure record settles it now (proved, or refuted
    by its verdict, F28-T10): the record is for the statement as it stands and every input of its
    link is a node of the target that derives proved. A root closed through a route is also vouched
    for as step 9 would have it, since its holes merged with nobody asked. One closed through a
    settling variant is not (D-12 v3.59, F28-T15): that variant's own proof was asked step 9 while
    the root was open, and whether the Lean statement is faithful is the fidelity grade's to say,
    beside the status and never instead of it."""
    record = node.closure
    if record is None or record.get("statement_hash") != node.statement_hash:
        return False
    if node.node_id == root and not root_vouched and record["link"]["kind"] != "variant":
        return False
    inputs = [str(i) for i in record["link"]["inputs"]]
    return bool(inputs) and all(i in nodes and status_of(i) == "proved" for i in inputs)


def settled(node: NodeFacts) -> bool:
    """The node has a merged artifact in the tree with its attestation (F03-Q7)."""
    return node.proof is not None and node.artifact in STATUS_FOR_ARTIFACT


def speculative_is_void(node: NodeFacts) -> bool:
    """F03-T11 (D-14 v3.19): when a ``speculative`` record does not decide the status.

    ``speculative`` is the proposer's own label on an open statement (F08-Q2) — the one status a
    proposal may give its node — and a label is not a verdict. Once a D-12 artifact settles the
    node (``settled``: a ``Proof.lean`` the gate accepted, with its merged attestation) the
    artifact decides and the label is history; no record lifts it, because a proposer's word
    never outranked the kernel's. Every other record status keeps its precedence: each is a
    person's judgment over the derivation, and an abandoned node with a merged proof still reads
    abandoned. Found by reading this function's caller for the Docs state map (F04-T21).
    """
    if node.override is None or node.override.status != "speculative":
        return False
    return settled(node)


def stale_is_void(node: NodeFacts) -> bool:
    """F08-T10 (D-8, D-18 v3.18): when a ``stale`` record does not decide the status.

    ``stale`` says a merged proof must be re-derived against a revised dependency. A node with
    no merged artifact has nothing to re-derive, so the mark says nothing of it (and the seven
    live parents that carry one were frozen by it: a record outranks everything, and
    ``node-status/v1`` has no value that clears one). On a settled node it lifts when the gate's
    own evidence says the re-run happened (``stale_lifted``). Evidence lifts it; no record and
    no date does, because a record is an assertion by whoever holds a key."""
    if node.override is None or node.override.status != "stale":
        return False
    return not settled(node) or node.stale_lifted


def disputed_is_void(node: NodeFacts) -> bool:
    """F08-T32 (D-18 v3.27): when a ``disputed`` record does not decide the status.

    ``disputed`` says a claim against the node was accepted for adjudication, and names the claim
    in its ``reference``. Once a listed curator has withdrawn that claim (F08-T31) the record
    rests on nothing, and the status is derived again from the tree — the shape of
    :func:`stale_is_void`. A withdrawn ``disputed`` record is absent already, so this covers the
    claim. An upheld dispute ends in D-8's revision, as before; no record is written to lift
    one, and no date is compared."""
    if node.override is None or node.override.status != "disputed":
        return False
    return node.dispute_withdrawn


#: How a ``disputed`` record's ``reference`` names a claim: ``defects/<file>`` of its own node, or
#: the claim's path from the graph root.
CLAIM_REF_RE = re.compile(
    r"^(?:targets/(?P<target>[^/]+)/nodes/(?P<node>[^/]+)/)?defects/(?P<name>[^/]+\.ya?ml)$"
)


def dispute_withdrawn(nodes_dir: Path, node_id: str, override: StatusRecord | None) -> bool:
    """Whether ``override`` is a ``disputed`` record whose ``reference`` names a defect claim a
    merged withdrawal names (F08-T32). A reference that names no claim on this target — a free
    dispute id, another target's path — is never withdrawn, so the record stands."""
    if override is None or override.status != "disputed":
        return False
    m = CLAIM_REF_RE.match(str(override.doc.get("reference") or ""))
    if m is None:
        return False
    if m.group("target") is not None and m.group("target") != nodes_dir.parent.name:
        return False
    holder = m.group("node") or node_id
    return f"{records.DEFECTS_DIR}/{m.group('name')}" in records.withdrawn(nodes_dir / holder)


def _git(graph_root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(graph_root), *args],
        capture_output=True,
        text=True,
        check=False,
        env=config.child_environment(drop=config.GIT_REPO_VARIABLES),
    )


def stale_lifted(
    graph_root: Path,
    record: Path,
    node_id: str,
    statement_hash: str,
    attestations: list[tuple[str, dict[str, Any]]],
) -> bool:
    """Whether a passing attestation for this node's statement comes from a run that included
    the commit that marked it stale: its ``graph_commit`` descends from the commit that added
    ``record``. Commit ancestry, never dates — a status record's date is whatever its author
    typed, and an attestation carries none. With no history to ask (not a git tree, the record
    uncommitted, a commit this clone has never seen) the answer is no: the mark stays."""
    try:
        rel = record.relative_to(graph_root).as_posix()
    except ValueError:
        return False
    added = _git(graph_root, "log", "--diff-filter=A", "--format=%H", "-1", "--", rel)
    marked = added.stdout.strip() if added.returncode == 0 else ""
    if not marked:
        return False
    for _name, doc in attestations:
        if (
            doc.get("node_id") == node_id
            and doc.get("statement_hash") == statement_hash
            and doc.get("verdict") == "pass"
            and doc.get("graph_commit")
        ):
            ran_at = str(doc["graph_commit"])
            if _git(graph_root, "merge-base", "--is-ancestor", marked, ran_at).returncode == 0:
                return True
    return False


def blocked_because(node: NodeFacts, status_of: Callable[[str], str]) -> tuple[bool, str | None]:
    """Whether ``node`` is blocked, and the mechanical reason where there is one (R6, R8).

    Two things block a node that has no artifact of its own: a dependency that is not proved, and
    a witness slot nobody has filled. Only some of those have a *nameable* cause — a dep that is
    merely unproved is the ordinary case and says nothing worth publishing, while a dep that has
    been refuted is a dead end a curator has to look at (D-12, D-14).

    A node's own holes are not dependencies it waits on (D-12 v3.19, F07-R22): a decomposition
    that merged on it left them on the record as lemmas it may draw on once they are proved,
    and the node stays open — provable directly, open to another decomposition — until one of
    the three closing artifacts settles it. A refuted hole is a dead route, not a dead node.

    A lemma (D-12 v3.38, F08-T41) has the same standing and needs no clause here: it is never
    in ``deps`` — ``NodeFacts.lemmas`` is its own record — so an unproved or refuted lemma is
    set aside by construction, exactly as a hole is set aside by name. A node that is both a
    declared dep and a lemma blocks as a dep (D-3).
    """
    unproved = [dep for dep in node.deps if dep not in node.holes and status_of(dep) != "proved"]
    if unproved:
        refuted = any(status_of(dep) == "refuted" for dep in unproved)
        return True, CAUSE_DEP_REFUTED if refuted else None
    if node.witness_stub and node.origin in HOLE_ORIGINS:
        return True, CAUSE_WITNESS_MISSING
    return False, None


def awaiting_witness(node: NodeFacts, status_of: Callable[[str], str]) -> bool:
    """D-29, R6: a hole blocked *only* by its unfilled witness slot — the witness is the work.

    The decisions document says holes enter the frontier as children with no human promotion
    step, and D-25 publishes ``origin: skeleton-hole`` as a frontier field to filter on. Such a
    node is ``blocked``, so membership cannot key off status alone; it keys off the reason. A
    node waiting on a dependency nobody has proved is *not* this: nothing about it can be worked
    yet, so it stays off the frontier. That is the distinction :func:`blocked_because` already
    draws, and this reuses it rather than deriving it a second time (found live 2026-09-16, when
    the first hole on an open Erdős target took its target off the frontier entirely).
    """
    blocked, cause = blocked_because(node, status_of)
    return blocked and cause == CAUSE_WITNESS_MISSING


def derive_causes(nodes: dict[str, NodeFacts], statuses: dict[str, str]) -> dict[str, str | None]:
    """R8, R6: the machine-readable reason a blocked node is blocked, or ``None``.

    ``dep-refuted`` is the one the curator has to see: a node under a refuted one can never be
    proved as it stands, and nothing else in the products would say so.
    """
    return {
        node_id: cause_of(nodes[node_id], statuses[node_id], lambda n: statuses.get(n, "ready"))
        for node_id in sorted(nodes)
    }


def cause_of(node: NodeFacts, status: str, status_of: Callable[[str], str]) -> str | None:
    """One node's cause, as :func:`derive_causes` publishes it in ``graph.json`` and the frontier
    entry repeats it (F03-T16): the mechanical reason a ``blocked`` node is blocked, else
    ``None``."""
    _, cause = blocked_because(node, status_of)
    return cause if status == "blocked" else None


def find_root(nodes: dict[str, NodeFacts], declaration: StatusRecord | None) -> str:
    """Q5: the declared root, else the unique node nothing depends on.

    A revision (F08-R9, D-8) leaves two sinks until the dependents are re-derived: the
    superseded node and the node that supersedes it. Neither is a new root — a superseded node
    is never the root, and a revision of an interior node is a sink only because its dependents
    still name the old id — so both are set aside before the sink is required to be unique. A
    revision of the root itself is then the one sink left. A declared root is followed the same
    way, to the node it has become (F11-Q29).
    """
    if declaration is not None and declaration.doc.get("root"):
        root = str(declaration.doc["root"])
        if root not in nodes:
            msg = f"declared root {root!r} is not a node"
            raise GraphError(msg)
        return _current_node(nodes, root)
    depended_on = {dep for n in nodes.values() for dep in n.deps}
    sinks = sorted(n for n in nodes if n not in depended_on)
    superseded = {n for n in sinks if is_superseded(nodes[n])}
    if len(sinks) > 1 and superseded:
        sinks = [n for n in sinks if n not in superseded]
    # A revision is set aside only when the node it revises is depended on: that revision is a
    # sink only because its dependents still name the old id. A revision of the root is the root's
    # successor and stays a candidate, so a variant beside it is ambiguity, never the root (C7).
    interior_revisions = {n for n in sinks if nodes[n].supersedes in depended_on}
    if len(sinks) > 1 and interior_revisions:
        sinks = [n for n in sinks if n not in interior_revisions]
    if len(sinks) != 1:
        msg = (
            f"root is ambiguous: {len(sinks)} nodes have no dependents ({', '.join(sinks)}); "
            f"declare one as `root:` in a targets/<id>/status/ record "
            f"({records.TARGET_STATUS_SCHEMAS[-1]})"
        )
        raise GraphError(msg)
    return sinks[0]


def _supersedes_of(node_dir: Path) -> str | None:
    try:
        meta = schemas.load_yaml(node_dir / "META.yaml")
    except (OSError, schemas.SchemaError):
        return None
    named = meta.get("supersedes") if isinstance(meta, dict) else None
    return str(named) if named else None


def current_id(nodes_dir: Path, node_id: str) -> str:
    """F08-T10 (D-8 v3.18): the node ``node_id`` has become — the end of its revision chain, read
    from the tree. A ``superseded`` status record's ``reference`` names the successor (``revise``
    and ``consolidate`` both write it), and the chain is followed while each step is sound:
    the successor is a node of this target, the chain does not loop, and a successor that says
    what it supersedes (a D-8 revision's ``META.yaml``) says *this* node. A consolidation's
    survivor says nothing and is followed as before. An unsound step is not followed and is
    logged by name; the walk stops at the last node soundly reached, because one bad record
    must never decide whether a target has products (2026-09-17)."""

    def successor_of(current: str) -> str | None:
        here = nodes_dir / current
        record = records.load_node_status(here) if here.is_dir() else None
        if record is None or record.status != "superseded":
            return None
        return str(record.doc.get("reference") or "") or None

    return follow_revisions(
        node_id,
        successor_of=successor_of,
        is_node=lambda n: (nodes_dir / n).is_dir(),
        supersedes_of=lambda n: _supersedes_of(nodes_dir / n),
    )


def follow_revisions(
    node_id: str,
    *,
    successor_of: Callable[[str], str | None],
    is_node: Callable[[str], bool],
    supersedes_of: Callable[[str], str | None],
) -> str:
    """:func:`current_id`'s walk over three facts about a node — the successor its latest
    ``superseded`` record names, whether a name is a node of the target, and what a node's own
    record says it supersedes — so a reader that is not a directory (the bundle's host reader,
    F08-T22) follows the same chain by the same soundness rules."""
    chain = [node_id]
    while True:
        successor = successor_of(chain[-1])
        if not successor:
            return chain[-1]
        if not is_node(successor):
            problem = "which is not a node of this target"
        elif successor in chain:
            problem = "which loops"
        else:
            named = supersedes_of(successor)
            problem = (
                f"whose own record says it supersedes {named}"
                if named is not None and named != chain[-1]
                else ""
            )
        if problem:
            log.warning(
                "%s: its superseded record names %s, %s; the revision is not followed",
                chain[-1],
                successor,
                problem,
            )
            return chain[-1]
        chain.append(successor)


def effective_deps(nodes_dir: Path, declared: object) -> tuple[str, ...]:
    """The deps a node has *now*: each recorded dep read through its revision chain, in the
    record's order, a dep two records reach once kept once. ``declared`` is ``META.yaml``'s
    ``deps`` as loaded, so anything but a list is no deps."""
    out: list[str] = []
    for dep in declared if isinstance(declared, (list, tuple)) else ():
        current = current_id(nodes_dir, str(dep))
        if current not in out:
            out.append(current)
    return tuple(out)


def effective_lemmas(nodes_dir: Path, recorded: object) -> tuple[Lemma, ...]:
    """D-12 v3.38: ``META.yaml``'s ``lemmas`` as the node has them *now* — each node read through
    its revision chain as ``effective_deps`` reads a dep, in the record's order, a node two
    entries reach kept once. Anything but a list of ``{hole, node}`` is no lemmas."""
    out: list[Lemma] = []
    for entry in recorded if isinstance(recorded, (list, tuple)) else ():
        if not isinstance(entry, dict) or not entry.get("node"):
            continue
        current = current_id(nodes_dir, str(entry["node"]))
        if all(known.node != current for known in out):
            out.append(Lemma(hole=str(entry.get("hole") or ""), node=current))
    return tuple(out)


def effective_restated(nodes_dir: Path, recorded: object) -> tuple[Restated, ...]:
    """F07-T78 (R22): ``META.yaml``'s ``restated`` with each node read through its revision chain,
    in the record's order. Anything but a list of ``{partial, hole, node}`` is none."""
    out: list[Restated] = []
    for entry in recorded if isinstance(recorded, (list, tuple)) else ():
        if not isinstance(entry, dict) or not all(
            entry.get(k) for k in ("partial", "hole", "node")
        ):
            continue
        out.append(
            Restated(
                partial=str(entry["partial"]),
                hole=str(entry["hole"]),
                node=current_id(nodes_dir, str(entry["node"])),
            )
        )
    return tuple(out)


def proved_lemmas(nodes_dir: Path, recorded: object) -> tuple[str, ...]:
    """F08-T41 (D-12 v3.38): the lemmas of a ``META.yaml`` that have a merged ``Proof.lean`` —
    the ones with a hole's standing *as a proved hole*: staged and imported before the node
    (``steps.stage``) and read by step 8 as declared. The predicate is the one staging applies
    to a hole (the artifact file is in the tree); an unproved lemma is left out everywhere and
    refuses nothing. Each node is read through its revision chain (``effective_lemmas``)."""
    return tuple(
        lm.node for lm in effective_lemmas(nodes_dir, recorded) if has_proof(nodes_dir, lm.node)
    )


def is_superseded(node: NodeFacts) -> bool:
    """D-8: a status record has replaced this node with the one its ``reference`` names. Never
    the root (``find_root``), never work (``products.in_frontier``, F03-R13)."""
    return node.override is not None and node.override.status == "superseded"


def _current_node(nodes: dict[str, NodeFacts], declared: str) -> str:
    """F11-Q29: the node a declared root has become.

    A declaration names the root as it was when written. A revision (D-8) or a consolidation
    (D-29) supersedes that node with a status record whose ``reference`` names the successor,
    and rewrites no target record — so the declaration is followed to the end of that chain.
    A successor that is not a node, or a chain that loops, is refused by name: publishing a
    superseded node as the root would be a silent wrong answer (C7).
    """
    chain = [declared]
    override = nodes[declared].override
    while override is not None and override.status == "superseded":
        successor = override.doc.get("reference")
        if not successor or str(successor) not in nodes:
            msg = (
                f"declared root {declared!r} is superseded and its successor {successor!r} is "
                "not a node; declare the root again in targets/<id>/status/"
            )
            raise GraphError(msg)
        if str(successor) in chain:
            path = " -> ".join([*chain, str(successor)])
            msg = f"declared root {declared!r} is superseded in a loop: {path}"
            raise GraphError(msg)
        chain.append(str(successor))
        override = nodes[chain[-1]].override
    return chain[-1]


#: F03-T24: the targets one ``products.generate`` has loaded, by resolved graph root and id;
#: ``None`` outside a render. A render writes nothing while it runs, so the target loaded first
#: is the target; outside one, every call reads the files again, as it always has.
_RENDER_MEMO: dict[tuple[Path, str], TargetGraph] | None = None


@contextmanager
def one_load_per_target() -> Iterator[None]:
    """F03-T24: within the block each target is loaded once (``qa.root_node`` and the fidelity
    grades asked for the same target nine times a render, 8,488 loads for 945 targets). Nested
    blocks share the outer memo; the memo is dropped when the outermost block ends."""
    global _RENDER_MEMO  # noqa: PLW0603 — the one switch, scoped by this block
    outer = _RENDER_MEMO
    if outer is None:
        _RENDER_MEMO = {}
    try:
        yield
    finally:
        if outer is None:
            _RENDER_MEMO = None


def load_target(graph_root: Path, target_id: str) -> TargetGraph:
    """Everything the products need about one target, statuses derived. Within
    ``one_load_per_target`` (a render) a target already loaded is returned as it was."""
    memo = _RENDER_MEMO
    if memo is None:
        return _load_target(graph_root, target_id)
    key = (graph_root.resolve(), target_id)
    if key not in memo:
        memo[key] = _load_target(graph_root, target_id)
    return memo[key]


def root_of(graph_root: Path, target_id: str) -> str:
    """The target's root, as ``load_target`` finds it and without deriving a status (F28-T14).

    Whether a root closed by the sweep reads settled asks what vouches for its statement, and
    every record that can (a certificate, catalog evidence) is pinned to the root: asking
    ``load_target`` for the root there asked it from inside itself, without end."""
    memo = _RENDER_MEMO
    loaded = memo.get((graph_root.resolve(), target_id)) if memo is not None else None
    if loaded is not None:
        return loaded.root
    return _load_nodes_and_root(graph_root, target_id)[2]


def _load_nodes_and_root(
    graph_root: Path, target_id: str
) -> tuple[dict[str, NodeFacts], records.StatusRecord | None, str]:
    """The target's nodes as the tree gives them, its status declaration, and its root."""
    nodes = load_nodes(graph_root, target_id, load_attestations(graph_root))
    if not nodes:
        msg = f"target {target_id!r} has no nodes"
        raise GraphError(msg)
    declaration = records.load_target_status(graph_root / "targets" / target_id)
    check_dag(nodes)  # a cycle is reported as one before the root is looked for
    return nodes, declaration, find_root(nodes, declaration)


def _load_target(graph_root: Path, target_id: str) -> TargetGraph:
    target_dir = graph_root / "targets" / target_id
    spec = schemas.load_json(layout.gate_spec_path(graph_root, target_id), "gate-spec/v1")
    nodes, declaration, root = _load_nodes_and_root(graph_root, target_id)
    # F28-T8: a root proved through a route also needs its statement vouched, by step 9's own rules;
    # asked only when the root carries a closure record, since only then can it matter.
    vouched = False
    if nodes[root].closure is not None:
        from opn_gate import modes  # noqa: PLC0415 — modes imports this module

        vouched = modes.root_vouched(target_dir) is not None
    statuses = derive_statuses(nodes, root=root, root_vouched=vouched)
    # F31-R2 (D-14 v3.47): what is shelved, derived once from the records and the routes, after
    # the statuses (which never read it) and before anything publishes the node.
    from opn_gate import shelving  # noqa: PLC0415 — shelving reads this module's facts

    derived = shelving.derive(nodes, root=root, used=shelving.used_nodes(nodes))
    nodes = {n: replace(node, shelved=derived[n]) for n, node in nodes.items()}
    return TargetGraph(
        target_id=target_id,
        path=target_dir,
        spec=spec,
        nodes=nodes,
        statuses=statuses,
        root=root,
        declaration=declaration,
    )


# --- ready_since and META status --------------------------------------------------------------


def ready_since_map(
    previous: Mapping[str, str | None], statuses: Mapping[str, str], commit_time: str
) -> dict[str, str | None]:
    """R8: keep the old timestamp for a node still ready; stamp a newly ready node with the
    merge commit's committer time; anything else carries no timestamp."""
    out: dict[str, str | None] = {}
    for node_id, status in statuses.items():
        if status != "ready":
            out[node_id] = None
            continue
        kept = previous.get(node_id)
        out[node_id] = kept if kept else commit_time
    return out


def previous_ready_since(frontier_doc: dict[str, Any] | None) -> dict[str, str | None]:
    if not frontier_doc:
        return {}
    return {
        str(e["node_id"]): e.get("ready_since")
        for e in frontier_doc.get("entries") or []
        if isinstance(e, dict) and "node_id" in e
    }


def commit_timestamp(graph_root: Path, commit: str) -> str:
    """The committer time of ``commit`` as the products' UTC timestamp (Q2: git, not the clock)."""
    proc = subprocess.run(
        ["git", "-C", str(graph_root), "log", "-1", "--format=%cI", commit],
        capture_output=True,
        text=True,
        check=True,
    )
    when = datetime.fromisoformat(proc.stdout.strip())
    return when.astimezone(UTC).strftime(TIMESTAMP_FORMAT)


def write_meta_status(node_dir: Path, status: str) -> bool:
    """R2, Q1: rewrite only the ``status:`` line of META.yaml; True when it changed."""
    if status not in ALL_STATUSES:
        msg = f"not a node status: {status!r}"
        raise ValueError(msg)
    path = node_dir / "META.yaml"
    text = path.read_text(encoding="utf-8")
    m = _META_STATUS_RE.search(text)
    if not m:
        msg = f"{path} has no status line to update"
        raise GraphError(msg)
    replacement = f"status: {status}"
    if m.group(0) == replacement:
        return False
    path.write_text(text[: m.start()] + replacement + text[m.end() :], encoding="utf-8")
    return True
