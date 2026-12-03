"""The per-node context bundle, ``nodes/<id>/CONTEXT.json`` (F10-T2; R3, R4; D-27, D-28, D-31).

One document an agent reads by clone or by tool: the statement and its hash, the declared
dependencies with their signatures, the witness, the derived status, the gate-spec reference,
the claim snapshot, the attempt log as typed records with every free-text field demarcated and
``detail`` capped, annex hashes with sizes, and whether an explainer exists. It is a rendering
of the node's own files plus the facts the products already derive — nothing evidentiary lives
here (F10-Q2) — so it is regenerated on every merge and byte-identical for one tree.

``build`` reads through a ``Reader`` rather than a directory so the same generator serves two
callers: the post-merge job over the checkout (``DiskReader``) and the api over the host, which
derives the identical document for a graph that has none committed yet (F10-Q7).
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import yaml

from opn_gate import demarcate, layout, literature, paths, schemas
from opn_gate import graph as graphmod
from opn_gate import records as recordsmod
from opn_gate.diagnostic import Diagnostic
from opn_gate.graph import GraphError

log = logging.getLogger(__name__)

#: The version the bundle is written at. F08-T22 (D-12 v3.23): ``context/v2`` adds
#: ``circular_below``; v1 is unchanged (D-34) and a graph rendered before the re-pin still
#: carries it, which is why a reader accepts every version in ``ACCEPTED``.
#: F08-T36 (D-16 v3.28): ``context/v3`` adds ``defect_claims``, the list ``graph.json`` carries.
#: F22-T13: ``context/v4`` gives each ``deps[]`` entry the dep's ``cause`` (testers 2026-10-06).
#: F10-T19 (D-12 v3.35, D-25 v3.35): ``context/v5`` carries ``circular``, ``literature`` and
#: ``literature_proposed`` as ``graph/v6`` does, beside v4's ``circular_below``.
#: F10-T49 (D-12 v3.38): ``context/v6`` carries ``lemmas`` beside ``deps`` — each with the hole
#: name, the signature the proof may use once the node is proved, its status and cause.
#: F08-T42 (D-12 v3.43): ``context/v8`` drops ``circular`` and ``circular_below``.
#: F10-T50 (D-25 v3.45): ``context/v9`` inlines each literature record's summary and references
#: and carries ``disputes``; v8 (F08-T42): no circularity; v7 (F26-R17): the review for the root.
#: F35-T8 (D-28, D-37 v3.53; F35-R12): ``context/v12`` adds two optional keys, absent on a target
#: that has neither: ``grouping`` (the shown one) and ``imports``; v11 (F31-T1): shelved.
SCHEMA = "context/v13"
ACCEPTED: tuple[str, ...] = (
    "context/v1",
    "context/v2",
    "context/v3",
    "context/v4",
    "context/v5",
    "context/v6",
    "context/v7",
    "context/v8",
    "context/v9",
    "context/v10",
    "context/v11",
    "context/v12",
    "context/v13",
)
FILE = layout.CONTEXT_FILE
CLAIMS_FILE = "claims.json"
CLAIMS_SCHEMA = "claims/v1"
DETAIL_MAX_CHARS = 500  # R3: no detail longer than this reaches a bundle
DETAIL_FIELD = "detail"
RECORD_LIMIT = 50  # §6: the newest records
MAX_BYTES = 256 * 1024  # §6
#: F10-T50 (D-25 v3.45): the caps ``context/v9`` puts on an inlined literature record, the same
#: as ``literature/v2``'s own, so a record the host serves can never make a bundle invalid; two
#: records at the caps are about 56 KB, far inside ``MAX_BYTES``.
SUMMARY_MAX_CHARS = 2000
REFERENCES_MAX = 20
TITLE_MAX_CHARS = 300
#: What the bundle says of a record it cannot read (missing, not UTF-8, not YAML, not a
#: literature record): the fact stays as the products published it.
UNREADABLE_SUMMARY = "(the literature record could not be read)"
UNREADABLE_REFERENCE: dict[str, Any] = {"title": "(unreadable record)", "url": None, "note": None}
#: F35-T8 (R12): how many groups of the shown grouping a bundle lists; the rest are counted in
#: ``groups_total`` and read from the record at ``path``.
GROUPS_MAX = 100
#: The product the shown grouping is read from, and the versions of it a bundle understands.
GROUPINGS_PRODUCT = "groupings.json"
GROUPINGS_PRODUCT_SCHEMAS: tuple[str, ...] = ("groupings/v1",)
IMPORT_SCHEMAS: tuple[str, ...] = ("import/v1",)
IMPORT_ATTESTATION_SCHEMAS: tuple[str, ...] = ("import-attestation/v1",)
IMPORT_ATTESTATION_FILE, IMPORT_DECLARATIONS_FILE = paths.IMPORT_JOB_FILES
#: What an anchor keeps in a bundle: where it points. The quoted phrase stays in the record.
ANCHOR_KEYS: tuple[str, ...] = ("document", "label", "lines", "section", "page", "proof_lines")
_IDENTIFIER_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
ELLIPSIS = "…"
KEEP_FILE = ".gitkeep"
YAML_SUFFIXES: tuple[str, ...] = (".yaml", ".yml")
LEAN_SUFFIX = ".lean"
PROSE_SUFFIX = ".md"
INVALID = "invalid"


class ContextError(GraphError):
    """The node's files do not render to a bundle; nothing is written (C7)."""


class Reader(Protocol):
    """Where the node's files come from: a checkout, or the graph's host at ``main``."""

    def read(self, path: str) -> bytes | None:
        """The bytes at a graph-relative path, or ``None`` when there is no such file."""

    def listdir(self, path: str) -> list[str]:
        """The names of the files directly under a directory; ``[]`` when it does not exist."""


class DiskReader:
    def __init__(self, root: Path) -> None:
        self.root = root

    def read(self, path: str) -> bytes | None:
        target = self.root / path
        return target.read_bytes() if target.is_file() else None

    def listdir(self, path: str) -> list[str]:
        directory = self.root / path
        if not directory.is_dir():
            return []
        return sorted(p.name for p in directory.iterdir() if p.is_file())


@dataclass(frozen=True)
class NodeState:
    """What the products derived for a node (F03); the bundle repeats it rather than re-deriving."""

    status: str
    cause: str | None
    proof_commit: str | None
    trust_base: str | None
    #: F08-T10: the node's deps as ``graph.json`` publishes them — read through any revision
    #: (D-8 v3.18). ``None`` when the states did not come from a graph document that has them.
    deps: tuple[str, ...] | None = None
    #: F08-T22: the node's origin as ``graph.json`` publishes it.
    origin: str | None = None
    #: D-25 v3.35: the literature status ``graph/v6`` publishes (F08-T40), repeated, never
    #: re-derived here: a signed record is verified by the gate's own signer, which a host reader
    #: has no business repeating (F10-Q7). ``None`` when the document carries none or predates v6.
    literature: dict[str, Any] | None = None
    literature_proposed: dict[str, Any] | None = None
    #: F10-T49 (D-12 v3.38): the node's lemmas as ``graph/v8`` publishes them, each
    #: ``(hole, node)`` with the node read through revisions; ``None`` when the document predates
    #: v7, in which case the builder reads ``META.yaml``'s record through ``_current_id``.
    lemmas: tuple[tuple[str, str], ...] | None = None
    #: F31-T1 (D-14 v3.47): the shelving ``graph/v15`` publishes for the node, repeated, never
    #: re-derived here (F10-Q7); ``None`` when the statement is not shelved or the document
    #: predates v15.
    shelved: dict[str, Any] | None = None


def _lemma_pairs(value: Any) -> tuple[tuple[str, str], ...] | None:
    if not isinstance(value, list):
        return None
    return tuple(
        (str(x.get("hole") or ""), str(x["node"]))
        for x in value
        if isinstance(x, dict) and x.get("node")
    )


def graph_states(doc: Mapping[str, Any]) -> dict[str, NodeState]:
    """The states a ``graph.json`` document (``graph/v2`` on) records, keyed by node id."""
    return {
        str(n["node_id"]): NodeState(
            status=str(n["status"]),
            cause=_optional(n.get("cause")),
            proof_commit=_optional(n.get("proof_commit")),
            trust_base=_optional(n.get("trust_base")),
            deps=(tuple(str(d) for d in n["deps"]) if isinstance(n.get("deps"), list) else None),
            origin=_optional(n.get("origin")),
            literature=_mapping(n.get("literature")),
            literature_proposed=_mapping(n.get("literature_proposed")),
            lemmas=_lemma_pairs(n.get("lemmas")),
            shelved=_mapping(n.get("shelved")),
        )
        for n in doc.get("nodes", [])
        if isinstance(n, dict)
    }


def _mapping(value: Any) -> dict[str, Any] | None:
    return dict(value) if isinstance(value, dict) else None


def _optional(value: object) -> str | None:
    return str(value) if isinstance(value, str) and value else None


def node_path(target_id: str, node_id: str) -> str:
    return f"targets/{target_id}/nodes/{node_id}"


def context_path(target_id: str, node_id: str) -> str:
    return f"{node_path(target_id, node_id)}/{FILE}"


# --- the pieces ----------------------------------------------------------------------------------


def _text(raw: bytes, path: str) -> str:
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        msg = f"{path} is not UTF-8"
        raise ContextError(msg) from exc


def _must(reader: Reader, path: str) -> bytes:
    raw = reader.read(path)
    if raw is None:
        msg = f"{path} is missing"
        raise ContextError(msg)
    return raw


def _parsed(raw: bytes, path: str) -> object:
    try:
        return yaml.safe_load(_text(raw, path))
    except yaml.YAMLError as exc:
        msg = f"{path} is not YAML: {exc}"
        raise schemas.SchemaError(msg) from exc


def _yaml(raw: bytes, path: str, schema_id: str | None) -> dict[str, Any]:
    return schemas.validate(_parsed(raw, path), schema_id)


def _statement(reader: Reader, node_dir: str) -> dict[str, Any]:
    path = f"{node_dir}/Statement.lean"
    raw = _must(reader, path)
    parsed = layout.parse_statement(_text(raw, path))
    if isinstance(parsed, Diagnostic):
        msg = f"{path}: {parsed.message}"
        raise ContextError(msg)
    return {"decl": parsed.decl_name, "hash": schemas.content_hash(raw), "text": parsed.text}


def _witness(reader: Reader, node_dir: str) -> dict[str, Any]:
    path = f"{node_dir}/Witness.lean"
    raw = reader.read(path)
    text = _text(raw, path) if raw is not None else None
    return {"text": text, "stub": text is None or layout.mentions_sorry(text)}


def _proof(reader: Reader, node_dir: str, statement_decl: str, state: NodeState) -> dict[str, Any]:
    from opn_gate.steps import artifact  # noqa: PLC0415 — steps.base would otherwise cycle

    path = f"{node_dir}/Proof.lean"
    raw = reader.read(path)
    kind: str | None = None
    if raw is not None:
        declared = layout.parse_declaration(_text(raw, path), "Proof.lean")
        if not isinstance(declared, Diagnostic):
            kind = artifact.kind_of(statement_decl, declared)
    resolved = state.status in graphmod.RESOLVED_STATUSES and raw is not None
    return {
        "present": raw is not None,
        "artifact": kind,
        "commit": state.proof_commit if resolved else None,
        "trust_base": state.trust_base if resolved else None,
    }


def _deps(
    reader: Reader,
    target_id: str,
    meta: Mapping[str, Any],
    states: Mapping[str, NodeState],
    effective: tuple[str, ...] | None = None,
) -> list[dict[str, Any]]:
    """The deps a prover builds against. F08-T10: ``effective`` is the node's deps as the graph
    product has them, read through any revision; ``meta`` keeps the record as it was written."""
    out = []
    raw_deps = meta.get("deps")
    recorded = [str(d) for d in raw_deps] if isinstance(raw_deps, list) else []
    for dep in recorded if effective is None else list(effective):
        path = f"{node_path(target_id, dep)}/Statement.lean"
        raw = _must(reader, path)
        if dep not in states:
            msg = f"dep {dep!r} has no derived status; the graph products do not know it"
            raise ContextError(msg)
        out.append(
            {
                "node_id": dep,
                "status": states[dep].status,
                # F22-T13: the reason beside the status, as graph.json records it; never
                # re-derived here.
                "cause": states[dep].cause,
                "statement_hash": schemas.content_hash(raw),
                "signature": _text(raw, path),
                # F31-R3 (D-14 v3.47): whether the dependency is shelved, as its row says.
                "shelved": states[dep].shelved,
            }
        )
    return out


def _lemmas(
    reader: Reader,
    target_id: str,
    meta: Mapping[str, Any],
    states: Mapping[str, NodeState],
    effective: tuple[tuple[str, str], ...] | None,
) -> list[dict[str, Any]]:
    """F10-T49 (D-12 v3.38): the lemmas a prover may draw on once proved — ``_deps``'s shape plus
    the hole's name. ``effective`` is what ``graph/v8`` published; given rows from before v7 the
    record (``META.yaml``'s ``lemmas``, ``meta/v6``) is read through revisions here, as
    ``graph.effective_lemmas`` reads it, a node two entries reach kept once."""
    pairs: list[tuple[str, str]]
    if effective is not None:
        pairs = list(effective)
    else:
        pairs = []
        for entry in meta.get("lemmas") or []:
            if not isinstance(entry, dict) or not entry.get("node"):
                continue
            current = _current_id(reader, target_id, states, str(entry["node"]))
            if all(known != current for _, known in pairs):
                pairs.append((str(entry.get("hole") or ""), current))
    out = []
    for hole, node in pairs:
        if node not in states:
            msg = f"lemma {node!r} has no derived status; the graph products do not know it"
            raise ContextError(msg)
        path = f"{node_path(target_id, node)}/Statement.lean"
        raw = _must(reader, path)
        out.append(
            {
                "node_id": node,
                "hole": hole,
                "status": states[node].status,
                "cause": states[node].cause,
                "statement_hash": schemas.content_hash(raw),
                "signature": _text(raw, path),
            }
        )
    return out


def _meta(reader: Reader, node_dir: str, meta: Mapping[str, Any], meta_path: str) -> dict[str, Any]:
    origin = str(meta.get("origin", "authored"))
    relation_raw = reader.read(f"{node_dir}/Relation.lean")
    relation_text = _text(relation_raw, "Relation.lean") if relation_raw is not None else None
    wrapped = demarcate.record(dict(meta), meta_path)
    acknowledged = wrapped.get("acknowledged_hazards")
    return {
        "origin": origin,
        "tutorial": bool(meta.get("tutorial", False)),
        "relation": graphmod.relation_label(relation_text, origin),
        "provenance": dict(meta.get("provenance") or {}),
        "supersedes": _optional(meta.get("supersedes")),
        "acknowledged_hazards": list(acknowledged) if isinstance(acknowledged, list) else [],
    }


def _gate_spec(reader: Reader, target_id: str) -> dict[str, Any]:
    path = f"targets/{target_id}/gate-spec.json"
    raw = _must(reader, path)
    try:
        spec = schemas.validate(__import__("json").loads(raw), "gate-spec/v1")
    except (ValueError, schemas.SchemaError) as exc:
        msg = f"{path} does not validate: {exc}"
        raise ContextError(msg) from exc
    return {
        "path": path,
        "hash": schemas.content_hash(raw),
        "network_commit": spec["network_commit"],
        "lean_toolchain": spec["lean_toolchain"],
        "mathlib_sha": spec["mathlib_sha"],
    }


def _claims(reader: Reader, node_id: str) -> dict[str, Any]:
    """The committed snapshot's entry for the node; empty when there is none or it is defective
    (operational, never evidentiary — the same rule the frontier applies, F05-R10)."""
    empty: dict[str, Any] = {"active": [], "history_count": 0}
    raw = reader.read(CLAIMS_FILE)
    if raw is None:
        return empty
    try:
        doc = schemas.validate(__import__("json").loads(raw), CLAIMS_SCHEMA)
    except (ValueError, schemas.SchemaError):
        return empty
    entry = (doc.get("nodes") or {}).get(node_id)
    if not isinstance(entry, dict):
        return empty
    return {
        "active": [dict(c) for c in entry.get("active", []) if isinstance(c, dict)],
        "history_count": int(entry.get("history_count", 0)),
    }


def shorten_detail(record: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """R3: the ``detail`` field cut to the cap, the cut named. The text is wrapped later, so the
    cap applies to what an agent will read."""
    detail = record.get(DETAIL_FIELD)
    if not isinstance(detail, str) or len(detail) <= DETAIL_MAX_CHARS:
        return record, []
    out = dict(record)
    out[DETAIL_FIELD] = detail[: DETAIL_MAX_CHARS - len(ELLIPSIS)] + ELLIPSIS
    return out, [DETAIL_FIELD]


def _attempts(reader: Reader, node_dir: str) -> dict[str, Any]:
    directory = f"{node_dir}/attempts"
    names = [n for n in reader.listdir(directory) if n != KEEP_FILE]
    yaml_names = sorted(n for n in names if n.endswith(YAML_SUFFIXES))
    lean_names = sorted(n for n in names if n.endswith(LEAN_SUFFIX))
    refuted: set[str] = set()
    histogram: dict[str, int] = {}
    parsed: list[tuple[str, dict[str, Any] | None]] = []
    named: list[str] = []  # partials a valid record names: one attempt with it (F03-T7)
    for name in yaml_names:
        path = f"{directory}/{name}"
        raw = _must(reader, path)
        doc: dict[str, Any] | None
        try:
            doc = recordsmod.postmortem_doc(_parsed(raw, path), path)
        except schemas.SchemaError:
            histogram[INVALID] = histogram.get(INVALID, 0) + 1
            parsed.append((path, None))
            continue
        if doc.get("outcome") == "refuted-route":
            refuted.add(str(doc["route_class"]))
        failure_class = doc.get("failure_class")
        if failure_class is not None:
            histogram[str(failure_class)] = histogram.get(str(failure_class), 0) + 1
        partial = (doc.get("artifacts") or {}).get("partial_proof")
        if isinstance(partial, str):
            named.append(partial)
        parsed.append((path, doc))
    truncated = len(parsed) > RECORD_LIMIT
    kept = parsed[-RECORD_LIMIT:] if truncated else parsed  # names sort by timestamp (F07-R11)
    records: list[dict[str, Any]] = []
    for path, doc in kept:
        if doc is None:
            records.append({"path": path, "invalid": True})
            continue
        shortened, cut = shorten_detail(doc)
        entry: dict[str, Any] = {"path": path, "record": demarcate.record(shortened, path)}
        if cut:
            entry["shortened"] = cut
        records.append(entry)
    assemblies = []
    for name in lean_names:
        path = f"{directory}/{name}"
        raw = _must(reader, path)
        assemblies.append({"path": path, "hash": schemas.content_hash(raw), "bytes": len(raw)})
    return {
        "count": recordsmod.count_attempts(len(yaml_names), lean_names, named),
        "refuted_route_classes": sorted(refuted),
        "failure_class_histogram": dict(sorted(histogram.items())),
        "records": records,
        "truncated": truncated,
        "assemblies": assemblies,
    }


def _annexes(reader: Reader, node_dir: str) -> list[dict[str, Any]]:
    directory = f"{node_dir}/annex"
    out = []
    for name in sorted(reader.listdir(directory)):
        if not name.endswith(PROSE_SUFFIX):
            continue
        path = f"{directory}/{name}"
        raw = _must(reader, path)
        out.append({"path": path, "hash": schemas.content_hash(raw), "bytes": len(raw)})
    return out


def _explainer_present(reader: Reader, node_dir: str) -> bool:
    return any(n.endswith(PROSE_SUFFIX) for n in reader.listdir(f"{node_dir}/explainer"))


def withdrawn_names(reader: Reader, target_id: str, node_id: str, directory: str) -> frozenset[str]:
    """``records.withdrawn_names`` through a reader (F08-T33): the file names under
    ``<node>/<directory>/`` a merged ``withdrawal/v1`` or ``v2`` record names. The same rule — a
    withdrawal that does not validate is logged and passed over, so the record it names stands;
    no date is compared — so the bundle the service derives over the host reads a withdrawn
    record as absent exactly where the gate's products do (F10-Q7)."""
    withdrawals = f"{node_path(target_id, node_id)}/{recordsmod.WITHDRAWALS_DIR}"
    prefix = f"{directory}/"
    named: set[str] = set()
    for name in sorted(reader.listdir(withdrawals)):
        if not name.endswith(YAML_SUFFIXES):
            continue
        path = f"{withdrawals}/{name}"
        raw = reader.read(path)
        if raw is None:
            continue
        try:
            doc = _yaml(raw, path, None)  # against the version it declares (D-34; F20-R7)
            if doc.get("schema") not in recordsmod.WITHDRAWAL_SCHEMAS:
                msg = f"{path} declares {doc.get('schema')!r}, not a withdrawal"
                raise schemas.SchemaError(msg)
        except (schemas.SchemaError, ContextError) as exc:
            log.warning("%s: a withdrawal that does not validate is passed over: %s", path, exc)
            continue
        withdraws = str(doc["withdraws"])
        if withdraws.startswith(prefix):
            named.add(withdraws[len(prefix) :])
    return frozenset(named)


def defect_claims(
    reader: Reader, target_id: str, node_id: str, *, status: str
) -> list[dict[str, Any]]:
    """F08-T36 (D-16 v3.28): every defect claim filed against the node, oldest first, as
    ``{file, class, state, accepted}`` — ``graph.json``'s row and ``CONTEXT.json`` carry this one
    list, built through a reader so the service derives the same bytes over the host (F10-Q7).

    ``state`` is ``withdrawn`` when a merged withdrawal names the claim (F08-T31), else
    ``standing``: every claim is shown, withdrawn ones too. ``accepted`` is true for the claim
    the node's standing ``disputed`` record names (D-18 v3.28, F08-T35); ``status`` is the node's
    derived status, so a record that F08-T32 has voided accepts nothing. A file that does not
    validate is logged and passed over, as ``records.defect_claims`` passes it over: the gate
    refused it at merge, and one bad file must never decide whether the graph has products."""
    directory = f"{node_path(target_id, node_id)}/{recordsmod.DEFECTS_DIR}"
    names = [n for n in sorted(reader.listdir(directory)) if n.endswith(YAML_SUFFIXES)]
    if not names:
        return []
    accepted_schemas = paths.SCHEMAS_FOR_ROLE["defect-claim"]
    gone = withdrawn_names(reader, target_id, node_id, recordsmod.DEFECTS_DIR)
    accepted = _accepted_claim(reader, target_id, node_id) if status == "disputed" else None
    out: list[dict[str, Any]] = []
    for name in names:
        path = f"{directory}/{name}"
        raw = reader.read(path)
        if raw is None:
            continue
        try:
            doc = _yaml(raw, path, None)
        except (schemas.SchemaError, ContextError) as exc:
            log.warning("%s: a defect claim that does not read is passed over: %s", path, exc)
            continue
        schema_id = str(doc.get("schema"))
        if schema_id not in accepted_schemas or schemas.violations(doc, schema_id):
            log.warning("%s: a defect claim that does not validate is passed over", path)
            continue
        rel = f"{recordsmod.DEFECTS_DIR}/{name}"
        out.append(
            {
                "file": rel,
                "class": str(doc["class"]),
                "state": "withdrawn" if name in gone else "standing",
                "accepted": rel == accepted and name not in gone,
            }
        )
    return out


def _accepted_claim(reader: Reader, target_id: str, node_id: str) -> str | None:
    """The claim the node's standing ``disputed`` record names, as ``defects/<file>``; ``None``
    when the latest standing record is not ``disputed`` or names no claim on this node."""
    record = _latest_status(reader, target_id, node_id)
    if record is None or record.status != "disputed":
        return None
    m = graphmod.CLAIM_REF_RE.match(str(record.doc.get("reference") or ""))
    if m is None:
        return None
    named = (m.group("target"), m.group("node"))
    if named not in ((None, None), (target_id, node_id)):
        return None
    return f"{recordsmod.DEFECTS_DIR}/{m.group('name')}"


def _latest_status(reader: Reader, target_id: str, node_id: str) -> recordsmod.StatusRecord | None:
    """``records.load_node_status`` through a reader: the latest status record not withdrawn."""
    status_dir = f"{node_path(target_id, node_id)}/status"
    gone = withdrawn_names(reader, target_id, node_id, "status")  # F08-T33
    docs = []
    for name in sorted(reader.listdir(status_dir)):
        if not name.endswith(YAML_SUFFIXES) or name in gone:
            continue
        path = f"{status_dir}/{name}"
        docs.append((Path(path), _yaml(_must(reader, path), path, None)))
    return recordsmod.latest_status(docs, recordsmod.NODE_STATUS_SCHEMAS)


def _current_id(
    reader: Reader, target_id: str, states: Mapping[str, NodeState], node_id: str
) -> str:
    """``graph.current_id`` through a reader (F08-T10's chain, F08-T22): the node ``node_id`` has
    become, following each ``superseded`` record's reference while the step is sound. A withdrawn
    status record is absent, as ``records.load_node_status`` reads it (F08-T31, F08-T33)."""

    def successor_of(current: str) -> str | None:
        record = _latest_status(reader, target_id, current)
        if record is None or record.status != "superseded":
            return None
        return str(record.doc.get("reference") or "") or None

    def supersedes_of(current: str) -> str | None:
        raw = reader.read(f"{node_path(target_id, current)}/META.yaml")
        if raw is None:
            return None
        try:
            meta = _yaml(raw, "META.yaml", None)
        except (schemas.SchemaError, ContextError):
            return None
        named = meta.get("supersedes")
        return str(named) if named else None

    return graphmod.follow_revisions(
        node_id,
        successor_of=successor_of,
        is_node=lambda n: n in states,
        supersedes_of=supersedes_of,
    )


# --- the document --------------------------------------------------------------------------------


def _literature_inline(
    reader: Reader, node_dir: str, lit: Mapping[str, Any] | None
) -> dict[str, Any] | None:
    """F10-T50 (D-25 v3.45): the graph's literature fact with the record's ``summary`` and
    ``references`` inlined, read from ``record`` through the reader so the gate's builder and the
    service's agree byte for byte (F10-Q7). A record that cannot be read or does not validate
    leaves the fact as the graph published it with a one-line summary saying so, never an error:
    the products already decided the status."""
    if lit is None:
        return None
    out = dict(lit)
    path = f"{node_dir}/{lit.get('record')}"
    raw = reader.read(path)
    doc: Mapping[str, Any] | None = None
    if raw is not None:
        try:
            parsed = yaml.safe_load(raw.decode("utf-8"))
        except (yaml.YAMLError, UnicodeDecodeError):
            parsed = None
        if isinstance(parsed, dict) and parsed.get("schema") in literature.SCHEMAS:
            doc = parsed
    if doc is None or not isinstance(doc.get("references"), list) or not doc.get("summary"):
        out["summary"] = UNREADABLE_SUMMARY
        out["references"] = [dict(UNREADABLE_REFERENCE)]
        return out
    out["summary"] = str(doc["summary"])[:SUMMARY_MAX_CHARS]
    out["references"] = [
        {"title": str(r.get("title"))[:TITLE_MAX_CHARS], "url": r.get("url"), "note": r.get("note")}
        for r in doc["references"][:REFERENCES_MAX]
        if isinstance(r, dict)
    ]
    return out


def build(
    reader: Reader,
    target_id: str,
    node_id: str,
    *,
    states: Mapping[str, NodeState],
    rendered_from: str | None,
) -> dict[str, Any]:
    """The validated bundle for one node, within the size budget (§6).

    Deterministic in the files and the states: no clock, no host, keys sorted by the canonical
    serialization, so two runs over one tree are byte-identical (AC3).
    """
    if node_id not in states:
        msg = f"{node_id} has no derived status; the graph products do not know it"
        raise ContextError(msg)
    state = states[node_id]
    node_dir = node_path(target_id, node_id)
    meta_path = f"{node_dir}/META.yaml"
    try:
        meta = _yaml(_must(reader, meta_path), meta_path, None)
    except schemas.SchemaError as exc:
        msg = f"{meta_path} does not validate: {exc}"
        raise ContextError(msg) from exc
    if meta.get("schema") not in layout.META_SCHEMAS:
        msg = f"{meta_path}: schema {meta.get('schema')!r} is not accepted"
        raise ContextError(msg)
    statement = _statement(reader, node_dir)
    doc: dict[str, Any] = {
        "schema": SCHEMA,
        "node_id": node_id,
        "target_id": target_id,
        "rendered_from": rendered_from,
        "status": state.status,
        "cause": state.cause,
        "statement": statement,
        "witness": _witness(reader, node_dir),
        "proof": _proof(reader, node_dir, statement["decl"], state),
        "deps": _deps(reader, target_id, meta, states, states[node_id].deps),
        "meta": _meta(reader, node_dir, meta, meta_path),
        "gate_spec": _gate_spec(reader, target_id),
        "claims": _claims(reader, node_id),
        "attempts": _attempts(reader, node_dir),
        "annexes": _annexes(reader, node_dir),
        "explainer_present": _explainer_present(reader, node_dir),
        "untrusted_note": demarcate.UNTRUSTED_NOTE,
        "defect_claims": defect_claims(reader, target_id, node_id, status=state.status),
        # F10-T19 (D-25 v3.35): graph/v6's literature status, repeated.
        # F10-T50 (D-25 v3.45): with the record's summary and references inlined, read through
        # the same reader on both builders (F10-Q7).
        "literature": _literature_inline(reader, node_dir, state.literature),
        "literature_proposed": _literature_inline(reader, node_dir, state.literature_proposed),
        # F10-T49 (D-12 v3.38): graph/v8's lemmas, each with the signature a proof may use.
        "lemmas": _lemmas(reader, target_id, meta, states, state.lemmas),
        # F26-R17 (D-9 v3.39): the target's review for its root — the state, the words, the
        # questions waiting — and null on any other node.
        "review": _review(reader, target_id, node_id, states),
        # F31-R3 (D-14 v3.47): the shelving reaching the node, as graph/v15's row says.
        "shelved": state.shelved,
    }
    # F35-R12 (D-28, D-37 v3.53): the shown grouping and the imports, only where the target
    # has them, so every other bundle is the one it was but for the schema string.
    product = _groupings_product(reader, target_id)
    grouping = _grouping(reader, target_id, product)
    if grouping is not None:
        doc["grouping"] = grouping
    imported = _imports(reader, target_id, meta, product)
    if imported:
        doc["imports"] = imported
    fit(doc)
    return schemas.validate(doc, SCHEMA)


# --- F35-R12: the shown grouping and the imports -------------------------------------------------


class Overlay:
    """A ``Reader`` that answers ``files`` first and ``base`` for everything else. The post-merge
    render reads through one, so a bundle sees the ``groupings.json`` made in the same pass and
    not the one the last render left on disk; ``None`` says the pass made no such file."""

    def __init__(self, base: Reader, files: Mapping[str, bytes | None]) -> None:
        self.base = base
        self.files = dict(files)
        self.root = getattr(base, "root", None)  # ``_review`` reads the tree when there is one

    def read(self, path: str) -> bytes | None:
        return self.files[path] if path in self.files else self.base.read(path)

    def listdir(self, path: str) -> list[str]:
        return self.base.listdir(path)


def groupings_path(target_id: str) -> str:
    return f"targets/{target_id}/{GROUPINGS_PRODUCT}"


def render_target(  # noqa: PLR0913 — one target's bundles, described
    reader: Reader,
    target_id: str,
    node_ids: list[str],
    *,
    states: Mapping[str, NodeState],
    rendered_from: str | None,
    groupings_product: bytes | None,
) -> dict[Path, bytes]:
    """Every node's bundle for one target, keyed by its path, as the post-merge render adds
    them. ``groupings_product`` is the ``groupings.json`` made in the same pass (``None``:
    the target has no grouping now); the bundles read it through an ``Overlay``, never the
    copy the last render left in the tree (F35-R12)."""
    fresh = Overlay(reader, {groupings_path(target_id): groupings_product})
    return {
        Path(context_path(target_id, node_id)): render(
            fresh, target_id, node_id, states=states, rendered_from=rendered_from
        )
        for node_id in node_ids
    }


def _declared(raw: bytes | None, path: str, accepted: tuple[str, ...], *, as_json: bool) -> Any:
    """The document at ``path`` when it validates against the version it declares, within
    ``accepted``; ``None`` when it is absent or does not, logged and never raised: one bad file
    must not decide whether a node has a bundle (2026-09-17)."""
    if raw is None:
        return None
    try:
        doc = json.loads(raw) if as_json else yaml.safe_load(raw.decode("utf-8"))
    except (ValueError, yaml.YAMLError) as exc:  # UnicodeDecodeError is a ValueError
        log.warning("%s is not read into the bundle: %s", path, type(exc).__name__)
        return None
    declared = doc.get("schema") if isinstance(doc, dict) else None
    if declared not in accepted or schemas.violations(doc, str(declared)):
        log.warning("%s is not read into the bundle: not a valid %s", path, " or ".join(accepted))
        return None
    return doc


def _groupings_product(reader: Reader, target_id: str) -> dict[str, Any] | None:
    """``targets/<id>/groupings.json`` as the products published it (F35-R10). Which grouping is
    shown needs the gate's signer and the order of merges, so the bundle repeats the product's
    answer and never derives one (F10-Q7)."""
    path = groupings_path(target_id)
    doc = _declared(reader.read(path), path, GROUPINGS_PRODUCT_SCHEMAS, as_json=True)
    return doc if isinstance(doc, dict) and doc.get("target") == target_id else None


def _grouping(
    reader: Reader, target_id: str, product: Mapping[str, Any] | None
) -> dict[str, Any] | None:
    """The shown grouping for a bundle: what the product says of it, with the record's documents
    and its groups in order (the first ``GROUPS_MAX``), each without its summary, members and
    quoted phrase, which stay in the record at ``path``. ``None`` when the target has no shown
    grouping or its record does not read as the grouping it is named for."""
    from opn_gate import groupings  # noqa: PLC0415 — only a target with a grouping reads it

    shown = product.get("shown") if product is not None else None
    if product is None or shown is None:
        return None
    entry = next((e for e in product["groupings"] if e["hash"] == shown), None)
    if entry is None:
        return None
    path = f"targets/{target_id}/{entry['path']}"
    raw = reader.read(path)
    record = groupings.parse(path, raw, target_id) if raw is not None else None
    if raw is None or not isinstance(record, dict) or schemas.content_hash(raw) != shown:
        log.warning("%s: the shown grouping does not read; the bundle carries none", path)
        return None
    return {
        "hash": shown,
        "path": path,
        "title": demarcate.wrap(str(record["title"]), path),
        "author": str(record["author"]),
        "signed": bool(entry["signers"]),
        "signers": [dict(s) for s in entry["signers"]],
        "documents": [
            {
                "id": d["id"],
                "title": demarcate.wrap(str(d["title"]), path),
                "authors": list(d["authors"]),
                "url": d["url"],
                "source": d["source"],
            }
            for d in record["documents"]
        ],
        "groups": [
            {
                "id": g["id"],
                "title": demarcate.wrap(str(g["title"]), path),
                "kind": g["kind"],
                "parent": g["parent"],
                "coverage": g["coverage"],
                "anchor": None
                if g["anchor"] is None
                else {k: g["anchor"][k] for k in ANCHOR_KEYS if k in g["anchor"]},
                "members": len(g["members"]),
            }
            for g in record["groups"][:GROUPS_MAX]
        ],
        "groups_total": len(record["groups"]),
    }


def _imports(
    reader: Reader, target_id: str, meta: Mapping[str, Any], product: Mapping[str, Any] | None
) -> list[dict[str, Any]]:
    """The imported developments a bundle names (D-38 v3.53): those the node's ``META.yaml``
    declares (``imports``, meta/v8) and those the shown grouping's coverage lists, by name. A
    reader lists files, never directories, so ``imports/`` itself is not enumerated.

    Each is its record's summary, whether an attestation of the record's tree is on the graph
    (read, not verified: the gate verifies it where a proof is checked), and where the
    declaration index is. An import whose record does not read is passed over."""
    declared = meta.get("imports")
    names = {str(n) for n in declared} if isinstance(declared, list) else set()
    coverage = product.get("coverage") if product is not None else None
    if isinstance(coverage, dict):
        names |= {str(i["import"]) for i in coverage["imports"]}
    out: list[dict[str, Any]] = []
    for name in sorted(n for n in names if _IDENTIFIER_RE.match(n)):
        directory = f"targets/{target_id}/{paths.IMPORTS_DIR}/{name}"
        path = f"{directory}/{paths.IMPORT_RECORD_FILE}"
        record = _declared(reader.read(path), path, IMPORT_SCHEMAS, as_json=False)
        if record is None or record["name"] != name or record["target"] != target_id:
            continue
        files = reader.listdir(directory)
        attestation = None
        if IMPORT_ATTESTATION_FILE in files:
            where = f"{directory}/{IMPORT_ATTESTATION_FILE}"
            attestation = _declared(
                reader.read(where), where, IMPORT_ATTESTATION_SCHEMAS, as_json=True
            )
        out.append(
            {
                "name": name,
                "title": record["title"],
                "entry_theorems": list(record["entry_theorems"]),
                "formal_authors": [dict(a) for a in record["formal_authors"]],
                "informal_authors": list(record["informal_authors"]),
                "attested": attestation is not None
                and attestation["import"] == name
                and attestation["target"] == target_id
                and attestation["tree_sha256"] == record["tree_sha256"],
                "record": path,
                "declarations": f"{directory}/{IMPORT_DECLARATIONS_FILE}"
                if IMPORT_DECLARATIONS_FILE in files
                else None,
            }
        )
    return out


def fit(doc: dict[str, Any]) -> None:
    """§6: under the byte cap, dropping the oldest attempt records first and saying so. A node
    whose files alone exceed the cap cannot be bundled, and that is an error, not a silent cut."""
    attempts = doc["attempts"]
    while len(schemas.canonical_json(doc)) > MAX_BYTES and attempts["records"]:
        attempts["records"] = attempts["records"][1:]
        attempts["truncated"] = True
    if len(schemas.canonical_json(doc)) > MAX_BYTES:
        msg = f"{doc['node_id']}: the bundle exceeds {MAX_BYTES} bytes with no attempt records"
        raise ContextError(msg)


def render(
    reader: Reader,
    target_id: str,
    node_id: str,
    *,
    states: Mapping[str, NodeState],
    rendered_from: str | None,
) -> bytes:
    """The bundle as the bytes the file holds."""
    return schemas.canonical_json(
        build(reader, target_id, node_id, states=states, rendered_from=rendered_from)
    )


def _review(reader: Any, target_id: str, node_id: str, states: Any) -> dict[str, Any] | None:
    """F26-R17: ``review.for_context`` for the root node, read through the reader's tree when it
    is a path; ``None`` elsewhere. A reader that is not a filesystem (the service's host reader)
    answers ``None`` until the products carry the review (T10 lifts it from graph.json)."""
    from opn_gate import review as reviewmod  # noqa: PLC0415 — only the root's bundle

    root = getattr(states, "root", None)
    if root is not None and root != node_id:
        return None
    base = getattr(reader, "root", None) or getattr(reader, "path", None)
    if not isinstance(base, Path):
        return None
    return reviewmod.for_context(base / "targets" / target_id)
