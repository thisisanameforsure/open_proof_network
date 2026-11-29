"""Curated intake: the target record, its checks, and the two acts that make it claimable
(F11-R1, R2, R4, R5; D-6, D-10, D-33).

D-6 says a target is listed only once five artifacts exist — prior art, library coverage,
provenance, attack routes and a root witness — and that intake is *curated*: a person decides,
and the tooling refuses what is under-documented rather than deciding for them. So this module
is mostly refusals, and every one of them happens before a byte is written (C7).

Three commands live here, and they are deliberately three rather than one:

``intake new``
    Everything that makes a target exist: the record, the ``gate-spec.json`` pinning the graph's
    Mathlib (D-7), the root node and the definitions it is stated over, a ``mechanical-only``
    certificate for each of them, and a ``listed`` declaration naming the root node, which every
    later declaration carries forward (R14). Admission runs on the root and on each definition
    before any of it is kept.
``intake post``
    The D-10 posting. A target that has not been posted upstream is not claimable, and posting is
    a thing a person does in the world; the record follows it.
``intake activate``
    D-33's flip to ``active``. It refuses while the target would still not be claimable, and names
    the condition that is missing — which is the whole point of deriving claimability rather than
    declaring it.

**Claimability is derived, never written** (R4). Its three inputs each have exactly one home: the
status comes from the target's ``status/`` records (D-33), the grade from its fidelity
certificates (R3), and the posting from this record. A target with no ``target.yaml`` at all is a
pre-F11 target and keeps F03's rule (Q4, Q5), so the tutorial graph is untouched.
"""

from __future__ import annotations

import logging
import re
import shutil
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from opn_gate import fidelity, layout, records, schemas
from opn_gate.diagnostic import Diagnostic

log = logging.getLogger(__name__)

#: New records are written at v2 (F15-R13): a proposal source, the proposer, the calibration flag
#: and the upstream opt-out, each optional, so a v1 record carries over by its schema string.
SCHEMA = "target/v3"  # v3 (F25-R4): classification
#: Every version the reader accepts (D-34: versioned, never edited). A record is validated
#: against the version it declares; anything outside the set is a graph defect.
#: v4 (F35-R7, D-6 v3.53) adds ``origin``; only ``intake import-proof`` writes it.
READABLE_SCHEMAS: tuple[str, ...] = ("target/v1", "target/v2", "target/v3", "target/v4")
TARGET_FILE = "target.yaml"
#: F35-R7 (D-6 v3.53): the one value ``origin`` takes, and the version that can hold it.
ORIGIN_IMPORTED = "imported"
IMPORTED_SCHEMA = "target/v4"
TARGET_STATUS_SCHEMA = "target-status/v2"
GATE_SPEC_SCHEMA = "gate-spec/v1"
LICENCE_NONE = "none-stated"
LISTED = "listed"
ACTIVE = "active"
DORMANT = "dormant"
#: D-33's statuses under which a node may be claimed (F14-R1). Work on a target is always possible
#: while it is open: a listed target is claimable before anyone signs or posts it, because the
#: human check sits on the proof (D-4 step 9), not on the claim. A dormancy declaration refuses no
#: claim either — it is a signal to the curator, not a lock on the target.
CLAIMING_STATUSES: tuple[str, ...] = (LISTED, ACTIVE, DORMANT)
#: F03-T14: the root statuses that leave nothing at the root to work on without resolving the
#: target. F03-T17 (D-33 as written, decisions v3.28): a merged counterexample or vacuity
#: certificate settles the root by a root-level D-12 artifact and so *resolves* the target, which
#: answers with ``status-resolved``; only a curator's ``abandoned`` (D-14) closes the root while
#: the status word stays, and claimability answers with the reason ``root-abandoned``.
CLOSED_ROOT_STATUSES: tuple[str, ...] = ("abandoned",)
ROOT_REASON_PREFIX = "root-"


def root_reasons(root_status: str | None) -> tuple[str, ...]:
    """F03-T14: why a target's root takes no claim, apart from the target's own status."""
    if root_status in CLOSED_ROOT_STATUSES:
        return (f"{ROOT_REASON_PREFIX}{root_status}",)
    return ()


#: D-6's Stage 0 exclusions. Not a judgment about the mathematics: these are the domains where a
#: statement's fidelity cannot be screened by anyone the network can currently reach.
EXCLUDED_DOMAINS: frozenset[str] = frozenset(
    {"algebraic-geometry", "algebraic-number-theory", "differential-geometry", "pde"}
)


class IntakeError(ValueError):
    """The target cannot be taken in as described. Raised before anything is written."""


@dataclass(frozen=True)
class SubjectCheck:
    """One admission result, for the root node or for one definition file."""

    subject: str
    ok: bool
    detail: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {"subject": self.subject, "ok": self.ok, "detail": self.detail}


#: The seam R2's admission runs behind: ``(path, subject) -> SubjectCheck``, where ``path`` is the
#: root's node directory or one ``defs/*.lean`` file. The CLI wires it to ``opn_gate.admit`` and
#: the toolchain; the fast tier hands in a fake, because admission needs Lean and intake's
#: refusals do not (conventions §2).
Checker = Callable[[Path, str], SubjectCheck]


# --- the record ----------------------------------------------------------------------------


def target_dir(graph_root: Path, target_id: str) -> Path:
    return graph_root / "targets" / target_id


def record_path(target_directory: Path) -> Path:
    return target_directory / TARGET_FILE


def curator_of(target_directory: Path) -> str | None:
    """The target's curator (D-21: they earn no proof credit on it), or ``None`` for a target
    that predates F11 and so has no curator on record."""
    doc = load_doc(target_directory)
    return None if doc is None else str(doc["curator"])


def read_record(path: Path) -> dict[str, Any]:
    """A target record file, validated against the version it declares (``READABLE_SCHEMAS``)."""
    doc = schemas.load_yaml(path)
    if doc.get("schema") not in READABLE_SCHEMAS:
        msg = (
            f"{path} declares {doc.get('schema')!r}; a target record is one of "
            f"{', '.join(READABLE_SCHEMAS)}"
        )
        raise schemas.SchemaError(msg)
    return doc


def record_schema(doc: dict[str, Any]) -> str:
    """The version a record declares, when it is one the reader accepts; else the current one,
    so validating a malformed document names the shape it should have."""
    declared = doc.get("schema")
    return str(declared) if declared in READABLE_SCHEMAS else SCHEMA


def load_doc(target_directory: Path) -> dict[str, Any] | None:
    """The target's ``target.yaml``, or ``None`` for a target that predates F11."""
    path = record_path(target_directory)
    if not path.is_file():
        return None
    return read_record(path)


def write_doc(target_directory: Path, doc: dict[str, Any]) -> Path:
    path = record_path(target_directory)
    path.parent.mkdir(parents=True, exist_ok=True)
    validated = schemas.validate(doc, record_schema(doc))
    path.write_text(
        yaml.safe_dump(validated, sort_keys=False, allow_unicode=True), encoding="utf-8"
    )
    return path


def is_calibration(doc: dict[str, Any] | None) -> bool:
    """F15-R13, Q9: whether the record marks a calibration target; absent reads as false."""
    return bool(doc.get("calibration", False)) if doc is not None else False


def is_imported(doc: dict[str, Any] | None) -> bool:
    """F35-R7 (D-6 v3.53): whether the record marks a target whose proof entered with its
    authors' Lean (``origin: imported``, ``target/v4``); absent reads as false."""
    return doc is not None and doc.get("origin") == ORIGIN_IMPORTED


def classification(doc: dict[str, Any] | None) -> dict[str, Any] | None:
    """F25-R4: the record's ``classification`` block, or ``None`` for a target that has none."""
    if doc is None:
        return None
    block = doc.get("classification")
    return dict(block) if isinstance(block, dict) else None


def check_classification(doc: dict[str, Any]) -> list[Diagnostic]:
    """F25-R4: every way the record's classification fails the shape ``target/v3`` gives it.

    The rule itself lives in the schema alone — the arXiv and MSC 2020 patterns, one or two and
    one to eight codes, no duplicates, both lists or neither — so nothing here can drift from it.
    What this adds is a *named* refusal: ``intake new`` and F25-T7's export get one
    ``classification-invalid`` per violation with the field it sits on, instead of a schema
    error over the whole record. A record with no block is fine: the block is optional at
    intake, and refusing a target without one is the export's (R4).
    """
    if "classification" not in doc:
        return []
    found: list[Diagnostic] = []
    for v in schemas.violations({**doc, "schema": SCHEMA}, SCHEMA):
        if not v.path.startswith("$['classification']"):
            continue
        found.append(
            Diagnostic(
                "classification-invalid",
                f"classification: {v.path}: {v.message} (F25-R4: one or two arXiv category "
                "codes such as math.NT and one to eight MSC 2020 codes such as 11A41, none "
                "repeated, both lists or neither)",
                {"field": v.path, "schema": SCHEMA},
            )
        )
    return found


def with_classification(
    doc: dict[str, Any], *, arxiv: Sequence[str], msc: Sequence[str]
) -> dict[str, Any]:
    """R4: the record as ``intake new`` writes it once ``--arxiv`` and ``--msc`` are read.

    Neither flag leaves the record exactly as the curator wrote it, at the version it declares.
    Both make it a ``target/v3`` record carrying the block — the earlier versions cannot hold
    one (D-34) — and the block is checked before anything is written. One flag without the
    other is refused by name: the schema requires both lists, and a half-classified target is
    not one the registry could take.
    """
    if not arxiv and not msc:
        return doc
    if not arxiv or not msc:
        missing = "--msc" if not msc else "--arxiv"
        msg = (
            f"a classification names both arXiv categories and MSC 2020 codes (F25-R4); pass "
            f"{missing} too, or neither flag"
        )
        raise IntakeError(msg)
    block = {"arxiv": list(arxiv), "msc2020": list(msc)}
    classified = {**doc, "schema": SCHEMA, "classification": block}
    problems = check_classification(classified)
    if problems:
        raise IntakeError("; ".join(p.message for p in problems))
    return classified


def proposer_of(doc: dict[str, Any] | None) -> str | None:
    """F15-R13: the login of the mathematician who proposed the problem, or ``None``."""
    value = doc.get("proposer") if doc is not None else None
    return str(value) if value else None


# --- R2's refusals -------------------------------------------------------------------------


def check_artifacts(doc: dict[str, Any]) -> None:
    """D-6's artifacts, as content rather than as keys.

    The schema already requires the keys; what it cannot require is that they say anything. An
    empty prior-art summary is exactly the under-documented target D-6 exists to keep off the
    list. Attack routes are the one artifact allowed to be empty (R2): "we have no idea how to
    attack this" is an honest and common answer, and pretending otherwise would invite fiction.
    """
    missing: list[str] = []
    if not str(doc["prior_art"].get("summary", "")).strip():
        missing.append("prior art (prior_art.summary is empty)")
    coverage = doc["library_coverage"]
    if "mathlib_sha" not in coverage or "missing_prerequisites" not in coverage:
        missing.append("library coverage (mathlib_sha and missing_prerequisites)")
    provenance = doc["provenance"]
    if not str(provenance.get("author", "")).strip():
        missing.append("provenance (provenance.author is empty)")
    if missing:
        msg = "D-6 needs every artifact before a target is listed; missing: " + "; ".join(missing)
        raise IntakeError(msg)


def check_domains(doc: dict[str, Any]) -> None:
    """R2: no target in one of D-6's four excluded domains is taken in at Stage 0."""
    excluded = sorted(set(doc["domains"]) & EXCLUDED_DOMAINS)
    if excluded:
        msg = (
            f"{', '.join(excluded)} is outside Stage 0 intake (D-6 excludes "
            f"{', '.join(sorted(EXCLUDED_DOMAINS))})"
        )
        raise IntakeError(msg)


def check_quotation(doc: dict[str, Any]) -> None:
    """R10, at the record rather than at the page.

    A source that publishes no licence has not given anyone permission to republish its wording,
    and the graph is published. So the informal statement of such a source is simply not stored:
    the network's own paraphrase stands in its place, and the page renders the citation and the
    link. Enforcing it here means the site cannot leak what the graph does not hold.
    """
    unlicensed = [s for s in doc["sources"] if str(s["licence"]) == LICENCE_NONE]
    if unlicensed and doc.get("informal") is not None:
        where = ", ".join(str(s["url"]) for s in unlicensed)
        msg = (
            f"{where} states no licence, so its informal statement may not be reproduced (R10): "
            "leave `informal` null and give a `paraphrase`"
        )
        raise IntakeError(msg)
    if doc.get("informal") is None and not str(doc.get("paraphrase") or "").strip():
        msg = "with no informal statement on record the target needs a one-line `paraphrase` (R10)"
        raise IntakeError(msg)


def check_witness(root_dir: Path) -> None:
    """D-6's fifth artifact: the root has a witness, and it is not the empty slot (D-4 step 7)."""
    from opn_gate import graph as graphmod  # noqa: PLC0415 — only this check needs the loader

    witness = root_dir / "Witness.lean"
    if not witness.is_file():
        msg = "the root has no Witness.lean; D-6 wants a root witness before it is listed"
        raise IntakeError(msg)
    if graphmod.witness_is_stub(root_dir):
        msg = (
            f"{witness.name} is still the unfilled slot; a listed target's root carries a real "
            "witness (D-6, D-4 step 7)"
        )
        raise IntakeError(msg)


PROPOSAL_SOURCE_KIND = "proposal"
_ISSUE_RE = re.compile(r"^(?P<repo>https://github\.com/[^/]+/[^/]+)/issues/(?P<n>[1-9][0-9]*)$")


def check_proposal(doc: dict[str, Any], *, repo_url: str | None) -> None:
    """F15-R13 (D-6 v3.17): a proposed problem's source is the issue it was filed as, on the
    graph repository and nowhere else — the form is the one channel, and its text stays in the
    issue (F15 §7). A ``proposal`` record with any other ref is refused by name; with no
    repository URL to check against, so is every proposal, since the check cannot be made."""
    source = doc.get("source") or {}
    if str(source.get("kind")) != PROPOSAL_SOURCE_KIND:
        return
    ref = str(source.get("ref", ""))
    m = _ISSUE_RE.match(ref)
    if repo_url is None:
        msg = "a proposal's ref is checked against the graph repository, and none is configured"
        raise IntakeError(msg)
    if m is None or m.group("repo").rstrip("/") != repo_url.rstrip("/"):
        msg = (
            f"source.ref {ref!r} is not an issue on the graph repository ({repo_url}/issues/<n>); "
            "a proposal is filed through the repository's form and nowhere else (F15-R13)"
        )
        raise IntakeError(msg)


def check_calibration(doc: dict[str, Any]) -> None:
    """F15-R13, Q9 (Stages v3.17): a calibration target is a known result on the formalization
    track; the flag on an open-track target would exempt an open problem from the steward rule."""
    if is_calibration(doc) and str(doc.get("track")) == OPEN_TRACK:
        msg = (
            "calibration: true is for known results on the formalization track (Stages v3.17, "
            "F15-Q9); an open-track target is never a calibration target"
        )
        raise IntakeError(msg)


def check_origin(doc: dict[str, Any]) -> None:
    """F35-R7 (D-6 v3.53): an imported target is a proof that already exists, taken in on the
    formalization track. The mark on an open-track record is refused as ``calibration`` is
    there (``check_calibration``), and for the same reason: it would exempt an open problem
    from the steward rule (``steward_exempt``)."""
    if is_imported(doc) and str(doc.get("track")) != FORMALIZATION_TRACK:
        msg = (
            "origin: imported is for a result whose proof exists in Lean elsewhere, taken in "
            "on the formalization track (D-6 v3.53, D-38); an open-track target is never "
            "imported"
        )
        raise IntakeError(msg)


def steward_exempt(doc: dict[str, Any]) -> bool:
    """Whether the steward rule (D-32 v3.17) leaves this target alone: the one place the
    exemption is decided, read by ``claimability`` and so by the products and by activation.

    The rule binds the open track only (D-6 v3.17): the formalization track, where on-ramp and
    calibration targets sit, exercises the protocol and not the mathematics. An imported target
    is exempt by its own mark as well (D-6 v3.53: "exempt from the steward rule at intake,
    since the understanding the rule protects is what the import is for"), so the exemption
    does not rest on which track a record happens to state; intake refuses the mark anywhere
    but the formalization track (``check_origin``)."""
    return str(doc.get("track")) != OPEN_TRACK or is_imported(doc)


def check(doc: dict[str, Any], root_dir: Path, *, repo_url: str | None = None) -> None:
    """Every refusal R2 names, in the order a curator would hit them."""
    check_artifacts(doc)
    check_domains(doc)
    check_quotation(doc)
    check_proposal(doc, repo_url=repo_url)
    check_calibration(doc)
    check_origin(doc)
    problems = check_classification(doc)
    if problems:
        raise IntakeError("; ".join(p.message for p in problems))
    check_witness(root_dir)


# --- R4: claimability, derived -----------------------------------------------------------


NO_STEWARD = "no-steward"


def claimability(  # noqa: PLR0913 — one argument per input the rule reads
    doc: dict[str, Any] | None,
    *,
    status: str,
    grade: str | None,
    drifted: bool = False,
    steward_rule: bool = False,
    stewards: tuple[str, ...] | list[str] = (),
    root_status: str | None = None,
) -> tuple[bool, tuple[str, ...]]:
    """F14-R1, F15-R4: ``(claimable, reasons)``. The reasons are empty exactly when it is claimable.

    Four things close claiming: a status that is not open (``resolved``, ``known-result``), a
    root that is refuted, defective or abandoned (``root_status``, F03-T14), and
    F12-R11's drift freeze, where an upstream edit stands on the root as it is and proving compute
    waits for a person (D-10 v3.12), and — while the graph's ``policy.json`` enforces the steward
    rule (F15-R3) — an ``open``-track target with no active steward (D-6 v3.17, D-32 v3.17). The
    ``formalization`` track is exempt: on-ramp and calibration targets exercise the protocol, not
    the mathematics. Every other input is unchanged, so a stewardless target stays published, on
    the frontier and open to fidelity review; it only refuses claims.

    The fidelity grade and the D-10 posting are published beside the answer but no longer decide
    it: a low-grade statement is worked on, and its proof waits for a reviewer (D-4 step 9).
    ``grade`` is kept in the signature so callers still hand it over and the old reason strings
    stay readable (``explain``) on products rendered before F14.

    ``doc`` is ``None`` for a pre-F11 target, which this does not decide for: the caller keeps
    F03's rule there.
    """
    del grade  # F14-R1: published, not a condition
    if doc is None:
        msg = "claimability is derived from a target record; this target has none"
        raise IntakeError(msg)
    reasons: list[str] = []
    if status not in CLAIMING_STATUSES:
        reasons.append(f"status-{status}")
    reasons.extend(root_reasons(root_status))
    if drifted:
        reasons.append("upstream-drift")
    if steward_rule and not steward_exempt(doc) and not stewards:
        reasons.append(NO_STEWARD)
    return not reasons, tuple(reasons)


#: The reasons ``explain`` words whole; the prefixed ones (``status-``, ``root-``,
#: ``grade-below-``) carry their value and are worded in ``explain`` itself.
FIXED_REASONS: dict[str, str] = {
    NO_STEWARD: "no steward has committed to digest and write it up (D-32 v3.17)",
    "no-posting": "it has not been posted upstream (D-10)",
    "upstream-drift": (
        "the statement it was imported from changed upstream; compute is frozen until a "
        "curator acts (D-10 v3.12)"
    ),
}


def explain(reason: str) -> str:
    """One reason, in the words the Targets page uses (R10)."""
    if reason.startswith("status-"):
        return f"the target's D-33 status is {reason.removeprefix('status-')}"
    if reason.startswith(ROOT_REASON_PREFIX):
        return (
            f"its root statement is {reason.removeprefix(ROOT_REASON_PREFIX)}, so nothing at the "
            "root is left to prove (D-12, D-14)"
        )
    if reason.startswith("grade-below-"):
        return f"its fidelity grade is below {reason.removeprefix('grade-below-')} (D-9)"
    return FIXED_REASONS.get(reason, reason)


# --- intake new (R2) -----------------------------------------------------------------------


@dataclass(frozen=True)
class Intake:
    target_id: str
    root: str
    written: tuple[str, ...]
    checks: tuple[SubjectCheck, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "target": self.target_id,
            "root": self.root,
            "written": list(self.written),
            "admission": [c.as_dict() for c in self.checks],
        }


def status_doc(
    status: str, cause: str, *, author: str, date: str, root: str | None = None
) -> dict[str, Any]:
    """A target declaration. ``root`` is declared at intake and carried forward by every later
    record (R14), because the products read it from the latest record alone (F03-Q5)."""
    doc: dict[str, Any] = {"schema": TARGET_STATUS_SCHEMA, "status": status}
    if root is not None:
        doc["root"] = root
    doc.update({"cause": cause, "author": author, "date": date[:10]})
    return schemas.validate(doc, TARGET_STATUS_SCHEMA)


def spec_for(
    template: dict[str, Any],
    *,
    target_id: str,
    mathlib_sha: str | None,
    memory_mib: int | None = None,
) -> dict[str, Any]:
    """R2: the new target's ``gate-spec.json`` — the template's, with its own id and Mathlib pin.

    The rest is taken rather than invented: the axiom allowlist, the hazard checkers and the
    step-3 caps are properties of the *gate* the graph pins (D-35), and a target that quietly
    ran under a different allowlist would be a second trust base. ``memory_mib`` is the one
    cap a curator may state, visibly, in the target's own spec (F35-Q10).
    """
    spec = dict(template)
    spec["graph_id"] = target_id
    spec["mathlib_sha"] = mathlib_sha
    if memory_mib is not None:
        # F35-Q10 (D-4 v3.53): a target whose proofs load a large import states its own step-3
        # memory; the rest of the caps, and every other target's, are the template's.
        spec["step3_caps"] = {**spec["step3_caps"], "memory_mib": memory_mib}
    return schemas.validate(spec, GATE_SPEC_SCHEMA)


def new(  # noqa: PLR0913 — one argument per input the target is built from
    graph_root: Path,
    target_id: str,
    *,
    doc: dict[str, Any],
    root_dir: Path,
    spec_template: dict[str, Any],
    defs_dir: Path | None = None,
    checker: Checker,
    author: str,
    date: str,
    repo_url: str | None = None,
    memory_mib: int | None = None,
) -> Intake:
    """R2: take the target in, or leave the graph exactly as it was.

    Admission runs on the scaffolded tree rather than on the inputs, because that is the tree the
    gate will see — the F08 lesson that a check reading a file from outside the sandbox's mounts
    passes every laptop tier. The tree is therefore written first and removed whole on any
    failure, which is safe precisely because the target directory is refused if it already
    exists: nothing that was there before can be inside it.
    """
    if str(doc["id"]) != target_id:
        msg = f"the record is for target {doc['id']!r}, not {target_id!r}"
        raise IntakeError(msg)
    destination = target_dir(graph_root, target_id)
    if destination.exists():
        msg = f"target {target_id!r} already exists at {destination}"
        raise IntakeError(msg)
    if not root_dir.is_dir():
        msg = f"--root {root_dir} is not a directory"
        raise IntakeError(msg)
    check(doc, root_dir, repo_url=repo_url)
    mathlib_sha = doc["library_coverage"]["mathlib_sha"]
    spec = spec_for(
        spec_template, target_id=target_id, mathlib_sha=mathlib_sha, memory_mib=memory_mib
    )
    root_id = root_dir.name
    curator_author = str(doc["provenance"]["author"])

    written: list[str] = []
    try:
        destination.mkdir(parents=True)
        layout.gate_spec_path(graph_root, target_id).write_bytes(schemas.canonical_json(spec))
        write_doc(destination, doc)
        shutil.copytree(root_dir, destination / "nodes" / root_id)
        if defs_dir is not None:
            shutil.copytree(defs_dir, destination / "defs")
        else:
            (destination / "defs").mkdir()
        checks = _admit_all(destination, root_id, checker)
        failed = [c for c in checks if not c.ok]
        if failed:
            names = "; ".join(f"{c.subject}: {c.detail}" for c in failed)
            msg = f"admission refused {target_id!r}: {names}"
            raise IntakeError(msg)
        for subject in fidelity.subjects_of(destination):
            fidelity.attest(
                destination,
                subject,
                fidelity.DEFAULT_GRADE,
                attestor=author,
                subject_author=curator_author,
                date=date[:10],
                evidence=(
                    f"admitted at intake: {subject} elaborates and passes F08's mechanical "
                    "admission. No human has read it against the informal statement, which is "
                    "what D-9's first rung says."
                ),
            )
        (destination / "status").mkdir(exist_ok=True)
        _write_status(
            destination,
            status_doc(
                LISTED,
                f"taken in by {author} (D-6 intake); claimable now, and a proof waits for a "
                "non-author reviewer until the statement is signed or carries catalog evidence "
                "(D-4 step 9, F14)",
                author=author,
                date=date,
                root=root_id,
            ),
            author=author,
            date=date,
        )
    except Exception:
        shutil.rmtree(destination, ignore_errors=True)
        raise
    written = sorted(
        p.resolve().relative_to(graph_root.resolve()).as_posix()
        for p in destination.rglob("*")
        if p.is_file()
    )
    log.info("intake: %s listed with root %s", target_id, root_id)
    return Intake(target_id, root_id, tuple(written), checks)


def _admit_all(destination: Path, root_id: str, checker: Checker) -> tuple[SubjectCheck, ...]:
    """R2: admission on the root node, then on each definition file."""
    out = [checker(destination / "nodes" / root_id, fidelity.ROOT_SUBJECT)]
    defs = destination / fidelity.DEFS_DIR
    if defs.is_dir():
        out.extend(
            checker(path, path.stem)
            for path in sorted(defs.iterdir())
            if path.is_file() and path.suffix == ".lean"
        )
    return tuple(out)


def _write_status(destination: Path, doc: dict[str, Any], *, author: str, date: str) -> Path:
    stamp = date.replace("-", "").replace(":", "")
    path = destination / "status" / f"{stamp}-{author}.yaml"
    if path.exists():
        msg = f"{path.name} already exists; status records are append-only"
        raise IntakeError(msg)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(doc, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return path


# --- intake post and activate (R5) ---------------------------------------------------------


def post(graph_root: Path, target_id: str, *, venue: str, url: str, date: str) -> tuple[str, ...]:
    """R5: record the D-10 posting. Refused when one is already on record — a posting is a fact
    about the world, and a second one would silently replace the first."""
    destination = target_dir(graph_root, target_id)
    doc = load_doc(destination)
    if doc is None:
        msg = f"target {target_id!r} has no {TARGET_FILE}; only a curated target can be posted"
        raise IntakeError(msg)
    if doc.get("posting") is not None:
        existing = doc["posting"]
        msg = (
            f"{target_id!r} is already posted at {existing['url']} ({existing['date']}); "
            "a posting is recorded once (D-10)"
        )
        raise IntakeError(msg)
    doc["posting"] = {"venue": venue, "url": url, "date": date[:10]}
    path = write_doc(destination, doc)
    return (path.resolve().relative_to(graph_root.resolve()).as_posix(),)


#: The statuses a curated target may be activated from: ``listed`` (R5) and ``dormant``, which
#: D-33 makes reversible. ``active`` has nothing to flip; ``resolved`` and ``known-result`` close
#: claiming (R4) and are not reopened by activation.
ACTIVATABLE: tuple[str, ...] = (LISTED, DORMANT)


def activation_refusal(destination: Path, doc: dict[str, Any]) -> str | None:
    """Why this curated target cannot be declared active, or ``None`` (F14-R2; D-33).

    One rule for both ways of saying it — ``intake activate`` and the curator's
    ``opn-gate status <target> active`` — so a second command cannot publish an ``active`` target
    that is not claimable, a state D-33 has no name for (Mike, 2026-09-13).
    """
    latest = records.load_target_status(destination)
    return activation_refusal_from(destination, doc, latest.status if latest is not None else None)


def activation_refusal_from(
    destination: Path, doc: dict[str, Any], current: str | None
) -> str | None:
    """``activation_refusal`` with the status it flips from given rather than read — for the gate,
    which sees the tree *after* the pull request's own ``active`` record and asks what the status
    was before it (``modes.check_activation``, F11-T8)."""
    if current is not None and current not in ACTIVATABLE:
        return (
            f"its status is {current!r}, and a target is activated from "
            f"{' or '.join(ACTIVATABLE)} only (D-33; R4)"
        )
    from opn_gate import policy, qa, signed, steward, watch  # noqa: PLC0415 — they import this

    frozen = watch.drift_state(destination, qa.subject_hash(destination, fidelity.ROOT_SUBJECT))
    rule = policy.load(destination.parents[1])  # targets/<id> sits two below the graph root
    claimable, reasons = claimability(
        doc,
        status=ACTIVE,
        grade=fidelity.target_grade(destination),
        drifted=frozen.frozen,
        steward_rule=rule.enforced,
        stewards=steward.active_logins(destination, signed.default_signer()),
    )
    if not claimable:
        return "; ".join(explain(r) for r in reasons)
    return None


def activate(
    graph_root: Path, target_id: str, *, author: str, date: str, status: str | None = None
) -> tuple[str, ...]:
    """F14-R2: flip the target to ``active``, or refuse naming why not.

    Work is open from intake (F14-R1), so activation is a curator's statement that the target is
    being worked on or back from dormancy (D-33). It is refused only from a closed status or
    while an upstream edit freezes the root.
    """
    destination = target_dir(graph_root, target_id)
    doc = load_doc(destination)
    if doc is None:
        msg = f"target {target_id!r} has no {TARGET_FILE}; only a curated target is activated"
        raise IntakeError(msg)
    refusal = activation_refusal(destination, doc)
    if refusal is not None:
        raise IntakeError(f"cannot activate {target_id}: {refusal}")
    grade = fidelity.target_grade(destination)
    path = _write_status(
        destination,
        status_doc(
            status or ACTIVE,
            f"activated by {author} at grade {grade} (D-33, F14-R2)",
            author=author,
            date=date,
            root=records.declared_root(destination),
        ),
        author=author,
        date=date,
    )
    return (path.resolve().relative_to(graph_root.resolve()).as_posix(),)


# --- intake import-fc (R9; D-10) ---------------------------------------------------------------

#: R9's allowlist. A statement is copied into a published repository, so the licence has to permit
#: that. `none-stated` is not on it and never will be: silence is not permission.
LICENCE_ALLOWLIST: frozenset[str] = frozenset({"Apache-2.0", "MIT", "CC-BY-4.0", "BSD-3-Clause"})
#: R9's denylist: unlicensed auto-merged AI corpora. Named rather than described, because the
#: hazard is specific — a statement whose provenance is an unreviewed machine translation
#: contaminates the prior-art pass, which is the one artifact D-6 cannot reconstruct later.
REPO_DENYLIST: frozenset[str] = frozenset({"lean-genius"})
FC_SOURCE_KIND = "formal-conjectures"
OPEN_TRACK = "open"
FORMALIZATION_TRACK = "formalization"
NOTICES_FILE = "THIRD_PARTY_NOTICES.md"
#: The leading comment of an upstream file, up to and including its copyright line.
_HEADER_BLOCK = "-/"


def copyright_header(text: str) -> str | None:
    """The upstream file's leading block comment when it carries a copyright line.

    Returned as the exact substring so R9's "verbatim" is a comparison rather than a promise: a
    statement adapted to D-3's shape must still contain this, character for character.
    """
    if not text.startswith("/-"):
        return None
    end = text.find(_HEADER_BLOCK)
    if end == -1:
        return None
    header = text[: end + len(_HEADER_BLOCK)]
    return header if "copyright" in header.casefold() else None


def check_licence(licence: str, repo: str) -> None:
    """R9: the two gates on where a statement may be copied from."""
    name = repo.rsplit("/", 1)[-1]
    if name in REPO_DENYLIST or repo in REPO_DENYLIST:
        msg = (
            f"{repo} is on the import denylist: unlicensed auto-merged AI corpora are a "
            "contamination hazard for the prior-art pass (R9)"
        )
        raise IntakeError(msg)
    if licence not in LICENCE_ALLOWLIST:
        msg = (
            f"{repo} is under {licence!r}, which is not one of "
            f"{', '.join(sorted(LICENCE_ALLOWLIST))}; a statement is copied into a published "
            "repository, and silence is not permission (R9)"
        )
        raise IntakeError(msg)


def listed_open_targets(graph_root: Path) -> list[str]:
    """Every open-track target already in the graph (R9 §6: Stage 0 lists a handful)."""
    targets = graph_root / "targets"
    if not targets.is_dir():
        return []
    out: list[str] = []
    for directory in sorted(p for p in targets.iterdir() if p.is_dir()):
        doc = load_doc(directory)
        if doc is not None and str(doc["track"]) == OPEN_TRACK:
            out.append(directory.name)
    return out


def notices_entry(*, target_id: str, repo: str, url: str, licence: str, attribution: str) -> str:
    return (
        f"## {target_id}\n\n"
        f"- upstream: {repo} ({url})\n"
        f"- licence: {licence}\n"
        f"- attribution: {attribution}\n"
    )


#: The notices file's opening, as the live graph carries it (F11-R9), kept byte for byte so the
#: rendered product reproduces the file it replaces (F14-R12).
NOTICES_HEAD = (
    "# Third-party notices\n\n"
    "Statements copied into this graph from elsewhere, with the licence that permitted it "
    "and the attribution it requires (D-10, F11-R9). Append-only.\n"
)


def github_repo(url: str) -> str:
    """``owner/name`` for a GitHub url, else the url's host: the ``upstream`` a notice names."""
    from urllib.parse import urlparse  # noqa: PLC0415 — only the notices need it

    parsed = urlparse(url)
    parts = [p for p in parsed.path.split("/") if p]
    if parsed.netloc == "github.com" and len(parts) >= 2:  # owner and name
        return f"{parts[0]}/{parts[1]}"
    return parsed.netloc or url


def notices_entries(target_id: str, doc: dict[str, Any]) -> list[str]:
    """F14-R12: the notice entries a target record owes — one per source whose licence let a
    statement be copied in. A source that states no licence was cited, never copied (R10), and
    owes none."""
    return [
        notices_entry(
            target_id=target_id,
            repo=github_repo(str(source["url"])),
            url=str(source["url"]),
            licence=str(source["licence"]),
            attribution=str(source["attribution"]),
        )
        for source in doc.get("sources") or []
        if source.get("licence") in LICENCE_ALLOWLIST
    ]


def render_notices(entries: list[str]) -> str:
    """The notices file for ``entries``, in the shape F11-R9's appends produced: the head, then
    each entry after one blank line, ending in one newline."""
    return NOTICES_HEAD.rstrip("\n") + "".join("\n\n" + e.rstrip("\n") for e in entries) + "\n"


@dataclass(frozen=True)
class Import:
    target_id: str
    source_path: str
    commit: str
    intake: Intake
    notice: str
    evidence: tuple[str, ...] = ()  # F14-R4: the evidence record and the attempts ledger

    def as_dict(self) -> dict[str, Any]:
        return {
            **self.intake.as_dict(),
            "imported": {"path": self.source_path, "commit": self.commit},
            "notice": self.notice,
            "evidence": list(self.evidence),
        }


def fc_record(  # noqa: PLR0913 — one argument per fact the import records
    base: dict[str, Any],
    *,
    target_id: str,
    path: str,
    commit: str,
    author: str,
    url: str,
    licence: str,
    attribution: str,
    accessed: str,
) -> dict[str, Any]:
    """R9: the curator's record with the upstream half filled in from the import.

    The curator writes what only a person can (prior art, domains, the paraphrase); provenance,
    sources and the track are derived here, so an imported target cannot claim to be anything
    other than what it is.
    """
    doc = dict(base)
    doc["schema"] = SCHEMA  # an import is written at the current version
    doc["id"] = target_id
    doc["track"] = OPEN_TRACK
    doc["source"] = {"kind": FC_SOURCE_KIND, "ref": path, "url": url}
    doc["provenance"] = {
        "statement_source": FC_SOURCE_KIND,
        "author": author,
        "adversarially_reviewed": False,
        "upstream_commit": commit,
        "upstream_path": path,
    }
    doc["sources"] = [
        {
            "kind": FC_SOURCE_KIND,
            "url": url,
            "accessed": accessed,
            "licence": licence,
            "attribution": attribution,
            "quote_policy": "cite",
        },
        *(s for s in base.get("sources") or []),
    ]
    doc["posting"] = None
    return schemas.validate(doc, SCHEMA)


def import_fc(  # noqa: PLR0913 — one argument per fact the import records
    graph_root: Path,
    target_id: str,
    *,
    source: Path,
    rel_path: str | None = None,
    commit: str,
    base: dict[str, Any],
    witness: str,
    statement: str | None = None,
    defs_dir: Path | None = None,
    repo: str,
    url: str,
    licence: str,
    attribution: str,
    upstream_author: str,
    spec_template: dict[str, Any],
    checker: Checker,
    author: str,
    date: str,
    listed_max: int,
    evidence_catalog: dict[str, Any] | None = None,
    evidence_key: str | None = None,
    network_commit: str | None = None,
    acknowledged_hazards: list[dict[str, Any]] | None = None,
) -> Import:
    """R9: copy one Formal Conjectures statement in as a listed open target.

    ``source`` is the file in a local checkout; ``rel_path`` is where it lives in the upstream
    repository, which is what the provenance records and what a reader needs to find it again.

    Every refusal comes before the tree is touched, and the last of them is the count: Stage 0
    lists a handful of open problems so the mission is visible, and a sixth one is a decision
    somebody has to make rather than a flag somebody passes.
    """
    check_licence(licence, repo)
    if not source.is_file():
        msg = f"the upstream statement file {source} does not exist"
        raise IntakeError(msg)
    upstream = source.read_text(encoding="utf-8")
    header = copyright_header(upstream)
    text = upstream if statement is None else statement
    if header is not None and header not in text:
        msg = (
            f"{source.name} carries a copyright header that the statement does not: an import "
            "keeps it verbatim (R9)"
        )
        raise IntakeError(msg)
    already = listed_open_targets(graph_root)
    if len(already) >= listed_max:
        msg = (
            f"{len(already)} open targets are already listed and the Stage 0 count is "
            f"{listed_max} ({', '.join(already)}); raise OPN_LISTED_TARGETS_MAX deliberately "
            "or retire one (R9 §6)"
        )
        raise IntakeError(msg)

    # F14-R4: the evidence is checked against the import before anything is written (C7).
    if (evidence_catalog is None) != (evidence_key is None):
        msg = "an import's evidence needs both the catalog and the row key (F14-R4)"
        raise IntakeError(msg)
    if evidence_catalog is not None and evidence_key is not None:
        from opn_gate import evidence as evidencemod  # noqa: PLC0415 — evidence reads qa and this

        try:
            row = evidencemod.catalog_row(evidence_catalog, evidence_key)
        except evidencemod.EvidenceError as exc:
            raise IntakeError(str(exc)) from exc
        upstream = rel_path or source.name
        if row["file"] != upstream:
            msg = (
                f"{evidence_key} is the catalog row for {row['file']}, and this import copies "
                f"{upstream} (F14-R4)"
            )
            raise IntakeError(msg)
        if network_commit is None:
            msg = "recording evidence names the network commit the catalog was read at (F14-R4)"
            raise IntakeError(msg)

    doc = fc_record(
        base,
        target_id=target_id,
        path=rel_path or source.name,
        commit=commit,
        author=upstream_author,
        url=url,
        licence=licence,
        attribution=attribution,
        accessed=date[:10],
    )
    staged = _stage_root(
        graph_root,
        target_id,
        statement=text,
        witness=witness,
        acknowledged_hazards=acknowledged_hazards,
    )
    result = new(
        graph_root,
        target_id,
        doc=doc,
        root_dir=staged,
        defs_dir=defs_dir,  # F14-R12: ported definitions, admitted with the root (F11-R2)
        spec_template=spec_template,
        checker=checker,
        author=author,
        date=date,
    )
    # F14-R12: the notice is rendered by the products from the record's sources; the import
    # writes nothing outside its own target, so its branch always merges (F11-Q26).
    notice = notices_entry(
        target_id=target_id, repo=repo, url=url, licence=licence, attribution=attribution
    )
    written_evidence: tuple[str, ...] = ()
    if evidence_catalog is not None and evidence_key is not None and network_commit is not None:
        from opn_gate import evidence as evidencemod  # noqa: PLC0415

        destination = target_dir(graph_root, target_id)
        try:
            added = evidencemod.add(
                destination,
                evidence_catalog,
                evidence_key,
                network_commit=network_commit,
                recorded_by=author,
                date=date,
                upstream_path=rel_path or source.name,
            )
        except evidencemod.EvidenceError as exc:
            shutil.rmtree(destination, ignore_errors=True)
            raise IntakeError(str(exc)) from exc
        except Exception:
            shutil.rmtree(destination, ignore_errors=True)
            raise
        root = graph_root.resolve()
        written_evidence = tuple(p.resolve().relative_to(root).as_posix() for p in added)
    return Import(
        target_id,
        str(doc["provenance"]["upstream_path"]),
        commit,
        result,
        notice,
        written_evidence,
    )


def _stage_root(  # noqa: PLR0913 — one argument per fact the root is built from
    graph_root: Path,
    target_id: str,
    *,
    statement: str,
    witness: str,
    acknowledged_hazards: list[dict[str, Any]] | None = None,
    node_id: str | None = None,
    imports: Sequence[str] = (),
) -> Path:
    """The root node directory an import scaffolds, built outside the graph so a refusal in
    ``new`` leaves nothing behind (C7). Its id is the target's, which is what a single-node
    imported target wants: there is one statement and it is the target. The curator's step-6
    acknowledgements (F02-R4; F14-T18) go into its META, validated as META is, so an intended
    literal or total division is admitted on the record the curator wrote.

    F35-R7: ``intake import-proof`` may name the root otherwise (``node_id``) and lists the
    imported developments its proof may name (``imports``, ``meta/v8``)."""
    from opn_gate import scaffold  # noqa: PLC0415 — only the import path builds a node

    staging = graph_root.parent / f".opn-import-{target_id}"
    if staging.exists():
        shutil.rmtree(staging)
    extra: dict[str, Any] = (
        {"acknowledged_hazards": list(acknowledged_hazards)} if acknowledged_hazards else {}
    )
    if imports:
        extra["imports"] = list(imports)
    proposal = scaffold.Proposal(
        node_id=node_id or target_id,
        target_id=target_id,
        statement=statement,
        witness=witness,
        author="upstream",
        extra_meta=extra,
    )
    if extra:
        meta = scaffold.meta_for(proposal, "0" * 64)
        try:
            schemas.validate(meta, str(meta["schema"]))
        except schemas.SchemaError as exc:
            msg = f"acknowledged_hazards: {exc}"
            raise IntakeError(msg) from exc
    scaffold.write(staging, proposal)
    return staging / proposal.node_id


# --- intake import-proof (F35-R7; D-6, D-38 v3.53) ---------------------------------------------
#
# A problem whose proof already exists in Lean enters as a formalization-track target marked
# ``origin: imported``. Five kinds of pull request put it on the record, in the modes that
# exist, one target and one act each (``import_plan``): the intake creates the target and its
# root; the import (mode ``import``) vendors the authors' Lean under it; the import build
# attests it; each further node is a proposal; each proof names a theorem of the import.
# The intake is first because a target directory with no ``gate-spec.json`` is one the
# products cannot load and the import build cannot pin (F35-T6's log).

IMPORT_RECORD_FILE = "import.yaml"
IMPORT_RECORD_SCHEMA = "import/v1"
DECLARATIONS_FILE = "declarations.json"
DECLARATIONS_SCHEMA = "declarations/v1"
IMPORTS_DIR = "imports"
PROOF_FILE = "Proof.lean"


@dataclass(frozen=True)
class NodeSpec:
    """A further node of an imported target, as the curator names it on the command line: its
    statement, its witness, and its relation to the root (D-30). ``relation_proof`` is the
    text of its ``Relation.lean``, which a label above ``related`` needs."""

    node_id: str
    statement: str
    witness: str
    relation: str = "related"
    relation_proof: str | None = None
    acknowledged_hazards: tuple[dict[str, Any], ...] = ()


@dataclass(frozen=True)
class StagedNode:
    """A further node staged beside the graph: admitted against the intake's tree, and held
    out of it, because an intake adds exactly one node (F11-R2) and a new node is a proposal."""

    node_id: str
    relation: str
    directory: Path

    def as_dict(self) -> dict[str, Any]:
        return {"node": self.node_id, "relation": self.relation, "staged": str(self.directory)}


@dataclass(frozen=True)
class ImportedIntake:
    intake: Intake
    imports: tuple[str, ...]
    nodes: tuple[StagedNode, ...]
    plan: tuple[dict[str, Any], ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            **self.intake.as_dict(),
            "origin": ORIGIN_IMPORTED,
            "imports": list(self.imports),
            "nodes": [n.as_dict() for n in self.nodes],
            "pull_requests": list(self.plan),
        }


def imported_record(base: dict[str, Any], *, target_id: str) -> dict[str, Any]:
    """R7: the curator's record as ``intake import-proof`` writes it: ``target/v4``, marked
    ``origin: imported``. The track is the curator's to state and is refused, never rewritten,
    when it is not ``formalization`` (``check_origin``): an open problem is not imported."""
    doc = dict(base)
    doc["schema"] = IMPORTED_SCHEMA
    doc["origin"] = ORIGIN_IMPORTED
    if str(doc.get("id")) != target_id:
        msg = f"the record is for target {doc.get('id')!r}, not {target_id!r}"
        raise IntakeError(msg)
    check_origin(doc)
    try:
        return schemas.validate(doc, IMPORTED_SCHEMA)
    except schemas.SchemaError as exc:
        raise IntakeError(str(exc)) from exc


def read_import(directory: Path, *, target_id: str) -> dict[str, Any]:
    """The record of the import staged at ``directory`` (``<name>/import.yaml`` beside
    ``<name>/src/``), held to everything the import pull request will be held to that can be
    read from bytes: the schema, the target and name it states, each file's kind and source,
    the licences, the tree's hash (``imports.check_tree``). An intake that names an import
    which could not merge would create a target whose root can never be proved."""
    from opn_gate import imports as importsmod  # noqa: PLC0415 — imports reads this module

    record_path = directory / IMPORT_RECORD_FILE
    if not record_path.is_file():
        msg = (
            f"no import is staged at {directory}: {record_path.name} is not there. "
            "`intake import-proof --import` names the directory that holds an import's "
            "import.yaml and src/ (D-38, F35-R1), as its own pull request will add them under "
            f"targets/{target_id}/{IMPORTS_DIR}/<name>/"
        )
        raise IntakeError(msg)
    try:
        record = schemas.load_yaml(record_path, IMPORT_RECORD_SCHEMA)
    except schemas.SchemaError as exc:
        raise IntakeError(f"{record_path}: {exc}") from exc
    if str(record["target"]) != target_id:
        msg = (
            f"{record_path} is an import of target {record['target']!r}, not {target_id!r} "
            "(its `target` field)"
        )
        raise IntakeError(msg)
    if str(record["name"]) != directory.name:
        msg = (
            f"{record_path} names the import {record['name']!r} and sits in a directory named "
            f"{directory.name!r}; an import is in the directory of its name (F35-R1)"
        )
        raise IntakeError(msg)
    rel_dir = f"targets/{target_id}/{IMPORTS_DIR}/{record['name']}"
    problems = importsmod.check_tree(directory, rel_dir, record)
    if problems:
        said = "; ".join(f"{p.code}: {p.message}" for p in problems[:3])
        raise IntakeError(f"the import staged at {directory} would be refused: {said}")
    return record


def check_node_specs(root_id: str, nodes: Sequence[NodeSpec]) -> None:
    """The refusals of the further nodes that need no file written: ids, and a relation."""
    from opn_gate import scaffold  # noqa: PLC0415 — only this path builds nodes

    seen = {root_id}
    for spec in nodes:
        if spec.node_id in seen:
            msg = f"node {spec.node_id!r} is named twice, or is the root; each node has one id"
            raise IntakeError(msg)
        seen.add(spec.node_id)
        if spec.relation not in scaffold.RELATION_LABELS:
            msg = (
                f"node {spec.node_id!r}: its relation to the root is one of "
                f"{', '.join(scaffold.RELATION_LABELS)} (D-30), not {spec.relation!r}"
            )
            raise IntakeError(msg)


def import_plan(
    target_id: str,
    *,
    root_id: str,
    imports: Sequence[tuple[str, Path, dict[str, Any]]],
    nodes: Sequence[StagedNode],
    written: Sequence[str],
) -> tuple[dict[str, Any], ...]:
    """The pull requests that put an imported target on the record, in the order they merge.
    Each is one target and one mode (D-2, D-3); none carries another's files."""
    base = f"targets/{target_id}"
    plan: list[dict[str, Any]] = [
        {
            "order": 1,
            "pull_request": "intake",
            "mode": "intake",
            "adds": list(written),
            "note": "creates the target and its root; merged first, because the import build "
            "reads the target's gate-spec.json for its pin",
        }
    ]
    for name, directory, _record in imports:
        plan.append(
            {
                "order": len(plan) + 1,
                "pull_request": f"import {name}",
                "mode": "import",
                "adds": [f"{base}/{IMPORTS_DIR}/{name}/"],
                "from": str(directory),
                "note": "the record and src/ alone, by a listed curator (F35-R2); a paper's "
                "source text is a pull request of its own in mode `source` "
                "(`opn-gate source fetch-arxiv`), at any point after the intake",
            }
        )
    for name, _directory, _record in imports:
        plan.append(
            {
                "order": len(plan) + 1,
                "pull_request": f"import build {name}",
                "mode": "import-build (the gate owner's job, not a pull request of yours)",
                "adds": [
                    f"{base}/{IMPORTS_DIR}/{name}/attestation.json",
                    f"{base}/{IMPORTS_DIR}/{name}/{DECLARATIONS_FILE}",
                ],
                "command": f"opn-gate import-build --graph . --target {target_id} "
                f"--name {name} --sandbox",
                "note": "builds, replays and attests the import at the target's pin and "
                "publishes its oleans (F35-R4); no proof passes before it",
            }
        )
    for node in nodes:
        plan.append(
            {
                "order": len(plan) + 1,
                "pull_request": f"node {node.node_id}",
                "mode": "proposal",
                "adds": [f"{base}/nodes/{node.node_id}/"],
                "from": str(node.directory),
                "note": f"a whole node directory, relation to the root: {node.relation} (D-30)",
            }
        )
    entries = sorted({str(t) for _n, _d, record in imports for t in record["entry_theorems"]})
    for node_id in (root_id, *(n.node_id for n in nodes)):
        plan.append(
            {
                "order": len(plan) + 1,
                "pull_request": f"proof {node_id}",
                "mode": "proof",
                "adds": [f"{base}/nodes/{node_id}/{PROOF_FILE}"],
                "command": f"opn-gate intake import-proof-file {target_id} --graph . "
                f"--node {node_id} --theorem <one of: {', '.join(entries)}>",
                "note": "an ordinary proof submission, gated at steps 1 to 8 with the import's "
                "oleans held to its attestation (F35-R6); a proof that settles the root waits "
                "for the statement's review as any target's does (D-4 step 9)",
            }
        )
    return tuple(plan)


def import_proof(  # noqa: PLR0912, PLR0913, PLR0915 — one refusal per branch, one input each
    graph_root: Path,
    target_id: str,
    *,
    doc: dict[str, Any],
    statement: str,
    witness: str,
    import_dirs: Sequence[Path],
    spec_template: dict[str, Any],
    checker: Checker,
    author: str,
    date: str,
    root_id: str | None = None,
    defs_dir: Path | None = None,
    acknowledged_hazards: list[dict[str, Any]] | None = None,
    nodes: Sequence[NodeSpec] = (),
    memory_mib: int | None = None,
    repo_url: str | None = None,
    staging: Path | None = None,
) -> ImportedIntake:
    """R7: stage the intake of a target whose proof exists in Lean elsewhere, or leave the
    graph as it was.

    The intake itself is ``new``'s, unchanged: the record, the gate-spec, the root, ``defs/``,
    the certificates and the listing. What this adds before it: the record is marked
    ``origin: imported`` on the formalization track; every import named is read where it is
    staged and held to what its own pull request will be held to (``read_import``); the root's
    ``META.yaml`` lists them (``meta/v8``). And after it: each further node is scaffolded as a
    variant with its relation to the root, listing the same imports, admitted through the same
    seam against the intake's tree, and then moved out to ``staging``, since an intake adds one
    node and each further one is a proposal of its own.
    """
    from opn_gate import scaffold  # noqa: PLC0415 — only this path builds nodes

    record = imported_record(doc, target_id=target_id)
    if not import_dirs:
        msg = "an imported target names at least one import (`--import <directory>`; D-38)"
        raise IntakeError(msg)
    read: list[tuple[str, Path, dict[str, Any]]] = []
    for directory in import_dirs:
        found = read_import(directory, target_id=target_id)
        if any(name == found["name"] for name, _d, _r in read):
            msg = f"the import {found['name']!r} is named twice"
            raise IntakeError(msg)
        read.append((str(found["name"]), directory, found))
    names = [name for name, _d, _r in read]
    root = root_id or target_id
    check_node_specs(root, nodes)
    if memory_mib is not None and memory_mib <= 0:
        msg = f"--memory-mib is a positive number of MiB, not {memory_mib}"
        raise IntakeError(msg)
    proposals: list[tuple[NodeSpec, scaffold.Proposal]] = []
    for spec in nodes:
        extra: dict[str, Any] = {"imports": list(names)}
        if spec.acknowledged_hazards:
            extra["acknowledged_hazards"] = [dict(h) for h in spec.acknowledged_hazards]
        proposal = scaffold.Proposal(
            node_id=spec.node_id,
            target_id=target_id,
            statement=spec.statement,
            witness=spec.witness,
            author=author,
            origin="variant",
            relation=spec.relation,
            relation_proof=spec.relation_proof,
            date=date,
            extra_meta=extra,
        )
        try:
            scaffold.validate(proposal)
            meta = scaffold.meta_for(proposal, "0" * 64)
            schemas.validate(meta, str(meta["schema"]))
        except (scaffold.ScaffoldError, schemas.SchemaError) as exc:
            raise IntakeError(f"node {spec.node_id!r}: {exc}") from exc
        proposals.append((spec, proposal))
    held = staging if staging is not None else graph_root.parent / f".opn-import-proof-{target_id}"
    clash = [s.node_id for s, _p in proposals if (held / "nodes" / s.node_id).exists()]
    if clash:
        msg = (
            f"{held / 'nodes'} already holds {', '.join(clash)}; remove what an earlier run "
            "staged, or name another directory"
        )
        raise IntakeError(msg)

    staged_root = _stage_root(
        graph_root,
        target_id,
        statement=statement,
        witness=witness,
        acknowledged_hazards=acknowledged_hazards,
        node_id=root,
        imports=names,
    )
    result = new(
        graph_root,
        target_id,
        doc=record,
        root_dir=staged_root,
        defs_dir=defs_dir,
        spec_template=spec_template,
        checker=checker,
        author=author,
        date=date,
        repo_url=repo_url,
        memory_mib=memory_mib,
    )
    destination = target_dir(graph_root, target_id)
    nodes_dir = destination / "nodes"
    staged: list[StagedNode] = []
    try:
        for spec, proposal in proposals:
            try:
                node_dir = scaffold.write(nodes_dir, proposal)
            except scaffold.ScaffoldError as exc:
                raise IntakeError(f"node {spec.node_id!r}: {exc}") from exc
            verdict = checker(node_dir, spec.node_id)
            if not verdict.ok:
                msg = f"admission refused node {spec.node_id!r}: {verdict.detail}"
                raise IntakeError(msg)
            out = held / "nodes" / spec.node_id
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(node_dir), str(out))
            staged.append(StagedNode(spec.node_id, spec.relation, out))
    except Exception:
        shutil.rmtree(destination, ignore_errors=True)
        for node in staged:
            shutil.rmtree(node.directory, ignore_errors=True)
        for emptied in (held / "nodes", held):
            if emptied.is_dir() and not any(emptied.iterdir()):
                emptied.rmdir()
        raise
    plan = import_plan(target_id, root_id=root, imports=read, nodes=staged, written=result.written)
    log.info("intake: %s staged as an imported target naming %s", target_id, ", ".join(names))
    return ImportedIntake(result, tuple(names), tuple(staged), plan)


# --- intake import-proof-file -------------------------------------------------------------------


@dataclass(frozen=True)
class ProofFile:
    target_id: str
    node_id: str
    path: str
    theorem: str
    term: str
    modules: tuple[str, ...]
    text: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "target": self.target_id,
            "node": self.node_id,
            "written": [self.path],
            "theorem": self.theorem,
            "term": self.term,
            "imports": list(self.modules),
        }


def _declared_module(import_dir: Path, theorem: str) -> str | None:
    """The module that declares ``theorem``, from the import's declaration index (the import
    build's product, F35-R5); ``None`` when the index is not there or does not list it."""
    path = import_dir / DECLARATIONS_FILE
    if not path.is_file():
        return None
    try:
        index = schemas.load_json(path, DECLARATIONS_SCHEMA)
    except schemas.SchemaError as exc:
        raise IntakeError(f"{path} does not read: {exc}") from exc
    for row in index["declarations"]:
        if row["name"] == theorem:
            return str(row["module"])
    return None


def proof_file_text(statement: Any, *, modules: Sequence[str], term: str) -> str:
    """A node's ``Proof.lean`` as step 2 takes it (F35-R6, D-4 v3.53): the statement's own
    text with one ``import`` line per module directly after its last import, and the ``sorry``
    body replaced by ``term``. ``statement`` is a ``layout.Statement``."""
    from opn_gate import layout  # noqa: PLC0415 — beside its one use here

    prefix = str(statement.prefix)
    at = layout._imports_end(prefix)
    lines = "".join(f"import {module}\n" for module in modules)
    suffix = str(statement.suffix)
    tail = suffix if suffix.strip() else "\n"
    text = prefix[:at] + lines + prefix[at:] + " " + term.strip() + tail
    return text if text.endswith("\n") else text + "\n"


def import_proof_file(  # noqa: PLR0912, PLR0913, PLR0915 — one branch per refusal, one flag each
    graph_root: Path,
    target_id: str,
    node_id: str,
    *,
    theorem: str,
    term: str | None = None,
    modules: Sequence[str] = (),
) -> ProofFile:
    """R7: write ``nodes/<node>/Proof.lean`` for a node that lists an import, naming a theorem
    of it, in the one shape step 2 accepts.

    With no ``term`` the body is the entry theorem's name, and a theorem the import records do
    not list among their ``entry_theorems`` is refused: those are the declarations whose axioms
    the import build judged. With a ``term`` the body is that term (an application, a lambda),
    ``theorem`` only says which module to import, and what the term's constants are is the
    gate's question at steps 4 and 8. The module comes from the import's declaration index, or
    from ``modules`` where the curator names them; each must be a module of a listed import.
    The text written is held to the gate's own step-2 checks before the file exists.
    """
    from opn_gate import layout, node_imports, paths  # noqa: PLC0415 — they read this module

    destination = target_dir(graph_root, target_id)
    node_dir = destination / "nodes" / node_id
    if not (node_dir / "Statement.lean").is_file():
        msg = f"target {target_id!r} has no node {node_id!r} in this checkout"
        raise IntakeError(msg)
    proof_path = node_dir / PROOF_FILE
    if proof_path.exists():
        msg = f"{node_id} already has a {PROOF_FILE}; a merged proof is not rewritten (D-3)"
        raise IntakeError(msg)
    listed = node_imports.listed(node_dir)
    if not listed:
        msg = (
            f"{node_id}'s META.yaml lists no import, so its proof may import none (D-4 v3.53); "
            "the list is written at intake"
        )
        raise IntakeError(msg)
    records: dict[str, dict[str, Any]] = {}
    for name in listed:
        directory = destination / IMPORTS_DIR / name
        try:
            records[name] = schemas.load_yaml(directory / IMPORT_RECORD_FILE, IMPORT_RECORD_SCHEMA)
        except (OSError, schemas.SchemaError) as exc:
            msg = (
                f"{node_id} lists the import {name!r}, and targets/{target_id}/{IMPORTS_DIR}/"
                f"{name}/{IMPORT_RECORD_FILE} is not in this checkout or does not read ({exc}); "
                "the import's pull request merges before a proof names it"
            )
            raise IntakeError(msg) from exc
    entries = {name: [str(t) for t in record["entry_theorems"]] for name, record in records.items()}
    owners = [name for name, listed_entries in entries.items() if theorem in listed_entries]
    if not owners and term is None:
        known = ", ".join(f"{t} ({name})" for name, ts in sorted(entries.items()) for t in ts)
        msg = (
            f"{theorem} is not an entry theorem of an import {node_id} lists (those are: "
            f"{known}); name one of them, or give the proof term with --term"
        )
        raise IntakeError(msg)
    chosen = [str(m) for m in modules]
    if not chosen:
        for name in owners or sorted(records):
            found = _declared_module(destination / IMPORTS_DIR / name, theorem)
            if found is not None:
                chosen = [found]
                break
    if not chosen:
        msg = (
            f"the module that declares {theorem} is not known: no {DECLARATIONS_FILE} of "
            f"{', '.join(sorted(records))} lists it (the import build writes that file). Run "
            "this after the import build, or name the module with --module"
        )
        raise IntakeError(msg)
    roots = node_imports.roots_for(node_dir)
    stray = [m for m in chosen if not layout.under(m, roots)]
    if stray:
        msg = (
            f"{', '.join(stray)}: not a module of an import {node_id} lists (module roots: "
            f"{', '.join(roots)}); a proof imports modules of its node's imports and no other "
            "(D-4 v3.53)"
        )
        raise IntakeError(msg)
    statement = layout.parse_statement((node_dir / "Statement.lean").read_text(encoding="utf-8"))
    if not isinstance(statement, layout.Statement):
        raise IntakeError(f"{node_id}'s Statement.lean does not parse: {statement.message}")
    body = term if term is not None else theorem
    if not body.strip() or layout.mentions_sorry(body):
        msg = "the proof term is empty or holds a sorry; a proof names a theorem of the import"
        raise IntakeError(msg)
    text = proof_file_text(statement, modules=chosen, term=body)
    problem = paths.check_proof_is_statement(
        statement, text, node_id=node_id, import_roots=roots
    ) or node_imports.artifact_problem(node_dir, PROOF_FILE, text)
    if problem is not None:
        raise IntakeError(f"the proof file would be refused at step 2: {problem.message}")
    proof_path.write_text(text, encoding="utf-8")
    rel = proof_path.resolve().relative_to(graph_root.resolve()).as_posix()
    return ProofFile(target_id, node_id, rel, theorem, body.strip(), tuple(chosen), text)


# --- the notices an import owes (F35-Q14; R3) ---------------------------------------------------


def import_notices_entries(target_id: str, record: dict[str, Any]) -> list[str]:
    """F35-Q14: the notice entries one import record owes, one per source, in the record's
    order: where the files came from and at which commit, the licence they state or the grant
    they are held under (who granted, when, under which licence, for what, and where the grant
    is kept), and the source's own ``notice`` line where the record carries one."""
    out: list[str] = []
    for source in record["sources"]:
        url = str(source["url"])
        where = f"{github_repo(url)} ({url}) at {source['commit']}"
        if str(source.get("path") or ""):
            where += f", {source['path']}"
        grant = source.get("grant")
        if source.get("licence") is not None:
            licence = str(source["licence"])
        elif isinstance(grant, dict):
            licence = (
                f"{grant['licence']}, by grant of {grant['grantor']} on {grant['date']} "
                f"({grant['scope']}; kept: {grant['kept']})"
            )
        else:
            continue  # neither: the import mode refuses it (import-unlicensed), so it owes none
        lines = [
            f"## {target_id}: import {record['name']}, source {source['id']}\n",
            f"- upstream: {where}",
            f"- licence: {licence}",
        ]
        if source.get("notice"):
            lines.append(f"- notice: {source['notice']}")
        out.append("\n".join(lines) + "\n")
    return out


def target_import_notices(target_directory: Path) -> list[str]:
    """Every notice entry the imports merged under ``target_directory`` owe, by import name. A
    directory whose record does not read owes none here and is logged: one import's defect
    never decides whether the graph has products."""
    base = target_directory / IMPORTS_DIR
    if not base.is_dir():
        return []
    entries: list[str] = []
    for directory in sorted(p for p in base.iterdir() if p.is_dir()):
        try:
            record = schemas.load_yaml(directory / IMPORT_RECORD_FILE, IMPORT_RECORD_SCHEMA)
        except (OSError, schemas.SchemaError) as exc:
            log.warning("notices: %s does not read and is left out: %s", directory, exc)
            continue
        entries.extend(import_notices_entries(target_directory.name, record))
    return entries
