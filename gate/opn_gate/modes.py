"""What kind of pull request this is, and what that kind may touch (F07-R3, R9, R10; F08-R2, R5,
R8).

Until F07 every pull request the gate saw was a proof of one node. D-12's other artifacts, D-13's
postmortems, D-31's annexes, D-14's approach records and D-3's explainers all reach the graph the
same way — a pull request — and they need different checks: a proof runs the Lean pipeline, an
append asserts nothing a kernel could check and merges on its schema, an explainer is prose about
an object that already merged. F08 adds the two kinds that change the graph's *structure*: a
proposal, which anyone may make and admission decides (D-29), and a curator record, which only a
listed identity may file (D-8, D-33).

So the diff is classified into exactly one mode before anything else runs:

===============  ==========================================================================
``proof``        the node's ``Proof.lean``, plus appends — the D-4 pipeline (D-12 #1, #2, #3)
``partial``      a ``.lean`` assembly under ``attempts/``, plus appends (D-12 #4, #5) and the
                 witnesses it carries for its holes, ``attempts/<assembly>.<n>.witness``
                 (F07-R23, D-29 v3.24)
``append``       only new postmortems, precheck records, annexes, approach records, revision
                 requests or defect claims (the last two may carry a Lean exhibit, which is
                 elaborated in the sandbox — ``opn_gate.exhibits``)
``explainer``    only new files under ``explainer/`` (D-3), on a node that already has a proof —
                 and, since F15-R8, signature files under ``explainer/signed/``, alone or with
                 new explainers: a real-identity contributor's comprehension claim on one
                 explainer, refused by name when the explainer is absent, the sentence
                 differs, the signature fails or the signer is neither an active steward of
                 the target nor a listed curator (F15-Q4). Since F20-R1, also glosses under
                 ``gloss/`` of a node of any status or of a target's definition modules
                 (D-3 v3.30), checked by ``opn_gate.glosses`` and never built
``proposal``     exactly one new node directory and nothing else — or only ``Witness.lean``
                 on a hole whose slot is unfilled (F08-R2, R5); admission decides, nobody
                 reviews (D-29)
``curator``      status records, or a versioned node ``<id>-v<n>``, by a login listed in the
                 graph's ``curators.json`` (F08-R8); reviewed by a second listed identity when
                 there is one (D-21, D-22). Also a curated target's D-10 posting: its
                 ``target.yaml`` modified alone, ``posting`` null to a posting (F11-R5)
``intake``       a whole new target — ``target.yaml``, ``gate-spec.json``, ``defs/``, the
                 fidelity certificates, a status record and exactly one node, the root — by a
                 listed curator (F11-R2, D-6); the root is admitted, which builds the
                 definitions first, and a second listed identity reviews when there is one
``fidelity``     only new certificates for one subject of an existing curated target, opened by
                 their attestor (F11-R3, D-9): the signature is the review, so nobody else
                 approves it, and it builds nothing
``curator``      … and the graph's ``policy.json``, the steward rule's switch (F15-R3, Q2),
                 flipped either way by a listed curator and nothing else in the same pull
                 request
``steward``      only new steward records — a signed commitment or step-down (F15-R1, R2;
                 D-32 v3.17) — each checked by name and nothing built; the signature binds
                 the record, not the pull request's author (F15-Q8), and the merge is the
                 curator's check of the identity link (F15-Q7). Inside an intake or a
                 curator pull request the records are checked the same way
``proposed-for`` exactly one new ``proposed-for/`` record on one node and nothing else (F18-R8,
                 D-14 v3.26): which node of its target the statement was proposed for, by the
                 node's proposer or a listed curator (``check_proposed_for``). Nothing is built
                 and nothing is derived from it. A proposal may carry its node's first record
``import``       an imported development (F35-R1 to R3, D-38 v3.53): a new
                 ``targets/<id>/imports/<name>/import.yaml`` and the files under its ``src/``,
                 and nothing else, by a listed curator. Read as bytes and never built: the
                 record validates, the tree hashes to what it records, every file is Lean or a
                 licence text supplied by exactly one licensed source, and a merged import is
                 never changed (``check_import``); a correction is a new ``<name>``
===============  ==========================================================================

A diff that fits none of them is rejected at step 2, naming the paths — never guessed at.

Modes are decided from the diff alone, plus one fact the host reports: who opened the pull
request, which the curator rule consults and the certificate rule compares with the attestor
(``check_certificate``). Whether the *submitter* called it a counterexample
or a reduction is in the ``opn-submission`` block (``submission-meta/v1``, F07-R2), and the
artifact checks that consume it are F07-T2's; classification never reads it, because the block is
not evidentiary and the paths are.
"""

from __future__ import annotations

import datetime
import json
import logging
import re
import subprocess
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any, Literal

import yaml

from opn_gate import annex as annexmod
from opn_gate import (
    answers,
    clock,
    closure,
    config,
    defs,
    evidence,
    explanations,
    fidelity,
    glosses,
    imports,
    intake,
    layout,
    ledger,
    panel,
    paths,
    policy,
    qa,
    records,
    schemas,
    sections,
    signed,
    steward,
)
from opn_gate import graph as graphmod
from opn_gate import sources as sourcesmod
from opn_gate.diagnostic import Diagnostic
from opn_gate.paths import Change, Located, Role
from opn_gate.signer import Signer

if TYPE_CHECKING:
    from opn_gate.literature import Record as LiteratureRecord
    from opn_gate.shelving import Record as ShelvingRecord
    from opn_gate.steps.review_step import Standing

Mode = Literal[
    "proof",
    "partial",
    "alternate",
    "append",
    "explainer",
    "proposal",
    "curator",
    "intake",
    "fidelity",
    "steward",
    "proposed-for",
    "registration",
    "display-name",
    # F26-R1 (D-9 v3.39): the review's records, each a mode of its own.
    "review",
    "candidate",
    "review-answer",
    "review-signature",
    "review-job",
    "pair-proof",  # F26-T16 (R8): a contributor's settled pair direction
    "import",  # F35-R2 (D-38 v3.53): an imported development, vendored by a listed curator
    "source",  # F35-T7 (R11; D-37 v3.53): a paper's source text, added whole by a curator
]

#: F25-R5, R6 (D-3, D-10 v3.37): the two records outside the node, each a mode of its own and
#: nothing else's. Explicit rows, placed before every other test in ``classify``, so the mode
#: table's fallthrough (``return "append"`` for whatever is left) can never absorb them — the
#: shape that swallowed the first steward record (log, 2026-09-17).
RECORD_MODES: dict[Role, Mode] = {
    "registration": "registration",
    "display-name": "display-name",
    # F26-R1 (D-9 v3.39): a review's opening, a candidate, an answer and a signature are each a
    # pull request of its own; a test, a question, a pair or an exhibit is the review job's to
    # write (a bot commit, R13), so a pull request carrying one classifies as `review-job` and
    # is refused by name — never absorbed as an append.
    "review": "review",
    "candidate": "candidate",
    "review-answer": "review-answer",
    "review-signature": "review-signature",
    "intent-test": "review-job",
    "review-question": "review-job",
    "pair": "review-job",
    "review-exhibit": "review-job",
    # F26-T16 (R8): a contributor's proof or refutation of one open pair direction, its Lean
    # inline; checked in the sandbox before the merge, re-checked by the job after it.
    "pair-proof": "pair-proof",
}

#: F15-R2, R6; F24-R2, R3: a steward's signed acts on a target, which merge as the steward mode
#: alone or ride with a curator's records — one list, so a new act cannot fall through a mode.
PANEL_ROLES: tuple[Role, ...] = ("steward", "writeup", "motion", "vote")
#: The modes that run the Lean pipeline; the others never build a proof (R9, R10; F08-R2).
BUILDING_MODES: tuple[Mode, ...] = ("proof", "partial", "alternate")
#: The curator's own modes: step 9 is a second listed curator when there is one (F08-R8, D-22),
#: and waived as ``single-curator`` when there is not. An import is taken in as a target is.
CURATOR_REVIEWED_MODES: tuple[Mode, ...] = ("curator", "intake", "import")
#: F08-R8: the graph's role file — the founder's, and the only one at Stage 0 (F08 §7).
CURATORS_FILE = "curators.json"
#: F08-R8, D-22: why step 9 is not asked of a curator PR while the founder is the only curator.
WAIVER_SINGLE_CURATOR = "single-curator"
#: F08-Q2: the one status a proposer may give their own new node.
PROPOSAL_STATUS = "speculative"
#: D-4 v3.11: step 9 is a property of the statement. For these modes — every kernel-checked
#: artifact of D-12 alike — the root's certificate or registry provenance stands in for a
#: person; an alternate asks no step 9 at all (v3.13), and curator records keep F08-R8's rule.
STATEMENT_REVIEW_MODES: tuple[Mode, ...] = ("proof", "partial")
#: D-4 v3.11: the rung the root's certificate must reach ("at least screened-and-signed").
STEP9_GRADE = fidelity.SIGNED_FROM
#: F14-R5 (Mike, 2026-09-14): registry provenance alone no longer satisfies step 9; a root's
#: recorded catalog evidence at the configured minimum does (``step9_evidence``).
#: What stood in for the review; ``pr-approval`` is the person D-4 asks for otherwise.
#: D-4 v3.20: ``intermediate`` and ``calibration`` are not things that stood in for a person —
#: they are why no person was asked: the artifact settles no root, or the target claims nothing
#: new. Recorded all the same, so an attestation never reads as if a review had happened.
StatementBasis = Literal["certificate", "provenance", "intermediate", "calibration"]
ReviewKind = Literal["certificate", "provenance", "intermediate", "calibration", "pr-approval"]
NOT_ASKED_INTERMEDIATE: StatementBasis = "intermediate"
NOT_ASKED_CALIBRATION: StatementBasis = "calibration"

log = logging.getLogger(__name__)

#: What a file looked like at the pull request's base commit: its bytes, or ``None`` when it did
#: not exist. Only the witness-completion rule needs the base (F08-R5): whether a hole's slot was
#: still unfilled is a fact about the tree *before* the change, and the head no longer has it.
BaseReader = Callable[[str], bytes | None]

_FRONT_MATTER_RE = re.compile(r"\A---[ \t]*\r?\n(?P<yaml>.*?)\r?\n---[ \t]*\r?\n", re.S)


@dataclass(frozen=True)
class Curators:
    """``curators.json`` (F08-R8): ``{identities: [{pseudonym, github_login}]}``."""

    identities: tuple[tuple[str, str], ...] = ()  # (pseudonym, github_login)

    @property
    def logins(self) -> frozenset[str]:
        return frozenset(login for _, login in self.identities)

    def pseudonym_of(self, login: str) -> str | None:
        for pseudonym, listed in self.identities:
            if listed == login:
                return pseudonym
        return None


class CuratorsError(ValueError):
    """``curators.json`` is present but is not the role file R8 describes."""


def load_curators(graph_root: Path) -> Curators:
    """The graph's curator list, or an empty one when the graph has no ``curators.json``.

    Checked at the boundary (conventions §4) but not by a published schema: the file is a role
    list the founder owns (F08 §7), not a record of the mathematics, so D-34's versioning does not
    reach it — and adding a schema would put it in ``info.json``'s index for no consumer.
    """
    path = graph_root / CURATORS_FILE
    if not path.is_file():
        return Curators()
    try:
        data = path.read_bytes()
    except OSError as exc:
        msg = f"{CURATORS_FILE} is not readable JSON: {exc}"
        raise CuratorsError(msg) from exc
    return parse_curators(data)


def parse_curators(data: bytes | None) -> Curators:
    """``curators.json``'s bytes as the role file, or an empty list for ``None`` (no file) — for
    the file as it stood on a pull request's base (F23-R9)."""
    if data is None:
        return Curators()
    try:
        doc = json.loads(data)
    except ValueError as exc:
        msg = f"{CURATORS_FILE} is not readable JSON: {exc}"
        raise CuratorsError(msg) from exc
    identities = doc.get("identities") if isinstance(doc, dict) else None
    if not isinstance(identities, list):
        msg = f"{CURATORS_FILE} must be an object with an `identities` list (F08-R8)"
        raise CuratorsError(msg)
    out: list[tuple[str, str]] = []
    for entry in identities:
        if not (
            isinstance(entry, dict)
            and isinstance(entry.get("pseudonym"), str)
            and isinstance(entry.get("github_login"), str)
            and entry["pseudonym"]
            and entry["github_login"]
        ):
            msg = f"{CURATORS_FILE}: each identity is {{pseudonym, github_login}}, got {entry!r}"
            raise CuratorsError(msg)
        out.append((entry["pseudonym"], entry["github_login"]))
    return Curators(tuple(out))


@dataclass(frozen=True)
class Classification:
    """What the diff is. ``mode`` is ``None`` exactly when ``problems`` says why it is nothing."""

    mode: Mode | None
    target_id: str | None
    node_id: str | None
    located: tuple[Located, ...] = ()
    problems: tuple[Diagnostic, ...] = ()
    #: The node directory admission runs on (F08-R1): a proposal's, or a curator's versioned node.
    admit: str | None = None
    #: Who may give step 9's approval. ``None`` means any non-author (D-4); a curator PR names the
    #: other listed identities (F08-R8), and an empty tuple is the founding-team waiver (D-22).
    reviewers: tuple[str, ...] | None = None
    #: The login that opened the pull request, as the host reported it. Only the certificate
    #: rule reads it after classification (a certificate is its attestor's own act, F11-R3);
    #: it is the host's fact, not a finding, so ``as_dict`` does not publish it.
    author: str | None = None
    #: Each existing ``Proof.lean`` the diff modifies. Whether that is allowed depends on the
    #: node's tutorial flag, which only ``check`` can read (D-3 v3.13, D-27); not published.
    replaced: tuple[str, ...] = ()
    #: D-4 v3.11: what satisfies step 9 in place of a person for a proof or a partial — the
    #: root's certificate or its registry provenance — and the reference the attestation records.
    #: Read from the graph (``with_statement_review``), since the diff alone cannot say.
    review_basis: StatementBasis | None = None
    review_reference: str | None = None
    #: F20-T6: whether the pull request was opened by the network's service (its App's login,
    #: ``config.service_login``), which acts for the identity it wrote into the record's own
    #: ``author``. The host's fact, like ``author``; not published.
    by_service: bool = False
    #: F26-R12 (D-4 v3.39): where the target's formalization review stands, in the words a verdict
    #: names it by, for a proof or partial whose step 9 read it; ``None`` when no review was read.
    review_state: str | None = None
    #: F26-R12: why step 9 holds this proof — the review is incomplete and no catalog evidence
    #: stands in. ``check`` reports it, so the pull request is refused before any sandbox.
    review_held: Diagnostic | None = None

    @property
    def ok(self) -> bool:
        return self.mode is not None

    @property
    def needs_gate(self) -> bool:
        """Whether the D-4 proof pipeline runs. Appends and explainers assert nothing (R9, R10);
        a proposal is admitted, not proved (F08-R2)."""
        return self.mode in BUILDING_MODES

    @property
    def needs_admission(self) -> bool:
        """Whether admission runs in the sandbox on a new node directory (F08-R2, R8)."""
        return self.admit is not None

    @property
    def needs_review(self) -> bool:
        """Step 9 is a review of a *statement's* claim; an append makes none (F07-Q4), a
        proposal is admitted mechanically (D-29), and a curator record needs a second curator
        only when there is one (F08-R8)."""
        if self.mode in CURATOR_REVIEWED_MODES:
            return bool(self.reviewers)
        if self.mode == "alternate":
            # D-4 v3.13: the statement met step 9 when the first proof merged, and a later proof
            # changes no verdict, status, dependency or credit (D-25, F07-Q20).
            return False
        if self.mode in STATEMENT_REVIEW_MODES and self.review_basis is not None:
            return False  # D-4 v3.11: the statement's certificate or provenance is the review
        return self.mode in BUILDING_MODES

    @property
    def review_kind(self) -> ReviewKind | None:
        """What satisfies step 9: a person's approval when one is asked, the root's certificate
        or provenance when it stands in (D-4 v3.11), and ``None`` where step 9 is not asked."""
        if self.needs_review:
            return "pr-approval"
        if self.mode in STATEMENT_REVIEW_MODES or self.mode == "alternate":
            # F07-T38: an alternate is not asked (v3.13) and says why, as v3.20's words do
            return self.review_basis
        return None

    @property
    def review_waived(self) -> str | None:
        """Why step 9 is not asked when the mode would otherwise ask it — for the record."""
        if self.mode in CURATOR_REVIEWED_MODES and not self.reviewers:
            return WAIVER_SINGLE_CURATOR
        return None

    def as_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "target": self.target_id,
            "node": self.node_id,
            "needs_gate": self.needs_gate,
            "needs_admission": self.needs_admission,
            "admit": self.admit,
            "needs_review": self.needs_review,
            "reviewers": None if self.reviewers is None else list(self.reviewers),
            "review_waived": self.review_waived,
            "review_kind": self.review_kind,
            "review_reference": (
                self.review_reference if self.review_kind in ("certificate", "provenance") else None
            ),
            "review_state": self.review_state,
            "problems": [d.as_dict() for d in self.problems],
        }


def with_statement_review(
    graph_root: Path,
    classification: Classification,
    *,
    minimum: int = config.DEFAULT_STEP9_MIN_SCORE,
) -> Classification:
    """D-4 step 9 (F14-R5): for a proof or a partial it is satisfied by the root's certificate,
    else by the root's recorded catalog evidence scoring ``minimum`` or more, else by a
    non-author's approval — decided from the checkout. Where a statement came from is not evidence
    that it says what the conjecture says, so registry provenance alone no longer stands in
    (F07-T17 narrowed; Mike, 2026-09-14).

    The checkout is the pull request's merge commit, and a building mode's diff cannot add a
    certificate or an evidence record or modify ``target.yaml`` (each makes it ``mode-mixed``), so
    what is read here is what stood on the base: nobody vouches for the statement in the pull
    request that proves it.
    """
    if classification.mode == "alternate" and classification.target_id is not None:
        # F07-T38: an alternate settles nothing (its node is proved), so the post-merge record says
        # which of v3.20's reasons applies; without one the job's --review-kind had nothing to take.
        return replace(classification, review_basis=alternate_basis(graph_root, classification))
    if classification.mode not in STATEMENT_REVIEW_MODES or classification.target_id is None:
        return classification
    target_dir = graph_root / "targets" / classification.target_id
    not_asked = step9_not_asked(graph_root, classification)
    if not_asked is not None:
        # D-4 v3.39: intermediate work never waits, so the review is not even read
        return replace(classification, review_basis=not_asked, review_reference=None)
    from opn_gate.steps import review_step  # noqa: PLC0415 — the steps package imports modes

    review_standing = review_step.standing(target_dir)
    if review_standing is not None:
        return with_review(classification, target_dir, review_standing, minimum=minimum)
    return without_review(classification, target_dir, minimum=minimum)


def without_review(
    classification: Classification,
    target_dir: Path,
    *,
    minimum: int = config.DEFAULT_STEP9_MIN_SCORE,
) -> Classification:
    """F26-Q7: step 9 for a proof that would settle the root of a target with no review — the rule
    it had before v3.39, exactly: the root's certificate, else catalog evidence, else a person."""
    certificate = root_certificate(target_dir)
    if certificate is not None:
        return replace(classification, review_basis="certificate", review_reference=certificate)
    recorded = step9_evidence(target_dir, minimum)
    if recorded is not None:
        # F14-R6: recorded as provenance, so the attestation schema and an older pin still read it.
        return replace(classification, review_basis="provenance", review_reference=recorded)
    return classification


def with_review(
    classification: Classification,
    target_dir: Path,
    standing: Standing,
    *,
    minimum: int = config.DEFAULT_STEP9_MIN_SCORE,
) -> Classification:
    """F26-R12 (D-4 v3.39): step 9 for a proof that would settle the root of a target with a
    review. Two bases, each its own function: the review complete at ``screened-and-signed`` or
    above (``review_step.standing``, recorded as a ``certificate``: the review earns the D-9 grade),
    else v3.15's catalog evidence (``step9_evidence``, recorded as ``provenance``, as F14-R6 does),
    which the automated stages never hold. Neither: step 9 holds, and the verdict names the
    review's state. A person's approval does not stand in for an incomplete review."""
    from opn_gate.steps import review_step  # noqa: PLC0415 — the steps package imports modes

    if standing.satisfies:
        return replace(
            classification,
            review_basis="certificate",
            review_reference=standing.reference,
            review_state=standing.words,
        )
    recorded = step9_evidence(target_dir, minimum)
    if recorded is not None:
        return replace(
            classification,
            review_basis="provenance",
            review_reference=recorded,
            review_state=standing.words,
        )
    return replace(
        classification,
        review_state=standing.words,
        review_held=review_step.held(target_dir.name, standing, minimum=minimum),
    )


def alternate_basis(graph_root: Path, classification: Classification) -> StatementBasis:
    """Why an alternate asks no review: ``calibration`` on a calibration target, else
    ``intermediate`` (it settles nothing: the node it proves is already proved)."""
    from opn_gate import intake  # noqa: PLC0415

    assert classification.target_id is not None
    target_dir = graph_root / "targets" / classification.target_id
    try:
        if intake.is_calibration(intake.load_doc(target_dir)):
            return NOT_ASKED_CALIBRATION
    except (ValueError, OSError) as exc:
        log.warning(
            "step 9: %s does not load; the alternate is intermediate: %s", target_dir.name, exc
        )
    return NOT_ASKED_INTERMEDIATE


def step9_not_asked(graph_root: Path, classification: Classification) -> StatementBasis | None:
    """D-4 v3.20 (F07-T24): why step 9 is not asked of this proof or partial at all, or ``None``
    when it is. The review is a mathematician confirming that the Lean statement says what the
    conjecture says, at the moment the conjecture would be called settled, so it is asked only of
    an artifact that settles the target: a proof on the root, or on a ``resolves`` variant (D-30:
    it implies the root) while the root is still open. A skeleton settles nothing (D-12 v3.19),
    and neither does a hole, a crux, or a variant beneath a closed root. A calibration target
    (``target.yaml``, curator-only and unmodifiable by a proof's diff) is a result already in the
    literature and asks nothing, as the tutorial node does not (D-27).

    Read from the checkout, like the certificate. A graph that does not load answers ``None``:
    the review stays asked, because nothing stands in for a person on a guess (C7)."""
    from opn_gate import graph as graphmod  # noqa: PLC0415 — graph imports records
    from opn_gate import intake  # noqa: PLC0415

    assert classification.target_id is not None
    target_dir = graph_root / "targets" / classification.target_id
    try:
        if intake.is_calibration(intake.load_doc(target_dir)):
            return NOT_ASKED_CALIBRATION
        if classification.mode == "partial":
            return NOT_ASKED_INTERMEDIATE
        tg = graphmod.load_target(graph_root, classification.target_id)
    except (ValueError, OSError) as exc:  # SchemaError, GraphError, IntakeError: a graph defect
        log.warning("step 9: %s does not load, so a review is asked: %s", target_dir.name, exc)
        return None
    node = tg.nodes.get(classification.node_id or "")
    root_open = tg.statuses.get(tg.root) not in graphmod.RESOLVED_STATUSES
    settles = (
        node is None
        or node.node_id == tg.root
        or (node.relation in ("resolves", "refutes") and root_open)
    )
    # ``resolves`` while the root is open is a proof of the root by another road, and ``refutes``
    # (D-30 v3.46, F28-T10) a refutation of it by one; a node the graph does not carry is treated
    # as if it settled, so the review stays asked (C7).
    return None if settles else NOT_ASKED_INTERMEDIATE


def root_vouched(target_dir: Path, *, minimum: int = config.DEFAULT_STEP9_MIN_SCORE) -> str | None:
    """F28-T8 (D-12 v3.42): what vouches for the root's statement, by step 9's own rules, or
    ``None``: a calibration target is never asked (``calibration``); a target with a review needs
    it complete (``certificate``) or catalog evidence (``provenance``); one without needs the
    root's certificate (``certificate``) or catalog evidence (``provenance``). A root proved by
    closure reads proved only with one of these, since that is the moment the conjecture would
    read settled; a person vouches by the same records (a certificate, a completed review)."""
    from opn_gate import intake  # noqa: PLC0415 — intake imports modes
    from opn_gate.steps import review_step  # noqa: PLC0415 — the steps package imports modes

    try:
        if intake.is_calibration(intake.load_doc(target_dir)):
            return "calibration"
    except (ValueError, OSError) as exc:
        log.warning("root vouching: %s does not load: %s", target_dir.name, exc)
    standing = review_step.standing(target_dir)
    if standing is not None:
        if standing.satisfies:
            return "certificate"
        return "provenance" if step9_evidence(target_dir, minimum) is not None else None
    if root_certificate(target_dir) is not None:
        return "certificate"
    if step9_evidence(target_dir, minimum) is not None:
        return "provenance"
    return None


def root_certificate(target_dir: Path) -> str | None:
    """The newest counting signature on the root, as ``fidelity/<file>``, when the root's grade is
    at least ``screened-and-signed`` — counting as F11-R3 counts: ``fidelity/v2`` pinned to the
    root as it stands (F11-T9), the latest one's grade. ``None`` otherwise, and when the
    certificates or the root cannot be read (C7: nothing stands in for a person on a guess)."""
    try:
        certs = fidelity.load(target_dir).get(fidelity.ROOT_SUBJECT, [])
        if not certs:
            return None
        counted = fidelity.counting(certs, fidelity.current_hash(target_dir, fidelity.ROOT_SUBJECT))
    except (ValueError, OSError) as exc:  # SchemaError, QaError, GraphError: a graph defect
        log.warning("step 9: the root certificates of %s do not read: %s", target_dir.name, exc)
        return None
    if not fidelity.meets(fidelity.grade_of(counted), STEP9_GRADE):
        return None
    newest = [cert for cert in counted if cert.signs][-1]
    return f"{fidelity.FIDELITY_DIR}/{newest.path.name}"


def step9_evidence(target_dir: Path, minimum: int = config.DEFAULT_STEP9_MIN_SCORE) -> str | None:
    """F14-R3, R5, R6: the newest evidence record pinned to the root as it stands, as the reference
    an attestation cites, when it scores ``minimum`` or more; ``None`` otherwise, and when the
    records or the root cannot be read (C7: nothing stands in for a person on a guess)."""
    try:
        record = evidence.current(target_dir)
    except (ValueError, OSError) as exc:  # SchemaError, EvidenceError, QaError: a graph defect
        log.warning("step 9: the evidence records of %s do not read: %s", target_dir.name, exc)
        return None
    if record is None or record.score < minimum:
        return None
    return record.reference()


def classify(  # noqa: PLR0911, PLR0912 — one return and one branch per rejection
    changes: Iterable[Change],
    *,
    author: str | None = None,
    curators: Curators | None = None,
    graph_root: Path | None = None,
    service_login: str | None = config.DEFAULT_SERVICE_LOGIN,
) -> Classification:
    """R3, F08-R2, R8: the diff's one mode, or the reasons it is not a submission at all.

    ``author`` is the login that opened the pull request, as the host reports it; ``curators`` is
    the graph's role file. Both are consulted only when the diff is curator-shaped.

    ``graph_root``, the checkout, is read for one fact the path cannot give: what a withdrawal
    withdraws. A withdrawal of a gloss or explainer version (F20-R7) is its author's, a steward's
    or a curator's and rides the explainer mode; every other withdrawal stays a curator record
    (F08-T31). Without a checkout every withdrawal is read as a curator's, the stricter reading.

    ``service_login`` is the login the network's service opens pull requests as (F20-T6): such a
    pull request acts for the identity the service wrote into the record's ``author``, which is
    how the explainer mode's role rules then read it (``acting_names``).
    """
    changes = list(changes)
    if not changes:
        return _rejected([Diagnostic("mode-empty", "the pull request changes no file")])

    located: list[Located] = []
    problems: list[Diagnostic] = []
    for change in changes:
        problems.extend(_locate_change(change, located))
    if problems:
        return _rejected(problems)

    targets = sorted({loc.target_id for loc in located})
    if len(targets) > 1:
        return _rejected(
            [
                Diagnostic(
                    "mode-multi-target",
                    f"a submission touches one target; this one touches {', '.join(targets)}",
                    {"targets": targets},
                )
            ]
        )
    target_id = targets[0]

    # F25-R5, R6: a registration or a display name is a pull request of its own.
    roles_present = {loc.role for loc in located}
    # F35-T7 (R11): so is a source directory, added whole by a listed curator.
    if roles_present & set(paths.SOURCE_ROLES):
        return _classify_source(located, target_id, roles_present, author, curators or Curators())
    if roles_present & set(RECORD_MODES):
        return _classify_record(located, target_id, roles_present, author, service_login)
    # F35-R2: an imported development is a pull request of its own, and a curator's.
    if roles_present & set(paths.IMPORT_ROLES):
        return _classify_import(
            located, target_id, roles_present, author=author, curators=curators or Curators()
        )

    # A new node directory is one whose definition files are added; a status record outside
    # every new directory, or a versioned directory, is a curator's act (F08-R8).
    new_dirs = sorted({loc.node_id for loc in located if loc.role == "node" and loc.node_id})
    versions_withdrawn = {
        loc.path
        for loc in located
        if loc.role == "withdrawal"
        and graph_root is not None
        and withdraws_version(graph_root, loc.path)
    }
    curator_records = [
        loc
        for loc in located
        if loc.role in paths.CURATOR_ROLES
        and loc.node_id not in new_dirs
        and loc.path not in versions_withdrawn
    ]
    if any(loc.role in paths.INTAKE_ROLES for loc in located):
        # A target's own files arrive whole in its intake (F11-R2); after it, exactly two of them
        # change again, each in a pull request of its own (F11-R5): the record takes its posting,
        # and a signer adds certificates (F11-R3). Anything else is an intake, or a mixture.
        roles = {loc.role for loc in located}
        added = {c.path for c in changes if c.status == "A"}
        adds_record = any(loc.role == "target-record" and loc.path in added for loc in located)
        if roles == {"definition"}:
            # F11-R15: definitions alone are a curator's addition to a target that exists.
            return _classify_definitions(
                located, target_id, author=author, curators=curators or Curators()
            )
        if adds_record or roles & {"gate-spec", "definition"}:
            return _classify_intake(
                located,
                changes,
                target_id,
                new_dirs,
                author=author,
                curators=curators or Curators(),
            )
        if roles == {"target-record"}:
            return _classify_posting(
                located, target_id, author=author, curators=curators or Curators()
            )
        if roles == {"fidelity"}:
            return _classify_certificate(located, target_id, author=author)
        return Classification(
            None,
            target_id,
            None,
            tuple(located),
            (
                Diagnostic(
                    "mode-mixed",
                    "a target's posting (target.yaml) and a signer's fidelity certificates are "
                    "each a pull request of their own, carrying nothing else (F11-R3, R5); this "
                    "one mixes: " + ", ".join(sorted(roles)),
                    {"roles": sorted(roles)},
                ),
            ),
        )
    if curator_records or any(paths.is_versioned(n) for n in new_dirs):
        return _classify_curator(
            located, changes, target_id, new_dirs, author=author, curators=curators or Curators()
        )
    # F15-R2, R6: steward records and write-up records alone are the steward mode — both are a
    # steward's signed acts — whoever opened the pull request (Q8); brought by anything else
    # that is not an intake or a curator record, they are a mixture.
    if all(loc.role in PANEL_ROLES for loc in located):
        return Classification("steward", target_id, None, tuple(located), author=author)

    nodes = sorted({loc.node_id for loc in located if loc.node_id is not None})
    if len(nodes) > 1:
        return _rejected(
            [
                Diagnostic(
                    "mode-multi-node",
                    "a submission touches one node (D-2, D-3); this one touches "
                    + ", ".join(nodes),
                    {"nodes": nodes},
                )
            ]
        )
    node_id = nodes[0] if nodes else None

    roles = {loc.role for loc in located}
    mode = _mode_for(roles)
    if mode is None:
        return Classification(None, target_id, node_id, tuple(located), (_mixed(roles),))
    pointers = [loc.path for loc in located if loc.role == "proposed-for"]
    if len(pointers) > 1:
        multiple = Diagnostic(
            "proposed-for-multiple",
            f"a pull request adds one proposed-for record (F18-R8; the latest is the one shown); "
            f"this one adds {len(pointers)}: " + ", ".join(pointers),
            {"paths": pointers},
        )
        return Classification(None, target_id, node_id, tuple(located), (multiple,))
    alternates = [loc.path for loc in located if loc.role == "alternate"]
    if len(alternates) > 1:
        multiple = Diagnostic(
            "alternate-multiple",
            f"a pull request adds one alternate proof (D-25); this one adds {len(alternates)}: "
            + ", ".join(alternates),
            {"paths": alternates},
        )
        return Classification(None, target_id, node_id, tuple(located), (multiple,))
    admit = node_id if mode == "proposal" else None
    modified = {c.path for c in changes if c.status == "M"}
    replaced = tuple(loc.path for loc in located if loc.role == "proof" and loc.path in modified)
    # F18-R8: who may write a proposed-for record is ``check_proposed_for``'s question, and the
    # curator half of it is the host's fact, so it rides on the classification. F20-R6, R7: so
    # is the steward-or-curator half of superseding a signed version and of a withdrawal.
    # F08-T40: and the opener of an SSH-signed literature confirmation (D-32 v3.35), which is
    # the signer's act as a gloss signature is (``check_literature_record``).
    # F31-R1 (D-14 v3.47): and of an SSH-signed shelving record (``check_shelving_record``).
    # F38-R4 (D-3 v3.54): and of an SSH-signed explanation signature, the signer's act too.
    # F40-R19 (D-3 v3.57): and of an SSH-signed signature on an answer, read the same way.
    literature = any(
        loc.role
        in ("literature", "shelving", "explanation-signature", "explanation-answer-signature")
        for loc in located
    )
    who = author if pointers or literature or mode == "explainer" else None
    return Classification(
        mode,
        target_id,
        node_id,
        tuple(located),
        admit=admit,
        replaced=replaced,
        author=who,
        by_service=mode == "explainer" and author is not None and author == service_login,
    )


def _classify_record(
    located: list[Located],
    target_id: str,
    roles: set[Role],
    author: str | None,
    service_login: str | None,
) -> Classification:
    """F25-R5, R6: the one record role present is the mode, when nothing else rides with it. Who
    the pull request acts for is the check's question (``check_registration``,
    ``check_display_name``): the opener, or, when the service opened it, the record's own author
    (F18-Q7's precedent, ``acting_names``)."""
    if len(roles) > 1:
        return Classification(None, target_id, None, tuple(located), (_mixed(roles),))
    (role,) = roles
    if role == "pair-proof" and len(located) > 1:
        # F26-T17 (R8): one direction per pull request, so the queue, the job's re-check and the
        # review line stay one to one with the work.
        listed = sorted(loc.path for loc in located)
        return Classification(
            None,
            target_id,
            None,
            tuple(located),
            (
                Diagnostic(
                    "pair-proof-multiple",
                    f"a pull request adds one pair-proof record, one direction (F26-R8); this one "
                    f"adds {len(listed)}: " + ", ".join(listed),
                    {"paths": listed},
                ),
            ),
        )
    return Classification(
        RECORD_MODES[role],
        target_id,
        None,
        tuple(located),
        author=author,
        by_service=author is not None and author == service_login,
    )


def _classify_import(
    located: list[Located],
    target_id: str,
    roles: set[Role],
    *,
    author: str | None,
    curators: Curators,
) -> Classification:
    """F35-R2 (D-38 v3.53): import records and vendored files, alone, by a listed curator.

    Every change is an addition under ``imports/<name>/``: ``_locate_change`` has already
    refused a modification or deletion (``import-immutable``) and a file that is neither the
    record nor under ``src/`` (``import-path``). The shape and the author are all the diff can
    say; the record, the tree's hash, the file kinds, the licences and whether the directory is
    already merged or attested are ``check_import``'s, which reads the tree. Nothing is built
    and nothing is admitted: the development is built once, by the import build (R4).
    """
    if not roles <= set(paths.IMPORT_ROLES):
        return Classification(None, target_id, None, tuple(located), (_mixed(roles),))
    if author is None or author not in curators.logins:
        who = "unknown" if author is None else repr(author)
        return Classification(
            None,
            target_id,
            None,
            tuple(located),
            (
                Diagnostic(
                    "curator-unlisted",
                    f"a development is imported by a curator (D-38, F35-R2) and the pull "
                    f"request's author ({who}) is not listed in {CURATORS_FILE}",
                    {"author": author, "listed": sorted(curators.logins)},
                ),
            ),
        )
    reviewers = tuple(sorted(curators.logins - {author}))
    return Classification(
        "import", target_id, None, tuple(located), reviewers=reviewers, author=author
    )


def _classify_source(
    located: list[Located],
    target_id: str,
    roles: set[Role],
    author: str | None,
    curators: Curators,
) -> Classification:
    """F35-T7 (R11; D-37 v3.53): one or more source directories, each arriving whole — its
    ``source.yaml`` and its files in the same pull request — with nothing else, opened by a
    listed curator. Every path here is an addition (``_locate_change`` refused the rest), so a
    directory whose record is not among them already has one: it merged, and is immutable."""
    if not roles <= set(paths.SOURCE_ROLES):
        return Classification(None, target_id, None, tuple(located), (_mixed(roles),))
    directory = {loc.path: "/".join(loc.path.split("/")[:4]) for loc in located}
    with_record = {directory[loc.path] for loc in located if loc.role == "source-record"}
    stray = sorted(loc.path for loc in located if directory[loc.path] not in with_record)
    if stray:
        return Classification(
            None,
            target_id,
            None,
            tuple(located),
            (
                Diagnostic(
                    "source-not-whole",
                    f"{', '.join(stray[:5])}: a source directory arrives whole, with its "
                    f"{paths.SOURCE_RECORD_FILE}, and is never added to afterwards (F35-R11); "
                    "a changed text is a new source under its own hash",
                    {"paths": stray},
                ),
            ),
        )
    if author is None or author not in curators.logins:
        who = "unknown" if author is None else repr(author)
        return Classification(
            None,
            target_id,
            None,
            tuple(located),
            (
                Diagnostic(
                    "curator-unlisted",
                    f"a paper's source text is added by a curator (F35-R11) and the pull "
                    f"request's author ({who}) is not listed in {CURATORS_FILE}",
                    {"author": author, "listed": sorted(curators.logins)},
                ),
            ),
        )
    return Classification("source", target_id, None, tuple(located), author=author)


def _classify_curator(  # noqa: PLR0913 — the diff, its located paths and the host's one fact
    located: list[Located],
    changes: list[Change],
    target_id: str,
    new_dirs: list[str],
    *,
    author: str | None,
    curators: Curators,
) -> Classification:
    """F08-R8: status records and versioned nodes, by a listed login, reviewed by another one.

    A curator PR may touch several nodes — D-8's revision marks the old node superseded and each
    dependent stale in the same change — so the one-node scope rule does not apply; the one-target
    rule still does. What it may do to those nodes is *add records*: a node's own files are
    immutable once merged (D-3), so any node file outside the one new versioned directory — a
    modified witness, a deleted relation, a witness added to an existing hole, which is a
    proposal (F08-R5) — is refused before the author is asked (F08-Q18).
    """
    roles = {loc.role for loc in located}
    # F15-R2, R6: a curator may carry a steward's signed record or a write-up record (Q8);
    # each is checked like any other.
    allowed = set(paths.NODE_ROLES) | set(paths.CURATOR_ROLES) | set(PANEL_ROLES)
    if "qa-record" in roles:
        # F12-R4: the screen's own claim rides with the QA record that produced it; the claim is
        # then held to being a screen-finding (``check_defect_claim``), not a contributor's.
        allowed.add("defect-claim")
    if "drift-record" in roles:
        # F12-R11: the watcher's revision request rides with the drift record that opened it,
        # held to the upstream-drift class (``check_revision_request``).
        allowed.add("revision-request")
    if not roles <= allowed:
        return Classification(None, target_id, None, tuple(located), (_mixed(roles),))
    node_roles = set(paths.NODE_ROLES)
    # F12-R10: the attempts ledger is the one curator file that grows in place.
    growing = {loc.path for loc in located if loc.role in paths.MODIFIABLE_ROLES}
    touched = sorted(
        {loc.path for loc in located if loc.role in node_roles and loc.node_id not in new_dirs}
        | {c.path for c in changes if c.status != "A" and c.path not in growing}
    )
    if touched:
        return Classification(
            None,
            target_id,
            None,
            tuple(located),
            (
                Diagnostic(
                    "mode-mixed",
                    f"{', '.join(touched)}: a curator pull request adds status records and at "
                    "most one versioned node directory (F08-R8); an existing node's files are "
                    "immutable (D-3), and a witness for a hole is a proposal (F08-R5)",
                    {"paths": touched},
                ),
            ),
        )
    unversioned = [n for n in new_dirs if not paths.is_versioned(n)]
    if unversioned:
        return Classification(
            None,
            target_id,
            None,
            tuple(located),
            (
                Diagnostic(
                    "mode-mixed",
                    f"{', '.join(unversioned)}: a new node is a proposal like anyone else's "
                    "(D-29, F08-Q3) and belongs in its own pull request; a curator pull request "
                    "adds status records and versioned nodes only (F08-R8)",
                    {"nodes": unversioned},
                ),
            ),
        )
    if len(new_dirs) > 1:
        return Classification(
            None,
            target_id,
            None,
            tuple(located),
            (
                Diagnostic(
                    "mode-multi-node",
                    "a revision adds one versioned node (D-8); this one adds "
                    + ", ".join(new_dirs),
                    {"nodes": new_dirs},
                ),
            ),
        )
    if author is None or author not in curators.logins:
        who = "unknown" if author is None else repr(author)
        return Classification(
            None,
            target_id,
            None,
            tuple(located),
            (
                Diagnostic(
                    "curator-unlisted",
                    f"status records and versioned nodes are a curator's act (D-8, D-29, D-33) and "
                    f"the pull request's author ({who}) is not listed in {CURATORS_FILE}",
                    {"author": author, "listed": sorted(curators.logins)},
                ),
            ),
        )
    admit = new_dirs[0] if new_dirs else None
    nodes = sorted({loc.node_id for loc in located if loc.node_id is not None})
    node_id = admit or (nodes[0] if len(nodes) == 1 else None)
    reviewers = tuple(sorted(curators.logins - {author}))
    return Classification(
        "curator", target_id, node_id, tuple(located), admit=admit, reviewers=reviewers
    )


def _classify_intake(  # noqa: PLR0913 — one return per refusal; the diff and the host's fact
    located: list[Located],
    changes: list[Change],
    target_id: str,
    new_dirs: list[str],
    *,
    author: str | None,
    curators: Curators,
) -> Classification:
    """F11-R2 (D-6): a curated target enters whole, by a listed curator, and its root is admitted.

    The pull request adds the target's record, its gate-spec, its definitions, the certificates
    intake wrote and its status record, plus exactly one node directory — the root — and
    nothing else: no proof, no append, no second node. Everything is an addition, since the
    target did not exist. The root is admitted in the sandbox like a proposal's node, and
    admission builds ``defs/`` before the root's Context, so the definitions are checked by the
    same act (F11-Q13). D-6's artifact rules on the record itself are ``intake new``'s and run
    where the curator ran it; the gate's step here is the shape and the author.
    """
    roles = {loc.role for loc in located}
    # F14-R4: an import may carry the root's catalog evidence and the attempts its row names.
    # F15-R13, Q8: a proposal's intake carries the proposer's steward record, signed offline.
    allowed = (
        set(paths.INTAKE_ROLES)
        | set(paths.NODE_ROLES)
        | {
            "target-status",
            "statement-evidence",
            "attempts-ledger",
            "steward",
        }
    )
    if not roles <= allowed:
        return Classification(None, target_id, None, tuple(located), (_mixed(roles),))
    modified = sorted(c.path for c in changes if c.status != "A")
    if modified:
        return Classification(
            None,
            target_id,
            None,
            tuple(located),
            (
                Diagnostic(
                    "mode-mixed",
                    f"{', '.join(modified)}: an intake adds a target that did not exist; nothing "
                    "in it is a modification (F11-R2, D-3)",
                    {"paths": modified},
                ),
            ),
        )
    for role, name in (("target-record", "target.yaml"), ("gate-spec", "gate-spec.json")):
        if role not in roles:
            return Classification(
                None,
                target_id,
                None,
                tuple(located),
                (
                    Diagnostic(
                        "intake-incomplete",
                        f"an intake adds targets/{target_id}/{name}; this one does not (F11-R2)",
                        {"missing": name},
                    ),
                ),
            )
    if len(new_dirs) != 1:
        return Classification(
            None,
            target_id,
            None,
            tuple(located),
            (
                Diagnostic(
                    "intake-root",
                    "an intake adds exactly one node, the root (F11-R2, D-6); this one adds "
                    + (", ".join(new_dirs) if new_dirs else "none"),
                    {"nodes": new_dirs},
                ),
            ),
        )
    if author is None or author not in curators.logins:
        who = "unknown" if author is None else repr(author)
        return Classification(
            None,
            target_id,
            None,
            tuple(located),
            (
                Diagnostic(
                    "curator-unlisted",
                    f"a target is taken in by a curator (D-6, F11-R2) and the pull request's "
                    f"author ({who}) is not listed in {CURATORS_FILE}",
                    {"author": author, "listed": sorted(curators.logins)},
                ),
            ),
        )
    root = new_dirs[0]
    reviewers = tuple(sorted(curators.logins - {author}))
    return Classification(
        "intake", target_id, root, tuple(located), admit=root, reviewers=reviewers
    )


def definitions_added(changes: Iterable[Change]) -> list[Located] | None:
    """The diff's files when it is new ``defs/`` files of one target and nothing else (F11-R15),
    else ``None``. The shape alone, without the author: the sandbox step that elaborates them is
    told no author, and who may open such a pull request is ``classify``'s question."""
    located: list[Located] = []
    for change in changes:
        if _locate_change(change, located):
            return None
    if not located or {loc.role for loc in located} != {"definition"}:
        return None
    return located if len({loc.target_id for loc in located}) == 1 else None


def _classify_definitions(
    located: list[Located], target_id: str, *, author: str | None, curators: Curators
) -> Classification:
    """F11-R15 (D-3; Q35): new ``defs/`` files alone are a listed curator's pull request.

    Every change is an addition: a definition is immutable, so ``_locate_change`` has already
    refused a rewrite or a deletion by path, and nothing else may ride along (the caller routes
    here only when definitions are the whole diff). That the target exists, that each name can
    be a module and that none collides with one already there are ``check_definitions``'s, which
    reads the tree; that they elaborate is the sandbox's (``cli.run_exhibits``).
    """
    if author is None or author not in curators.logins:
        who = "unknown" if author is None else repr(author)
        return Classification(
            None,
            target_id,
            None,
            tuple(located),
            (
                Diagnostic(
                    "curator-unlisted",
                    f"a shared definition is added by a curator, never by a prover (D-3, "
                    f"F11-R15), and the pull request's author ({who}) is not listed in "
                    f"{CURATORS_FILE}",
                    {"author": author, "listed": sorted(curators.logins)},
                ),
            ),
        )
    reviewers = tuple(sorted(curators.logins - {author}))
    return Classification(
        "curator", target_id, None, tuple(located), reviewers=reviewers, author=author
    )


def _classify_posting(
    located: list[Located], target_id: str, *, author: str | None, curators: Curators
) -> Classification:
    """F11-R5 (D-10): ``targets/<id>/target.yaml`` modified alone is ``intake post``'s curator PR.

    The shape is all the diff can say; that the modification is the posting and nothing else is
    ``check_posting``'s, which needs the base. The record is the only path in the pull request —
    the caller routes here only when it is — so the one-node rule has nothing to count.
    """
    if author is None or author not in curators.logins:
        who = "unknown" if author is None else repr(author)
        return Classification(
            None,
            target_id,
            None,
            tuple(located),
            (
                Diagnostic(
                    "curator-unlisted",
                    f"recording a target's D-10 posting is a curator's act (F11-R5) and the pull "
                    f"request's author ({who}) is not listed in {CURATORS_FILE}",
                    {"author": author, "listed": sorted(curators.logins)},
                ),
            ),
        )
    reviewers = tuple(sorted(curators.logins - {author}))
    return Classification(
        "curator", target_id, None, tuple(located), reviewers=reviewers, author=author
    )


_CERTIFICATE_NAME_RE = re.compile(r"^(?P<subject>.+)-[1-9][0-9]*\.ya?ml$")


def certificate_subject(path: str) -> str:
    """The subject a certificate's file name gives (``fidelity/<subject>-<n>.yaml``, F11-R3), or
    the bare file name when it follows no such pattern (then ``check_certificate`` refuses it)."""
    name = PurePosixPath(path).name
    m = _CERTIFICATE_NAME_RE.match(name)
    return m.group("subject") if m else name


def _classify_certificate(
    located: list[Located], target_id: str, *, author: str | None
) -> Classification:
    """F11-R3, D-9: new certificates for one subject, and nothing else, are the signer's own PR.

    Every change is an addition — a certificate is not modifiable, so ``_locate_change`` has
    already refused a rewrite or a deletion by path. Who may open it is not a curator question:
    the pull request's author must be the certificate's attestor, which is in the file, so it is
    ``check_certificate``'s, with the other content rules. No reviewer is named: D-9's non-author
    signature *is* the review of the statement, and asking another person to approve it would
    make the signer's act someone else's.
    """
    subjects = sorted({certificate_subject(loc.path) for loc in located})
    if len(subjects) != 1:
        return Classification(
            None,
            target_id,
            None,
            tuple(located),
            (
                Diagnostic(
                    "certificate-subjects",
                    "a certificate pull request signs one subject (F11-R3, D-9); this one adds "
                    "certificates for " + ", ".join(subjects),
                    {"subjects": subjects},
                ),
            ),
        )
    return Classification("fidelity", target_id, None, tuple(located), author=author)


def _mixed(roles: set[Role]) -> Diagnostic:
    return Diagnostic(
        "mode-mixed",
        "this pull request mixes kinds of change that belong in separate ones: "
        + ", ".join(sorted(roles)),
        {"roles": sorted(roles)},
    )


def _locate_change(change: Change, located: list[Located]) -> list[Diagnostic]:
    """Place one change, or say why it is outside every mode. Appends to ``located`` on success."""
    if change.old_path is not None:
        return [
            Diagnostic(
                "path-forbidden",
                f"{change.old_path} -> {change.path}: nothing in the graph is renamed",
                {"path": change.old_path, "status": change.status},
            )
        ]
    where = paths.locate(change.path)
    inside = paths.import_parts(change.path)
    if inside is not None and inside[2] not in paths.IMPORT_JOB_FILES:
        # F35-R2: inside an import directory the refusals have names of their own. Its two job
        # files (the attestation, the declaration index) stay no submission's path, below.
        _target, name, _rest = inside
        if where is None:
            return [
                Diagnostic(
                    "import-path",
                    f"{change.path}: an import directory holds {paths.IMPORT_RECORD_FILE} and "
                    f"the vendored files under {paths.IMPORT_SRC_DIR}/, and nothing else "
                    "(F35-R2)",
                    {"path": change.path, "status": change.status, "import": name},
                )
            ]
        if change.status != "A":
            return [
                Diagnostic(
                    "import-immutable",
                    f"{change.path}: a merged import's files may not be "
                    f"{_verb(change.status)}; a correction is a new import beside {name!r}, "
                    "under a name of its own (F35-R2, D-38)",
                    {"path": change.path, "status": change.status, "import": name},
                )
            ]
    if where is None:
        return [
            Diagnostic(
                "path-forbidden",
                f"{change.path} is not a path any submission may touch",
                {"path": change.path, "status": change.status},
            )
        ]
    allowed: tuple[str, ...] = ("A", "M") if where.role in paths.MODIFIABLE_ROLES else ("A",)
    if change.status not in allowed:
        return [
            Diagnostic(
                "path-forbidden",
                f"{change.path}: a {where.role} may not be {_verb(change.status)}",
                {"path": change.path, "status": change.status, "role": where.role},
            )
        ]
    located.append(where)
    return []


#: The roles the explainer mode carries: prose about Lean that asserts nothing a kernel checks,
#: and the signatures on it (F15-R8; F20-R1).
#: A withdrawal reaches this table only when it withdraws a gloss or explainer version (F20-R7):
#: ``classify`` sends every other withdrawal to the curator mode first.
EXPLAINER_FAMILY: frozenset[Role] = frozenset(
    {
        "explainer",
        "explainer-signature",
        "gloss",
        "gloss-signature",
        "withdrawal",
        # F35-T7 (R9, R10; D-37 v3.53): a grouping is accepted "in the explainer mode's way" —
        # path, schema, content hash, no build, from anyone — and signed as an explainer is.
        "grouping",
        "grouping-signature",
    }
)


def withdraws_version(graph_root: Path, path: str) -> bool:
    """Whether the withdrawal at ``path`` names a gloss or explainer version (F20-R7). One that
    cannot be read names nothing, so it stays a curator record and is refused there (C7)."""
    try:
        doc = yaml.safe_load((graph_root / path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError):
        return False
    named = doc.get("withdraws") if isinstance(doc, dict) else None
    return isinstance(named, str) and named.startswith(VERSION_DIRS)


#: The directories whose files are versions of a chain (D-3 v3.30), as a withdrawal names them.
VERSION_DIRS: tuple[str, ...] = ("gloss/", "explainer/")


def _mode_for(roles: set[Role]) -> Mode | None:  # noqa: PLR0911 — one return per mode
    appendish = set(paths.APPEND_ROLES)
    if "node" in roles:  # F08-R2: a whole new directory, and nothing outside it
        # F18-R8: a proposal may carry its node's first proposed-for record.
        allowed = set(paths.NODE_ROLES) | {"node-status", "proposed-for"}
        return "proposal" if roles <= allowed else None
    if roles == {"witness"}:  # F08-R5: filling a hole's slot
        return "proposal"
    if roles & (set(paths.NODE_ROLES) | {"node-status"}):
        return None  # a node file or a status record outside a new directory, with other things
    if "proposed-for" in roles:  # F18-R8: a pointer is a pull request of its own
        return "proposed-for" if roles == {"proposed-for"} else None
    if "proof" in roles or "waiver" in roles:
        return "proof" if roles <= ({"proof", "waiver"} | appendish) else None
    if "alternate" in roles:  # D-25 v3.13: a later proof of a proved node, plus appends
        return "alternate" if roles <= ({"alternate"} | appendish) else None
    if "partial" in roles:
        # F07-R23: the assembly, the witnesses it carries for its holes, and appends. A carried
        # witness with no assembly beside it falls through to the end and fits no mode. F32-R1:
        # and the proofs it carries, which fit no mode alone either.
        carried = {"partial", "hole-witness", "hole-proof"}
        return "partial" if roles <= (carried | appendish) else None
    if roles & EXPLAINER_FAMILY:
        # F15-R8: signature files alone, or with new explainers, are the explainer mode; F20-R1
        # (D-3 v3.30): so are glosses, prose about a Lean file that asserts as little.
        return "explainer" if roles <= EXPLAINER_FAMILY else None
    # F15: a steward record, a write-up or a policy file is nobody's append; only D-13's,
    # D-31's and D-14's records reach the append mode.
    return "append" if roles <= appendish else None


def _rejected(problems: list[Diagnostic]) -> Classification:
    return Classification(None, None, None, (), tuple(problems))


def _verb(status: str) -> str:
    return {"A": "added", "M": "modified", "D": "deleted", "R": "renamed"}[status]


# --- the checks the non-building modes run instead of a build ----------------------------------


def check_as_service(
    root: Path,
    path: str,
    content: bytes,
    *,
    service_login: str = config.DEFAULT_SERVICE_LOGIN,
    signer: Signer | None = None,
) -> list[Diagnostic]:
    """The gate's classifier and checks over ``root`` with one new file at ``path``, as the merge
    would run them on a pull request the service opened adding it: every problem, or none. The
    file is written into ``root`` and left there; ``root`` is the caller's scratch tree.

    One function for both callers that must judge a gloss, explainer or withdrawal before any
    pull request exists (F20-T6, T10): the service's pre-flight, over the files it fetched from
    the host, and the drafter's own check of each draft (R16), over a copy of its checkout — so
    neither restates a rule."""
    dest = root / path
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(content)
    try:
        curators = load_curators(root)
    except CuratorsError:
        curators = Curators()
    classification = classify(
        [Change("A", path)],
        author=service_login,
        curators=curators,
        graph_root=root,
        service_login=service_login,
    )
    problems = list(classification.problems)
    if classification.ok:
        problems.extend(check(root, classification, signer=signer))
    return problems


def check(  # noqa: PLR0912, PLR0915 — one branch per role with a check of its own
    graph_root: Path,
    classification: Classification,
    *,
    base: BaseReader | None = None,
    signer: Signer | None = None,
) -> list[Diagnostic]:
    """R9, R10, F08-R2, R5, R8: everything a pull request is checked for before any sandbox.

    Content rules that belong to a file rather than to a mode — an annex is named for its own
    content, a postmortem validates against its schema — are applied to those files wherever they
    appear, so a proof that carries an append is held to the same rules. A proposal's shape and a
    witness completion's precondition are mode rules, checked here so a malformed proposal never
    costs a sandbox.

    ``signer`` verifies the signed records the explainer mode reads (stewards, signatures); by
    default the platform's ssh-keygen. The service passes its own verifier, since its runtime
    has no OpenSSH (F06-Q6, F20-T6).
    """
    # F26-R12: step 9 held by an incomplete review is a refusal before any sandbox
    problems: list[Diagnostic] = (
        [] if classification.review_held is None else [classification.review_held]
    )
    added = frozenset(loc.path for loc in classification.located)
    for located in classification.located:
        if located.role == "literature":
            # F08-T40 (D-25 v3.35): an append whose signed form is a steward's or curator's act.
            problems.extend(
                check_literature_record(
                    graph_root, located, classification, signer=signer, base=base
                )
            )
        elif located.role == "shelving":
            # F31-R1 (D-14 v3.47): an append that is always a steward's or curator's act.
            problems.extend(
                check_shelving_record(graph_root, located, classification, signer=signer, base=base)
            )
        elif located.role == "explanation":
            # F38-R1 to R3 (D-3 v3.54): a settled target's script, one chain per target.
            problems.extend(check_explanation(graph_root, located, base=base, added=added))
        elif located.role == "explanation-signature":
            # F38-R4: a steward's or curator's signature on the head version.
            problems.extend(
                check_explanation_signature(
                    graph_root, located, classification, signer=signer, base=base, added=added
                )
            )
        elif located.role == "explanation-answer":
            # F39-R1, R2 (D-3 v3.56): an answer to a question on a settled target's explanation.
            problems.extend(check_explanation_answer(graph_root, located, base=base, added=added))
        elif located.role == "explanation-answer-signature":
            # F40-R19 (D-3 v3.57): a steward's or curator's signature on an answer, which may
            # be one this pull request files (``added``).
            problems.extend(
                check_explanation_answer_signature(
                    graph_root, located, classification, signer=signer, base=base, added=added
                )
            )
        elif located.role in paths.APPEND_ROLES:
            problems.extend(check_append_file(graph_root, located, mode=classification.mode))
        elif located.role == "explainer":
            found = check_explainer_file(graph_root, located, classification)
            problems.extend(
                found
                or check_draft_provenance(graph_root, located, classification)
                or check_version_head(graph_root, located, base=base, added=added)
                or check_model_lock(graph_root, located, signer=signer)
                or check_own_edit_opener(graph_root, located, classification, signer=signer)
            )
        elif located.role == "explainer-signature":
            problems.extend(
                check_explainer_signature(
                    graph_root, located, classification, signer=signer, base=base
                )
            )
        elif located.role == "gloss":
            found = glosses.check_gloss(graph_root, located)
            problems.extend(
                found
                or check_draft_provenance(graph_root, located, classification)
                or check_version_head(graph_root, located, base=base, added=added)
                or check_model_lock(graph_root, located, signer=signer)
                or check_own_edit_opener(graph_root, located, classification, signer=signer)
            )
        elif located.role == "gloss-signature":
            problems.extend(
                check_gloss_signature(graph_root, located, classification, signer=signer, base=base)
            )
        elif located.role == "grouping":
            # F35-T7 (R9; D-37 v3.53): checked for form, never built.
            problems.extend(check_grouping(graph_root, located, base=base, added=added))
        elif located.role == "grouping-signature":
            problems.extend(
                check_grouping_signature(
                    graph_root, located, classification, signer=signer, base=base
                )
            )
        elif located.role == "source-record":
            # F35-T7 (R11): the record's check reads its whole directory, so a source-file
            # has no branch of its own.
            problems.extend(
                sourcesmod.check_record(
                    graph_root, located.path, located.target_id, author=classification.author
                )
            )
        elif located.role == "statement-evidence":
            problems.extend(check_evidence(graph_root, located))
        elif located.role in ("formalization", "formalization-statement"):
            problems.extend(check_formalization(graph_root, located))
        elif located.role == "steward":
            problems.extend(check_steward_record(graph_root, located, classification, base=base))
        elif located.role == "writeup":
            problems.extend(check_writeup_record(graph_root, located, classification, base=base))
        elif located.role == "motion":
            problems.extend(check_motion_record(graph_root, located, classification, base=base))
        elif located.role == "vote":
            problems.extend(check_vote_record(graph_root, located, classification, base=base))
        elif located.role == "proposed-for":
            problems.extend(check_proposed_for(graph_root, located, classification))
        elif located.role == "policy":
            # F15-R3: the switch validates; who may flip it is the curator mode's author rule.
            data = _read(graph_root, located)
            problems.extend(
                [data] if isinstance(data, Diagnostic) else _check_schema(located, data)
            )
        elif located.role == "withdrawal":
            problems.extend(check_withdrawal(graph_root, located, classification, signer=signer))
        elif located.role == "credit-correction":
            problems.extend(check_credit_correction(graph_root, located))
        elif located.role == "operator-record":
            problems.extend(check_operator_record(graph_root, located))
        elif located.role == "registration":
            problems.extend(check_registration(graph_root, located, classification, signer=signer))
        elif located.role in REVIEW_RECORD_ROLES:
            problems.extend(
                check_review_record(graph_root, located, classification, signer=signer, base=base)
            )
        elif located.role == "display-name":
            problems.extend(
                check_display_name(graph_root, located, classification, signer=signer, base=base)
            )
        elif located.role in paths.CURATOR_ROLES:
            problems.extend(check_status_record(graph_root, located, classification))
        elif located.role == "target-record" and classification.mode == "curator":
            problems.extend(check_posting(graph_root, located, base))
        elif located.role == "target-record" and classification.mode == "intake":
            problems.extend(check_target_record(graph_root, located))
    if classification.mode == "curator":
        problems.extend(check_definitions(graph_root, classification))
    if classification.mode == "import":
        problems.extend(check_import(graph_root, classification, base))
    if classification.mode == "proposal":
        problems.extend(check_proposal(graph_root, classification, base))
    if classification.mode == "fidelity":
        problems.extend(check_certificate(graph_root, classification))
    if classification.mode == "alternate":
        problems.extend(check_alternate(graph_root, classification))
    problems.extend(check_replaced_proof(graph_root, classification))
    # F31-R5 (D-14 v3.47): work against a shelved statement, refused from the parent tree.
    problems.extend(check_shelved(graph_root, classification))
    return problems


def shelved_refusal(
    graph_root: Path, target_id: str, node_id: str, *, added: frozenset[str] = frozenset()
) -> Diagnostic | None:
    """F31-R5 (D-14 v3.47): ``node-shelved`` with the cause when ``node_id`` is shelved — derived
    from the tree (``graph.load_target`` + ``shelving.derive``), never from ``graph.json``, which
    lags the record until the post-merge render; ``added`` names the records this pull request
    itself brings, which are not yet on the record and decide nothing (F31-Q8). A tree that does
    not load refuses nothing here: the checks that read it say what is wrong with it."""
    from opn_gate import shelving  # noqa: PLC0415 — only this check and the products read them

    try:
        tg = graphmod.load_target(graph_root, target_id)
    except (ValueError, OSError):  # SchemaError, GraphError: another check names the defect
        return None
    if node_id not in tg.nodes:
        return None
    found = tg.nodes[node_id].shelved
    if added:  # the tree holds this pull request's own records; judge it without them
        found = shelving.derive(
            tg.nodes, root=tg.root, used=shelving.used_nodes(tg.nodes), exclude=added
        )[node_id]
    if found is None:
        return None
    where = "it" if found["via"] == node_id else f"{found['via']}, which it is a hole beneath,"
    return Diagnostic(
        "node-shelved",
        f"{node_id} is shelved: {found['by']} shelved {where} on {found['date']} "
        f"({found['via']}/{found['record']}, scope {found['scope']}) — {found['cause']!s}; work "
        "on a shelved statement is refused until a steward or curator lifts it (D-14 v3.47)",
        {"node": node_id, "shelved": dict(found)},
    )


def check_shelved(graph_root: Path, classification: Classification) -> list[Diagnostic]:
    """F31-R5: the statement a pull request works on — a proof, partial or alternate's node, a
    witness completion's hole, the node a ``proposed-for`` record names — is not shelved. A
    proposal of a whole new node attaches to a shelved statement only through such a record
    (a variant is the root's, and the root is never shelved); a dependency on a shelved *proved*
    statement is use, which a shelving never forbids (Q6)."""
    if classification.target_id is None:
        return []
    node_id: str | None = None
    if classification.mode in ("proof", "partial", "alternate"):
        node_id = classification.node_id
    elif classification.mode == "proposal" and classification.located:
        roles = {loc.role for loc in classification.located}
        if roles == {"witness"}:
            node_id = classification.admit
    if node_id is None:
        pointers = [loc for loc in classification.located if loc.role == "proposed-for"]
        if classification.mode in ("proposal", "proposed-for") and pointers:
            data = _read(graph_root, pointers[0])
            doc = None if isinstance(data, Diagnostic) else _document(pointers[0], data)
            if isinstance(doc, dict) and doc.get("for"):
                node_id = str(doc["for"])
    if node_id is None:
        return []
    added = frozenset(loc.path for loc in classification.located if loc.role == "shelving")
    refusal = shelved_refusal(graph_root, classification.target_id, node_id, added=added)
    return [] if refusal is None else [refusal]


def warnings(graph_root: Path, classification: Classification) -> list[Diagnostic]:
    """What the gate tells a pull request without refusing it (F20-R5). Never a problem: the
    classification's ``ok`` does not read these. Today: ``explainer-name-unanchored`` on each
    explainer record whose anchored sections cite a name their steps do not use."""
    from opn_gate import explainers  # noqa: PLC0415 — explainers reads glosses, as this does

    found: list[Diagnostic] = []
    for located in classification.located:
        if located.role == "explainer" and located.node_id is not None:
            found.extend(explainers.name_warnings(graph_root, located))
        elif located.role == "gloss":
            found.extend(_gloss_anchor_warnings(graph_root, located))
    return found


#: A level-2 heading ending in an explainer's step anchor (F20-Q2), ``## The bound {steps: s3}``.
_STEP_HEADING_RE = re.compile(r"^##\s.*\{steps:[^{}]*\}\s*$", re.M)


def _gloss_anchor_warnings(graph_root: Path, located: Located) -> list[Diagnostic]:
    """Testers 2026-10-27 (F-D7): ``gloss-step-anchors`` on a gloss whose text carries step-anchored
    headings, which only an explainer reads. A warning: the gloss is valid as it stands."""
    try:
        text = (graph_root / located.path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return []
    body = text.split("\n---\n", 1)[1] if text.startswith("---\n") and "\n---\n" in text else text
    if _STEP_HEADING_RE.search(body) is None:
        return []
    return [
        Diagnostic(
            "gloss-step-anchors",
            f"{located.path} is a gloss whose headings name outline steps ({{steps: …}}); only an "
            "explainer reads those anchors, so if these words walk through a proof or partial, "
            "file them as its explainer (subject kind proof, with the artifact's hash) and "
            "withdraw this gloss",
            {"path": located.path},
        )
    ]


def check_import(
    graph_root: Path, classification: Classification, base: BaseReader | None
) -> list[Diagnostic]:
    """F35-R1 to R3 (D-38 v3.53): each import directory the pull request adds to, read as bytes.

    In order, stopping at the first that refuses a directory: it is not attested, on the base
    or in the checkout (``import-immutable``: an attestation names the tree, and nothing joins
    it after); its record arrives in this pull request (a record already there is a merged
    import, ``import-immutable``; none at all, ``import-path``); the record satisfies
    ``import/v1`` and names the directory it is in (``record-invalid``, with the field); and
    then the tree itself (``imports.check_tree``): the budget, the file kinds, one source per
    file, the licences, the hash.
    """
    added = {loc.path for loc in classification.located}
    names = sorted(
        {parts[1] for loc in classification.located if (parts := paths.import_parts(loc.path))}
    )
    problems: list[Diagnostic] = []
    for name in names:
        rel_dir = f"targets/{classification.target_id}/{paths.IMPORTS_DIR}/{name}"
        record_rel = f"{rel_dir}/{paths.IMPORT_RECORD_FILE}"
        attestation_rel = f"{rel_dir}/{paths.IMPORT_JOB_FILES[0]}"
        if (graph_root / attestation_rel).exists() or (
            base is not None and base(attestation_rel) is not None
        ):
            problems.append(
                Diagnostic(
                    "import-immutable",
                    f"{rel_dir}/ has an import attestation, which names its tree; nothing is "
                    f"added to it or changed in it. A correction is a new import beside "
                    f"{name!r}, under a name of its own (F35-R2, D-38)",
                    {"path": rel_dir, "import": name},
                )
            )
            continue
        if record_rel not in added:
            merged = (graph_root / record_rel).is_file()
            problems.append(
                Diagnostic(
                    "import-immutable",
                    f"{record_rel} is already merged and records the tree it was merged with; "
                    f"nothing is added to that tree. A correction is a new import beside "
                    f"{name!r}, under a name of its own (F35-R2, D-38)",
                    {"path": rel_dir, "import": name},
                )
                if merged
                else Diagnostic(
                    "import-path",
                    f"{rel_dir}/ has no {paths.IMPORT_RECORD_FILE}; vendored files arrive "
                    "with the record that says where each came from (F35-R1)",
                    {"path": record_rel, "import": name},
                )
            )
            continue
        located = Located("import-record", record_rel, str(classification.target_id), None)
        data = _read(graph_root, located)
        if isinstance(data, Diagnostic):
            problems.append(data)
            continue
        invalid = _check_schema(located, data, code="record-invalid")
        if invalid:
            problems.extend(invalid)
            continue
        doc = _document(located, data)
        assert isinstance(doc, dict)  # _check_schema just parsed the same bytes
        placed = [
            Diagnostic(
                "record-invalid",
                f"{record_rel}: `{field}` is {doc[field]!r}, and the record is in "
                f"{rel_dir}/, so it is {expected!r} (F35-R1)",
                {"path": record_rel, "schema": "import/v1", "field": field},
            )
            for field, expected in (("target", classification.target_id), ("name", name))
            if doc[field] != expected
        ]
        if placed:
            problems.extend(placed)
            continue
        problems.extend(imports.check_tree(graph_root / rel_dir, rel_dir, doc))
    return problems


def check_definitions(graph_root: Path, classification: Classification) -> list[Diagnostic]:
    """F11-R15: what a definition added after intake is held to before any sandbox.

    The target must be on the record: the diff adds no gate-spec (it would be an intake), so one
    in the tree was there on the base, and without one this is an intake that forgot everything
    but its definitions (R2). Then the merged ``defs/`` must still be buildable as modules — each
    name a Lean identifier, each import a library module or another definition, no cycle — which
    is ``defs.order``'s answer with its own diagnostics; and no new name may differ from another
    only in case, since those are one file on a case-folding checkout and two modules in the
    sandbox. The same path cannot be added twice: git calls that a modification, refused by path.
    """
    added = [loc for loc in classification.located if loc.role == "definition"]
    if not added or classification.target_id is None:
        return []
    target_id = classification.target_id
    spec = layout.gate_spec_path(graph_root, target_id)
    if not spec.is_file():
        return [
            Diagnostic(
                "intake-incomplete",
                f"targets/{target_id} is not a target on this graph: a definition is added to "
                "a target that exists (F11-R15), and a new target arrives whole, in an intake "
                f"that adds targets/{target_id}/gate-spec.json (F11-R2)",
                {"missing": "gate-spec.json"},
            )
        ]
    target_dir = spec.parent
    ordered = defs.order(target_dir)
    if isinstance(ordered, Diagnostic):
        return [ordered]
    problems: list[Diagnostic] = []
    present = sorted(p.name for p in defs.target_defs_dir(target_dir).glob("*.lean"))
    for loc in added:
        name = PurePosixPath(loc.path).name
        twins = [other for other in present if other != name and other.lower() == name.lower()]
        if twins:
            problems.append(
                Diagnostic(
                    "defs-clash",
                    f"defs/{name} differs from defs/{twins[0]} only in case: one file on a "
                    "case-folding checkout and two modules in the sandbox; choose another name",
                    {"file": name, "existing": twins[0]},
                )
            )
    return problems


def check_status_record(  # noqa: PLR0911 — one return per rule
    graph_root: Path, located: Located, classification: Classification
) -> list[Diagnostic]:
    """A status record validates against its schema; inside a proposer's new node it may only
    say ``speculative`` (F08-Q2) — every other status is a curator's judgment (D-8, D-14, D-18).
    A target declared ``active`` is held to activation's rule (``check_activation``)."""
    data = _read(graph_root, located)
    if isinstance(data, Diagnostic):
        return [data]
    problems = _check_schema(located, data, code="record-invalid")
    if problems:
        return problems
    if located.role == "target-status":
        return check_activation(graph_root, located, data, classification)
    if classification.mode != "proposal":
        if located.role == "node-status":
            return check_dispute_reference(graph_root, located, data)
        return problems
    doc = _document(located, data)
    if isinstance(doc, Diagnostic):
        return [doc]  # defence in depth: _check_schema just parsed this same document
    if doc.get("status") != PROPOSAL_STATUS:
        return [
            Diagnostic(
                "proposal-status",
                f"{located.path}: a proposal may mark its node {PROPOSAL_STATUS!r} and nothing "
                f"else (D-14, F08-Q2); {doc.get('status')!r} is a curator's record (F08-R8)",
                {"path": located.path, "status": doc.get("status")},
            )
        ]
    return []


def check_dispute_reference(graph_root: Path, located: Located, data: bytes) -> list[Diagnostic]:
    """F08-T38 (D-18 v3.28): a ``disputed`` record names the defect claim it accepts — a valid,
    standing claim on its own node — by the curator command's own rule (``curator.accepted_claim``,
    F08-T35), so a hand-written record is held to what the command writes. Without a claim it
    could never lift when one is withdrawn (``graph.disputed_is_void``, F08-T32). Every other
    status (``abandoned``, D-14) takes no claim and is not asked."""
    from opn_gate import curator  # noqa: PLC0415 — curator pulls in the toolchain steps

    doc = _document(located, data)
    if isinstance(doc, Diagnostic):
        return [doc]  # defence in depth: _check_schema just parsed this same document
    if doc.get("status") != curator.DISPUTED or located.node_id is None:
        return []
    reference = doc.get("reference")
    node_dir = PurePosixPath(located.path).parent.parent
    try:
        curator.accepted_claim(
            graph_root / node_dir,
            located.target_id,
            located.node_id,
            None if reference is None else str(reference),
        )
    except curator.CuratorError as exc:
        return [
            Diagnostic(
                "dispute-claim-unnamed",
                f"{located.path}: a disputed record names the defect claim on this node it "
                f"accepts for adjudication (D-18 v3.28); {exc}",
                {"path": located.path, "reference": reference},
            )
        ]
    return []


def parent_file(graph_root: Path, base: BaseReader | None, rel: str) -> bytes | None:
    """A file as it stood in the merge's parent tree (the pull request's base), or ``None`` when
    it did not exist there. Without ``base`` (a local check, the service's composer) the
    checkout stands in for it."""
    if base is not None:
        return base(rel)
    path = graph_root / rel
    return path.read_bytes() if path.is_file() else None


def approval_key(graph_root: Path, base: BaseReader | None) -> str | None:
    """D-3, D-32 v3.33: the network's approval key as the merge's parent tree publishes it."""
    return signed.published_key(parent_file(graph_root, base, signed.APPROVAL_KEY_PATH))


def _parent_policy(graph_root: Path, base: BaseReader | None) -> policy.Policy:
    """``policy.json`` as the merge's parent tree has it; ``SchemaError`` when it does not read."""
    return policy.parse(parent_file(graph_root, base, policy.FILE))


def _parent_curators(graph_root: Path, base: BaseReader | None) -> frozenset[str]:
    """The logins ``curators.json`` lists in the merge's parent tree (F23-R9)."""
    try:
        return parse_curators(parent_file(graph_root, base, CURATORS_FILE)).logins
    except CuratorsError:
        return frozenset()


def check_steward_admission(
    graph_root: Path,
    located: Located,
    record: steward.Record,
    base: BaseReader | None,
    *,
    signer: Signer | None = None,
) -> list[Diagnostic]:
    """F23-R9, F24-R4 (D-32 v3.33, v3.34; D-22 v3.33): a ``steward/v2`` or ``v3`` record is
    admitted only when an approval-key record carries the approval key of the merge's parent
    tree, and a commitment's ``admitted_by`` is one the parent tree's rules allow:

    * ``motion:<n>``, when motion n is a passed invitation naming the login, under either
      admission;
    * a login the parent's ``curators.json`` lists, at any time (the reviewed path, and a
      curator adding a steward directly, F24-Q1);
    * ``self``, under ``open`` only, and only while the target has no panel member on the gate's
      day (``steward-invitation-required``): every later steward comes by invitation.

    And no commitment takes its login over ``steward_cap`` unlapsed stewardships of *other*
    targets (``steward-cap``). A commitment from a login already active on the target is a
    restatement, which changes only the name and link the page shows and admits nobody, so none
    of this is asked of it; it carries the admission of the commitment it restates (``self`` for
    a ``steward/v1`` one) and nothing else (F24-T7, F24-Q15). Which curator merges a pull request
    is not known until it has merged, so under ``reviewed`` the gate holds the record to a listed
    curator; that the merger is that curator is the merge actor's to leave alone (``curate/`` is
    never one of its branches, F23-T7) and the curator's to honour. A step-down needs no
    admission: anyone may stop being a steward."""
    found: list[Diagnostic] = []
    details = {"path": located.path, "login": record.login}
    problem = signed.approval_key_problem(record.doc, approval_key(graph_root, base))
    if problem is not None:
        found.append(Diagnostic("steward-signature", f"{located.path}: {problem}", details))
    if record.action != steward.COMMIT:
        return found
    verifier = signer or signed.default_signer()
    target_dir = graph_root / "targets" / str(located.target_id)
    prior = steward.restated(target_dir, record, verifier)
    if prior is not None:  # F24-T7 (F24-Q15): a restatement admits nobody
        return [*found, *_restatement_problems(located, record, prior, details)]
    try:
        rules = _parent_policy(graph_root, base)
    except schemas.SchemaError as exc:
        return [*found, Diagnostic("steward-admission", f"{located.path}: {exc}", details)]
    curators = _parent_curators(graph_root, base)
    today = clock.today()
    target_id = str(located.target_id)
    admitted = str(record.admitted_by)
    try:
        if admitted.startswith(steward.MOTION_PREFIX):
            found.extend(
                _invitation_problems(
                    graph_root,
                    located,
                    record,
                    admitted,
                    today=today,
                    signer=verifier,
                    curators=curators,
                )
            )
        elif admitted in curators:
            pass
        elif admitted == steward.SELF and rules.admission == policy.OPEN:
            others = set(
                panel.members(graph_root, target_id, today, settings=rules.panel, signer=verifier)
            ) - {record.login}
            if others:
                found.append(
                    Diagnostic(
                        "steward-invitation-required",
                        f"{located.path}: {target_id} has a panel ({', '.join(sorted(others))}), "
                        f"so a steward joins by a passed invitation (admitted_by "
                        f"{steward.MOTION_PREFIX}<n>) or a curator, not {steward.SELF!r} "
                        "(F24-R4, D-32 v3.34)",
                        {**details, "panel": sorted(others)},
                    )
                )
        elif rules.admission == policy.OPEN:
            found.append(
                Diagnostic(
                    "steward-admission",
                    f"{located.path}: steward admission is {policy.OPEN}, so the record is "
                    f"admitted by {steward.SELF!r}, a passed invitation or a listed curator, not "
                    f"{admitted!r} (D-32 v3.33, v3.34)",
                    {**details, "admission": rules.admission, "admitted_by": admitted},
                )
            )
        else:
            found.append(
                Diagnostic(
                    "steward-admission",
                    f"{located.path}: steward admission is {policy.REVIEWED}, so the record "
                    f"names the listed curator who admits it or a passed invitation, not "
                    f"{admitted!r} (D-32 v3.33, v3.34)",
                    {**details, "admission": rules.admission, "admitted_by": admitted},
                )
            )
        held = [
            t
            for t in panel.stewardships(
                graph_root, record.login, today, settings=rules.panel, signer=verifier
            )
            if t != target_id
        ]
    except schemas.SchemaError as exc:  # a panel record in the tree no longer reads
        return [*found, Diagnostic("record-invalid", str(exc), {"path": located.path})]
    if len(held) >= rules.panel.cap:
        found.append(
            Diagnostic(
                "steward-cap",
                f"{located.path}: {record.login} already stewards {len(held)} other targets "
                f"({', '.join(held)}), and steward_cap is {rules.panel.cap} (F24-R4)",
                {**details, "stewardships": held, "cap": rules.panel.cap},
            )
        )
    return found


def _restatement_problems(
    located: Located, record: steward.Record, prior: steward.Record, details: dict[str, Any]
) -> list[Diagnostic]:
    """F24-T7 (F24-Q15): a restatement carries the admission of the commitment it restates
    (``self`` for a ``steward/v1`` one, which names none), so no restatement rewrites on the
    record how its steward was admitted."""
    claimed, carried = record.admitted_by, prior.admitted_by or steward.SELF
    if claimed is None or claimed == carried:
        return []
    return [
        Diagnostic(
            "steward-admission",
            f"{located.path}: {record.login} is already active, so this commitment restates "
            f"the one that admitted them and carries its admission ({carried!r}), not "
            f"{claimed!r} (F24-T7, F24-Q15)",
            {**details, "admitted_by": claimed, "restates": carried},
        )
    ]


def _invitation_problems(  # noqa: PLR0913 — the record, its tree, and how to read it
    graph_root: Path,
    located: Located,
    record: steward.Record,
    admitted: str,
    *,
    today: datetime.date,
    signer: Signer,
    curators: frozenset[str],
) -> list[Diagnostic]:
    """F24-R4: why ``admitted_by: motion:<n>`` does not admit the record's login, if it does
    not."""
    text = admitted[len(steward.MOTION_PREFIX) :]
    why = (
        panel.passed_invitation(
            graph_root,
            str(located.target_id),
            int(text),
            record.login,
            today=today,
            signer=signer,
            curators=curators,
        )
        if text.isdigit()
        else f"{admitted!r} names no motion"
    )
    if why is None:
        return []
    return [
        Diagnostic(
            "steward-invitation",
            f"{located.path}: {why}; a commitment admitted by a motion needs a passed invitation "
            "naming its login (F24-R4)",
            {"path": located.path, "login": record.login, "admitted_by": admitted},
        )
    ]


def check_steward_record(  # noqa: PLR0911 — one return per rule
    graph_root: Path,
    located: Located,
    classification: Classification,
    *,
    signer: Signer | None = None,
    base: BaseReader | None = None,
) -> list[Diagnostic]:
    """F15-R1, R2: a steward record validates, names the target it sits under, is numbered as
    R1 lays them out, and *counts* — its signature verifies under its own key, its sentence is
    the fixed one, and a step-down is signed with the key its login committed with. A record
    that would merge and count for nothing is refused here by name instead.

    The verdict is sequential: the target's records are checked in order with the pull
    request's own among them, so a step-down is judged against the commit it undoes, and only
    the pull request's files are reported.
    """
    data = _read(graph_root, located)
    if isinstance(data, Diagnostic):
        return [data]
    problems = _check_schema(located, data, code="record-invalid")
    if problems:
        return problems
    doc = _document(located, data)
    if isinstance(doc, Diagnostic):
        return [doc]
    if doc.get("target") != located.target_id:
        return [
            Diagnostic(
                "steward-target",
                f"{located.path} is a record for target {doc.get('target')!r}, and it sits under "
                f"targets/{located.target_id}/ (F15-R1)",
                {"path": located.path, "target": doc.get("target")},
            )
        ]
    name = PurePosixPath(located.path).name
    if not re.match(r"^[1-9][0-9]*\.ya?ml$", name):
        return [
            Diagnostic(
                "steward-name",
                f"{located.path}: a steward record is stewards/<n>.yaml, numbered (F15-R1)",
                {"path": located.path},
            )
        ]
    target_dir = graph_root / "targets" / located.target_id
    if not intake.record_path(target_dir).is_file() and not any(
        loc.role == "target-record" for loc in classification.located
    ):
        return [
            Diagnostic(
                "steward-uncurated",
                f"{located.target_id} has no {intake.TARGET_FILE}: a steward commits to a "
                "curated target (F15-R1, D-6 v3.17)",
                {"target": located.target_id},
            )
        ]
    try:
        checked = steward.check(steward.load(target_dir), signer or signed.default_signer())
    except schemas.SchemaError as exc:  # an earlier record no longer reads: a graph defect
        return [Diagnostic("record-invalid", str(exc), {"path": located.path})]
    verdict = next((c for c in checked if c.record.path.name == name), None)
    if verdict is None:  # defence in depth: the file was read above
        return [
            Diagnostic(
                "steward-name",
                f"{located.path} is not among the target's numbered records",
                {"path": located.path},
            )
        ]
    found = [
        Diagnostic(
            problem.split(":", 1)[0],
            f"{located.path}: {problem}",
            {"path": located.path, "login": verdict.record.login},
        )
        for problem in verdict.problems
    ]
    if verdict.record.doc.get("schema") in steward.SIGNED_VIA:
        found.extend(
            check_steward_admission(
                graph_root, located, verdict.record, base, signer=signer or signed.default_signer()
            )
        )
    return found


def check_writeup_record(  # noqa: PLR0911 — one return per rule
    graph_root: Path,
    located: Located,
    classification: Classification,
    *,
    signer: Signer | None = None,
    base: BaseReader | None = None,
) -> list[Diagnostic]:
    """F15-R6: a write-up record validates, names the target it sits under, is numbered, its
    signature verifies under its own key, and its signer is an active steward of the target or
    a listed curator (``real_identities``) — the stewards read with the pull request's own
    records in the tree, so a steward may commit and record in one pull request."""
    from opn_gate import writeup  # noqa: PLC0415 — only this check reads write-ups

    data = _read(graph_root, located)
    if isinstance(data, Diagnostic):
        return [data]
    problems = _check_schema(located, data, code="record-invalid")
    if problems:
        return problems
    doc = _document(located, data)
    if isinstance(doc, Diagnostic):
        return [doc]
    if doc.get("target") != located.target_id:
        return [
            Diagnostic(
                "writeup-target",
                f"{located.path} is a record for target {doc.get('target')!r}, and it sits under "
                f"targets/{located.target_id}/ (F15-R6)",
                {"path": located.path, "target": doc.get("target")},
            )
        ]
    if not re.match(r"^[1-9][0-9]*\.ya?ml$", PurePosixPath(located.path).name):
        return [
            Diagnostic(
                "writeup-name",
                f"{located.path}: a write-up record is writeup/<n>.yaml, numbered (F15-R6)",
                {"path": located.path},
            )
        ]
    verifier = signer or signed.default_signer()
    if doc.get("schema") == writeup.SCHEMA_V2:
        return check_writeup_v2(graph_root, located, doc, signer=verifier, base=base)
    found: list[Diagnostic] = []
    if not signed.verifies(doc, verifier):
        found.append(
            Diagnostic(
                "writeup-signature",
                f"{located.path}: the signature does not verify under the record's key",
                {"path": located.path},
            )
        )
    who = str(doc.get("signer"))
    if who not in real_identities(graph_root, located.target_id, signer=verifier):
        found.append(
            Diagnostic(
                "writeup-signer",
                f"{located.path}: {who!r} is neither an active steward of {located.target_id} "
                "nor a listed curator; a write-up record is theirs to sign (F15-R6, Q4)",
                {"path": located.path, "signer": who},
            )
        )
    return found


def _panel_record(
    graph_root: Path, located: Located, *, prefix: str, directory: str
) -> dict[str, Any] | list[Diagnostic]:
    """F24-R2, R3: a motion or vote record's document once it validates, names the target it
    sits under and is numbered; otherwise the refusals, named ``<prefix>-…``."""
    data = _read(graph_root, located)
    if isinstance(data, Diagnostic):
        return [data]
    problems = _check_schema(located, data, code="record-invalid")
    if problems:
        return problems
    doc = _document(located, data)
    if isinstance(doc, Diagnostic):
        return [doc]
    if doc.get("target") != located.target_id:
        return [
            Diagnostic(
                "motion-target" if prefix == "motion" else "vote-target",
                f"{located.path} is a record for target {doc.get('target')!r}, and it sits under "
                f"targets/{located.target_id}/ (F24-R2, R3)",
                {"path": located.path, "target": doc.get("target")},
            )
        ]
    if not re.match(r"^[1-9][0-9]*\.ya?ml$", PurePosixPath(located.path).name):
        return [
            Diagnostic(
                "motion-name" if prefix == "motion" else "vote-name",
                f"{located.path}: a {prefix} record is {directory}/<n>.yaml, numbered (F24-R2, R3)",
                {"path": located.path},
            )
        ]
    return doc


def _signed_and_dated(  # noqa: PLR0913 — the record, its tree, and how to read it
    graph_root: Path,
    located: Located,
    doc: dict[str, Any],
    *,
    prefix: str,
    signer: Signer,
    base: BaseReader | None,
) -> list[Diagnostic]:
    """F24-R10, §7: a panel record's signature verifies, an approval-key record carries the
    parent tree's approval key (``<prefix>-signature``), and its date is within one day of the
    gate's clock (``<prefix>-date``)."""
    signature = (
        "motion-signature"
        if prefix == "motion"
        else "vote-signature"
        if prefix == "vote"
        else "writeup-signature"
    )
    found: list[Diagnostic] = []
    if not signed.verifies(doc, signer):
        found.append(
            Diagnostic(
                signature,
                f"{located.path}: the signature does not verify under the record's key",
                {"path": located.path},
            )
        )
    problem = signed.approval_key_problem(doc, approval_key(graph_root, base))
    if problem is not None:
        found.append(Diagnostic(signature, f"{located.path}: {problem}", {"path": located.path}))
    on = panel.day_of(doc["date"])
    if not clock.near(on):
        found.append(
            Diagnostic(
                "motion-date"
                if prefix == "motion"
                else "vote-date"
                if prefix == "vote"
                else "writeup-date",
                f"{located.path} is dated {on.isoformat()}, more than one day from the gate's "
                f"day {clock.today().isoformat()} (F24-R10)",
                {"path": located.path, "date": on.isoformat(), "today": clock.today().isoformat()},
            )
        )
    return found


def check_motion_record(
    graph_root: Path,
    located: Located,
    classification: Classification,
    *,
    signer: Signer | None = None,
    base: BaseReader | None = None,
) -> list[Diagnostic]:
    """F24-R2, R10: a motion validates, names its target, is numbered, is signed (with the
    parent's approval key when made through the service) and dated within a day of the gate's
    clock; it copies the parent's panel settings; its opener is on the panel on its date or a
    listed curator; an invitation names someone not on the panel with no other open invitation
    on the target; a ``verify-writeup`` names an existing write-up record. The tree read is the
    pull request's own, so a motion may ride with the records it needs."""
    from opn_gate import writeup  # noqa: PLC0415 — writeup reads the panel

    doc = _panel_record(graph_root, located, prefix="motion", directory="motions")
    if isinstance(doc, list):
        return doc
    del classification
    verifier = signer or signed.default_signer()
    found = _signed_and_dated(graph_root, located, doc, prefix="motion", signer=verifier, base=base)
    details = {"path": located.path}
    try:
        settings = _parent_policy(graph_root, base).panel
    except schemas.SchemaError as exc:
        return [*found, Diagnostic("motion-settings", f"{located.path}: {exc}", details)]
    if doc["settings"] != settings.motion_settings():
        found.append(
            Diagnostic(
                "motion-settings",
                f"{located.path}: the motion's settings are not policy.json's panel settings in "
                "the merge's parent tree; a motion copies them as they stand (F24-R1)",
                {**details, "expected": settings.motion_settings(), "found": doc["settings"]},
            )
        )
    curators = _parent_curators(graph_root, base)
    target_id = str(located.target_id)
    n = int(PurePosixPath(located.path).name.split(".", 1)[0])
    opened = panel.day_of(doc["date"])
    opener = str(doc["opened_by"])
    subject = doc["subject"]
    try:
        on_panel = panel.members(
            graph_root, target_id, opened, settings=settings, signer=verifier, before_motion=n
        )
        if opener not in on_panel and opener not in curators:
            found.append(
                Diagnostic(
                    "motion-opener",
                    f"{located.path}: {opener!r} is neither on {target_id}'s panel on "
                    f"{opened.isoformat()} nor a listed curator (F24-R2)",
                    {**details, "opened_by": opener, "panel": list(on_panel)},
                )
            )
        if doc["kind"] == panel.INVITE:
            found.extend(
                _invitation_motion_problems(
                    graph_root,
                    located,
                    n,
                    str(subject["login"]),
                    on_panel=on_panel,
                    signer=verifier,
                    curators=curators,
                )
            )
        elif doc["kind"] == panel.VERIFY_WRITEUP:
            target_dir = graph_root / "targets" / target_id
            records = {a.n for a in writeup.load_any(target_dir) if a.is_record}
            if int(subject["writeup"]) not in records:
                found.append(
                    Diagnostic(
                        "motion-writeup-unknown",
                        f"{located.path}: write-up {subject['writeup']} is not a write-up record "
                        f"of {target_id} (F24-R2)",
                        {**details, "writeup": subject["writeup"]},
                    )
                )
    except schemas.SchemaError as exc:  # another panel record in the tree does not read
        return [*found, Diagnostic("record-invalid", str(exc), details)]
    return found


def _invitation_motion_problems(  # noqa: PLR0913 — the invitation, its tree, and how to read it
    graph_root: Path,
    located: Located,
    n: int,
    login: str,
    *,
    on_panel: tuple[str, ...],
    signer: Signer,
    curators: frozenset[str],
) -> list[Diagnostic]:
    """F24-R10: an invitation of a member, or a second open one for the same login."""
    details = {"path": located.path, "login": login}
    if login in on_panel:
        return [
            Diagnostic(
                "motion-invite-member",
                f"{located.path}: {login} is already on {located.target_id}'s panel (F24-R2)",
                details,
            )
        ]
    others = [
        t.n
        for t in panel.tallies(
            graph_root,
            str(located.target_id),
            today=clock.today(),
            signer=signer,
            curators=curators,
        )
        if t.n != n
        and t.kind == panel.INVITE
        and t.subject.get("login") == login
        and t.state == panel.OPEN
    ]
    if others:
        return [
            Diagnostic(
                "motion-invite-open",
                f"{located.path}: motion {others[0]} already invites {login} and is still open; "
                "one open invitation per login (F24-R10)",
                {**details, "open": others},
            )
        ]
    return []


def check_vote_record(
    graph_root: Path,
    located: Located,
    classification: Classification,
    *,
    signer: Signer | None = None,
    base: BaseReader | None = None,
) -> list[Diagnostic]:
    """F24-R3, R10: a vote validates, names its target, is numbered, is signed and dated within
    a day of the gate's clock, names a motion that exists (the pull request's own included), is
    dated inside that motion's window under the motion's own settings, and is cast by someone
    whose vote the motion reads: the panel on the motion's date, or the curators where curators
    count (``panel.eligible_voters``)."""
    doc = _panel_record(graph_root, located, prefix="vote", directory="votes")
    if isinstance(doc, list):
        return doc
    del classification
    verifier = signer or signed.default_signer()
    found = _signed_and_dated(graph_root, located, doc, prefix="vote", signer=verifier, base=base)
    target_id = str(located.target_id)
    n = int(doc["motion"])
    login = str(doc["login"])
    details = {"path": located.path, "motion": n, "login": login}
    try:
        motion = next(
            (m for m in panel.load_motions(graph_root / "targets" / target_id) if m.n == n), None
        )
        if motion is None:
            return [
                *found,
                Diagnostic(
                    "vote-motion-unknown",
                    f"{located.path}: {target_id} has no motion {n} (F24-R10)",
                    details,
                ),
            ]
        base_settings = panel.current_settings(graph_root)
        window = panel.voting_settings_of(motion.settings, base_settings).window_days
        closes = motion.date + datetime.timedelta(days=window)
        cast = panel.day_of(doc["date"])
        if not motion.date <= cast <= closes:
            found.append(
                Diagnostic(
                    "vote-window",
                    f"{located.path}: motion {n} is open from {motion.date.isoformat()} to "
                    f"{closes.isoformat()}, and the vote is dated {cast.isoformat()} (F24-R3)",
                    {**details, "opened": motion.date.isoformat(), "closes": closes.isoformat()},
                )
            )
        eligible = panel.eligible_voters(
            graph_root, target_id, n, signer=verifier,
            curators=_parent_curators(graph_root, base),
        )  # fmt: skip
        if login not in eligible:
            found.append(
                Diagnostic(
                    "vote-not-member",
                    f"{located.path}: {login} was not on {target_id}'s panel on "
                    f"{motion.date.isoformat()}, when motion {n} was opened, and is no curator "
                    "whose vote counts on it (F24-R3)",
                    details,
                )
            )
    except schemas.SchemaError as exc:
        return [*found, Diagnostic("record-invalid", str(exc), {"path": located.path})]
    return found


def check_writeup_v2(
    graph_root: Path,
    located: Located,
    doc: dict[str, Any],
    *,
    signer: Signer,
    base: BaseReader | None,
) -> list[Diagnostic]:
    """F24-R5, R10: a ``writeup/v2`` act is signed (with the parent's approval key when made
    through the service) and dated within a day of the gate's clock. Anyone may make a
    ``record``; every later act names an existing record, is signed by one of its authors, and an
    author signs once (the record's own signer has signed already)."""
    from opn_gate import writeup  # noqa: PLC0415 — writeup reads the panel

    found = _signed_and_dated(graph_root, located, doc, prefix="writeup", signer=signer, base=base)
    if doc["action"] == writeup.RECORD:
        return found
    who = str(doc["signer"])
    w = int(doc["writeup"])
    n = int(PurePosixPath(located.path).name.split(".", 1)[0])
    details = {"path": located.path, "writeup": w, "signer": who}
    try:
        acts = writeup.load_any(graph_root / "targets" / str(located.target_id))
    except schemas.SchemaError as exc:
        return [*found, Diagnostic("record-invalid", str(exc), {"path": located.path})]
    record = next((a for a in acts if a.n == w and a.is_record), None)
    if record is None:
        return [
            *found,
            Diagnostic(
                "writeup-unknown",
                f"{located.path}: write-up {w} is not a write-up record of {located.target_id} "
                "(F24-R5)",
                details,
            ),
        ]
    if who not in record.authors:
        return [
            *found,
            Diagnostic(
                "writeup-not-author",
                f"{located.path}: {who} is not among write-up {w}'s authors "
                f"({', '.join(record.authors)}); its later acts are theirs (F24-R5)",
                details,
            ),
        ]
    if doc["action"] == writeup.AUTHOR_SIGN and (
        record.signer == who
        or any(
            a.n < n and a.action == writeup.AUTHOR_SIGN and a.writeup == w and a.signer == who
            for a in acts
        )
    ):
        found.append(
            Diagnostic(
                "writeup-signed-twice",
                f"{located.path}: {who} has already signed write-up {w} (F24-R10)",
                details,
            )
        )
    return found


def check_literature_record(  # noqa: PLR0911 — one return per rule
    graph_root: Path,
    located: Located,
    classification: Classification,
    *,
    signer: Signer | None = None,
    base: BaseReader | None = None,
) -> list[Diagnostic]:
    """F08-T40 (D-3, D-25, D-32 v3.35): a literature record validates and names the node it sits
    under. Unsigned (``via``, ``key``, ``signature`` all null, ``confirms`` null) it is anyone's
    proposal and nothing more is asked. Signed, it is checked as a steward record is: the
    signature verifies under its key; an ``approval-key`` record carries the approval key of the
    merge's parent tree (``signed.approval_key_problem``); its contributor is an active steward of
    the target or a listed curator (``real_identities``, the stewards read with the pull request's
    own records in the tree); a ``confirms`` names a record on the node; and an SSH signature is
    its signer's — the key they committed with as a steward, or they opened the pull request
    (``check_signer_opener``, F21-Q18). The products apply the same rule (``literature.derive``)."""
    from opn_gate import literature  # noqa: PLC0415 — only this check and the products read them

    data = _read(graph_root, located)
    if isinstance(data, Diagnostic):
        return [data]
    problems = _check_schema(located, data, code="record-invalid")
    if problems:
        return problems
    doc = _document(located, data)
    if isinstance(doc, Diagnostic):
        return [doc]
    if doc.get("node") != located.node_id:
        return [
            Diagnostic(
                "literature-node",
                f"{located.path} is a record for node {doc.get('node')!r}, and it sits under "
                f"nodes/{located.node_id}/ (D-25 v3.35)",
                {"path": located.path, "node": doc.get("node")},
            )
        ]
    record = literature.Record(PurePosixPath(located.path).name, doc)
    if not record.signed and not record.half_signed:
        if record.confirms is not None:
            return [
                Diagnostic(
                    "literature-signature",
                    f"{located.path}: an unsigned record is a proposal and confirms nothing; a "
                    "confirmation is signed by a steward of the target or a curator (D-32 v3.35)",
                    {"path": located.path, "confirms": record.confirms},
                )
            ]
        if record.disputes is not None:
            # F08-T43 (D-25 v3.45): a dispute is a signed act, as a confirmation is.
            return [
                Diagnostic(
                    "literature-signature",
                    f"{located.path}: an unsigned record is a proposal and disputes nothing; a "
                    "dispute is signed by a steward of the target or a curator (D-25 v3.45)",
                    {"path": located.path, "disputes": record.disputes},
                )
            ]
        return []
    verifier = signer or signed.default_signer()
    assert located.target_id is not None
    problem = literature.signature_problem(
        record,
        signers=real_identities(graph_root, located.target_id, signer=verifier),
        approval_key=approval_key(graph_root, base),
        verifier=verifier,
    )
    if problem is not None:
        code, reason = problem
        details = {"path": located.path, "signer": record.contributor}
        message = f"{located.path}: {reason}"
        if code == "literature-signer-unlisted":
            return [Diagnostic("literature-signer-unlisted", message, details)]
        return [Diagnostic("literature-signature", message, details)]
    node_dir = graph_root / "targets" / located.target_id / "nodes" / str(located.node_id)
    found = _literature_named_problems(located, record, node_dir)
    if found or _by_approval_key(doc):
        return found  # an approval-key signature is the service's act for the login it names
    return check_signer_opener(
        graph_root,
        located,
        classification,
        signer_name=record.contributor,
        key=str(doc.get(signed.KEY_FIELD) or ""),
        verifier=verifier,
    )


def check_shelving_record(  # noqa: PLR0911 — one return per rule
    graph_root: Path,
    located: Located,
    classification: Classification,
    *,
    signer: Signer | None = None,
    base: BaseReader | None = None,
) -> list[Diagnostic]:
    """F31-R1 (D-14, D-32 v3.47): a shelving record validates, names the node it sits under and
    is signed by an active steward of the target or a listed curator — under the approval key of
    the merge's parent tree through the service, or under the signer's own key, which is then
    their steward key or they opened the pull request (``check_signer_opener``). Then the tree's
    own rules, read from the parent tree and never from ``graph.json``: the root is never shelved
    (``node-root``); a statement a merged proof uses may not be (``node-used``, rule 3); a
    retirement names one of the node's merged partials (``shelving-route-unknown``). Nothing is
    asked about standing records: the directory is append-only and the latest record wins."""
    from opn_gate import shelving  # noqa: PLC0415 — only this check and the products read them

    data = _read(graph_root, located)
    if isinstance(data, Diagnostic):
        return [data]
    problems = _check_schema(located, data, code="record-invalid")
    if problems:
        return problems
    doc = _document(located, data)
    if isinstance(doc, Diagnostic):
        return [doc]
    if doc.get("node") != located.node_id:
        return [
            Diagnostic(
                "shelving-node",
                f"{located.path} is a record for node {doc.get('node')!r}, and it sits under "
                f"nodes/{located.node_id}/ (D-14 v3.47)",
                {"path": located.path, "node": doc.get("node")},
            )
        ]
    record = shelving.Record(PurePosixPath(located.path).name, doc)
    verifier = signer or signed.default_signer()
    assert located.target_id is not None
    problem = shelving.signature_problem(
        record,
        signers=real_identities(graph_root, located.target_id, signer=verifier),
        approval_key=approval_key(graph_root, base),
        verifier=verifier,
    )
    if problem is not None:
        code, reason = problem
        details = {"path": located.path, "signer": record.contributor}
        message = f"{located.path}: {reason}"
        if code == "shelving-signer-unlisted":
            return [Diagnostic("shelving-signer-unlisted", message, details)]
        return [Diagnostic("shelving-signature", message, details)]
    found = _shelving_tree_problems(graph_root, located, record)
    if found or _by_approval_key(doc):
        return found  # an approval-key signature is the service's act for the login it names
    return check_signer_opener(
        graph_root,
        located,
        classification,
        signer_name=record.contributor,
        key=str(doc.get(signed.KEY_FIELD) or ""),
        verifier=verifier,
    )


def _shelving_tree_problems(
    graph_root: Path, located: Located, record: ShelvingRecord
) -> list[Diagnostic]:
    """F31-R1's rules about the tree (rule 3): the root, a used statement, an unknown route —
    each read from the target as it loads, which is the parent tree plus this record."""
    from opn_gate import shelving  # noqa: PLC0415 — see check_shelving_record

    assert located.target_id is not None and located.node_id is not None
    details: dict[str, Any] = {"path": located.path, "node": located.node_id}
    try:
        tg = graphmod.load_target(graph_root, located.target_id)
    except (ValueError, OSError) as exc:  # SchemaError, GraphError: a graph defect
        return [
            Diagnostic(
                "graph-unreadable",
                f"{located.path}: targets/{located.target_id} does not load, so the record's "
                f"node cannot be judged: {exc}",
                details,
            )
        ]
    node = tg.nodes.get(located.node_id)
    if node is None:
        return [
            Diagnostic(
                "shelving-node",
                f"{located.path}: {located.node_id} is not a node of {located.target_id}",
                details,
            )
        ]
    # F31-Q18: a route record on the root retires one of the root's decompositions and never
    # shelves the root; only a node-scope record on the root is refused.
    if located.node_id == tg.root and record.scope != shelving.SCOPE_ROUTE:
        return [
            Diagnostic(
                "node-root",
                f"{located.path}: {located.node_id} is the root of {located.target_id}; the root "
                "is never shelved (D-14 v3.47)",
                details,
            )
        ]
    if located.node_id in shelving.used_nodes(tg.nodes):
        return [
            Diagnostic(
                "node-used",
                f"{located.path}: a merged proof uses {located.node_id}; a statement a proof "
                "rests on is not shelved (D-14 v3.47)",
                details,
            )
        ]
    if record.scope == shelving.SCOPE_ROUTE:
        known = [p.path for p in node.partials]
        if record.route not in known:
            listed = f" (its partials: {', '.join(known)})" if known else ""
            return [
                Diagnostic(
                    "shelving-route-unknown",
                    f"{located.path}: {record.route!r} is not a merged partial of "
                    f"{located.node_id}{listed}",
                    {**details, "route": record.route, "partials": known},
                )
            ]
    return []


def _literature_named_problems(
    located: Located, record: LiteratureRecord, node_dir: Path
) -> list[Diagnostic]:
    """What a signed record names: ``confirms`` is a record on the node; ``disputes`` (F08-T43,
    D-25 v3.45) is an unsigned proposal on the node — not a missing file, not the record itself,
    not a signed record (a later signed record supersedes one by date, with nothing to dispute);
    and never both, a conflict returned alone."""
    named = record.confirms
    rejected = record.disputes
    if named is not None and rejected is not None:
        return [
            Diagnostic(
                "literature-record-conflict",
                f"{located.path}: confirms {named!r} and disputes {rejected!r}; a signed record "
                "names the proposal it confirms or the one it disputes, never both (D-25 v3.45)",
                {"path": located.path, "confirms": named, "disputes": rejected},
            )
        ]
    found: list[Diagnostic] = []
    if named is not None and not (node_dir / named).is_file():
        found.append(
            Diagnostic(
                "literature-record-unknown",
                f"{located.path}: confirms {named!r}, which is not a record on the node",
                {"path": located.path, "confirms": named},
            )
        )
    if rejected is not None:
        why = _not_a_proposal(node_dir, rejected, own=record.path)
        if why is not None:
            found.append(
                Diagnostic(
                    "literature-record-unknown",
                    f"{located.path}: disputes {rejected!r}, which {why}",
                    {"path": located.path, "disputes": rejected},
                )
            )
    return found


def _not_a_proposal(node_dir: Path, named: str, *, own: str) -> str | None:
    """F08-T43 (D-25 v3.45): why ``named`` (relative to the node) is not an unsigned proposal a
    signed record may dispute, or ``None`` when it is one."""
    from opn_gate import literature  # noqa: PLC0415 — only the literature checks read it

    if named == own:
        return "is this record itself"
    path = node_dir / named
    if not path.is_file():
        return "is not a record on the node"
    try:
        doc = schemas.load_yaml(path)
    except schemas.SchemaError:
        return "is not a record that reads"
    other = literature.Record(path.name, doc)
    if other.signed or other.half_signed:
        return "is a signed record, not a proposal"
    return None


#: F26-R1 (D-9 v3.39): the review records a pull request may carry, and the job's own.
REVIEW_RECORD_ROLES: tuple[Role, ...] = (
    "review",
    "candidate",
    "review-answer",
    "review-signature",
    "intent-test",
    "review-question",
    "pair",
    "review-exhibit",
    "pair-proof",
)
REVIEW_JOB_ROLES: tuple[Role, ...] = ("intent-test", "review-question", "pair", "review-exhibit")


#: F26-R2: the opener role of the background review the gate opens on an existing target. It is
#: never admitted by pull request: ``opn-gate review open`` writes into a checkout for a
#: curator's direct commit (``review_open``).
REVIEW_NETWORK_ROLE = "network"


def check_review_record(
    graph_root: Path,
    located: Located,
    classification: Classification,
    *,
    signer: Signer | None = None,
    base: BaseReader | None = None,
) -> list[Diagnostic]:
    """F26-T1: a review record validates against its schema and names the target it sits under;
    a record only the review job writes (R13) is refused in any pull request. F26-T3: the
    opening (``review.yaml``) is admitted by the rule of R2 (``check_review_opening``). The
    roles' further rules — the blind rule, who may answer or sign — are T5 and T10's and arrive
    beside this, never instead of it."""
    if located.role in REVIEW_JOB_ROLES:
        return [
            Diagnostic(
                "review-job-record",
                f"{located.path}: a {located.role} record is written only by the gate's review job "
                "(F26-R13); a pull request may add a candidate, an answer or a signature",
                {"path": located.path, "role": located.role},
            )
        ]
    if located.path.endswith(".lean"):
        return []  # the Lean beside a candidate is checked with the record and by the job
    data = _read(graph_root, located)
    if isinstance(data, Diagnostic):
        return [data]
    problems = _check_schema(located, data, code="record-invalid")
    doc = None if problems else _document(located, data)
    if isinstance(doc, Diagnostic):
        problems.append(doc)
    elif doc is not None and doc.get("target") != located.target_id:
        problems.append(
            Diagnostic(
                "review-target-mismatch",
                f"{located.path} is a record for target {doc.get('target')!r}, and it sits under "
                f"targets/{located.target_id}/ (F26-R1)",
                {"path": located.path, "target": doc.get("target")},
            )
        )
    elif doc is not None and located.role == "review":
        problems.extend(
            check_review_opening(graph_root, located, classification, doc, signer=signer, base=base)
        )
    elif doc is not None and located.role == "pair-proof":
        problems.extend(check_pair_proof_record(graph_root, located, classification, doc))
    return problems


def check_pair_proof_record(
    graph_root: Path, located: Located, classification: Classification, doc: dict[str, Any]
) -> list[Diagnostic]:
    """F26-T17 (R8; D-9 v3.39): a contributor's settlement of one open pair direction, before any
    sandbox. The record is named for itself (``pair_proof_check.name_problem``); it is the work
    of whoever the pull request acts for, the opener or, when the service opened it, the record's
    own author (``acting_names``, F18-Q7's precedent as for candidates and answers); and the tree
    takes it (``pair_proof_check.admissible``): the review, both candidates surviving at the
    hashes it carries, the direction open, not settled already, the kind fitting, the Lean the
    template's.

    The tree read is the checkout at the merge commit. The pull request adds this one file and
    nothing else (the mode carries one record, ``pair-proof-multiple``), and it sits under
    ``pair-proofs/``, which nothing the rules read derives from, so the candidates, exhibits and
    pairs read here are the merge's parent's; the record itself is passed over by name when the
    earlier records are read. The Lean is judged in the sandbox next (``needs_pair_proof``)."""
    from opn_gate import pair_proof_check  # noqa: PLC0415 — the verdict imports the review's

    name = PurePosixPath(located.path).name
    found = pair_proof_check.name_problem(doc, name)
    if found is not None:
        return [_at(found, located)]
    author = str(doc.get("author"))
    names = acting_names(graph_root, classification, author)
    if author not in names:
        return [
            Diagnostic(
                "pair-proof-not-author",
                f"{located.path}: author {author!r} is not who this pull request acts for; a pair "
                "proof is credited to the one who files it, and the service writes the author "
                "from the sign-in (F26-R8, F18-Q7)",
                {"path": located.path, "author": author, "opened_by": sorted(names)},
            )
        ]
    target_dir = graph_root / "targets" / located.target_id
    got = pair_proof_check.admissible(target_dir, doc, own=name)
    return [_at(got, located)] if isinstance(got, Diagnostic) else []


def _at(found: Diagnostic, located: Located) -> Diagnostic:
    """``found`` with the record's path at the front of its message and in its details."""
    return Diagnostic(
        found.code, f"{located.path}: {found.message}", {"path": located.path, **found.details}
    )


def check_review_opening(  # noqa: PLR0911, PLR0913 — one return per rule; the record and its tree
    graph_root: Path,
    located: Located,
    classification: Classification,
    doc: dict[str, Any],
    *,
    signer: Signer | None = None,
    base: BaseReader | None = None,
) -> list[Diagnostic]:
    """F26-R2 (D-9 v3.39): who may open a review, read from the merge's parent tree.

    The opener's role is one ``policy.json``'s ``review_openers`` lists (``policy/v4``; the
    default is all three, and a pull request cannot widen the setting for itself, since the
    policy is read from the base). The opener holds that role: a ``curator`` is a half of a
    ``curators.json`` pair, a ``steward`` an active steward of the target (F15-R1), and a
    ``proposer`` is whoever the pull request acts for — F26-T10's proposal record will name the
    proposer, and until it does the identity is held to ``acting_names`` alone. In every role the
    opener is who the pull request acts for (the opener, or the record's own identity when the
    service opened it, F18-Q7). ``network`` is never admitted by pull request: the background
    opening is a curator's direct commit of what ``opn-gate review open`` wrote. And a root
    version has one review: where the base already holds ``review.yaml``, the new record names
    the old one in ``supersedes`` (by the old record's ``source.ref``, the root version it
    reviewed) or is refused. Without ``base`` the checkout holds the record under check itself,
    so the opened-twice rule is the gate run's and the local check's alone when a base is given.
    """
    raw = doc.get("opened_by")
    opened_by: dict[str, Any] = raw if isinstance(raw, dict) else {}
    identity = str(opened_by.get("identity"))
    role = str(opened_by.get("role"))
    details = {"path": located.path, "identity": identity, "role": role}
    if role == REVIEW_NETWORK_ROLE:
        return [
            Diagnostic(
                "review-network-by-hand",
                f"{located.path}: a review opened by the network is the background review, "
                "written by `opn-gate review open` into a checkout for a curator's direct commit, "
                "never a pull request (F26-R2); open it as a proposer, steward or curator",
                details,
            )
        ]
    try:
        rules = _parent_policy(graph_root, base)
    except schemas.SchemaError as exc:
        return [
            Diagnostic(
                "review-opener-not-allowed",
                f"{located.path}: policy.json does not read, so no role may open a review: {exc}",
                details,
            )
        ]
    if role not in rules.review_openers:
        return [
            Diagnostic(
                "review-opener-not-allowed",
                f"{located.path}: policy.json lets {_roles_phrase(rules.review_openers)} open a "
                f"review, and this one is opened as a {role} (F26-R2)",
                {**details, "allowed": list(rules.review_openers)},
            )
        ]
    names = acting_names(graph_root, classification, identity)
    reason = _review_role_not_held(
        graph_root, located.target_id, role, identity, names=names, signer=signer
    )
    if reason is not None:
        return [
            Diagnostic(
                "review-opener-not-held",
                f"{located.path}: {reason} (F26-R2)",
                {**details, "opened_by": sorted(names)},
            )
        ]
    if base is None:
        return []
    existing = parent_file(graph_root, base, located.path)
    if existing is None:
        return []
    try:
        old = yaml.safe_load(existing.decode("utf-8"))
    except (UnicodeDecodeError, yaml.YAMLError):
        old = None
    old_source = old.get("source") if isinstance(old, dict) else None
    old_ref = old_source.get("ref") if isinstance(old_source, dict) else None
    supersedes = doc.get("supersedes")
    if old_ref is None or supersedes != old_ref:
        return [
            Diagnostic(
                "review-opened-twice",
                f"{located.path}: a review of this target is already open on root "
                f"{old_ref!r}; a second opening follows a D-8 revision of the root and names the "
                f"review it replaces in `supersedes` (F26-R1), and this one names {supersedes!r}",
                {**details, "existing": old_ref, "supersedes": supersedes},
            )
        ]
    return []


def _roles_phrase(roles: tuple[str, ...]) -> str:
    return "nobody" if not roles else " or ".join(f"a {r}" for r in roles)


def _review_role_not_held(  # noqa: PLR0913 — the role, who claims it, and what the tree says
    graph_root: Path,
    target_id: str,
    role: str,
    identity: str,
    *,
    names: frozenset[str],
    signer: Signer | None,
) -> str | None:
    """Why ``identity`` does not hold ``role`` for this pull request, or ``None`` when they do."""
    if identity not in names:
        return (
            f"opened_by.identity {identity!r} is not who this pull request acts for; a review is "
            "opened by the one who asks, and the service writes the identity from the sign-in"
        )
    if role == "curator":
        try:
            listed = load_curators(graph_root)
        except CuratorsError:
            listed = Curators()
        halves = {half for pair in listed.identities for half in pair}
        if not (names & halves):
            return f"{identity!r} is not a listed curator (curators.json)"
    elif role == "steward":
        verifier = signer or signed.default_signer()
        active = set(steward.active_logins(graph_root / "targets" / target_id, verifier))
        if not (names & active):
            return f"{identity!r} is not an active steward of {target_id} (F15-R1)"
    elif role != "proposer":
        return f"{role!r} is not a role that opens a review"
    return None


#: F25-R5: ``registrations/<date>-<n>.yaml``, the date the record was filed and a number from 1.
_REGISTRATION_NAME_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}-[1-9][0-9]*\.ya?ml$")
ATTESTATIONS_DIR = "attestations"
OK_VERDICT = "pass"


def check_registration(  # noqa: PLR0911 — one return per rule
    graph_root: Path,
    located: Located,
    classification: Classification,
    *,
    signer: Signer | None = None,
) -> list[Diagnostic]:
    """F25-R5 (D-3, D-10 v3.37): a registration record validates, names the target it sits under
    and is named ``<date>-<n>``; its ``submitted_by`` is a listed curator or an active steward of
    the target (``real_identities``) and is who the pull request acts for — the opener, or the
    record's own author when the service opened it (``acting_names``, F18-Q7); its ``proof.node``
    is a node of the target and ``proof.attestation`` a passing attestation of that node; and its
    ``graph_commit`` is in the checkout's history when the checkout is a repository with one
    (``_commit_problem``). Nothing here is a verdict about the registry: the record says what the
    curator was told, and the products derive the latest (``registrations.derive``)."""
    data = _read(graph_root, located)
    if isinstance(data, Diagnostic):
        return [data]
    problems = _check_schema(located, data, code="record-invalid")
    if problems:
        return problems
    doc = _document(located, data)
    if isinstance(doc, Diagnostic):
        return [doc]
    if doc.get("target") != located.target_id:
        return [
            Diagnostic(
                "registration-target-mismatch",
                f"{located.path} is a record for target {doc.get('target')!r}, and it sits under "
                f"targets/{located.target_id}/ (F25-R5)",
                {"path": located.path, "target": doc.get("target")},
            )
        ]
    name = PurePosixPath(located.path).name
    if not _REGISTRATION_NAME_RE.match(name):
        return [
            Diagnostic(
                "registration-name",
                f"{located.path}: a registration record is registrations/<date>-<n>.yaml, the date "
                "it was filed and a number from 1 (F25-R5)",
                {"path": located.path},
            )
        ]
    submitted_by = str(doc.get("submitted_by"))
    verifier = signer or signed.default_signer()
    if submitted_by not in real_identities(graph_root, located.target_id, signer=verifier):
        return [
            Diagnostic(
                "registration-not-curator",
                f"{located.path}: submitted_by {submitted_by!r} is neither a listed curator nor an "
                f"active steward of {located.target_id}; a registration is theirs to record "
                "(D-10 v3.37)",
                {"path": located.path, "submitted_by": submitted_by},
            )
        ]
    names = acting_names(graph_root, classification, submitted_by)
    if submitted_by not in names:
        return [
            Diagnostic(
                "registration-not-opener",
                f"{located.path}: submitted_by {submitted_by!r} did not open this pull request "
                "(F25-R5); the service writes it from the sign-in that asked",
                {"path": located.path, "submitted_by": submitted_by, "opened_by": sorted(names)},
            )
        ]
    raw_proof = doc.get("proof")
    proof: dict[str, Any] = raw_proof if isinstance(raw_proof, dict) else {}
    node = str(proof.get("node"))
    target_dir = graph_root / "targets" / located.target_id
    if not (target_dir / "nodes" / node / "META.yaml").is_file():
        return [
            Diagnostic(
                "registration-proof-unknown",
                f"{located.path}: proof.node {node!r} is not a node of {located.target_id}",
                {"path": located.path, "node": node},
            )
        ]
    found = _attestation_problem(graph_root, located, str(proof.get("attestation")), node)
    if found is not None:
        return [found]
    commit = str(doc.get("graph_commit"))
    reason = _commit_problem(graph_root, commit)
    if reason is not None:
        return [
            Diagnostic(
                "registration-commit-unknown",
                f"{located.path}: {reason}",
                {"path": located.path, "graph_commit": commit},
            )
        ]
    return []


def _attestation_problem(
    graph_root: Path, located: Located, number: str, node: str
) -> Diagnostic | None:
    """Why ``attestations/<number>.json`` is not a passing attestation of ``node``, or ``None``.
    The attestation is the fact a registration rests on (F25-R5): what was registered is what
    that merge proved."""
    rel = f"{ATTESTATIONS_DIR}/{number}.json"
    details = {"path": located.path, "node": node, "attestation": number}
    path = graph_root / rel
    if not path.is_file():
        return Diagnostic(
            "registration-attestation-unknown",
            f"{located.path}: proof.attestation names {rel}, which is not on the graph",
            details,
        )
    try:
        att = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return Diagnostic(
            "registration-attestation-mismatch",
            f"{located.path}: {rel} does not read as an attestation",
            details,
        )
    if not isinstance(att, dict) or att.get("node_id") != node:
        attested = att.get("node_id") if isinstance(att, dict) else None
        return Diagnostic(
            "registration-attestation-mismatch",
            f"{located.path}: {rel} attests node {attested!r}, not proof.node {node!r}",
            details,
        )
    if att.get("verdict") != OK_VERDICT:
        return Diagnostic(
            "registration-attestation-mismatch",
            f"{located.path}: {rel} is not a passing attestation (verdict {att.get('verdict')!r})",
            details,
        )
    return None


def _commit_problem(graph_root: Path, commit: str) -> str | None:
    """Why ``commit`` is not in the checkout's history, or ``None`` when it is — or when the
    question cannot be asked: a plain tree (every fixture, the service's scratch copy) or a
    shallow clone has no history to answer from, and a check that cannot run refuses nothing
    (F25-Q, proposed). Child git calls drop the repository variables (log, 2026-09-11)."""
    if not (graph_root / ".git").exists():
        return None
    env = config.child_environment(drop=config.GIT_REPO_VARIABLES)

    def git(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", "-C", str(graph_root), *args],
            capture_output=True,
            text=True,
            check=False,
            env=env,
        )

    shallow = git("rev-parse", "--is-shallow-repository")
    if shallow.returncode != 0 or shallow.stdout.strip() != "false":
        return None
    if git("merge-base", "--is-ancestor", commit, "HEAD").returncode == 0:
        return None
    return (
        f"graph_commit {commit[:12]}… is not in the graph's history; name the commit the wrapper "
        "was exported from (opn-export.json)"
    )


def _github_unverified(
    located: Located, doc: dict[str, Any], classification: Classification, curators: Curators
) -> Diagnostic | None:
    """F34-T13 (D-19 v3.51 (ii)): only the service knows a pseudonym's pairing, so only it writes
    the GitHub login; a hand-opened record may carry only the login ``curators.json`` pairs with
    its pseudonym."""
    github = doc.get("github")
    if github is None or classification.by_service:
        return None
    pseudonym = str(doc.get("pseudonym"))
    paired_login = next((login for p, login in curators.identities if p == pseudonym), None)
    if github == paired_login:
        return None
    return Diagnostic(
        "display-name-github-unverified",
        f"{located.path}: a display name's GitHub login is written by the service from its own "
        "record of the pairing, never by hand (D-19 v3.51)",
        {"path": located.path, "pseudonym": pseudonym, "github": github},
    )


def check_display_name(  # noqa: PLR0911 — one return per rule
    graph_root: Path,
    located: Located,
    classification: Classification,
    *,
    signer: Signer | None = None,
    base: BaseReader | None = None,
) -> list[Diagnostic]:
    """F25-R6 (D-3, D-19 v3.37): a display-name record validates, sits at
    ``names/<pseudonym>.yaml`` for the pseudonym it carries, and its signature verifies under its
    key. Written by the holder of the pseudonym and nobody else: through the service, the record
    is signed with the approval key of the merge's parent tree (``check_approval_signature``) and
    the service acts for the bearer it names; opened by hand, its pseudonym must be the one the
    graph pairs with the opener's login (``curators.json``), whether the approval key or the
    opener's own SSH key signed it — a login spelled like a pseudonym is never its holder
    (``acting_names``'s rule). No pairing exists for an ordinary contributor, so a hand-opened
    SSH record for one is refused by name: the route is ``POST /me/name`` (F25-Q, proposed)."""
    data = _read(graph_root, located)
    if isinstance(data, Diagnostic):
        return [data]
    problems = _check_schema(located, data, code="record-invalid")
    if problems:
        return problems
    doc = _document(located, data)
    if isinstance(doc, Diagnostic):
        return [doc]
    pseudonym = str(doc.get("pseudonym"))
    if PurePosixPath(located.path).stem != pseudonym:
        return [
            Diagnostic(
                "display-name-stem-mismatch",
                f"{located.path} carries a record for {pseudonym!r}; a display name is "
                f"{paths.NAMES_DIR}/<pseudonym>.yaml (F25-R6)",
                {"path": located.path, "pseudonym": pseudonym},
            )
        ]
    verifier = signer or signed.default_signer()
    if not signed.verifies(doc, verifier):
        return [
            Diagnostic(
                "display-name-unsigned",
                f"{located.path}: the signature does not verify under the record's key",
                {"path": located.path, "pseudonym": pseudonym},
            )
        ]
    try:
        curators = load_curators(graph_root)
    except CuratorsError:
        curators = Curators()
    paired_to_opener = {p for p, login in curators.identities if login == classification.author}
    unverified = _github_unverified(located, doc, classification, curators)
    if unverified is not None:
        return [unverified]
    if _by_approval_key(doc):
        found = check_approval_signature(graph_root, located, doc, base)
        if found:
            return found
        if classification.by_service or pseudonym in paired_to_opener:
            return []  # the service acts for the bearer it names; a curator for her own pseudonym
        return [
            Diagnostic(
                "display-name-not-owner",
                f"{located.path}: a display name is written by the holder of {pseudonym!r} alone "
                "(D-3 v3.37), and this pull request does not act for them",
                {"path": located.path, "pseudonym": pseudonym, "opened_by": classification.author},
            )
        ]
    if not classification.by_service and pseudonym in paired_to_opener:
        return []
    if not classification.by_service and any(p == pseudonym for p, _ in curators.identities):
        return [
            Diagnostic(
                "display-name-not-owner",
                f"{located.path}: {pseudonym!r} is paired with a login that did not open this pull "
                "request (D-3 v3.37)",
                {"path": located.path, "pseudonym": pseudonym, "opened_by": classification.author},
            )
        ]
    return [
        Diagnostic(
            "display-name-ssh-unpaired",
            f"{located.path}: an SSH-signed display name needs a login the graph pairs with "
            f"{pseudonym!r}, and none is; the holder sets it through POST /me/name, which the "
            "service signs with the approval key (F25-R6)",
            {"path": located.path, "pseudonym": pseudonym, "opened_by": classification.author},
        )
    ]


def check_formalization(graph_root: Path, located: Located) -> list[Diagnostic]:
    """F14-R7: a formalization arrives as its record and its statement, and the pair is sound —
    one sorry-bodied theorem, declared and hashed as the record says, never a node's name, library
    and ``Defs.*`` imports only (``formalizations.problems``). The record's path carries the
    check; its statement is checked through it, so a pair is reported once, and a statement with no
    record beside it is ``formalization-incomplete``. That it is added, not modified, is the curator
    mode's rule (a formalization is not a modifiable role)."""
    from opn_gate import formalizations  # noqa: PLC0415 — only these paths need it

    parts = PurePosixPath(located.path).parts
    name = parts[3] if len(parts) > 3 else ""
    target_dir = graph_root / "targets" / located.target_id
    record = formalizations.formalizations_dir(target_dir) / name / formalizations.RECORD_FILE
    if located.role == "formalization-statement" and record.is_file():
        return []
    return formalizations.problems(target_dir, name)


def check_evidence(graph_root: Path, located: Located) -> list[Diagnostic]:
    """F14-R3: an evidence record validates, and it speaks for the root as it stands at head.

    A record pinned to another statement would count for nothing at step 9, so adding one is a
    mistake the curator hears about now (``evidence-stale``) rather than a record that silently
    does nothing. Whether the score is the catalog's is the curator's act, like the record
    itself; the attestation cites the file, so the claim is public (F14-R6)."""
    data = _read(graph_root, located)
    if isinstance(data, Diagnostic):
        return [data]
    problems = _check_schema(located, data, code="record-invalid")
    if problems:
        return problems
    doc = _document(located, data)
    if isinstance(doc, Diagnostic):
        return [doc]
    target_dir = graph_root / "targets" / located.target_id
    try:
        current = qa.subject_hash(target_dir, fidelity.ROOT_SUBJECT)
    except ValueError as exc:  # QaError, GraphError, SchemaError: the root does not read
        return [
            Diagnostic(
                "evidence-unreadable",
                f"{located.path}: the root's statement does not read: {exc}",
                {"path": located.path},
            )
        ]
    if doc.get("statement_hash") != current:
        return [
            Diagnostic(
                "evidence-stale",
                f"{located.path}: pinned to {doc.get('statement_hash')}, and the root's statement "
                f"as it stands is {current} (F14-R3)",
                {"path": located.path, "recorded": doc.get("statement_hash"), "current": current},
            )
        ]
    return []


_ABSENT = object()


def check_target_record(graph_root: Path, located: Located) -> list[Diagnostic]:
    """F11-R1, F25-R4 (D-34): an intake's ``target.yaml`` satisfies the version it declares.

    Until F25-T5 nothing on the gate read the record an intake added: D-6's artifact rules are
    ``intake new``'s and run where the curator ran it, and every record the tool wrote had been
    validated by ``intake.write_doc``. A classification is the first field the registry reads
    off the record, so a malformed one — a code that is not an arXiv category, nine MSC codes —
    must be refused here too, by the schema and not by a second statement of it.
    """
    data = _read(graph_root, located)
    if isinstance(data, Diagnostic):
        return [data]
    doc = _document(located, data)
    if isinstance(doc, Diagnostic):
        return [doc]
    declared = intake.record_schema(doc)
    return [
        Diagnostic(
            "record-invalid",
            f"{located.path} does not satisfy {declared}: {v.path}: {v.message}",
            {"path": located.path, "schema": declared, "field": v.path},
        )
        for v in schemas.violations(doc, declared)[:5]
    ]


def check_posting(  # noqa: PLR0911 — one return per rule
    graph_root: Path, located: Located, base: BaseReader | None
) -> list[Diagnostic]:
    """F11-R5, D-10: a modified target record records its posting and nothing else.

    Two facts, one from each side of the diff: at the base ``posting`` was null (``intake post``
    records a posting once, so a rewrite or a removal is refused), and at the head it is a
    posting the record's schema accepts — with every other field exactly as it was, because the
    record's other fields are D-6's artifacts and are not re-opened by posting (F11-Q10).
    """
    if base is None:
        return [
            Diagnostic(
                "posting-unverified",
                f"{located.path}: whether the target had no posting before is a fact about the "
                "base commit, which this check was not given (F11-R5)",
                {"path": located.path},
            )
        ]
    before_bytes = base(located.path)
    data = _read(graph_root, located)
    if isinstance(data, Diagnostic):
        return [data]
    after = _document(located, data)
    if isinstance(after, Diagnostic):
        return [after]
    before = _document(located, before_bytes) if before_bytes is not None else None
    if not isinstance(before, dict):
        return [
            Diagnostic(
                "posting-unverified",
                f"{located.path}: the base commit holds no readable target record to compare the "
                "posting against (F11-R5)",
                {"path": located.path},
            )
        ]
    declared = intake.record_schema(after)  # D-34: validated at the version it declares
    violations = schemas.violations(after, declared)
    if violations:
        return [
            Diagnostic(
                "record-invalid",
                f"{located.path} does not satisfy {declared}: {v.path}: {v.message}",
                {"path": located.path, "schema": declared, "field": v.path},
            )
            for v in violations[:5]
        ]
    changed = sorted(
        key
        for key in set(before) | set(after)
        if key != "posting" and before.get(key, _ABSENT) != after.get(key, _ABSENT)
    )
    if changed:
        return [
            Diagnostic(
                "posting-fields",
                f"{located.path}: a curator modifies a target record only to record its D-10 "
                f"posting (F11-R5); this change also edits {', '.join(changed)}",
                {"path": located.path, "fields": changed},
            )
        ]
    if before.get("posting") is not None:
        return [
            Diagnostic(
                "posting-recorded",
                f"{located.path}: the target is already posted at {before['posting'].get('url')}; "
                "a posting is recorded once and never rewritten or removed (F11-R5, D-10)",
                {"path": located.path, "posting": before["posting"]},
            )
        ]
    if after.get("posting") is None:
        return [
            Diagnostic(
                "posting-absent",
                f"{located.path}: the change records no posting; a curator modifies a target "
                "record only to record its D-10 posting (F11-R5)",
                {"path": located.path},
            )
        ]
    return []


def check_certificate(  # noqa: PLR0911, PLR0912, PLR0915 — one return per rule that stops the rest
    graph_root: Path, classification: Classification
) -> list[Diagnostic]:
    """F11-R3, D-9, F12-R9: a certificate pull request is its signer's, on a screened statement.

    In order: the target is curated (its ``target.yaml`` is in the tree — and since this pull
    request adds certificates only, the head's record is the base's); every added file is a
    certificate valid at the version it declares, named for the one subject it grades, which is
    the root or one of the target's definitions. Then, per certificate: it is ``fidelity/v2`` and
    pinned to the subject's hash at head (F11-T9: anything else merges and counts for nothing,
    ``certificate-unpinned`` / ``certificate-stale``); the pull request's author is its attestor;
    it agrees with the subject's author on record (the earliest certificate already in the tree);
    and from ``screened-and-signed`` up the attestor is not that author. Last, for a signature,
    the subject's QA pass is complete for the statement as it stands, read from the files alone
    (``qa.require_complete``) — the exhibit replay F12-R9 adds belongs to the command, which runs
    where a toolchain is; this mode starts no sandbox.
    """
    target_id = classification.target_id
    assert target_id is not None
    target_dir = graph_root / "targets" / target_id
    if not intake.record_path(target_dir).is_file():
        return [
            Diagnostic(
                "certificate-uncurated",
                f"{target_id} has no {intake.TARGET_FILE}: certificates stand beside a curated "
                "target (F11-R3), and a new target's certificates ride in its intake (F11-R2)",
                {"target": target_id},
            )
        ]
    docs: list[tuple[Located, dict[str, Any]]] = []
    problems: list[Diagnostic] = []
    for located in classification.located:
        data = _read(graph_root, located)
        doc = data if isinstance(data, Diagnostic) else _document(located, data)
        if isinstance(doc, Diagnostic):
            problems.append(doc)
            continue
        # Validated against the version the file declares, from the set the reader accepts
        # (D-34); whether that version may still be *added* is the unpinned rule below.
        declared = str(doc.get("schema"))
        if declared not in fidelity.READABLE_SCHEMAS:
            problems.append(
                Diagnostic(
                    "certificate-invalid",
                    f"{located.path} declares {declared!r}; a fidelity certificate is one of "
                    f"{', '.join(fidelity.READABLE_SCHEMAS)}",
                    {"path": located.path, "schema": declared},
                )
            )
            continue
        violations = schemas.violations(doc, declared)
        problems.extend(
            Diagnostic(
                "certificate-invalid",
                f"{located.path} does not satisfy {declared}: {v.path}: {v.message}",
                {"path": located.path, "schema": declared, "field": v.path},
            )
            for v in violations[:5]
        )
        if not violations:
            docs.append((located, doc))
    if problems:
        return problems
    for located, doc in docs:
        if certificate_subject(located.path) != doc["subject"]:
            problems.append(
                Diagnostic(
                    "certificate-name",
                    f"{located.path} grades {doc['subject']!r}; a certificate is named "
                    f"fidelity/<subject>-<n>.yaml for the subject it grades (F11-R3)",
                    {"path": located.path, "subject": doc["subject"]},
                )
            )
    if problems:
        return problems
    subject = str(docs[0][1]["subject"])
    known = fidelity.subjects_of(target_dir)
    if subject not in known:
        return [
            Diagnostic(
                "certificate-subject",
                f"{subject!r} is not a fidelity subject of {target_id}; D-9's subjects are the "
                f"root and each definition: {', '.join(known)}",
                {"subject": subject, "subjects": list(known)},
            )
        ]
    added = {PurePosixPath(loc.path).name for loc, _ in docs}
    try:
        on_disk = fidelity.load(target_dir).get(subject, [])
    except ValueError as exc:  # SchemaError: an earlier certificate no longer reads
        return [Diagnostic("certificate-invalid", str(exc), {"subject": subject})]
    on_record = fidelity.author_of([c for c in on_disk if c.path.name not in added])
    try:
        current = fidelity.current_hash(target_dir, subject)
    except ValueError as exc:  # QaError: the root does not load, so no statement to pin
        current = None
        unhashable: str | None = str(exc)
    else:
        unhashable = None
    author = classification.author
    for located, doc in docs:
        attestor, grade = str(doc["attestor"]), str(doc["grade"])
        subject_author = str(doc["subject_author"])
        if doc["schema"] != fidelity.SCHEMA:
            problems.append(
                Diagnostic(
                    "certificate-unpinned",
                    f"{located.path} is {doc['schema']}, which pins no statement and counts for "
                    f"nothing; a new certificate is {fidelity.SCHEMA}, pinned to the statement it "
                    "signs (D-9, F12-R9)",
                    {"path": located.path, "schema": doc["schema"]},
                )
            )
        elif doc["statement_hash"] != current:
            pinned = doc["statement_hash"]
            problems.append(
                Diagnostic(
                    "certificate-stale",
                    f"{located.path} is pinned to {pinned}, and {subject!r} as it stands is "
                    + (current if current is not None else f"unreadable ({unhashable})")
                    + ": a certificate counts only for the statement it was signed against "
                    "(D-9, F12-R9)",
                    {"path": located.path, "statement_hash": pinned, "current": current},
                )
            )
        if author is None or attestor != author:
            who = "unknown" if author is None else repr(author)
            problems.append(
                Diagnostic(
                    "certificate-attestor",
                    f"{located.path} is attested by {attestor!r} and the pull request was opened "
                    f"by {who}: a certificate is its signer's own pull request (F11-R3, D-9)",
                    {"path": located.path, "attestor": attestor, "author": author},
                )
            )
        if on_record is not None and subject_author != on_record:
            problems.append(
                Diagnostic(
                    "certificate-author",
                    f"{located.path} names {subject_author!r} as the author of {subject!r}, which "
                    f"is on record as authored by {on_record!r}; a subject has one author (D-9)",
                    {
                        "path": located.path,
                        "subject_author": subject_author,
                        "on_record": on_record,
                    },
                )
            )
        if fidelity.is_signature(grade) and attestor == subject_author:
            problems.append(
                Diagnostic(
                    "certificate-self-signed",
                    f"{located.path}: {attestor!r} authored {subject!r}, so they cannot attest it "
                    f"at {grade!r}; every rung from {fidelity.SIGNED_FROM} up is a non-author's "
                    "signature (D-9, F11-R3)",
                    {"path": located.path, "attestor": attestor, "grade": grade},
                )
            )
    if problems:
        return problems
    if any(fidelity.is_signature(str(doc["grade"])) for _, doc in docs):
        try:
            qa.require_complete(target_dir, subject, routed=qa.routed_by_claims(target_dir))
        except ValueError as exc:  # QaError, or a record or root that does not load
            return [
                Diagnostic(
                    "certificate-qa-incomplete",
                    f"{exc} — a signature from {fidelity.SIGNED_FROM} up rests on a complete QA "
                    "pass for the statement as it stands (F12-R9, D-9)",
                    {"subject": subject, "qa_code": getattr(exc, "code", None)},
                )
            ]
    return []


def check_activation(
    graph_root: Path, located: Located, data: bytes, classification: Classification
) -> list[Diagnostic]:
    """F14-R2 (was F11-R4, R5; D-33): a curated target is declared ``active`` only as activation
    allows.

    The rule is ``intake.activation_refusal`` — the one both ``intake activate`` and ``opn-gate
    status <target> active`` apply (F11-T10): from ``listed`` or ``dormant`` only, and not while an
    upstream edit freezes the root (the grade and the posting left the rule with F14-R1).
    A record written any other way reaches the graph through this check instead. The gate sees
    the tree *after* the pull request, whose latest status record is this one, so the status it
    flips from is read with the pull request's own status records left out — the base's, since
    status records are append-only. A target with no ``target.yaml`` keeps F08-R11, since
    claimability is not derived for it (F11-Q4, Q5).
    """
    doc = _document(located, data)
    if isinstance(doc, Diagnostic) or doc.get("status") != intake.ACTIVE:
        return [doc] if isinstance(doc, Diagnostic) else []
    target_dir = graph_root / "targets" / located.target_id
    added = frozenset(
        PurePosixPath(loc.path).name
        for loc in classification.located
        if loc.role == "target-status" and loc.target_id == located.target_id
    )
    try:
        record = intake.load_doc(target_dir)
        if record is None:
            return []
        prior = records.load_target_status(target_dir, exclude=added)
        refusal = intake.activation_refusal_from(
            target_dir, record, prior.status if prior is not None else None
        )
    except ValueError as exc:  # SchemaError, FidelityError, QaError: the inputs do not read
        refusal = f"claimability cannot be derived: {exc}"
    if refusal is None:
        return []
    return [
        Diagnostic(
            "activation-refused",
            f"{located.path}: {located.target_id} cannot be declared active (F11-R4, R5; D-6, "
            f"D-33): {refusal}",
            {"path": located.path, "refusal": refusal},
        )
    ]


def check_proposed_for(  # noqa: PLR0911 — one return per rule
    graph_root: Path, located: Located, classification: Classification
) -> list[Diagnostic]:
    """F18-R8 (D-14 v3.26): a proposed-for record validates, is written by the node's proposer —
    the record's ``author`` is its ``META.yaml`` ``provenance.author`` — or arrives in a pull
    request a listed curator opened, and names one other node of the same target that has not
    been superseded (D-8). Each failure is refused by its own code; a superseded node is refused
    naming its successor, which is the node the record should name.

    The record is a hint: it claims nothing about the mathematics, and nothing derives a status,
    a frontier entry or a dependency from it, so nothing else is asked of it."""
    data = _read(graph_root, located)
    if isinstance(data, Diagnostic):
        return [data]
    found = _check_schema(located, data, code="proposed-for-malformed")
    if found:
        return [
            Diagnostic("proposed-for-malformed", d.message, {**d.details, "path": located.path})
            for d in found
        ][:1]
    doc = _document(located, data)
    if isinstance(doc, Diagnostic):  # defence in depth: _check_schema just parsed it
        return [Diagnostic("proposed-for-malformed", doc.message, {"path": located.path})]
    node_id = str(located.node_id)
    named = str(doc["for"])
    nodes_dir = graph_root / "targets" / located.target_id / "nodes"
    details: dict[str, Any] = {"path": located.path, "node": node_id, "for": named}
    author = str(doc["author"])
    proposer = _proposer_of(nodes_dir / node_id)
    if author != proposer and not _is_curator(graph_root, classification.author):
        return [
            Diagnostic(
                "proposed-for-author",
                f"{located.path}: a proposed-for record is written by the node's proposer "
                f"({proposer!r}) or a listed curator (F18-R8, D-14 v3.26); this one is "
                f"{author!r}, in a pull request opened by "
                f"{classification.author or 'an unknown login'}",
                {**details, "author": author, "proposer": proposer},
            )
        ]
    if named == node_id:
        return [
            Diagnostic(
                "proposed-for-self",
                f"{located.path}: a statement is proposed for another node of its target, never "
                "for itself (F18-R8)",
                details,
            )
        ]
    if not (nodes_dir / named).is_dir():
        return [
            Diagnostic(
                "proposed-for-unknown-node",
                f"{located.path}: {named} is not a node of {located.target_id} (F18-R8)",
                details,
            )
        ]
    successor = _successor_of(nodes_dir, named)
    if successor is not None:
        instead = f" by {successor}: name that node instead" if successor != named else ""
        return [
            Diagnostic(
                "proposed-for-superseded",
                f"{located.path}: {named} has been superseded{instead} (D-8); a statement is "
                "proposed for a live node (F18-R8)",
                {**details, "successor": successor if successor != named else None},
            )
        ]
    return []


def _proposer_of(node_dir: Path) -> str | None:
    """The node's ``provenance.author`` at head, or ``None`` when its META does not read."""
    try:
        meta = schemas.load_yaml(node_dir / "META.yaml")
    except (OSError, schemas.SchemaError):
        return None
    provenance = meta.get("provenance")
    author = provenance.get("author") if isinstance(provenance, dict) else None
    return str(author) if author else None


def _is_curator(graph_root: Path, login: str | None) -> bool:
    """Whether the login that opened the pull request is listed in ``curators.json``."""
    if not login:
        return False
    try:
        return login in load_curators(graph_root).logins
    except CuratorsError:
        return False


def _successor_of(nodes_dir: Path, node_id: str) -> str | None:
    """The end of ``node_id``'s revision chain when a status record says it is superseded (the
    node itself when the record names no sound successor), else ``None`` — ``uses``'s reading."""
    try:
        record = records.load_node_status(nodes_dir / node_id)
    except (OSError, schemas.SchemaError):
        return None
    if record is None or record.status != "superseded":
        return None
    return graphmod.current_id(nodes_dir, node_id)


def check_proposal(
    graph_root: Path, classification: Classification, base: BaseReader | None
) -> list[Diagnostic]:
    """F08-R2, R5: a proposal is a whole node directory, or a witness for a hole's empty slot."""
    node_id = classification.admit
    assert node_id is not None
    roles = {loc.role for loc in classification.located}
    prefix = f"targets/{classification.target_id}/nodes/{node_id}/"
    added = {loc.path[len(prefix) :] for loc in classification.located}
    if roles == {"witness"}:
        return check_witness_completion(graph_root, classification, base)
    required = (*paths.NODE_DEFINITION_FILES, paths.WITNESS_FILE)
    missing = [name for name in required if name not in added]
    if missing:
        return [
            Diagnostic(
                "proposal-incomplete",
                f"a proposal adds a whole node directory (D-3); {node_id} is missing "
                + ", ".join(missing),
                {"node": node_id, "missing": missing},
            )
        ]
    return []


def check_witness_completion(
    graph_root: Path, classification: Classification, base: BaseReader | None
) -> list[Diagnostic]:
    """F08-R5, F07-Q3: ``Witness.lean`` alone may change on a hole whose slot is unfilled.

    Three facts, each from the tree: the node exists (its ``META.yaml`` is at the head, untouched
    by this diff), its origin is a hole's (the post-merge job is the only thing that creates a
    node with a slot), and its witness at the *base* was the slot — so a witness that was already
    real is never replaced, because a witness is as immutable as the statement it serves (D-3).
    """
    located = classification.located[0]
    node_id = located.node_id
    assert node_id is not None
    node_dir = graph_root / "targets" / located.target_id / "nodes" / node_id
    if not (node_dir / "META.yaml").is_file():
        return [
            Diagnostic(
                "proposal-incomplete",
                f"a proposal adds a whole node directory (D-3); {node_id} has no META.yaml, so "
                "this Witness.lean belongs to nothing",
                {"node": node_id, "missing": list(paths.NODE_DEFINITION_FILES)},
            )
        ]
    try:
        meta = schemas.load_yaml(node_dir / "META.yaml")
    except schemas.SchemaError as exc:
        return [Diagnostic("meta-invalid", str(exc), {"node": node_id})]
    origin = str(meta.get("origin"))
    if origin not in graphmod.HOLE_ORIGINS:
        return [
            Diagnostic(
                "witness-not-a-hole",
                f"{node_id} has origin {origin!r}; only a hole's witness slot is filled in after "
                "the node exists (D-29, F07-Q3), and any other witness is immutable (D-3)",
                {"node": node_id, "origin": origin},
            )
        ]
    if base is None:
        return [
            Diagnostic(
                "witness-completion-unverified",
                f"{located.path}: whether the witness slot was still unfilled is a fact about the "
                "base commit, which this check was not given",
                {"path": located.path},
            )
        ]
    before = base(located.path)
    # The slot is unfilled while `sorry` is a token of its code; the slot's own header comment
    # names the word, so a witness filled under that header is real (F08-Q18).
    if before is not None and not layout.mentions_sorry(before.decode("utf-8", errors="replace")):
        return [
            Diagnostic(
                "witness-filled",
                f"{node_id} already has a witness; a witness is immutable once it is real (D-3), "
                "and a different one is a different node",
                {"node": node_id, "path": located.path},
            )
        ]
    return []


def check_append_file(
    graph_root: Path, located: Located, *, mode: Mode | None = None
) -> list[Diagnostic]:
    """One appended record: name, size and schema — plus D-16's pre-triage for a defect claim.
    An append claims nothing a kernel could check, so this is all the gate asks before the
    sandbox; an exhibit's elaboration is the sandbox's (``opn_gate.exhibits``)."""
    data = _read(graph_root, located)
    if isinstance(data, Diagnostic):
        return [data]
    problems: list[Diagnostic] = []
    if located.role == "defect-claim":
        problems.extend(check_defect_claim(graph_root, located, data, mode=mode))
        if problems:
            return problems
    if located.role == "revision-request" and mode == "curator":
        problems.extend(check_watcher_request(located, data))
        if problems:
            return problems
    if located.role in paths.CONTENT_HASHED_ROLES:
        naming = paths.check_content_hash_name(located, data)
        if naming is not None:
            problems.append(naming)
    if located.role == "annex" and len(data) > paths.ANNEX_MAX_BYTES:
        problems.append(
            Diagnostic(
                "annex-too-large",
                f"{located.path}: {len(data)} bytes; an annex is capped at "
                f"{paths.ANNEX_MAX_BYTES} bytes",
                {"path": located.path, "bytes": len(data), "cap": paths.ANNEX_MAX_BYTES},
            )
        )
    problems.extend(_check_schema(located, data))
    if located.role == "annex" and not problems:
        problems.extend(_check_step_ids(located, data))
    return problems


def _check_step_ids(located: Located, data: bytes) -> list[Diagnostic]:
    """F18-R6: a stepped annex names each step once, since a hole is matched to a step by its
    name; JSON Schema cannot say that of a list of objects, so it is asked here."""
    doc = _document(located, data)
    if isinstance(doc, Diagnostic):
        return [doc]
    repeated = annexmod.duplicate_step_ids(doc)
    if not repeated:
        return []
    return [
        Diagnostic(
            "append-invalid",
            f"{located.path} names the step "
            + ", ".join(repeated)
            + " more than once; a stepped annex's step ids are unique (D-31 v3.26)",
            {"path": located.path, "schema": doc.get("schema"), "duplicates": repeated},
        )
    ]


def referenced_file(located: Located, stmt_ref: str) -> str | None:
    """F08-R7: the file a defect claim points at, from where the record sits — a node's own
    ``Statement.lean`` under ``nodes/<id>/defects/``, a ``defs/`` file under ``defs/defects/``.
    ``None`` when the reference and the location disagree."""
    if located.node_id is not None:
        if stmt_ref != located.node_id:
            return None
        return f"targets/{located.target_id}/nodes/{located.node_id}/Statement.lean"
    if not stmt_ref.startswith("defs/"):
        return None
    return f"targets/{located.target_id}/{stmt_ref}"


def check_defect_claim(  # noqa: PLR0911 — one return per rule
    graph_root: Path, located: Located, data: bytes, *, mode: Mode | None = None
) -> list[Diagnostic]:
    """D-16's pre-triage, repeated in CI as D-35 requires: the class is from the taxonomy and the
    exhibit is present (both the schema's), and the line is an existing line of the referenced
    file (this check's). A claim that fails any of them bounces; nothing is adjudicated here.

    F12-R4, Q7: a ``defect-claim/v2`` claim of class ``screen-finding`` is the screen's, so it
    names the exhibit file the QA record cites, and one that ``routes`` names a screen-finding
    claim in its own directory. In a curator pull request (the QA run's), a claim is the
    screen's or nothing: a curator files their own claims as anyone does, in an append.
    """
    doc = _document(located, data)
    if isinstance(doc, Diagnostic):
        return [doc]
    schema_problems = _check_schema(located, data, code="record-invalid")
    if schema_problems:
        return schema_problems
    retired = check_retired_class(located, doc)
    if retired:
        return retired
    finding_problems = check_screen_finding(graph_root, located, doc, mode=mode)
    if finding_problems:
        return finding_problems
    stmt_ref = str(doc.get("stmt_ref"))
    path = referenced_file(located, stmt_ref)
    if path is None:
        return [
            Diagnostic(
                "defect-ref",
                f"{located.path}: stmt_ref {stmt_ref!r} is not the statement this record sits "
                "under (a node's defects/ names that node; defs/defects/ names a defs/ file)",
                {"path": located.path, "stmt_ref": stmt_ref},
            )
        ]
    target = graph_root / path
    if not target.is_file():
        return [
            Diagnostic(
                "defect-ref",
                f"{located.path}: stmt_ref {stmt_ref!r} names no file ({path})",
                {"path": located.path, "stmt_ref": stmt_ref, "file": path},
            )
        ]
    lines = target.read_text(encoding="utf-8").splitlines()
    line = int(doc["line"])
    if line > len(lines):
        return [
            Diagnostic(
                "defect-line",
                f"{located.path}: line {line} is beyond {path}, which has {len(lines)} lines "
                "(D-16: a claim points at a specific line or bounces)",
                {"path": located.path, "line": line, "lines": len(lines), "file": path},
            )
        ]
    return []


def check_retired_class(located: Located, doc: dict[str, Any]) -> list[Diagnostic]:
    """F08-T42 (D-12, D-16 v3.43): the ``circular-decomposition`` class is retired, and with it
    ``ancestor``, which only that class carried. The implication its exhibit proved holds of every
    hole by its merged assembly, so the claim separated nothing; a hole definitionally equal to an
    ancestor is refused where the hole is made (``offload-restates-ancestor``). A merged claim of
    the class stays in the record as history and nothing reads it."""
    if doc.get("class") != records.CIRCULAR_CLASS and doc.get("ancestor") is None:
        return []
    return [
        Diagnostic(
            "defect-class-retired",
            f"{located.path}: the {records.CIRCULAR_CLASS} class and its `ancestor` field were "
            "retired in decisions v3.43 (D-12, D-16): every hole implies its parent by its "
            "assembly, so the claim records nothing a hole does not already say",
            {"path": located.path, "class": doc.get("class"), "ancestor": doc.get("ancestor")},
        )
    ]


SCREEN_FINDING = "screen-finding"
UPSTREAM_DRIFT = "upstream-drift"


def check_watcher_request(located: Located, data: bytes) -> list[Diagnostic]:
    """F12-R11: in a curator pull request a revision request is the watcher's — class
    ``upstream-drift`` — or nothing; a person's request is an append like anyone's."""
    doc = _document(located, data)
    if isinstance(doc, Diagnostic):
        return [doc]
    if doc.get("defect_class") == UPSTREAM_DRIFT:
        return []
    return [
        Diagnostic(
            "defect-class",
            f"{located.path}: a curator pull request carries the watcher's request "
            f"({UPSTREAM_DRIFT}) beside its drift record and no other; file a "
            f"{doc.get('defect_class')!r} request as an append like anyone else (F12-R11, D-8)",
            {"path": located.path, "class": doc.get("defect_class")},
        )
    ]


def check_screen_finding(
    graph_root: Path, located: Located, doc: dict[str, Any], *, mode: Mode | None
) -> list[Diagnostic]:
    """F12-R4's two v2 rules, and the curator-mode restriction (F12-Q7)."""
    claim_class = str(doc.get("class"))
    if mode == "curator" and claim_class != SCREEN_FINDING:
        return [
            Diagnostic(
                "defect-class",
                f"{located.path}: a curator pull request carries the screen's own claim "
                f"({SCREEN_FINDING}) beside its QA record and no other; file a {claim_class} "
                "claim as an append like anyone else (F12-R4, D-16)",
                {"path": located.path, "class": claim_class},
            )
        ]
    if claim_class == SCREEN_FINDING:
        exhibit = doc.get("qa_exhibit")
        if not isinstance(exhibit, str) or not (graph_root / exhibit).is_file():
            return [
                Diagnostic(
                    "defect-ref",
                    f"{located.path}: a {SCREEN_FINDING} claim names the exhibit file the QA "
                    f"record cites under targets/<id>/qa/exhibits/ (F12-R4, R15); "
                    f"qa_exhibit is {exhibit!r}",
                    {"path": located.path, "qa_exhibit": exhibit},
                )
            ]
    routes = doc.get("routes")
    if isinstance(routes, dict):
        name = str(routes.get("claim"))
        sibling = (graph_root / located.path).parent / name
        routed_doc = _document(located, sibling.read_bytes()) if sibling.is_file() else None
        if not isinstance(routed_doc, dict) or routed_doc.get("class") != SCREEN_FINDING:
            return [
                Diagnostic(
                    "defect-route",
                    f"{located.path}: routes {name!r}, which is not a {SCREEN_FINDING} claim in "
                    "the same directory (F12-R4)",
                    {"path": located.path, "claim": name},
                )
            ]
    return []


def exhibit_of(role: Role, doc: dict[str, Any]) -> str | None:
    """The Lean exhibit a record carries, or ``None`` (F08-R6, R7)."""
    if role == "defect-claim":
        value = doc.get("exhibit")
    elif role == "revision-request":
        evidence = doc.get("evidence")
        value = evidence.get("exhibit") if isinstance(evidence, dict) else None
    else:
        value = None
    return value if isinstance(value, str) and value.strip() else None


def exhibits(graph_root: Path, classification: Classification) -> list[Located]:
    """The appended records whose exhibit the sandbox has to elaborate (F08-R6, R7)."""
    out: list[Located] = []
    for located in classification.located:
        if located.role not in paths.EXHIBIT_ROLES:
            continue
        data = _read(graph_root, located)
        if isinstance(data, Diagnostic):
            continue  # already a problem in `check`; nothing to elaborate
        doc = _document(located, data)
        if not isinstance(doc, Diagnostic) and exhibit_of(located.role, doc) is not None:
            out.append(located)
    return out


def check_explainer_file(
    graph_root: Path, located: Located, classification: Classification
) -> list[Diagnostic]:
    """R10: an explainer is prose about a merged proof; on an unproved node it is a misfiled
    annex (D-3), and it is named for its content like one, because a correction is a new entry.

    F20-R2, R4: an explainer whose front matter declares ``explainer/v1`` names the merged
    artifact it describes — which may be a partial assembly on a node with no ``Proof.lean`` —
    and the outline steps its sections describe; ``explainers.check_record`` holds it to both.
    One filed before F20 keeps the rule above."""
    from opn_gate import explainers  # noqa: PLC0415 — explainers reads glosses, as this does

    data = _read(graph_root, located)
    if isinstance(data, Diagnostic):
        return [data]
    if located.node_id is not None and explainers.is_record(data):
        naming = paths.check_content_hash_name(located, data)
        if naming is not None:
            return [naming]
        return explainers.check_record(graph_root, located, data) or []
    if located.node_id is not None and not _has_proof(graph_root, located):
        return [
            Diagnostic(
                "explainer-unproved",
                f"{located.node_id} has no merged proof, so this text is an annex misfiled as an "
                "explainer: submit it under annex/ (D-3, D-31)",
                {"path": located.path, "node": located.node_id},
            )
        ]
    naming = paths.check_content_hash_name(located, data)
    return [naming] if naming is not None else []


def real_identities(graph_root: Path, target_id: str, *, signer: Signer) -> frozenset[str]:
    """F15-Q4: who is real-identity at Stage 0 — the target's active stewards and the graph's
    listed curators, both curator-checked. Widening the set is one function when a registry
    exists (D-22)."""
    try:
        listed = load_curators(graph_root).logins
    except CuratorsError:
        listed = frozenset()
    target_dir = graph_root / "targets" / target_id
    return frozenset(steward.active_logins(target_dir, signer)) | listed


def acting_names(
    graph_root: Path, classification: Classification | None, record_author: str | None
) -> frozenset[str]:
    """F20-T6: the names of whoever a gloss, explainer or withdrawal pull request acts for.

    A pull request the service opened (``Classification.by_service``) acts for the identity the
    service authenticated, which it writes into the record's own ``author`` and nowhere else; any
    other pull request acts for the login that opened it, whatever its record says. A listed
    curator is known by both halves of their ``curators.json`` pair, each read in the direction
    its namespace allows: the service's pseudonym to the login it is paired with (a pseudonym is
    the service's to issue, once), and a host login to its pseudonym (a login is the host's) —
    never a host login to a login, since anyone may register a login spelled like a pseudonym.
    The service refuses to write a pseudonym spelled like another person's real-identity login
    (``api/opn_api/glosses.py``), which is what makes the first direction safe for stewards too.
    Empty when nobody is known."""
    if classification is None:
        return frozenset()
    who = record_author if classification.by_service else classification.author
    if not who:
        return frozenset()
    try:
        curators = load_curators(graph_root)
    except CuratorsError:
        return frozenset({who})
    if classification.by_service:
        paired = {login for pseudonym, login in curators.identities if pseudonym == who}
    else:
        paired = {pseudonym for pseudonym, login in curators.identities if login == who}
    return frozenset({who, *paired})


def check_signer_opener(  # noqa: PLR0913 — the record, its signer, its key and who opened it
    graph_root: Path,
    located: Located,
    classification: Classification,
    *,
    signer_name: str,
    key: str,
    verifier: Signer,
) -> list[Diagnostic]:
    """F21-Q18: a gloss or explainer signature is the person's it names. The signature verifies
    under the key the record carries, which proves the record unchanged and says nothing about
    who holds the key. So it passes when that key is the one the signer committed with as a
    steward of the target (F15-R1), which keeps F15-Q8's carried record, or when the signer
    opened the pull request (``acting_names``; a curator has no key on record). The service
    opens no signature, so one in a service pull request acts for no one."""
    target_dir = graph_root / "targets" / located.target_id
    if key and steward.commit_key_of(target_dir, signer_name, verifier) == key:
        return []
    names = acting_names(graph_root, classification, None)
    if signer_name in names:
        return []
    return [
        Diagnostic(
            "signer-not-opener",
            f"{located.path}: the signature names {signer_name!r}, under a key that is not their "
            "steward key, and they did not open this pull request (F21-Q18)",
            {"path": located.path, "signer": signer_name, "opened_by": sorted(names)},
        )
    ]


def check_approval_signature(
    graph_root: Path, located: Located, doc: dict[str, Any], base: BaseReader | None
) -> list[Diagnostic]:
    """F23-R10, R11 (D-3 v3.33): a ``via: approval-key`` signature is the service's, made for the
    signed-in login it names, so its key must be ``keys/approval.pub`` in the merge's parent tree
    — a pull request cannot bring its own. ``signature-invalid`` otherwise; empty for an SSH
    signature, which ``check_signer_opener`` ties to its signer instead."""
    problem = signed.approval_key_problem(doc, approval_key(graph_root, base))
    if problem is None:
        return []
    return [
        Diagnostic(
            "signature-invalid",
            f"{located.path}: {problem}",
            {"path": located.path, "signer": doc.get("signer")},
        )
    ]


def _by_approval_key(doc: dict[str, Any]) -> bool:
    return doc.get(signed.VIA_FIELD) == signed.VIA_APPROVAL_KEY


def check_explainer_signature(
    graph_root: Path,
    located: Located,
    classification: Classification,
    *,
    signer: Signer | None = None,
    base: BaseReader | None = None,
) -> list[Diagnostic]:
    """F15-R8: a signature validates, sits under the node and target it names, is named for
    the explainer it signs, and is valid — the explainer is on the node (at head, so one
    arriving in the same pull request counts), the affirmation is the fixed sentence, the
    signature verifies under its own key — and its signer is a real-identity contributor
    (``real_identities``). Each failure is refused by name; a signature claims nothing about
    the mathematics and changes no verdict, so nothing else is asked of it."""
    from opn_gate import explainers  # noqa: PLC0415 — only this check reads signatures

    data = _read(graph_root, located)
    if isinstance(data, Diagnostic):
        return [data]
    problems = _check_schema(located, data, code="record-invalid")
    if problems:
        return problems
    doc = _document(located, data)
    if isinstance(doc, Diagnostic):
        return [doc]
    if doc.get("target") != located.target_id or doc.get("node") != located.node_id:
        return [
            Diagnostic(
                "signature-node",
                f"{located.path} signs an explainer on {doc.get('target')}/{doc.get('node')}, "
                f"and it sits under {located.target_id}/{located.node_id} (F15-R8)",
                {"path": located.path, "target": doc.get("target"), "node": doc.get("node")},
            )
        ]
    node_dir = graph_root / "targets" / located.target_id / "nodes" / str(located.node_id)
    verifier = signer or signed.default_signer()
    sig = explainers.signature_of(doc, graph_root / located.path)
    found = [
        Diagnostic(
            problem.split(":", 1)[0],
            f"{located.path}: {problem}",
            {"path": located.path, "signer": sig.signer},
        )
        for problem in explainers.problems_of(sig, node_dir, verifier)
    ]
    if sig.signer not in real_identities(graph_root, located.target_id, signer=verifier):
        found.append(
            Diagnostic(
                "signer-unlisted",
                f"{located.path}: {sig.signer!r} is neither an active steward of "
                f"{located.target_id} nor a listed curator; at Stage 0 a signature is a "
                "real-identity contributor's (F15-R8, Q4; D-22)",
                {"path": located.path, "signer": sig.signer},
            )
        )
    found.extend(check_approval_signature(graph_root, located, doc, base))
    if found or _by_approval_key(doc):
        return found  # an approval-key signature is the service's act for the login it names
    return check_signer_opener(
        graph_root, located, classification, signer_name=sig.signer, key=sig.key, verifier=verifier
    )


def check_grouping(
    graph_root: Path,
    located: Located,
    *,
    base: BaseReader | None = None,
    added: frozenset[str] = frozenset(),
) -> list[Diagnostic]:
    """F35-T7 (R9; D-37 v3.53): a grouping is held to its form (``groupings.check_record``).
    What it superseded is a fact about the pull request's base, read as ``check_version_head``
    reads a gloss's (F22-T11): the siblings that stood on the base, plus the pull request's own."""
    from opn_gate import groupings  # noqa: PLC0415 — only this check reads groupings

    data = _read(graph_root, located)
    if isinstance(data, Diagnostic):
        return [data]
    present = None if base is None else _on_base(graph_root, base, added)
    return groupings.check_record(
        graph_root, located.path, located.target_id, data, present=present
    )


def check_grouping_signature(
    graph_root: Path,
    located: Located,
    classification: Classification,
    *,
    signer: Signer | None = None,
    base: BaseReader | None = None,
) -> list[Diagnostic]:
    """F35-T7 (R10; D-37 v3.53): a grouping signature is checked exactly as an explainer's is
    (``check_explainer_signature``): it validates, sits under the target it names, is named for
    a grouping on that target (at head, so one arriving in the same pull request counts),
    carries the fixed sentence, verifies under its own key, and its signer is an active steward
    of the target or a listed curator. It claims nothing about the mathematics."""
    from opn_gate import groupings  # noqa: PLC0415 — only this check reads groupings

    data = _read(graph_root, located)
    if isinstance(data, Diagnostic):
        return [data]
    problems = _check_schema(located, data, code="record-invalid")
    if problems:
        return problems
    doc = _document(located, data)
    if isinstance(doc, Diagnostic):
        return [doc]
    if doc.get("target") != located.target_id:
        return [
            Diagnostic(
                "signature-node",
                f"{located.path} signs a grouping of {doc.get('target')}, and it sits under "
                f"{located.target_id} (F35-R10)",
                {"path": located.path, "target": doc.get("target"), "node": None},
            )
        ]
    verifier = signer or signed.default_signer()
    target_dir = graph_root / "targets" / located.target_id
    found = groupings.signature_problems(located.path, doc, target_dir, verifier)
    who = str(doc["signer"])
    if who not in real_identities(graph_root, located.target_id, signer=verifier):
        found.append(
            Diagnostic(
                "signer-unlisted",
                f"{located.path}: {who!r} is neither an active steward of {located.target_id} nor "
                "a listed curator; a grouping is signed by one of them (F35-R10; D-22)",
                {"path": located.path, "signer": who},
            )
        )
    found.extend(check_approval_signature(graph_root, located, doc, base))
    if found or _by_approval_key(doc):
        return found  # an approval-key signature is the service's act for the login it names
    return check_signer_opener(
        graph_root,
        located,
        classification,
        signer_name=who,
        key=str(doc.get("key") or ""),
        verifier=verifier,
    )


def _record_parent(graph_root: Path, located: Located) -> Path:
    """The directory holding a record's ``gloss/``, ``explainer/`` or ``withdrawals/``: its node,
    or its target for a definition module's gloss."""
    rel = PurePosixPath(located.path)
    depth = 3 if rel.parent.name == glosses.SIGNED_DIR else 2
    return graph_root / rel.parents[depth - 1]


def _versions_of(parent: Path, role: str) -> list[glosses.Version]:
    from opn_gate import explainers  # noqa: PLC0415 — explainers reads glosses, as this does

    return glosses.load_versions(parent) if role == "gloss" else explainers.versions(parent)


def check_draft_provenance(
    graph_root: Path, located: Located, classification: Classification
) -> list[Diagnostic]:
    """F21-R2 (Q2; D-3 v3.31): no new drafts. The network drafts nothing (F21-R1), so an added
    gloss or explainer version carrying a ``drafter`` block is refused ``draft-not-accepted``
    whoever opened the pull request — the service, a curator or anyone else. The block stays in
    the schemas only for the versions already merged, which still validate, render and can be
    superseded by a person; refusing it here keeps anyone from filing words as "machine-drafted
    by" a model. ``classification`` names the opener in the refusal and decides nothing.
    (F20-T10's ``drafter-not-service`` let the service's own pull request through.)"""
    parent = _record_parent(graph_root, located)
    stem = PurePosixPath(located.path).stem
    version = next((v for v in _versions_of(parent, located.role) if v.hash == stem), None)
    if version is None or version.drafter is None:
        return []
    return [
        Diagnostic(
            "draft-not-accepted",
            f"{located.path} carries a drafter block: the network accepts no new drafts "
            "(F21-R2, D-3 v3.31). Words are a contributor's work; file the version with yourself "
            "as its author (drafter: null) and name any model that helped in drafted_with",
            {"path": located.path, "author": classification.author},
        )
    ]


def _on_base(graph_root: Path, base: BaseReader, added: frozenset[str]) -> Callable[[Path], bool]:
    """Whether a file of the checkout stood on the pull request's base or is one of its own."""

    def present(path: Path) -> bool:
        rel = path.relative_to(graph_root).as_posix()
        return rel in added or base(rel) is not None

    return present


def check_version_head(
    graph_root: Path,
    located: Located,
    *,
    base: BaseReader | None = None,
    added: frozenset[str] = frozenset(),
) -> list[Diagnostic]:
    """F20-R6: a gloss or explainer that supersedes names the current head of a chain of its own
    subject. Who may supersede a signed version is no longer asked: anyone may, and a person's
    change to verified words is pending until a steward or curator signs it (F21-R13, withdrawing
    F20-R6's ``signed-supersede``; ``opn_gate.sections``).

    F22-T11: what the version superseded is a fact about the pull request's base. With ``base``,
    the siblings and withdrawals read are those that stood on the base, plus the pull request's
    own files (``added``); the files are read from the checkout, since a version is named for its
    content and never changes. A replay runs on ``main``'s tip, where a rival merged later sits
    beside the version (#415, #417), so reading the checkout refused the version that had
    superseded the head legitimately; a true fork (a rival on the base) is still refused. Without
    ``base`` (``gloss file``, the service's composer) the checkout is the base plus the file."""
    parent = _record_parent(graph_root, located)
    siblings = _versions_of(parent, located.role)
    stem = PurePosixPath(located.path).stem
    version = next((v for v in siblings if v.hash == stem), None)
    if version is None or version.supersedes is None:
        return []  # nothing superseded; a file that did not load was refused by its own check
    present = None if base is None else _on_base(graph_root, base, added)
    if present is not None:
        siblings = [v for v in siblings if v.hash == stem or present(v.path)]
    directory = glosses.GLOSS_DIR if located.role == "gloss" else "explainer"
    return glosses.head_problems(
        located.path, version, siblings, glosses.withdrawn_versions(parent, directory, present)
    )


def _chain_before(
    graph_root: Path, located: Located, *, signer: Signer | None, models_only: bool
) -> tuple[glosses.Version, sections.Derived, str] | None:
    """The version ``located`` adds, what its chain shows over the versions ahead of it (with the
    valid signatures on them), and the version's text; ``None`` when there is nothing to judge (no
    such version, no version ahead, an unreadable file, or, with ``models_only``, a person's
    version)."""
    from opn_gate import explainers  # noqa: PLC0415 — explainers reads glosses, as this does

    parent = _record_parent(graph_root, located)
    siblings = _versions_of(parent, located.role)
    stem = PurePosixPath(located.path).stem
    version = next((v for v in siblings if v.hash == stem), None)
    if version is None or (models_only and not version.by_model):
        return None
    gloss = located.role == "gloss"
    directory = glosses.GLOSS_DIR if gloss else explainers.EXPLAINER_DIR
    withdrawn = glosses.withdrawn_versions(parent, directory)
    same = [v for v in siblings if v.subject == version.subject]
    chain = glosses.chain_of(glosses.chains(same, withdrawn), version.hash)
    if chain is None:
        return None  # defence in depth: every version is in some chain
    ahead = chain.versions[: [v.hash for v in chain.versions].index(version.hash)]
    if not ahead:
        return None
    verifier = signer or signed.default_signer()
    if gloss:
        approvals: dict[str, list[frozenset[str] | None]] = {
            h: [None if s.sections is None else frozenset(s.sections) for s in found]
            for h, found in glosses.valid_signatures(parent, verifier).items()
        }
    else:
        approvals = explainers.approvals_of(explainers.valid(parent, verifier))
    before = sections.of_chain(glosses.Chain(ahead, withdrawn), approvals, withdrawn)
    try:
        text = (graph_root / located.path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None  # the file's own check names what is wrong with it
    return version, before, text


def check_own_edit_opener(
    graph_root: Path,
    located: Located,
    classification: Classification | None,
    *,
    signer: Signer | None = None,
) -> list[Diagnostic]:
    """F21-Q14: an author's edit of their own written words shows at once (the owner's ruling,
    Q10), so a version that uses that privilege must be filed by its author. On a pull request the
    service did not open, a version naming an ``author`` that changes a section the chain shows
    as written by that same author is refused ``author-not-opener`` unless the author is among the
    opener's names (``acting_names``). The service writes the author from the token, so its pull
    requests are not in question; a version that merely proposes a change to another's words is
    pending and gains nothing from its name, so it is not checked; with no opener known (a local
    classify without ``--author``) nothing is judged."""
    if classification is None or classification.by_service or not classification.author:
        return []
    found = _chain_before(graph_root, located, signer=signer, models_only=False)
    if found is None:
        return []
    version, before, text = found
    if version.by_model or version.author is None:
        return []
    gloss = located.role == "gloss"
    edits = sections.own_edits(before, sections.parts_of_text(text, gloss=gloss), version.author)
    if not edits or version.author in acting_names(graph_root, classification, version.author):
        return []
    keys = ", ".join(p.key for p in edits)
    return [
        Diagnostic(
            "author-not-opener",
            f"{located.path} names author {version.author} and changes words that author wrote "
            f"({keys}), which would show at once as their own edit (F21-Q10); but the pull "
            f"request was opened by {classification.author}. File it through the service, which "
            "writes the author from the token, or open it as the author; a change to another "
            "person's words is filed under your own name and waits for a steward or curator",
            {
                "path": located.path,
                "author": version.author,
                "opened_by": classification.author,
                "sections": [p.key for p in edits],
            },
        )
    ]


def check_model_lock(
    graph_root: Path, located: Located, *, signer: Signer | None = None
) -> list[Diagnostic]:
    """F21-R12 (D-3 v3.31, Q7): a version a model drafted (one naming ``drafted_with``) may not
    change or omit a section its chain shows as written or verified: ``locked-by-a-person``, one
    per such section, naming its key and the Lean it describes — for an explainer's ``steps:``
    section the lines its steps span in the proof's outline (the least start to the greatest
    end), for its overview or a gloss the whole file. What the chain shows is derived over the
    versions ahead of this one, with the valid signatures on them (``opn_gate.sections``). A
    person's version is never refused here: their change to locked words is pending until a
    steward or curator signs it. (A legacy ``drafter`` block is refused before this, R2.)"""
    found = _chain_before(graph_root, located, signer=signer, models_only=True)
    if found is None:
        return []
    version, before, text = found
    gloss = located.role == "gloss"
    target_dir = graph_root / "targets" / located.target_id
    out: list[Diagnostic] = []
    for placed in sections.breaches(before, sections.parts_of_text(text, gloss=gloss)):
        file, lines = _locked_lean(target_dir, version, placed.key)
        where = (
            f"Lean lines {lines[0]}-{lines[1]} of {file}" if lines is not None else f"all of {file}"
        )
        out.append(
            Diagnostic(
                "locked-by-a-person",
                f"{located.path} names drafted_with and changes or omits section {placed.key} "
                f"({where}), which its chain shows as {placed.state} (version "
                f"{placed.version[:12]}…): a person's words are locked against models (F21-R12, "
                "D-3 v3.31). Keep that section exactly as the chain shows it, or file the version "
                "as your own words (drafted_with: null); a person's change to it is pending until "
                "a steward or curator signs it",
                {
                    "path": located.path,
                    "section": placed.key,
                    "state": placed.state,
                    "version": placed.version,
                    "file": file,
                    "lines": list(lines) if lines is not None else None,
                },
            )
        )
    return out


def _locked_lean(
    target_dir: Path, version: glosses.Version, key: str
) -> tuple[str, tuple[int, int] | None]:
    """The Lean a locked section describes, as ``(file relative to the target, lines)``: an
    explainer's ``steps:`` section spans its steps' lines in the artifact's outline (``None`` when
    the outline or a step is missing); its overview, and a gloss, are the whole file."""
    from opn_gate import explainers  # noqa: PLC0415 — explainers reads glosses, as this does

    kind, node, third = version.subject
    if kind != "proof":
        lean = glosses.subject_file(target_dir, {"kind": kind, "node": node, "module": third})
        return (lean.relative_to(target_dir).as_posix() if lean is not None else str(kind)), None
    node_dir = target_dir / "nodes" / str(node)
    proof = str(third)
    artifact = explainers.merged_artifacts(node_dir).get(proof, proof)
    file = f"nodes/{node}/{artifact}"
    if not key.startswith(sections.STEPS):
        return file, None
    outline = explainers.outline_of(target_dir, proof)
    steps = explainers.outline_steps(outline) if outline is not None else {}
    named_steps = [steps.get(s) for s in key[len(sections.STEPS) :].split(",")]
    spans = [s["span"] for s in named_steps if s is not None]
    if not spans or len(spans) != len(named_steps):
        return file, None
    return file, (min(s["start_line"] for s in spans), max(s["end_line"] for s in spans))


def check_explanation(  # noqa: PLR0911 — one return per rule
    graph_root: Path,
    located: Located,
    *,
    base: BaseReader | None = None,
    added: frozenset[str] = frozenset(),
) -> list[Diagnostic]:
    """F38-R1 to R3 (D-3 v3.54): an explanation is named for its bytes, validates, sits under
    the target it names and keeps R3's rules about its parts (``explanations.structure_problems``).
    Then the tree it merges into: the target's root is proved, every statement a part names is a
    node of the target and its hash is the node's ``statement_hash``, and ``supersedes`` is the
    head of the target's one chain, null exactly when the chain is empty. The chain is read as it
    stood on the base plus the pull request's own files (F22-T11), so a replay on a later tip is
    not refused for a version merged after it."""
    data = _read(graph_root, located)
    if isinstance(data, Diagnostic):
        return [data]
    naming = paths.check_content_hash_name(located, data)
    if naming is not None:
        return [naming]
    problems = _check_schema(located, data, code="record-invalid")
    if problems:
        return problems
    doc = _document(located, data)
    if isinstance(doc, Diagnostic):
        return [doc]
    details: dict[str, Any] = {"path": located.path, "target": doc.get("target")}
    if doc.get("target") != located.target_id:
        return [
            Diagnostic(
                "explanation-target",
                f"{located.path} explains target {doc.get('target')!r}, and it sits under "
                f"targets/{located.target_id}/ (F38-R2)",
                details,
            )
        ]
    found = explanations.structure_problems(located.path, doc)
    if found:
        return found
    found = _explanation_tree_problems(graph_root, located, doc)
    if found:
        return found
    return _explanation_chain_problems(graph_root, located, doc, base=base, added=added)


def _explanation_tree_problems(
    graph_root: Path, located: Located, doc: dict[str, Any]
) -> list[Diagnostic]:
    """F38-R2: the root is proved, and each statement named is the target's with its hash."""
    details: dict[str, Any] = {"path": located.path, "target": located.target_id}
    try:
        tg = graphmod.load_target(graph_root, located.target_id)
    except (ValueError, OSError) as exc:  # SchemaError, GraphError: a graph defect
        return [
            Diagnostic(
                "graph-unreadable",
                f"{located.path}: targets/{located.target_id} does not load, so whether its root "
                f"is proved cannot be judged: {exc}",
                details,
            )
        ]
    status = tg.statuses.get(tg.root)
    if status != "proved":
        return [
            Diagnostic(
                "explanation-root-open",
                f"{located.path}: the root {tg.root} of {located.target_id} is {status}; an "
                "explanation is of a settled proof, filed once the root is proved (D-3 v3.54)",
                {**details, "root": tg.root, "status": status},
            )
        ]
    found: list[Diagnostic] = []
    for part in doc["parts"]:
        for named in part["statements"]:
            node = tg.nodes.get(named["id"])
            where = {**details, "part": part["id"], "node": named["id"]}
            if node is None:
                found.append(
                    Diagnostic(
                        "explanation-statement-unknown",
                        f"{located.path}: part {part['id']} names {named['id']}, which is not a "
                        f"statement of {located.target_id} (F38-R2)",
                        where,
                    )
                )
            elif named["hash"] != node.statement_hash:
                found.append(
                    Diagnostic(
                        "explanation-statement-hash",
                        f"{located.path}: part {part['id']} names {named['id']} with hash "
                        f"{named['hash'][:12]}…, and its statement_hash is "
                        f"{node.statement_hash[:12]}…: the part was drafted against another "
                        "statement (F38-R2)",
                        {**where, "hash": named["hash"], "statement_hash": node.statement_hash},
                    )
                )
    return found


def _explanation_versions(
    graph_root: Path, located: Located, base: BaseReader | None, added: frozenset[str]
) -> list[explanations.Version]:
    """The target's versions as they stood on the base plus the pull request's own files; the
    checkout's, without a base (``check_as_service``, the service's pre-flight)."""
    versions = explanations.load_versions(graph_root / "targets" / str(located.target_id))
    if base is None:
        return versions
    present = _on_base(graph_root, base, added)
    return [v for v in versions if present(v.path)]


def _explanation_chain_problems(
    graph_root: Path,
    located: Located,
    doc: dict[str, Any],
    *,
    base: BaseReader | None,
    added: frozenset[str],
) -> list[Diagnostic]:
    """F38-R3: one chain per target; a new version supersedes its head, or starts it."""
    stem = PurePosixPath(located.path).stem
    others = [
        v
        for v in _explanation_versions(graph_root, located, base, added)
        if v.hash != stem and v.path.relative_to(graph_root).as_posix() not in added
    ]
    head = explanations.head(others)
    supersedes = doc.get("supersedes")
    expected = None if head is None else head.hash
    problems: list[Diagnostic] = []
    # F38-Q6, F41-Q4: a pull request files one version. The chain check leaves the pull
    # request's own files out, so two arriving successors of one head would each pass it.
    target_dir = PurePosixPath("targets") / str(located.target_id) / "explanation"
    arriving = sorted(
        a for a in added if PurePosixPath(a).parent == target_dir and a.endswith(".yaml")
    )
    if len(arriving) > 1:
        problems.append(
            Diagnostic(
                "explanation-one-per-pull-request",
                f"{located.path}: this pull request adds {len(arriving)} versions of "
                f"{located.target_id}'s explanation, and a pull request files one (F38-Q6)",
                {"path": located.path, "versions": arriving},
            )
        )
    if supersedes == expected:
        return problems
    return [
        *problems,
        Diagnostic(
            "explanation-fork",
            f"{located.path} supersedes {str(supersedes)[:12] if supersedes else None}, and the "
            f"head of {located.target_id}'s explanations is "
            f"{expected[:12] if expected else 'none (the chain is empty)'}: a target has one "
            "chain, and a new version supersedes its head (F38-R3)",
            {"path": located.path, "supersedes": supersedes, "head": expected},
        ),
    ]


def check_explanation_answer(  # noqa: PLR0911 — one return per rule
    graph_root: Path,
    located: Located,
    *,
    base: BaseReader | None = None,
    added: frozenset[str] = frozenset(),
) -> list[Diagnostic]:
    """F39-R1, R2 (D-3 v3.56): an answer is named for its bytes, validates, sits under the target
    it names and keeps the rules about itself (``answers.structure_problems``). Then the tree it
    merges into, as an explanation's: the target's root is proved, and every statement it names
    is a node of the target at its ``statement_hash``. Then what it is pinned to and what it
    supersedes (``answers.pin_problems``, ``answers.chain_problems``), each read as the tree
    stood on the base plus the pull request's own files (F38-Q6): the version of the explanation
    it names merged before it or arrives with it, and a replay on a later tip is not refused for
    an answer merged after it. It carries no signature, changes no status and earns nothing."""
    data = _read(graph_root, located)
    if isinstance(data, Diagnostic):
        return [data]
    naming = paths.check_content_hash_name(located, data)
    if naming is not None:
        return [naming]
    problems = _check_schema(located, data, code="record-invalid")
    if problems:
        return problems
    doc = _document(located, data)
    if isinstance(doc, Diagnostic):
        return [doc]
    if doc.get("target") != located.target_id:
        return [
            Diagnostic(
                "explanation-target",
                f"{located.path} answers a question on the explanation of "
                f"{doc.get('target')!r}, and it sits under targets/{located.target_id}/ (F39-R2)",
                {"path": located.path, "target": doc.get("target")},
            )
        ]
    found = answers.structure_problems(located.path, doc)
    if found:
        return found
    found = _answer_tree_problems(graph_root, located, doc)
    if found:
        return found
    target_dir = graph_root / "targets" / str(located.target_id)
    found = answers.pin_problems(
        located.path,
        doc,
        target_dir,
        versions=_explanation_versions(graph_root, located, base, added),
    )
    if found:
        return found
    return answers.chain_problems(
        located.path, doc, target_dir, among=_answers_beside(graph_root, located, base, added)
    )


def _answer_tree_problems(
    graph_root: Path, located: Located, doc: dict[str, Any]
) -> list[Diagnostic]:
    """F39-R2: the root is proved, and each statement named is the target's with its hash. The
    explanation's rule (``_explanation_tree_problems``) and its codes, said of an answer."""
    details: dict[str, Any] = {"path": located.path, "target": located.target_id}
    try:
        tg = graphmod.load_target(graph_root, located.target_id)
    except (ValueError, OSError) as exc:  # SchemaError, GraphError: a graph defect
        return [
            Diagnostic(
                "graph-unreadable",
                f"{located.path}: targets/{located.target_id} does not load, so whether its root "
                f"is proved cannot be judged: {exc}",
                details,
            )
        ]
    status = tg.statuses.get(tg.root)
    if status != "proved":
        return [
            Diagnostic(
                "explanation-root-open",
                f"{located.path}: the root {tg.root} of {located.target_id} is {status}; an "
                "answer is to a question on the explanation of a settled proof, filed once the "
                "root is proved (D-3 v3.56)",
                {**details, "root": tg.root, "status": status},
            )
        ]
    found: list[Diagnostic] = []
    for named in doc["statements"]:
        node = tg.nodes.get(named["id"])
        where = {**details, "node": named["id"]}
        if node is None:
            found.append(
                Diagnostic(
                    "explanation-statement-unknown",
                    f"{located.path} names {named['id']}, which is not a statement of "
                    f"{located.target_id} (F39-R2)",
                    where,
                )
            )
        elif named["hash"] != node.statement_hash:
            found.append(
                Diagnostic(
                    "explanation-statement-hash",
                    f"{located.path} names {named['id']} with hash {named['hash'][:12]}…, and "
                    f"its statement_hash is {node.statement_hash[:12]}…: the answer was drafted "
                    "against another statement (F39-R2)",
                    {**where, "hash": named["hash"], "statement_hash": node.statement_hash},
                )
            )
    return found


def _answers_beside(
    graph_root: Path, located: Located, base: BaseReader | None, added: frozenset[str]
) -> list[answers.Answer]:
    """The target's other answers as they stood on the base plus the pull request's own files;
    the checkout's, without a base (``check_as_service``). Never the answer under check, which
    would read as its own rival. The pull request's other answers count, so two in one diff that
    supersede the same answer are each refused."""
    stem = PurePosixPath(located.path).stem
    return [a for a in _answers_merging(graph_root, located, base, added) if a.hash != stem]


def _answers_merging(
    graph_root: Path, located: Located, base: BaseReader | None, added: frozenset[str]
) -> list[answers.Answer]:
    """The target's answers as they stood on the base plus the pull request's own files; the
    checkout's, without a base (``check_as_service``, the service's pre-flight). An answer that
    sits in the checkout only because it merged later (a replay on a newer main) is not one."""
    found = answers.load(graph_root / "targets" / str(located.target_id))
    if base is None:
        return found
    present = _on_base(graph_root, base, added)
    return [a for a in found if present(a.path)]


def check_explanation_answer_signature(  # noqa: PLR0913 — the record, the pull request, the base
    graph_root: Path,
    located: Located,
    classification: Classification,
    *,
    signer: Signer | None = None,
    base: BaseReader | None = None,
    added: frozenset[str] = frozenset(),
) -> list[Diagnostic]:
    """F40-R19 (D-3 v3.57): a signature on an answer validates, sits under the target it names,
    and is valid (``answers.signature_problems``: the answer is in the tree, the video and
    manifest are the answer's, the sentence is the fixed one, the signature verifies, the file
    is named for the answer). The answer is read on the base plus the pull request's own files
    (F38-Q6), so the answer and its signature may arrive together (F40-Q5) and a replay on a
    later tip is judged as the merge was. No answer in that tree supersedes the one signed, as
    a signature on the video is on the head. Then, exactly as an explanation's signature: the
    signer is an active steward of the target or a listed curator (``real_identities``), an
    approval-key signature carries the parent tree's approval key, and an SSH one is its
    signer's (``check_signer_opener``). It changes no status and earns nothing."""
    data = _read(graph_root, located)
    if isinstance(data, Diagnostic):
        return [data]
    problems = _check_schema(located, data, code="record-invalid")
    if problems:
        return problems
    doc = _document(located, data)
    if isinstance(doc, Diagnostic):
        return [doc]
    if doc.get("target") != located.target_id:
        return [
            Diagnostic(
                "explanation-target",
                f"{located.path} signs an answer on the explanation of {doc.get('target')!r}, "
                f"and it sits under targets/{located.target_id}/ (F40-R19)",
                {"path": located.path, "target": doc.get("target")},
            )
        ]
    verifier = signer or signed.default_signer()
    target_dir = graph_root / "targets" / str(located.target_id)
    known = _answers_merging(graph_root, located, base, added)
    found = answers.signature_problems(located.path, doc, target_dir, verifier, among=known)
    digest = str(doc["answer"])
    newer = next((a for a in known if a.supersedes == digest), None)
    if newer is not None and any(a.hash == digest for a in known):
        found.append(
            Diagnostic(
                "answer-superseded",
                f"{located.path} signs answer {digest[:12]}…, which {newer.hash[:12]}… "
                "supersedes: a signature is on an answer the page can show, so sign the one "
                "that replaced it (F40-R19)",
                {"path": located.path, "answer": digest, "superseded_by": newer.hash},
            )
        )
    who = str(doc["signer"])
    if who not in real_identities(graph_root, str(located.target_id), signer=verifier):
        found.append(
            Diagnostic(
                "signer-unlisted",
                f"{located.path}: {who!r} is neither an active steward of {located.target_id} nor "
                "a listed curator; an answer is signed by one of them (F40-R19; D-22)",
                {"path": located.path, "signer": who},
            )
        )
    found.extend(check_approval_signature(graph_root, located, doc, base))
    if found or _by_approval_key(doc):
        return found  # an approval-key signature is the service's act for the login it names
    return check_signer_opener(
        graph_root,
        located,
        classification,
        signer_name=who,
        key=str(doc.get(signed.KEY_FIELD) or ""),
        verifier=verifier,
    )


def check_explanation_signature(  # noqa: PLR0913 — the record, the pull request, the base
    graph_root: Path,
    located: Located,
    classification: Classification,
    *,
    signer: Signer | None = None,
    base: BaseReader | None = None,
    added: frozenset[str] = frozenset(),
) -> list[Diagnostic]:
    """F38-R4 (D-3 v3.54): a signature validates, sits under the target it names, is valid
    (``explanations.signature_problems``: the version is beside it, the video and manifest are
    the version's, the sentence is the fixed one, the signature verifies, the file is named for
    the version), signs the head of the chain (read as ``check_explanation`` reads it, or, since
    D-3 v3.58, the version this pull request files that supersedes it: ``_explanation_latest``,
    F41-R9) and is a real-identity contributor's: an active steward of the target or a listed
    curator. Then, as a gloss signature: an approval-key signature carries the parent tree's
    approval key, and an SSH one is its signer's (``check_signer_opener``). It changes no status
    and earns nothing."""
    data = _read(graph_root, located)
    if isinstance(data, Diagnostic):
        return [data]
    problems = _check_schema(located, data, code="record-invalid")
    if problems:
        return problems
    doc = _document(located, data)
    if isinstance(doc, Diagnostic):
        return [doc]
    if doc.get("target") != located.target_id:
        return [
            Diagnostic(
                "explanation-target",
                f"{located.path} signs an explanation of {doc.get('target')!r}, and it sits "
                f"under targets/{located.target_id}/ (F38-R4)",
                {"path": located.path, "target": doc.get("target")},
            )
        ]
    verifier = signer or signed.default_signer()
    target_dir = graph_root / "targets" / str(located.target_id)
    found = explanations.signature_problems(located.path, doc, target_dir, verifier)
    head = _explanation_latest(graph_root, located, base, added)
    digest = str(doc["explanation"])
    if not any(d.code == "explanation-absent" for d in found) and (
        head is None or head.hash != digest
    ):
        found.append(
            Diagnostic(
                "explanation-not-head",
                f"{located.path} signs {digest[:12]}…, and the head of {located.target_id}'s "
                f"explanations is {head.hash[:12] if head else None}…: a signature is on the "
                "version the page plays once this pull request merges, the head or the one "
                "version filed beside it that supersedes the head (F38-R4; F41-R9)",
                {"path": located.path, "explanation": digest, "head": head and head.hash},
            )
        )
    who = str(doc["signer"])
    if who not in real_identities(graph_root, str(located.target_id), signer=verifier):
        found.append(
            Diagnostic(
                "signer-unlisted",
                f"{located.path}: {who!r} is neither an active steward of {located.target_id} nor "
                "a listed curator; an explanation is signed by one of them (F38-R4; D-22)",
                {"path": located.path, "signer": who},
            )
        )
    found.extend(check_approval_signature(graph_root, located, doc, base))
    if found or _by_approval_key(doc):
        return found  # an approval-key signature is the service's act for the login it names
    return check_signer_opener(
        graph_root,
        located,
        classification,
        signer_name=who,
        key=str(doc.get(signed.KEY_FIELD) or ""),
        verifier=verifier,
    )


def _explanation_latest(
    graph_root: Path, located: Located, base: BaseReader | None, added: frozenset[str]
) -> explanations.Version | None:
    """F41-R9 (D-3 v3.58): the version a signature must name, the one the page plays once the
    pull request merges. That is the head of the chain on the merge's parent tree, unless a
    version the pull request files supersedes that head (null when the chain is empty): then
    that arriving version is the latest. An arriving version that supersedes anything else is
    never the latest (``check_explanation`` refuses it as a fork), and two arriving together
    that each supersede the head leave no latest at all (``None``), so neither they nor the old
    head may be signed.

    Without a base (``check_as_service``) the checkout's head is read, as before."""
    versions = _explanation_versions(graph_root, located, base, added)
    if base is None:
        return explanations.head(versions)

    def arrives(v: explanations.Version) -> bool:
        return v.path.relative_to(graph_root).as_posix() in added

    merged = explanations.head([v for v in versions if not arrives(v)])
    expected = None if merged is None else merged.hash
    successors = [v for v in versions if arrives(v) and v.supersedes == expected]
    if not successors:
        return merged
    return successors[0] if len(successors) == 1 else None


def check_gloss_signature(
    graph_root: Path,
    located: Located,
    classification: Classification,
    *,
    signer: Signer | None = None,
    base: BaseReader | None = None,
) -> list[Diagnostic]:
    """F20-R8: a gloss signature validates, sits beside the gloss it signs under the node (or
    target) it names, is valid (``glosses.signature_problems``) and is a real-identity
    contributor's: an active steward of the target or a listed curator. It changes no status,
    grade or digestion state (F20-Q12), so nothing else is asked of it."""
    data = _read(graph_root, located)
    if isinstance(data, Diagnostic):
        return [data]
    problems = _check_schema(located, data, code="record-invalid")
    if problems:
        return problems
    doc = _document(located, data)
    if isinstance(doc, Diagnostic):
        return [doc]
    if doc.get("target") != located.target_id or doc.get("node") != located.node_id:
        return [
            Diagnostic(
                "signature-node",
                f"{located.path} signs a gloss on {doc.get('target')}/{doc.get('node')}, and it "
                f"sits under {located.target_id}/{located.node_id} (F20-R8)",
                {"path": located.path, "target": doc.get("target"), "node": doc.get("node")},
            )
        ]
    verifier = signer or signed.default_signer()
    found = glosses.signature_problems(
        located.path, doc, _record_parent(graph_root, located), verifier
    )
    who = str(doc["signer"])
    if who not in real_identities(graph_root, located.target_id, signer=verifier):
        found.append(
            Diagnostic(
                "signer-unlisted",
                f"{located.path}: {who!r} is neither an active steward of {located.target_id} nor "
                "a listed curator; a gloss is signed by one of them (F20-R8; D-22)",
                {"path": located.path, "signer": who},
            )
        )
    found.extend(check_approval_signature(graph_root, located, doc, base))
    if found or _by_approval_key(doc):
        return found  # an approval-key signature is the service's act for the login it names
    return check_signer_opener(
        graph_root,
        located,
        classification,
        signer_name=who,
        key=str(doc.get("key") or ""),
        verifier=verifier,
    )


def _has_proof(graph_root: Path, located: Located) -> bool:
    """A node has a merged proof when ``Proof.lean`` is in the tree — the one file a submission
    may create, and it only ever arrives by a merge (D-3) — or when the post-merge sweep proved
    it by closure (F28-T11; D-12 v3.42): a proving ``closure.json`` is the node's proof too."""
    assert located.node_id is not None
    node_dir = graph_root / "targets" / located.target_id / "nodes" / located.node_id
    return (node_dir / "Proof.lean").is_file() or closure.proves(node_dir)


def check_replaced_proof(graph_root: Path, classification: Classification) -> list[Diagnostic]:
    """D-3 v3.13: a merged ``Proof.lean`` is never modified; a later proof of the node is an
    alternate (D-25). The tutorial node is the exception D-27 makes it: permanently open, every
    operator proves it again, and it earns nothing, so its proof file is a rehearsal slot rather
    than a record. A META that cannot be read is not taken as a tutorial (C7: refuse)."""
    problems: list[Diagnostic] = []
    for path in classification.replaced:
        node = path.rsplit("/", 1)[0]
        try:
            meta = yaml.safe_load((graph_root / node / "META.yaml").read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError):
            meta = None
        if isinstance(meta, dict) and meta.get("tutorial") is True:
            continue
        problems.append(
            Diagnostic(
                "proof-replaces-merged",
                f"{path}: a merged Proof.lean is never modified (D-3 v3.13); a later proof of "
                f"this node is submitted as {node}/attempts/<ts>-<pseudonym>"
                f"{paths.ALTERNATE_SUFFIX} (D-25)",
                {"path": path},
            )
        )
    return problems


def check_alternate(graph_root: Path, classification: Classification) -> list[Diagnostic]:
    """R7, D-25 v3.13: an alternate is a later proof of a proved node. The one duplicate the gate
    refuses is an exact copy of the node's proof or of an alternate already recorded; no
    similarity between proofs is ever judged (F07-Q20)."""
    problems: list[Diagnostic] = []
    for located in (loc for loc in classification.located if loc.role == "alternate"):
        assert located.node_id is not None
        if not _has_proof(graph_root, located):
            problems.append(
                Diagnostic(
                    "alternate-unproved",
                    f"{located.node_id} has no merged Proof.lean and no proving closure, so there "
                    "is nothing for this to be an alternate to: submit it as the node's "
                    "Proof.lean (D-25)",
                    {"path": located.path, "node": located.node_id},
                )
            )
            continue
        data = _read(graph_root, located)
        if isinstance(data, Diagnostic):
            problems.append(data)
            continue
        node_dir = graph_root / "targets" / located.target_id / "nodes" / located.node_id
        itself = graph_root / located.path
        recorded = sorted(
            p
            for p in (node_dir / "attempts").glob(f"*{paths.ALTERNATE_SUFFIX}")
            if p.is_file() and p != itself
        )
        proof = node_dir / "Proof.lean"  # absent on a node proved by closure (F28-T11)
        for other in (*([proof] if proof.is_file() else []), *recorded):
            if other.read_bytes() == data:
                same = other.relative_to(graph_root).as_posix()
                problems.append(
                    Diagnostic(
                        "alternate-duplicate",
                        f"{located.path} is byte-identical to {same}; an alternate must differ "
                        "from every proof already recorded (D-25)",
                        {"path": located.path, "same_as": same},
                    )
                )
                break
    return problems


def check_withdrawal(
    graph_root: Path,
    located: Located,
    classification: Classification | None = None,
    *,
    signer: Signer | None = None,
) -> list[Diagnostic]:
    """F08-T31 (D-14, D-18 v3.27): a withdrawal validates, and names a record that is on the
    record — a valid status record or defect claim in this node's own ``status/`` or
    ``defects/``. Who may file one is the curator mode's rule (F08-R8): a listed login, reviewed
    by another one. The schema's pattern keeps the name inside the node, so a record of another
    node or another target cannot be named at all; one that is not there is refused by name.

    F20-R7 (D-3 v3.30): or a gloss or explainer version beside it — under a node, or under the
    target for a definition module's gloss — withdrawn by that version's author (the record's
    ``author`` is the version's), or in a pull request an active steward of the target or a
    listed curator opened; a curator's pull request is the curator mode, already asked."""
    data = _read(graph_root, located)
    if isinstance(data, Diagnostic):
        return [data]
    problems = _check_schema(located, data, code="record-invalid")
    if problems:
        return problems
    doc = _document(located, data)
    if isinstance(doc, Diagnostic):
        return [doc]  # defence in depth: _check_schema just parsed this same document
    named = str(doc["withdraws"])
    node_dir = PurePosixPath(located.path).parent.parent
    if named.startswith(VERSION_DIRS):
        return _check_version_withdrawal(graph_root, located, doc, classification, signer)
    if _is_record_on_file(graph_root, f"{node_dir}/{named}"):
        return []
    return [
        Diagnostic(
            "withdrawal-unknown-record",
            f"{located.path} withdraws {named}, which is not a status record or a defect claim "
            f"of this node on the record ({node_dir}/{named}); a withdrawal names one of its own "
            "node's records (F08-T31, D-18 v3.27)",
            {"path": located.path, "withdraws": named},
        )
    ]


def _check_version_withdrawal(
    graph_root: Path,
    located: Located,
    doc: dict[str, Any],
    classification: Classification | None,
    signer: Signer | None,
) -> list[Diagnostic]:
    """F20-R7: the version is on the record beside the withdrawal, and the withdrawal is its
    author's, or a steward's or curator's pull request."""
    named = str(doc["withdraws"])
    directory, _, name = named.partition("/")
    parent = _record_parent(graph_root, located)
    role = "gloss" if directory == glosses.GLOSS_DIR else "explainer"
    stem = PurePosixPath(name).stem
    version = next((v for v in _versions_of(parent, role) if v.hash == stem), None)
    if version is None or (role == "explainer" and located.node_id is None):
        return [
            Diagnostic(
                "withdrawal-unknown-record",
                f"{located.path} withdraws {named}, which is not a {role} version on the record "
                f"beside it ({parent.relative_to(graph_root).as_posix()}/{named}); a withdrawal "
                "names a version under its own node, or a definition gloss under its target "
                "(F20-R7)",
                {"path": located.path, "withdraws": named},
            )
        ]
    if classification is None or classification.mode == "curator":
        return []  # the curator mode asked who opened it (F08-R8)
    # F20-T6: who acts is the opener, or for a pull request the service opened the record's own
    # ``author``, which the service fills from the identity it authenticated (``acting_names``).
    names = acting_names(graph_root, classification, str(doc["author"]))
    if version.author is not None and version.author in names:
        return []
    verifier = signer or signed.default_signer()
    if names & real_identities(graph_root, located.target_id, signer=verifier):
        return []
    opened = classification.author
    return [
        Diagnostic(
            "withdrawal-unauthorized",
            f"{located.path} withdraws {named}, by {doc['author']!r} in a pull request opened by "
            f"{opened or 'an unknown login'}; a version is withdrawn by its author "
            f"({version.author or 'a draft has none'}), an active steward of {located.target_id} "
            "or a listed curator, and a pull request acts for whoever opened it, or for the "
            "record's author when the network's service opened it (F20-R7, D-3 v3.30)",
            {
                "path": located.path,
                "withdraws": named,
                "author": doc["author"],
                "opened_by": opened,
            },
        )
    ]


def check_operator_record(graph_root: Path, located: Located) -> list[Diagnostic]:  # noqa: PLR0911
    """F34-T13 (D-19 v3.51 (i)): an operator record validates, sits in the directory named for its
    operator, names only identities on the ledger, never the operator itself, and none that another
    operator's newest record holds. Who may file one is the curator mode's rule; it is append-only
    like every curator record, and a newer record for the same operator supersedes it."""
    data = _read(graph_root, located)
    if isinstance(data, Diagnostic):
        return [data]
    problems = _check_schema(located, data, code="record-invalid")
    if problems:
        return problems
    doc = _document(located, data)
    if isinstance(doc, Diagnostic):
        return [doc]
    operator = str(doc["operator"])
    directory = PurePosixPath(located.path).parent.name
    if directory != operator:
        return [
            Diagnostic(
                "operator-record-dir-mismatch",
                f"{located.path} names operator {operator!r}; an operator record is "
                f"{paths.OPERATORS_DIR}/{operator}/<timestamp>-<curator>.yaml (F34-T13)",
                {"path": located.path, "operator": operator},
            )
        ]
    identities = [str(i) for i in doc["identities"]]
    if operator in identities:
        return [
            Diagnostic(
                "operator-identity-is-operator",
                f"{located.path} names {operator!r} among its own identities; the operator is the "
                "person the identities belong to (D-19 v3.51)",
                {"path": located.path, "operator": operator},
            )
        ]
    unknown = [
        i for i in identities if not (graph_root / ledger.LEDGER_DIR / f"{i}.json").is_file()
    ]
    if unknown:
        return [
            Diagnostic(
                "operator-identity-unknown",
                f"{located.path} names {', '.join(unknown)}, with no ledger file; an operator "
                "record groups identities the ledger credits (D-19 v3.51)",
                {"path": located.path, "identities": unknown},
            )
        ]
    held = {
        i: other
        for other, (_p, rec) in ledger.operator_records(graph_root).items()
        if other != operator
        for i in rec.get("identities") or []
        if i in identities
    }
    if held:
        return [
            Diagnostic(
                "operator-identity-held",
                f"{located.path} names {', '.join(sorted(held))}, already another operator's; an "
                "identity belongs to one operator, and that operator's newer record releases it "
                "first (D-19 v3.51)",
                {"path": located.path, "held": held},
            )
        ]
    return []


def check_credit_correction(graph_root: Path, located: Located) -> list[Diagnostic]:
    """F07-T66 (D-18, D-19 v3.27): a credit correction validates, names a line its ``from``
    holds active on this target's ledger as it stands, and moves it to someone else. Who may file
    one is the curator mode's rule (F08-R8). The post-merge ledger step applies it
    (``ledger.apply_correction``)."""
    data = _read(graph_root, located)
    if isinstance(data, Diagnostic):
        return [data]
    problems = _check_schema(located, data, code="record-invalid")
    if problems:
        return problems
    doc = _document(located, data)
    if isinstance(doc, Diagnostic):
        return [doc]  # defence in depth: _check_schema just parsed this same document
    if doc.get("to") == doc["from"]:
        return [
            Diagnostic(
                "credit-correction-same-identity",
                f"{located.path} moves a line from {doc['from']!r} to {doc['from']!r}; a "
                "correction names the identity that should hold it, or null for none (F07-T66)",
                {"path": located.path, "identity": doc["from"]},
            )
        ]
    try:
        held = ledger.corrected_entry(graph_root, doc, target=located.target_id)
    except schemas.SchemaError:
        held = False  # a ledger that does not read holds nothing a correction can name
    if held:
        return []
    return [
        Diagnostic(
            "credit-correction-unknown-entry",
            f"{located.path} names a {doc['line']} line on {doc['node']} ({doc['artifact']}, "
            f"merge {doc['merge_commit'][:12]}) that ledger/{doc['from']}.json does not hold "
            f"active on {located.target_id} (F07-T66, D-19 v3.27)",
            {
                "path": located.path,
                "from": doc["from"],
                "line": doc["line"],
                "node": doc["node"],
                "merge_commit": doc["merge_commit"],
            },
        )
    ]


def _is_record_on_file(graph_root: Path, rel: str) -> bool:
    """Whether ``rel`` is a node's status record or defect claim, present and valid against a
    version its role accepts (F08-T31: what a withdrawal may name)."""
    role = paths.locate(rel)
    path = graph_root / rel
    if role is None or role.role not in ("node-status", "defect-claim") or not path.is_file():
        return False
    try:
        record = schemas.load_yaml(path)
    except schemas.SchemaError:
        return False
    schema_id = str(record.get("schema"))
    accepted = paths.SCHEMAS_FOR_ROLE[role.role]
    return schema_id in accepted and not schemas.violations(record, schema_id)


def _read(graph_root: Path, located: Located) -> bytes | Diagnostic:
    path = graph_root / located.path
    try:
        return path.read_bytes()
    except OSError as exc:
        return Diagnostic(
            "append-unreadable",
            f"{located.path} cannot be read from the checkout: {exc.strerror}",
            {"path": located.path},
        )


def _check_schema(
    located: Located, data: bytes, *, code: str = "append-invalid"
) -> list[Diagnostic]:
    accepted = paths.SCHEMAS_FOR_ROLE.get(located.role)
    if accepted is None:
        return []
    doc = _document(located, data)
    if isinstance(doc, Diagnostic):
        return [doc]
    # The record names its own version and several may be live (D-34), so the accepted set is
    # what is pinned; anything outside it is refused naming the set rather than one version.
    schema_id = str(doc.get("schema"))
    if schema_id not in accepted:
        return [
            Diagnostic(
                code,
                f"{located.path} declares {schema_id!r}; a {located.role} record is one of "
                f"{', '.join(accepted)}",
                {"path": located.path, "schema": schema_id},
            )
        ]
    violations = schemas.violations(doc, schema_id)
    return [
        Diagnostic(
            code,
            f"{located.path} does not satisfy {schema_id}: {v.path}: {v.message}",
            {"path": located.path, "schema": schema_id, "field": v.path},
        )
        for v in violations[:5]
    ]


def _document(located: Located, data: bytes) -> dict[str, Any] | Diagnostic:
    """The record inside an appended file: the file itself for YAML and JSON records, the YAML
    front matter for an annex, whose body is prose the gate never reads (D-31)."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return Diagnostic(
            "append-invalid",
            f"{located.path} is not valid UTF-8",
            {"path": located.path},
        )
    if located.role == "annex":
        m = _FRONT_MATTER_RE.match(text)
        if m is None:
            return Diagnostic(
                "append-invalid",
                f"{located.path} has no YAML front matter; an annex declares its node, its "
                "contributor and the licence its author releases the prose under (D-23, D-31)",
                {"path": located.path},
            )
        text = m.group("yaml")
    try:
        doc = yaml.safe_load(text)  # a superset of JSON, so it reads both records
    except yaml.YAMLError as exc:
        return Diagnostic(
            "append-invalid",
            f"{located.path} is not parseable: {exc.__class__.__name__}",
            {"path": located.path},
        )
    if not isinstance(doc, dict):
        return Diagnostic(
            "append-invalid",
            f"{located.path} must hold one record object",
            {"path": located.path},
        )
    return doc
