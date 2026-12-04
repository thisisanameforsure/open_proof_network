"""The ``Store`` seam (conventions §1): the api's operational tables (C9; D-35).

Three tables (F05-R12): identities, tokens and claims. Everything here is rebuildable from the
graph without any verdict changing. The tokens table also carries the short-lived items that
have no table of their own — OAuth state nonces, identity proofs and rate-limit counters —
under key prefixes with a TTL attribute, so the stack stays at three tables.

``MemoryStore`` is the in-process implementation: the unit tests' fake and the local runner's
default. ``DynamoStore`` talks to DynamoDB through boto3, imported lazily because boto3 is a dev
dependency here and part of the Lambda runtime there.
"""

from __future__ import annotations

import copy
import math
import re
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime
from decimal import Decimal
from typing import Any, Protocol

from opn_api import clock

KEY_TOKEN = "token#"  # noqa: S105 — a key prefix
KEY_STATE = "state#"
KEY_PROOF = "proof#"
KEY_RATE = "rate#"
KEY_JOB = "job#"
KEY_PSEUDONYM = "pseudonym#"
KEY_PROOF_REF = "proofref#"
# F07-T16: the pull requests the service opened. Three prefixes in the tokens table, no TTL, rather
# than a fourth table: a stack update adding a table would answer 503 under R13 between the deploy
# and the update.
KEY_SUBMISSION = "submission#"
KEY_SUBMISSION_PR = "submissionpr#"
KEY_SUBMISSIONS_OPEN = "submissions#open"
KEY_SUBMISSION_NODE = "submissionnode#"
KEY_SUBMISSION_EXPECTING = "submissionexpecting#"
#: F07-T70: every record one pseudonym opened, open or closed — a string set of ids per
#: pseudonym (lower-cased, as the pseudonym is reserved), so ``GET /submissions/mine`` can name
#: the caller's finished pull requests without a scan. Records put before the index existed
#: join it when they are next written (a close re-puts the record).
KEY_SUBMISSIONS_BY = "submissionsby#"
#: The kinds that *create* a node (F08-T11): a record of one is findable by the node it proposes,
#: so a route can tell a node waiting on its pull request from one nobody proposed.
PROPOSAL_KINDS = ("speculative", "variant")
# F13-T4: one record per fast check, no TTL (Q3), in the tokens table like the submissions.
KEY_CHECK = "check#"
# F06-T11: a precheck job that has opened its pull request — a counter (``bump_counter``) whose
# TTL is the job's retention, so taking it is one atomic add on either store.
KEY_PRECHECK_USED = "precheckused#"
#: F26-T11 (R15): the review questions the App's notice has already named, per target — a string
#: set of question ids, no TTL, in the tokens table like the open-submissions index. The graph is
#: never written to remember it: what the network has said on the host is the service's own fact.
KEY_REVIEW_NOTICE = "reviewnotice#"
#: mcpfix (testers 2026-11-25): the pull requests a live read found merged, kept for
#: ``RECENT_MERGE_S`` so the routes can say what has merged and is not in the products yet (the
#: frontier's ``pending_render``, a precheck waiting on a cited annex). One string set of
#: ``<pr>@<expires epoch>`` in the tokens table, added to and pruned atomically; an entry past its
#: time is ignored and pruned by the next reader.
KEY_RECENT_MERGES = "submissions#recentmerges"
#: F39-T3 (R5, R6): viewers' questions on an explanation: soft state with no TTL, in the tokens
#: table. ``questions#<target>`` is a target's index: the string set ``ids`` of its page numbers,
#: and the string set ``answers`` of the answer hashes anyone has given a verdict on.
#: ``questions#<target>#<page>`` is one page: an attribute ``q.<id>`` per question (the record as
#: asked, written once), ``same.<id>`` (the string set of logins who have the question too),
#: ``answer.<id>`` (the answer recorded as answering it) and ``hidden`` (the string set of hidden
#: ids), each changed by one atomic update of one attribute, so two people acting at once lose
#: nothing. Listing a target then costs its index and a few pages, never a read per question.
KEY_QUESTIONS = "questions#"
#: ``questionverdict#<target>#<answer>``: an attribute ``v.<login>`` per person, true or false.
KEY_QUESTION_VERDICTS = "questionverdict#"
#: F40-T3 (R21): the targets that have questions at all, as one string set ``ids``, so a list
#: across targets reads the targets with questions and never walks the index of every target.
KEY_QUESTION_TARGETS = "questiontargets"
#: F40-T3 (R4, R5): a draft answer and its versions: soft state with no TTL, in the tokens table.
#: ``draft#<target>#<draft id>`` is the draft's own record (``draft``: its state, its pending
#: job, what each version was, small). ``draft#<target>#<draft id>#v<n>`` is one version's body
#: (``body``: the answer, the scene and the clip's record), written once and never rewritten: a
#: DynamoDB item holds 400 KB, a scene alone may be tens of kilobytes, and a draft has up to
#: fifty versions, so each version is an item of its own.
KEY_DRAFT = "draft#"
#: F40-T3 (R1): named entries under a key that names its own window, each an attribute
#: ``e.<name>``: the drafting jobs a target started on a day (``studiostarts#<target>#<day>``)
#: and what a month's jobs reported spending (``studiospend#<YYYY-MM>``). A window that has
#: passed is a key nobody reads, so nothing depends on DynamoDB's lazy TTL sweep or on a counter
#: that never lapses (the 2026-10-29 lesson, ``duplicates.counter_key``).
ENTRY_PREFIX = "e."
#: Questions to a page. A DynamoDB item holds 400 KB and a question as asked is under 2 KB, so
#: a page of 25 leaves each question some 14 KB for the logins that have it too.
QUESTIONS_PER_PAGE = 25
#: ``q-<page>-<ULID>``: the store's id of a question; the page is where DynamoDB keeps it.
QUESTION_ID_RE = re.compile(r"^q-(?P<page>0|[1-9][0-9]{0,8})-(?P<ulid>[0-9A-HJKMNP-TV-Z]{26})$")


class ConflictError(Exception):
    """A uniqueness rule refused the write; ``what`` names the rule."""

    def __init__(self, what: str) -> None:
        super().__init__(what)
        self.what = what


@dataclass(frozen=True)
class Identity:
    id: str
    pseudonym: str
    proof_kind: str
    proof_reference: str
    created: str
    #: F25-R16 (Q24): the ``DCO_VERSION`` this identity last accepted — at issuance, at a web
    #: sign-in's tick, or through ``POST /dco/accept``. ``None`` is "never recorded", which every
    #: identity created before the field existed reads as, and the service treats as stale.
    dco_version: str | None = None


@dataclass(frozen=True)
class TokenRecord:
    token_hash: str
    identity_id: str
    created: str
    revoked: bool = False
    #: F05-T27: when a rotation (``POST /tokens/renew``) retired this token.
    renewed: str | None = None
    #: F05-T29 (D-19 v3.29): the last authenticated use, refreshed at most once a day.
    last_used: str | None = None


@dataclass(frozen=True)
class Claim:
    id: str
    node_id: str
    target_id: str
    identity_id: str
    created: str
    expires: str
    released: str | None = None


@dataclass(frozen=True)
class Submission:
    """A pull request the service opened on the graph (F07-T16): what it was, where it is, and —
    once a live read found it merged or closed — when that was seen and the state it was in, so
    a finished pull request never costs another host call.

    ``kind`` is the artifact type for ``POST /submissions`` (``proof``, ``partial``, …) and the
    record's kind for the other routes (``postmortem``, ``annex``, ``approach-record``,
    ``speculative``, ``variant``, ``witness``). ``node_id`` is ``None`` for a target-level record.
    Operational, not evidentiary (C9): the graph's attestations are the record of what merged.
    """

    id: str
    kind: str
    node_id: str | None
    target_id: str
    pr_number: int
    pr_url: str
    pseudonym: str
    precheck_job_id: str | None
    created: str
    closed: str | None = None
    final_state: dict[str, Any] | None = None
    #: F07-T35: the content fingerprints (``duplicates.fingerprint``) of what the pull request
    #: carries, so a later copy can be refused while it is open; empty for a record made before.
    fingerprints: tuple[str, ...] = ()
    #: F08-T18: a defect claim's D-16 class, so an open claim of the same class on the node can be
    #: named in the next claim's receipt (ruling D2); ``None`` for every other kind, and for a
    #: claim recorded before the field existed.
    defect_class: str | None = None
    #: F25-R2: the ``automation`` block ``POST /submissions`` accepted (D-23 v3.37), served on the
    #: record's row; ``None`` for every other kind and for a record made before the field existed.
    automation: dict[str, Any] | None = None
    #: Testers 2026-10-09b (C6): the node ids a partial's holes are expected to become (the
    #: precheck's ``expected_node_id`` where ``expected_new``, F06-T15), so a hole child answers
    #: ``node-pending`` or ``products-pending`` naming the pull request, as a proposal does.
    expected_nodes: tuple[str, ...] = ()


def proposes(submission: Submission) -> bool:
    return submission.kind in PROPOSAL_KINDS and submission.node_id is not None


@dataclass(frozen=True)
class CheckLog:
    """One fast check (F13-R9): who asked, about what, where it went and how it ended — the
    content's hash and size, never the content (C9 v2, F13-Q3). ``caller`` is an identity id when
    ``caller_kind`` is ``identity`` and a keyed hash of the source address otherwise (Q4).
    ``outcome`` is ``answered`` or the refusal's code. Operational, never evidentiary."""

    id: str
    created: str
    caller_kind: str
    caller: str
    target_id: str
    node_id: str | None
    mode: str
    environment: str | None
    content_sha256: str
    content_bytes: int
    outcome: str
    okay: bool | None
    error_count: int | None
    lint: list[str]
    axle_request_id: str | None
    upstream_status: int | None
    latency_ms: int


@dataclass(frozen=True)
class Question:
    """One viewer's question about a line of a target's explanation video (F39-R5): soft state,
    never on the graph. ``by`` is the asker's GitHub login as GitHub spells it; ``same`` the
    casefolded logins of the others who have the question too, sorted; ``answer`` the merged
    answer a steward or curator recorded as answering it; ``follows`` the answer it follows up.
    Operational, never evidentiary."""

    id: str
    target_id: str
    explanation: str
    part: str
    row: str
    t: float
    text: str
    by: str
    asked_at: str
    follows: str | None = None
    same: tuple[str, ...] = ()
    answer: str | None = None
    hidden: bool = False
    #: F40-T3: the question's latest draft answer and its state, kept beside the question so a
    #: target's list is one read; ``answered_at`` is when ``answer`` was recorded, when known.
    draft: str | None = None
    draft_state: str | None = None
    answered_at: str | None = None


def question_page(question_id: str) -> int | None:
    """The page a question id names, or ``None`` for a string that is no question id."""
    m = QUESTION_ID_RE.match(question_id)
    return int(m.group("page")) if m else None


def _as_asked(question: Question, page: int) -> Question:
    """A question as a store keeps a new one: under the store's id, its seconds a float, and
    nothing said of it yet."""
    return replace(
        question,
        id=f"q-{page}-{question.id}",
        t=float(question.t),
        same=(),
        answer=None,
        hidden=False,
        draft=None,
        draft_state=None,
        answered_at=None,
    )


def _question_order(question: Question) -> tuple[str, str]:
    """What "newest first" sorts on, descending: when it was asked, then its id's ULID."""
    return question.asked_at, question.id.rsplit("-", 1)[-1]


class Store(Protocol):
    def check(self) -> list[str]:
        """Names of tables that cannot be reached; empty when healthy (R13)."""
        ...

    def put_identity(self, identity: Identity) -> None:
        """Atomic with the pseudonym (case-insensitive) and proof-reference uniqueness rules."""
        ...

    def get_identity(self, identity_id: str) -> Identity | None: ...

    def set_dco_version(self, identity_id: str, version: str | None) -> None:
        """F25-R16 (Q24): record the sign-off version ``identity_id`` accepted; ``KeyError`` for an
        identity that does not exist, never a row made up for it."""
        ...

    def count_identities_by_proof(self, proof_kind: str, reference: str) -> int: ...

    def put_token(self, record: TokenRecord) -> None: ...

    def get_token(self, token_hash: str) -> TokenRecord | None: ...

    def get_identity_by_pseudonym(self, pseudonym: str) -> Identity | None:
        """The identity holding ``pseudonym``, matched case-insensitively as it is reserved."""
        ...

    def revoke_tokens(self, identity_id: str) -> int:
        """F05-T21: mark every token of ``identity_id`` revoked; how many were not already."""
        ...

    def renew_token(self, old_hash: str, new: TokenRecord, at: str) -> bool:
        """F05-T27: store ``new`` and retire ``old_hash`` (revoked, ``renewed`` = ``at``), but
        only if the old token is still unrevoked; ``False``, with nothing stored, if it is not,
        so one token renews once even when two renewals race."""
        ...

    def touch_token(self, token_hash: str, at: str, before: str) -> bool:
        """F05-T29: set the token's ``last_used`` to ``at``, but only if it has none or one no
        later than ``before`` — a conditional write, so a busy token costs one write a day
        however many requests race. ``True`` if it wrote."""
        ...

    def get_identity_by_proof(self, proof_kind: str, reference: str) -> Identity | None:
        """F05-T27: the identity a proof reference made, through its uniqueness marker."""
        ...

    def list_tokens(self, identity_id: str) -> list[TokenRecord]:
        """F05-T27: every token record of ``identity_id``, live, lapsed, renewed or revoked."""
        ...

    def put_job(self, job_id: str, record: dict[str, Any], expires: datetime) -> None:
        """A precheck job (F06-R3). Readable until ``expires``, unlike an ephemeral item."""
        ...

    def get_job(self, job_id: str) -> dict[str, Any] | None: ...

    def put_claim(self, claim: Claim) -> None: ...

    def get_claim(self, claim_id: str) -> Claim | None: ...

    def list_claims(self) -> list[Claim]: ...

    def put_ephemeral(self, key: str, data: dict[str, Any], expires: datetime) -> None: ...

    def take_ephemeral(self, key: str, now: datetime) -> dict[str, Any] | None:
        """Read and delete in one step (single use); ``None`` when absent or expired."""
        ...

    def get_ephemeral(self, key: str, now: datetime) -> dict[str, Any] | None:
        """Read without deleting (F23-R3: a web session is read on every request); ``None`` when
        absent or expired."""
        ...

    def drop_ephemeral(self, key: str) -> None:
        """Delete at once, whether or not present (F23: a session ended by its holder)."""
        ...

    def bump_counter(self, key: str, expires: datetime, *, by: int = 1) -> int:
        """Add ``by`` (one by default; negative to give back a reservation, F13-T28) to the
        counter at ``key`` atomically and return it; it disappears after ``expires``."""
        ...

    def drop_counter(self, key: str) -> None:
        """Forget the counter at ``key`` at once (F07-T35: a slot whose request failed to open)."""
        ...

    def put_submission(self, submission: Submission) -> None:
        """Record an opened pull request, reachable by id and by number; open unless closed."""
        ...

    def get_submission(self, submission_id: str) -> Submission | None: ...

    def get_submission_by_pr(self, pr_number: int) -> Submission | None: ...

    def get_submission_by_node(self, node_id: str) -> Submission | None:
        """The newest record that proposed ``node_id`` (``PROPOSAL_KINDS``), open or closed."""
        ...

    def get_submission_expecting(self, node_id: str) -> Submission | None:
        """The newest partial whose holes are expected to create ``node_id`` (testers
        2026-10-09b, C6), open or closed."""
        ...

    def list_open_submissions(self) -> list[Submission]:
        """Every record no live read has found finished, by id (ULIDs sort by time)."""
        ...

    def list_submissions_by(self, pseudonym: str) -> list[Submission]:
        """F07-T70: every record ``pseudonym`` opened, open or closed, by id; the pseudonym is
        matched case-insensitively, as it is reserved."""
        ...

    def close_submission(
        self, submission_id: str, *, closed: str, final_state: dict[str, Any]
    ) -> Submission | None:
        """Mark a record finished with the state that finished it; ``None`` when absent."""
        ...

    def put_check(self, record: CheckLog) -> None:
        """Record one fast check (F13-R9); a record is written once and never changed."""
        ...

    def get_check(self, check_id: str) -> CheckLog | None: ...

    def note_merged(self, pr_number: int, expires: datetime) -> None:
        """mcpfix: remember that pull request ``pr_number`` merged, until ``expires``."""
        ...

    def recently_merged(self, now: datetime) -> list[int]:
        """mcpfix: the pull requests ``note_merged`` named whose time has not passed, ascending;
        entries past their time are pruned."""
        ...

    def forget_merged(self, pr_number: int) -> None:
        """mcpfix: drop ``pr_number`` from the recent merges (its products have rendered)."""
        ...

    def review_notified(self, target_id: str) -> set[str]:
        """The question ids of ``target_id``'s review a notice has named (F26-R15); empty when
        none has."""
        ...

    def add_review_notified(self, target_id: str, question_ids: set[str]) -> None:
        """Add ``question_ids`` to what the notices of ``target_id`` have named, atomically (a
        set union, so two runs cannot lose each other's ids); an empty set writes nothing."""
        ...

    def add_question(self, question: Question) -> Question:
        """F39-R5: keep a new question of ``question.target_id``. ``question.id`` arrives as a
        bare ULID; the store answers the question under its own id, ``q-<page>-<ulid>``, with
        nothing said of it yet. A question does not expire."""
        ...

    def get_question(self, target_id: str, question_id: str) -> Question | None:
        """The question, hidden or not; ``None`` when the target has none under that id."""
        ...

    def list_questions(self, target_id: str, limit: int) -> list[Question]:
        """The target's questions that are not hidden, newest first, at most ``limit``."""
        ...

    def add_question_same(self, target_id: str, question_id: str, login: str) -> None:
        """F39-R6: ``login`` has the question too. A set union, so saying it twice counts once
        and two people saying it at once both count. The caller has read the question."""
        ...

    def hide_question(self, target_id: str, question_id: str) -> None:
        """F39-R6: the question leaves every list; hiding twice is once."""
        ...

    def answer_question(
        self, target_id: str, question_id: str, answer: str, at: str | None = None
    ) -> None:
        """F39-R6: record ``answer`` (an answer's hash) as answering the question; the latest
        is kept. ``at`` is when (F40-R21), or ``None`` when the caller does not say."""
        ...

    def set_question_draft(
        self, target_id: str, question_id: str, draft_id: str, state: str
    ) -> None:
        """F40-T3: the question's latest draft and the state it is in, as its lists show it.
        The draft's own record is the truth; this is its copy beside the question."""
        ...

    def question_targets(self) -> list[str]:
        """F40-R21: every target that has had a question asked, sorted."""
        ...

    def put_draft(self, target_id: str, draft_id: str, record: dict[str, Any]) -> None:
        """F40-R4: a draft's own record, whole; it does not expire."""
        ...

    def get_draft(self, target_id: str, draft_id: str) -> dict[str, Any] | None:
        """The draft's record as written, or ``None`` when the target has no such draft."""
        ...

    def add_draft_version(
        self, target_id: str, draft_id: str, n: int, body: dict[str, Any]
    ) -> bool:
        """F40-R5: keep version ``n``'s body, once. ``False``, with nothing written, when the
        draft already has a version ``n``: a version is never rewritten."""
        ...

    def get_draft_version(self, target_id: str, draft_id: str, n: int) -> dict[str, Any] | None: ...

    def set_entry(self, key: str, name: str, value: Any, expires: datetime | None) -> None:
        """F40-R1: keep ``value`` under ``name`` at ``key``; writing a name again replaces it.
        ``expires`` is when the whole key may be forgotten, or ``None`` for never."""
        ...

    def drop_entry(self, key: str, name: str) -> None:
        """Forget ``name`` at ``key``, whether or not it was there."""
        ...

    def entries(self, key: str) -> dict[str, Any]:
        """Every entry at ``key`` by name; empty when there is none."""
        ...

    def put_verdict(self, target_id: str, answer: str, login: str, helped: bool) -> None:
        """F39-R6: whether ``answer`` answered the question for ``login``; one per login per
        answer, the latest kept."""
        ...

    def list_verdicts(self, target_id: str) -> dict[str, dict[str, bool]]:
        """Every verdict on the target's answers: answer hash, then login, then ``helped``."""
        ...


# --- memory ------------------------------------------------------------------------------------


@dataclass
class MemoryStore:
    identities: dict[str, Identity] = field(default_factory=dict)
    unique: set[str] = field(default_factory=set)
    tokens: dict[str, TokenRecord] = field(default_factory=dict)
    claims: dict[str, Claim] = field(default_factory=dict)
    jobs: dict[str, dict[str, Any]] = field(default_factory=dict)
    ephemeral: dict[str, tuple[dict[str, Any], datetime]] = field(default_factory=dict)
    counters: dict[str, tuple[int, datetime]] = field(default_factory=dict)
    submissions: dict[str, Submission] = field(default_factory=dict)
    submissions_by_pr: dict[int, str] = field(default_factory=dict)
    submissions_by_node: dict[str, str] = field(default_factory=dict)
    submissions_expecting: dict[str, str] = field(default_factory=dict)
    submissions_by_pseudonym: dict[str, set[str]] = field(default_factory=dict)
    open_submissions: set[str] = field(default_factory=set)
    checks: dict[str, CheckLog] = field(default_factory=dict)
    review_notices: dict[str, set[str]] = field(default_factory=dict)
    recent_merges: dict[int, datetime] = field(default_factory=dict)
    questions: dict[str, dict[str, Question]] = field(default_factory=dict)
    question_verdicts: dict[str, dict[str, dict[str, bool]]] = field(default_factory=dict)
    drafts: dict[str, dict[str, Any]] = field(default_factory=dict)
    draft_versions: dict[str, dict[str, Any]] = field(default_factory=dict)
    soft_entries: dict[str, dict[str, Any]] = field(default_factory=dict)

    def check(self) -> list[str]:
        return []

    def put_identity(self, identity: Identity) -> None:
        keys = _unique_keys(identity)
        for key, what in keys:
            if key in self.unique:
                raise ConflictError(what)
        self.unique.update(k for k, _ in keys)
        self.identities[identity.id] = identity

    def get_identity(self, identity_id: str) -> Identity | None:
        return self.identities.get(identity_id)

    def set_dco_version(self, identity_id: str, version: str | None) -> None:
        self.identities[identity_id] = replace(self.identities[identity_id], dco_version=version)

    def count_identities_by_proof(self, proof_kind: str, reference: str) -> int:
        return sum(
            1
            for i in self.identities.values()
            if i.proof_kind == proof_kind and i.proof_reference == reference
        )

    def put_token(self, record: TokenRecord) -> None:
        self.tokens[record.token_hash] = record

    def get_token(self, token_hash: str) -> TokenRecord | None:
        return self.tokens.get(token_hash)

    def get_identity_by_pseudonym(self, pseudonym: str) -> Identity | None:
        wanted = pseudonym.lower()
        for found in self.identities.values():
            if found.pseudonym.lower() == wanted:
                return found
        return None

    def renew_token(self, old_hash: str, new: TokenRecord, at: str) -> bool:
        old = self.tokens.get(old_hash)
        if old is None or old.revoked:
            return False
        self.tokens[new.token_hash] = new
        self.tokens[old_hash] = replace(old, revoked=True, renewed=at)
        return True

    def touch_token(self, token_hash: str, at: str, before: str) -> bool:
        record = self.tokens.get(token_hash)
        if record is None or (record.last_used is not None and record.last_used > before):
            return False
        self.tokens[token_hash] = replace(record, last_used=at)
        return True

    def get_identity_by_proof(self, proof_kind: str, reference: str) -> Identity | None:
        for found in self.identities.values():
            if found.proof_kind == proof_kind and found.proof_reference == reference:
                return found
        return None

    def list_tokens(self, identity_id: str) -> list[TokenRecord]:
        return [r for r in self.tokens.values() if r.identity_id == identity_id]

    def revoke_tokens(self, identity_id: str) -> int:
        count = 0
        for digest, record in list(self.tokens.items()):
            if record.identity_id == identity_id and not record.revoked:
                self.tokens[digest] = replace(record, revoked=True)
                count += 1
        return count

    def put_job(self, job_id: str, record: dict[str, Any], expires: datetime) -> None:
        self.jobs[job_id] = dict(record)

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        found = self.jobs.get(job_id)
        return dict(found) if found is not None else None

    def put_claim(self, claim: Claim) -> None:
        self.claims[claim.id] = claim

    def get_claim(self, claim_id: str) -> Claim | None:
        return self.claims.get(claim_id)

    def list_claims(self) -> list[Claim]:
        return sorted(self.claims.values(), key=lambda c: c.id)

    def put_ephemeral(self, key: str, data: dict[str, Any], expires: datetime) -> None:
        self.ephemeral[key] = (dict(data), expires)

    def take_ephemeral(self, key: str, now: datetime) -> dict[str, Any] | None:
        item = self.ephemeral.pop(key, None)
        if item is None or item[1] <= now:
            return None
        return item[0]

    def get_ephemeral(self, key: str, now: datetime) -> dict[str, Any] | None:
        item = self.ephemeral.get(key)
        if item is None or item[1] <= now:
            return None
        return dict(item[0])

    def drop_ephemeral(self, key: str) -> None:
        self.ephemeral.pop(key, None)

    def bump_counter(self, key: str, expires: datetime, *, by: int = 1) -> int:
        count, _ = self.counters.get(key, (0, expires))
        self.counters[key] = (count + by, expires)
        return count + by

    def drop_counter(self, key: str) -> None:
        self.counters.pop(key, None)

    def put_submission(self, submission: Submission) -> None:
        self.submissions[submission.id] = submission
        self.submissions_by_pr[submission.pr_number] = submission.id
        if proposes(submission) and submission.id >= self.submissions_by_node.get(
            str(submission.node_id), ""
        ):  # ULIDs sort by time: closing an older record never hides a newer proposal
            self.submissions_by_node[str(submission.node_id)] = submission.id
        for expected in submission.expected_nodes:
            if submission.id >= self.submissions_expecting.get(expected, ""):
                self.submissions_expecting[expected] = submission.id
        self.submissions_by_pseudonym.setdefault(submission.pseudonym.lower(), set()).add(
            submission.id
        )
        if submission.closed is None:
            self.open_submissions.add(submission.id)
        else:
            self.open_submissions.discard(submission.id)

    def get_submission(self, submission_id: str) -> Submission | None:
        return self.submissions.get(submission_id)

    def get_submission_by_pr(self, pr_number: int) -> Submission | None:
        found = self.submissions_by_pr.get(pr_number)
        return self.submissions.get(found) if found is not None else None

    def get_submission_by_node(self, node_id: str) -> Submission | None:
        found = self.submissions_by_node.get(node_id)
        return self.submissions.get(found) if found is not None else None

    def get_submission_expecting(self, node_id: str) -> Submission | None:
        found = self.submissions_expecting.get(node_id)
        return self.submissions.get(found) if found is not None else None

    def list_open_submissions(self) -> list[Submission]:
        return [self.submissions[i] for i in sorted(self.open_submissions) if i in self.submissions]

    def list_submissions_by(self, pseudonym: str) -> list[Submission]:
        ids = self.submissions_by_pseudonym.get(pseudonym.lower(), set())
        return [self.submissions[i] for i in sorted(ids) if i in self.submissions]

    def close_submission(
        self, submission_id: str, *, closed: str, final_state: dict[str, Any]
    ) -> Submission | None:
        found = self.submissions.get(submission_id)
        if found is None:
            return None
        done = replace(found, closed=closed, final_state=dict(final_state))
        self.put_submission(done)
        return done

    def put_check(self, record: CheckLog) -> None:
        self.checks[record.id] = replace(record, lint=list(record.lint))

    def get_check(self, check_id: str) -> CheckLog | None:
        found = self.checks.get(check_id)
        return replace(found, lint=list(found.lint)) if found is not None else None

    def review_notified(self, target_id: str) -> set[str]:
        return set(self.review_notices.get(target_id, set()))

    def add_review_notified(self, target_id: str, question_ids: set[str]) -> None:
        if question_ids:
            self.review_notices.setdefault(target_id, set()).update(question_ids)

    def note_merged(self, pr_number: int, expires: datetime) -> None:
        self.recent_merges[pr_number] = max(expires, self.recent_merges.get(pr_number, expires))

    def recently_merged(self, now: datetime) -> list[int]:
        for number, until in list(self.recent_merges.items()):
            if until <= now:
                del self.recent_merges[number]
        return sorted(self.recent_merges)

    def forget_merged(self, pr_number: int) -> None:
        self.recent_merges.pop(pr_number, None)

    # --- viewers' questions (F39-T3) -----------------------------------------------------------

    def add_question(self, question: Question) -> Question:
        held = self.questions.setdefault(question.target_id, {})
        kept = _as_asked(question, len(held) // QUESTIONS_PER_PAGE)
        held[kept.id] = kept
        return kept

    def get_question(self, target_id: str, question_id: str) -> Question | None:
        return self.questions.get(target_id, {}).get(question_id)

    def list_questions(self, target_id: str, limit: int) -> list[Question]:
        live = [q for q in self.questions.get(target_id, {}).values() if not q.hidden]
        live.sort(key=_question_order, reverse=True)
        return live[:limit]

    def _change_question(self, target_id: str, question_id: str, **changes: Any) -> None:
        found = self.get_question(target_id, question_id)
        if found is not None:
            self.questions[target_id][question_id] = replace(found, **changes)

    def add_question_same(self, target_id: str, question_id: str, login: str) -> None:
        found = self.get_question(target_id, question_id)
        if found is not None:
            same = tuple(sorted({*found.same, login}))
            self._change_question(target_id, question_id, same=same)

    def hide_question(self, target_id: str, question_id: str) -> None:
        self._change_question(target_id, question_id, hidden=True)

    def answer_question(
        self, target_id: str, question_id: str, answer: str, at: str | None = None
    ) -> None:
        self._change_question(target_id, question_id, answer=answer, answered_at=at)

    def set_question_draft(
        self, target_id: str, question_id: str, draft_id: str, state: str
    ) -> None:
        self._change_question(target_id, question_id, draft=draft_id, draft_state=state)

    def question_targets(self) -> list[str]:
        return sorted(target for target, held in self.questions.items() if held)

    # --- draft answers (F40-T3) ----------------------------------------------------------------

    def put_draft(self, target_id: str, draft_id: str, record: dict[str, Any]) -> None:
        self.drafts[_draft_key(target_id, draft_id)] = copy.deepcopy(record)

    def get_draft(self, target_id: str, draft_id: str) -> dict[str, Any] | None:
        found = self.drafts.get(_draft_key(target_id, draft_id))
        return copy.deepcopy(found) if found is not None else None

    def add_draft_version(
        self, target_id: str, draft_id: str, n: int, body: dict[str, Any]
    ) -> bool:
        key = _version_key(target_id, draft_id, n)
        if key in self.draft_versions:
            return False
        self.draft_versions[key] = copy.deepcopy(body)
        return True

    def get_draft_version(self, target_id: str, draft_id: str, n: int) -> dict[str, Any] | None:
        found = self.draft_versions.get(_version_key(target_id, draft_id, n))
        return copy.deepcopy(found) if found is not None else None

    def set_entry(self, key: str, name: str, value: Any, expires: datetime | None) -> None:
        self.soft_entries.setdefault(key, {})[name] = copy.deepcopy(value)

    def drop_entry(self, key: str, name: str) -> None:
        self.soft_entries.get(key, {}).pop(name, None)

    def entries(self, key: str) -> dict[str, Any]:
        return copy.deepcopy(self.soft_entries.get(key, {}))

    def put_verdict(self, target_id: str, answer: str, login: str, helped: bool) -> None:
        self.question_verdicts.setdefault(target_id, {}).setdefault(answer, {})[login] = helped

    def list_verdicts(self, target_id: str) -> dict[str, dict[str, bool]]:
        held = self.question_verdicts.get(target_id, {})
        return {answer: dict(votes) for answer, votes in held.items()}


def _unique_keys(identity: Identity) -> list[tuple[str, str]]:
    return [
        (KEY_PSEUDONYM + identity.pseudonym.lower(), "pseudonym"),
        (KEY_PROOF_REF + identity.proof_kind + "#" + identity.proof_reference, "proof-reference"),
    ]


# --- dynamodb ----------------------------------------------------------------------------------


def _epoch(when: datetime) -> int:
    return int(when.timestamp())


def plain(value: Any) -> Any:
    """DynamoDB numbers come back as ``Decimal``; turn a read item back into plain JSON types.

    The seam's contract is that what goes in comes out (conventions §1), and the memory store
    honours it exactly — which is why nothing caught this until a job record read from DynamoDB
    was re-serialised into a pull-request body and ``json.dumps`` refused a Decimal. Integral
    values become ``int`` and the rest ``float``, which is what they were before boto3 saw them.
    """
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, dict):
        return {k: plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(v) for v in value]
    if isinstance(value, set):
        return {plain(v) for v in value}
    return value


def storable(value: Any) -> Any:
    """``plain``'s inverse at the write side: turn plain JSON types into what boto3 will accept.

    boto3 refuses a ``float`` outright ("Float types are not supported"), so a record carrying one
    raised ``TypeError`` on DynamoDB while ``MemoryStore`` took it happily — the two halves of the
    seam disagreeing about what can be stored, which is the one thing a seam may not do
    (conventions §1, C7). The conversion goes through ``str`` rather than ``Decimal(value)``
    because ``Decimal(0.1)`` is the exact binary expansion, fifty-odd digits of it, while
    ``Decimal("0.1")`` is the number the caller wrote; ``plain`` then returns the same float, since
    ``str`` round-trips a Python float exactly.

    A non-finite float has no DynamoDB representation and is not valid JSON either, so it is
    refused here by name instead of reaching boto3 as a puzzle.
    """
    if isinstance(value, bool):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):  # NaN or ±inf
            msg = f"cannot store the non-finite number {value!r}"
            raise ValueError(msg)
        return Decimal(str(value))
    if isinstance(value, dict):
        return {k: storable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [storable(v) for v in value]
    if isinstance(value, set):
        return {storable(v) for v in value}
    return value


class DynamoStore:
    """The three tables (R12). Key layout:

    identities: ``id`` — an identity row, or a uniqueness marker (``pseudonym#<lower>``,
    ``proofref#<kind>#<ref>``) written in the same transaction as the identity (R4, R6).
    tokens: ``key`` — ``token#<hash>`` rows, plus ``state#``, ``proof#``, ``rate#`` and
    ``job#`` items carrying ``expires_at`` (the table's TTL attribute). A job is readable
    until it expires, unlike the single-use ephemeral items. Submissions (F07-T16) carry no
    TTL: ``submission#<ulid>`` is the record, ``submissionpr#<n>`` points a pull-request number at
    it, and ``submissions#open`` holds the open ids as a string set. Fast checks (F13-T4)
    are ``check#<ulid>`` records, also without TTL, and ``reviewnotice#<target>`` holds the
    review questions a notice has named as a string set (F26-T11). Viewers' questions on an
    explanation (F39-T3) are ``questions#<target>`` (the index of a target's pages),
    ``questions#<target>#<page>`` (a page of questions, an attribute each) and
    ``questionverdict#<target>#<answer>`` (who said an answer helped), all without TTL.
    The Steward Studio (F40-T3): ``questiontargets`` holds the targets that have a question
    as a string set, ``draft#<target>#<id>`` is a draft answer's record and
    ``draft#<target>#<id>#v<n>`` one of its versions, written once and never again, all
    without TTL. Named entries under one key (``set_entry``) hold the day's starts
    (``studiostarts#<target>#<day>``, an item that expires) and the month's recorded
    spend (``studiospend#<month>``, kept).
    claims: ``id`` — one row per claim; the registry is read by scan (Stage 0 volume).
    """

    def __init__(
        self, *, identities: str, tokens: str, claims: str, resource: Any | None = None
    ) -> None:
        if resource is None:
            import boto3  # noqa: PLC0415 — Lambda runtime / dev dependency

            resource = boto3.resource("dynamodb")
        self._client = resource.meta.client
        self._names = {"identities": identities, "tokens": tokens, "claims": claims}
        self._identities = resource.Table(identities)
        self._tokens = resource.Table(tokens)
        self._claims = resource.Table(claims)

    def check(self) -> list[str]:
        missing: list[str] = []
        for what, name in self._names.items():
            try:
                self._client.describe_table(TableName=name)
            except Exception:
                missing.append(f"{what} table {name!r}")
        return missing

    def put_identity(self, identity: Identity) -> None:
        table = self._names["identities"]
        row = {k: v for k, v in asdict(identity).items() if v is not None}  # as put_token does
        items = [{"Put": {"TableName": table, "Item": row}}]
        for key, what in _unique_keys(identity):
            items.append(
                {
                    "Put": {
                        "TableName": table,
                        "Item": {"id": key, "what": what, "identity_id": identity.id},
                        "ConditionExpression": "attribute_not_exists(id)",
                    }
                }
            )
        try:
            self._client.transact_write_items(TransactItems=items)
        except self._client.exceptions.TransactionCanceledException as exc:
            reasons = exc.response.get("CancellationReasons", [])
            for index, reason in enumerate(reasons):
                if index > 0 and reason.get("Code") == "ConditionalCheckFailed":
                    raise ConflictError(_unique_keys(identity)[index - 1][1]) from exc
            raise

    def get_identity(self, identity_id: str) -> Identity | None:
        item = self._identities.get_item(Key={"id": identity_id}).get("Item")
        return _identity(item) if item and "pseudonym" in item else None

    def set_dco_version(self, identity_id: str, version: str | None) -> None:
        """One attribute on the identity row, under the condition that the row is an identity's
        (a uniqueness key shares the table and has no pseudonym), so nothing is made up."""
        try:
            self._identities.update_item(
                Key={"id": identity_id},
                UpdateExpression="SET dco_version = :v",
                ConditionExpression="attribute_exists(pseudonym)",
                ExpressionAttributeValues={":v": version},
            )
        except Exception as exc:
            code = getattr(exc, "response", {}).get("Error", {}).get("Code")
            if code != "ConditionalCheckFailedException":
                raise
            raise KeyError(identity_id) from exc

    def count_identities_by_proof(self, proof_kind: str, reference: str) -> int:
        key = KEY_PROOF_REF + proof_kind + "#" + reference
        return 1 if self._identities.get_item(Key={"id": key}).get("Item") else 0

    def put_token(self, record: TokenRecord) -> None:
        fields_ = {k: v for k, v in asdict(record).items() if v is not None}
        self._tokens.put_item(Item={"key": KEY_TOKEN + record.token_hash, **fields_})

    def get_token(self, token_hash: str) -> TokenRecord | None:
        item = self._tokens.get_item(Key={"key": KEY_TOKEN + token_hash}).get("Item")
        if not item:
            return None
        return TokenRecord(
            token_hash=str(item["token_hash"]),
            identity_id=str(item["identity_id"]),
            created=str(item["created"]),
            revoked=bool(item.get("revoked", False)),
            renewed=_optional(item.get("renewed")),
            last_used=_optional(item.get("last_used")),
        )

    def renew_token(self, old_hash: str, new: TokenRecord, at: str) -> bool:
        """The new token is stored first and the old one retired under a condition; if the
        condition fails (the old token was renewed or revoked meanwhile) the new one is deleted
        again. A crash between the two leaves both valid until the old one lapses, never the
        holder with neither."""
        self.put_token(new)
        try:
            self._tokens.update_item(
                Key={"key": KEY_TOKEN + old_hash},
                UpdateExpression="SET revoked = :yes, renewed = :at",
                ConditionExpression=(
                    "attribute_exists(#k) AND (attribute_not_exists(revoked) OR revoked = :no)"
                ),
                ExpressionAttributeNames={"#k": "key"},
                ExpressionAttributeValues={":yes": True, ":no": False, ":at": at},
            )
        except Exception as exc:
            code = getattr(exc, "response", {}).get("Error", {}).get("Code")
            if code != "ConditionalCheckFailedException":
                raise
            self._tokens.delete_item(Key={"key": KEY_TOKEN + new.token_hash})
            return False
        return True

    def touch_token(self, token_hash: str, at: str, before: str) -> bool:
        """One conditional ``UpdateItem``: timestamps are ``clock.render``'s fixed-width UTC form,
        so DynamoDB's string comparison orders them as times."""
        try:
            self._tokens.update_item(
                Key={"key": KEY_TOKEN + token_hash},
                UpdateExpression="SET last_used = :at",
                ConditionExpression=(
                    "attribute_exists(#k) AND "
                    "(attribute_not_exists(last_used) OR last_used <= :before)"
                ),
                ExpressionAttributeNames={"#k": "key"},
                ExpressionAttributeValues={":at": at, ":before": before},
            )
        except Exception as exc:
            code = getattr(exc, "response", {}).get("Error", {}).get("Code")
            if code != "ConditionalCheckFailedException":
                raise
            return False
        return True

    def get_identity_by_proof(self, proof_kind: str, reference: str) -> Identity | None:
        key = KEY_PROOF_REF + proof_kind + "#" + reference
        item = self._identities.get_item(Key={"id": key}).get("Item")
        found = item.get("identity_id") if item else None
        return self.get_identity(str(found)) if found else None

    def list_tokens(self, identity_id: str) -> list[TokenRecord]:
        """A scan, as ``revoke_tokens`` (no index by identity, R12): run only when a lapsed
        identity re-proves, which is rare."""
        out: list[TokenRecord] = []
        kwargs: dict[str, Any] = {
            "FilterExpression": "begins_with(#k, :prefix) AND identity_id = :id",
            "ExpressionAttributeNames": {"#k": "key"},
            "ExpressionAttributeValues": {":prefix": KEY_TOKEN, ":id": identity_id},
        }
        while True:
            page = self._tokens.scan(**kwargs)
            for item in page.get("Items", []):
                record = self.get_token(str(item["token_hash"]))
                if record is not None:
                    out.append(record)
            last = page.get("LastEvaluatedKey")
            if not last:
                return out
            kwargs["ExclusiveStartKey"] = last

    def get_identity_by_pseudonym(self, pseudonym: str) -> Identity | None:
        """Through the uniqueness marker ``put_identity`` writes with every identity (R4)."""
        item = self._identities.get_item(Key={"id": KEY_PSEUDONYM + pseudonym.lower()}).get("Item")
        found = item.get("identity_id") if item else None
        return self.get_identity(str(found)) if found else None

    def revoke_tokens(self, identity_id: str) -> int:
        """No index by identity (three tables, R12): one scan of the ``token#`` rows for it, each
        page filtered on DynamoDB's side, then each match written back marked. A founder's
        command, run rarely; the scan reads the whole tokens table, every key prefix in it."""
        count = 0
        kwargs: dict[str, Any] = {
            "FilterExpression": "begins_with(#k, :prefix) AND identity_id = :id",
            "ExpressionAttributeNames": {"#k": "key"},
            "ExpressionAttributeValues": {":prefix": KEY_TOKEN, ":id": identity_id},
        }
        while True:
            page = self._tokens.scan(**kwargs)
            for item in page.get("Items", []):
                if not bool(item.get("revoked", False)):
                    self._tokens.update_item(
                        Key={"key": item["key"]},
                        UpdateExpression="SET revoked = :yes",
                        ExpressionAttributeValues={":yes": True},
                    )
                    count += 1
            last = page.get("LastEvaluatedKey")
            if not last:
                return count
            kwargs["ExclusiveStartKey"] = last

    def put_job(self, job_id: str, record: dict[str, Any], expires: datetime) -> None:
        self._tokens.put_item(
            Item={
                "key": KEY_JOB + job_id,
                "job": storable(record),
                "expires_at": _epoch(expires),
            }
        )

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        item = self._tokens.get_item(Key={"key": KEY_JOB + job_id}).get("Item")
        job = item.get("job") if item else None
        # `plain`: a job record carries a whole attestation, which is re-serialised into a
        # pull-request body later (F07-R2). A Decimal in it is a 500 at that point, not here.
        return plain(dict(job)) if isinstance(job, dict) else None

    def put_claim(self, claim: Claim) -> None:
        self._claims.put_item(Item=asdict(claim))

    def get_claim(self, claim_id: str) -> Claim | None:
        item = self._claims.get_item(Key={"id": claim_id}).get("Item")
        return _claim(item) if item else None

    def list_claims(self) -> list[Claim]:
        out: list[Claim] = []
        kwargs: dict[str, Any] = {}
        while True:
            page = self._claims.scan(**kwargs)
            out.extend(_claim(i) for i in page.get("Items", []))
            last = page.get("LastEvaluatedKey")
            if not last:
                return sorted(out, key=lambda c: c.id)
            kwargs["ExclusiveStartKey"] = last

    def put_ephemeral(self, key: str, data: dict[str, Any], expires: datetime) -> None:
        self._tokens.put_item(
            Item={"key": key, "data": storable(data), "expires_at": _epoch(expires)}
        )

    def take_ephemeral(self, key: str, now: datetime) -> dict[str, Any] | None:
        # No guard: an unconditional DeleteItem reports an absent item as a response with no
        # ``Attributes``, never as an error, so there is no client error that means "no such
        # nonce". Anything DynamoDB raises here — throttling, a missing table, a permission —
        # is an outage and reaches the app's boundary as one (C7; F05-Q7), rather than reading
        # as an expired nonce and a 400.
        deleted = self._tokens.delete_item(Key={"key": key}, ReturnValues="ALL_OLD")
        item = deleted.get("Attributes")
        if not item or int(item.get("expires_at", 0)) <= _epoch(now):
            return None
        data = item.get("data")
        # `plain`, as in get_job: what went in comes back out, ints not Decimals.
        return plain(dict(data)) if isinstance(data, dict) else None

    def get_ephemeral(self, key: str, now: datetime) -> dict[str, Any] | None:
        item = self._tokens.get_item(Key={"key": key}).get("Item")
        if not item or int(item.get("expires_at", 0)) <= _epoch(now):
            return None
        data = item.get("data")
        return plain(dict(data)) if isinstance(data, dict) else None

    def drop_ephemeral(self, key: str) -> None:
        self._tokens.delete_item(Key={"key": key})

    def bump_counter(self, key: str, expires: datetime, *, by: int = 1) -> int:
        updated = self._tokens.update_item(
            Key={"key": key},
            UpdateExpression="ADD #c :n SET expires_at = if_not_exists(expires_at, :exp)",
            ExpressionAttributeNames={"#c": "count"},
            ExpressionAttributeValues={":n": by, ":exp": _epoch(expires)},
            ReturnValues="UPDATED_NEW",
        )
        return int(updated["Attributes"]["count"])

    def drop_counter(self, key: str) -> None:
        self._tokens.delete_item(Key={"key": key})

    # --- submissions (F07-T16): three key prefixes in the tokens table, no TTL -----------------

    def put_submission(self, submission: Submission) -> None:
        self._tokens.put_item(
            Item={"key": KEY_SUBMISSION + submission.id, "submission": storable(asdict(submission))}
        )
        self._tokens.put_item(
            Item={
                "key": KEY_SUBMISSION_PR + str(submission.pr_number),
                "submission_id": submission.id,
            }
        )
        if proposes(submission):
            current = self.get_submission_by_node(str(submission.node_id))
            if current is None or submission.id >= current.id:  # as MemoryStore: newest wins
                self._tokens.put_item(
                    Item={
                        "key": KEY_SUBMISSION_NODE + str(submission.node_id),
                        "submission_id": submission.id,
                    }
                )
        for expected in submission.expected_nodes:
            current = self.get_submission_expecting(expected)
            if current is None or submission.id >= current.id:
                self._tokens.put_item(
                    Item={
                        "key": KEY_SUBMISSION_EXPECTING + expected,
                        "submission_id": submission.id,
                    }
                )
        self._open_index("DELETE" if submission.closed is not None else "ADD", submission.id)
        self._tokens.update_item(  # F07-T70: atomic, as the open index
            Key={"key": KEY_SUBMISSIONS_BY + submission.pseudonym.lower()},
            UpdateExpression="ADD #ids :one",
            ExpressionAttributeNames={"#ids": "ids"},
            ExpressionAttributeValues={":one": {submission.id}},
        )

    def _open_index(self, action: str, submission_id: str) -> None:
        """``ADD`` or ``DELETE`` one id in the open index's string set — atomic on DynamoDB's side,
        so two requests closing two records cannot lose each other's write."""
        self._tokens.update_item(
            Key={"key": KEY_SUBMISSIONS_OPEN},
            UpdateExpression=f"{action} #ids :one",
            ExpressionAttributeNames={"#ids": "ids"},
            ExpressionAttributeValues={":one": {submission_id}},
        )

    def get_submission(self, submission_id: str) -> Submission | None:
        item = self._tokens.get_item(Key={"key": KEY_SUBMISSION + submission_id}).get("Item")
        record = item.get("submission") if item else None
        return _submission(plain(dict(record))) if isinstance(record, dict) else None

    def get_submission_by_pr(self, pr_number: int) -> Submission | None:
        item = self._tokens.get_item(Key={"key": KEY_SUBMISSION_PR + str(pr_number)}).get("Item")
        found = item.get("submission_id") if item else None
        return self.get_submission(str(found)) if found else None

    def get_submission_by_node(self, node_id: str) -> Submission | None:
        item = self._tokens.get_item(Key={"key": KEY_SUBMISSION_NODE + node_id}).get("Item")
        found = item.get("submission_id") if item else None
        return self.get_submission(str(found)) if found else None

    def get_submission_expecting(self, node_id: str) -> Submission | None:
        item = self._tokens.get_item(Key={"key": KEY_SUBMISSION_EXPECTING + node_id}).get("Item")
        found = item.get("submission_id") if item else None
        return self.get_submission(str(found)) if found else None

    def list_open_submissions(self) -> list[Submission]:
        item = self._tokens.get_item(Key={"key": KEY_SUBMISSIONS_OPEN}).get("Item") or {}
        out: list[Submission] = []
        for submission_id in sorted(str(i) for i in item.get("ids") or ()):
            found = self.get_submission(submission_id)
            if found is not None and found.closed is None:
                out.append(found)
        return out

    def list_submissions_by(self, pseudonym: str) -> list[Submission]:
        key = KEY_SUBMISSIONS_BY + pseudonym.lower()
        item = self._tokens.get_item(Key={"key": key}).get("Item") or {}
        out: list[Submission] = []
        for submission_id in sorted(str(i) for i in item.get("ids") or ()):
            found = self.get_submission(submission_id)
            if found is not None:
                out.append(found)
        return out

    def close_submission(
        self, submission_id: str, *, closed: str, final_state: dict[str, Any]
    ) -> Submission | None:
        found = self.get_submission(submission_id)
        if found is None:
            return None
        done = replace(found, closed=closed, final_state=dict(final_state))
        self.put_submission(done)
        return done

    # --- fast checks (F13-T4): one key prefix in the tokens table, no TTL ---------------------

    def put_check(self, record: CheckLog) -> None:
        self._tokens.put_item(
            Item={"key": KEY_CHECK + record.id, "check": storable(asdict(record))}
        )

    def get_check(self, check_id: str) -> CheckLog | None:
        item = self._tokens.get_item(Key={"key": KEY_CHECK + check_id}).get("Item")
        record = item.get("check") if item else None
        return _check(plain(dict(record))) if isinstance(record, dict) else None

    # --- review notices (F26-T11): one string set per target, no TTL ----------------------------

    def review_notified(self, target_id: str) -> set[str]:
        item = self._tokens.get_item(Key={"key": KEY_REVIEW_NOTICE + target_id}).get("Item") or {}
        return {str(i) for i in item.get("ids") or ()}

    def add_review_notified(self, target_id: str, question_ids: set[str]) -> None:
        if not question_ids:  # DynamoDB stores no empty set
            return
        self._tokens.update_item(
            Key={"key": KEY_REVIEW_NOTICE + target_id},
            UpdateExpression="ADD #ids :one",
            ExpressionAttributeNames={"#ids": "ids"},
            ExpressionAttributeValues={":one": set(question_ids)},
        )

    # --- recent merges (mcpfix): one string set, ``<pr>@<expires epoch>`` -----------------------

    def note_merged(self, pr_number: int, expires: datetime) -> None:
        self._tokens.update_item(
            Key={"key": KEY_RECENT_MERGES},
            UpdateExpression="ADD #ids :one",
            ExpressionAttributeNames={"#ids": "ids"},
            ExpressionAttributeValues={":one": {f"{pr_number}@{_epoch(expires)}"}},
        )

    def recently_merged(self, now: datetime) -> list[int]:
        item = self._tokens.get_item(Key={"key": KEY_RECENT_MERGES}).get("Item") or {}
        live: set[int] = set()
        stale: set[str] = set()
        for entry in item.get("ids") or ():
            number, _, until = str(entry).partition("@")
            if not (number.isdigit() and until.isdigit()) or int(until) <= _epoch(now):
                stale.add(str(entry))
            else:
                live.add(int(number))
        if stale:
            self._tokens.update_item(
                Key={"key": KEY_RECENT_MERGES},
                UpdateExpression="DELETE #ids :one",
                ExpressionAttributeNames={"#ids": "ids"},
                ExpressionAttributeValues={":one": stale},
            )
        return sorted(live)

    def forget_merged(self, pr_number: int) -> None:
        item = self._tokens.get_item(Key={"key": KEY_RECENT_MERGES}).get("Item") or {}
        gone = {str(e) for e in item.get("ids") or () if str(e).partition("@")[0] == str(pr_number)}
        if gone:
            self._tokens.update_item(
                Key={"key": KEY_RECENT_MERGES},
                UpdateExpression="DELETE #ids :one",
                ExpressionAttributeNames={"#ids": "ids"},
                ExpressionAttributeValues={":one": gone},
            )

    # --- viewers' questions (F39-T3): an index and pages per target, no TTL --------------------

    def _soft(self, key: str) -> dict[str, Any]:
        """One soft-state item, read consistently: a page that has just been written is read
        back as written (a person sees the question they asked)."""
        found = self._tokens.get_item(Key={"key": key}, ConsistentRead=True).get("Item")
        return dict(found) if found else {}

    def _set_attribute(self, key: str, name: str, value: Any) -> None:
        self._tokens.update_item(
            Key={"key": key},
            UpdateExpression="SET #a = :v",
            ExpressionAttributeNames={"#a": name},
            ExpressionAttributeValues={":v": storable(value)},
        )

    def _add_to_set(self, key: str, name: str, member: str) -> None:
        self._tokens.update_item(
            Key={"key": key},
            UpdateExpression="ADD #ids :one",
            ExpressionAttributeNames={"#ids": name},
            ExpressionAttributeValues={":one": {member}},
        )

    def _question_pages(self, target_id: str) -> list[int]:
        index = self._soft(KEY_QUESTIONS + target_id)
        return sorted(int(p) for p in index.get("ids") or () if str(p).isdigit())

    def _page_questions(self, target_id: str, page: int) -> list[Question]:
        item = self._soft(_question_page_key(target_id, page))
        hidden = {str(i) for i in item.get("hidden") or ()}
        out: list[Question] = []
        for name, record in item.items():
            if not name.startswith("q.") or not isinstance(record, dict):
                continue
            question_id = name[2:]
            draft = item.get("draft." + question_id)
            found = _question(
                plain(dict(record)),
                same=item.get("same." + question_id),
                answer=item.get("answer." + question_id),
                hidden=question_id in hidden,
            )
            out.append(
                replace(
                    found,
                    draft=_optional_str(draft.get("id")) if isinstance(draft, dict) else None,
                    draft_state=_optional_str(draft.get("state"))
                    if isinstance(draft, dict)
                    else None,
                    answered_at=_optional_str(item.get("answered." + question_id)),
                )
            )
        return out

    def add_question(self, question: Question) -> Question:
        target_id = question.target_id
        pages = self._question_pages(target_id)
        page = pages[-1] if pages else 0
        if pages and len(self._page_questions(target_id, page)) >= QUESTIONS_PER_PAGE:
            page += 1  # the newest page is full: two askers at once may both open the next
        if page not in pages:
            self._add_to_set(KEY_QUESTIONS + target_id, "ids", str(page))
        if not pages:  # the target's first question (F40-R21); a set, so a race adds it once
            self._add_to_set(KEY_QUESTION_TARGETS, "ids", target_id)
        kept = _as_asked(question, page)
        record = {k: v for k, v in asdict(kept).items() if k not in _SAID_OF_A_QUESTION}
        self._set_attribute(_question_page_key(target_id, page), "q." + kept.id, record)
        return kept

    def get_question(self, target_id: str, question_id: str) -> Question | None:
        page = question_page(question_id)
        if page is None:
            return None
        for found in self._page_questions(target_id, page):
            if found.id == question_id:
                return found
        return None

    def list_questions(self, target_id: str, limit: int) -> list[Question]:
        out: list[Question] = []
        for page in reversed(self._question_pages(target_id)):
            out.extend(q for q in self._page_questions(target_id, page) if not q.hidden)
            if len(out) >= limit:
                break
        out.sort(key=_question_order, reverse=True)
        return out[:limit]

    def add_question_same(self, target_id: str, question_id: str, login: str) -> None:
        page = question_page(question_id)
        if page is not None:
            key = _question_page_key(target_id, page)
            self._add_to_set(key, "same." + question_id, login)

    def hide_question(self, target_id: str, question_id: str) -> None:
        page = question_page(question_id)
        if page is not None:
            self._add_to_set(_question_page_key(target_id, page), "hidden", question_id)

    def answer_question(
        self, target_id: str, question_id: str, answer: str, at: str | None = None
    ) -> None:
        page = question_page(question_id)
        if page is not None:
            key = _question_page_key(target_id, page)
            self._set_attribute(key, "answered." + question_id, at)
            self._set_attribute(key, "answer." + question_id, answer)

    def set_question_draft(
        self, target_id: str, question_id: str, draft_id: str, state: str
    ) -> None:
        page = question_page(question_id)
        if page is not None:
            key = _question_page_key(target_id, page)
            self._set_attribute(key, "draft." + question_id, {"id": draft_id, "state": state})

    def question_targets(self) -> list[str]:
        return sorted(str(t) for t in self._soft(KEY_QUESTION_TARGETS).get("ids") or ())

    # --- draft answers (F40-T3): a record and an item per version, no TTL ----------------------

    def put_draft(self, target_id: str, draft_id: str, record: dict[str, Any]) -> None:
        self._tokens.put_item(
            Item={"key": _draft_key(target_id, draft_id), "draft": storable(record)}
        )

    def get_draft(self, target_id: str, draft_id: str) -> dict[str, Any] | None:
        found = self._soft(_draft_key(target_id, draft_id)).get("draft")
        return plain(dict(found)) if isinstance(found, dict) else None

    def add_draft_version(
        self, target_id: str, draft_id: str, n: int, body: dict[str, Any]
    ) -> bool:
        try:
            self._tokens.put_item(
                Item={"key": _version_key(target_id, draft_id, n), "body": storable(body)},
                ConditionExpression="attribute_not_exists(#k)",
                ExpressionAttributeNames={"#k": "key"},
            )
        except Exception as exc:
            code = getattr(exc, "response", {}).get("Error", {}).get("Code")
            if code != "ConditionalCheckFailedException":
                raise
            return False
        return True

    def get_draft_version(self, target_id: str, draft_id: str, n: int) -> dict[str, Any] | None:
        found = self._soft(_version_key(target_id, draft_id, n)).get("body")
        return plain(dict(found)) if isinstance(found, dict) else None

    def set_entry(self, key: str, name: str, value: Any, expires: datetime | None) -> None:
        if expires is None:
            self._set_attribute(key, ENTRY_PREFIX + name, value)
            return
        self._tokens.update_item(
            Key={"key": key},
            UpdateExpression="SET #a = :v, expires_at = :exp",
            ExpressionAttributeNames={"#a": ENTRY_PREFIX + name},
            ExpressionAttributeValues={":v": storable(value), ":exp": _epoch(expires)},
        )

    def drop_entry(self, key: str, name: str) -> None:
        self._tokens.update_item(
            Key={"key": key},
            UpdateExpression="REMOVE #a",
            ExpressionAttributeNames={"#a": ENTRY_PREFIX + name},
        )

    def entries(self, key: str) -> dict[str, Any]:
        return {
            name[len(ENTRY_PREFIX) :]: plain(value)
            for name, value in self._soft(key).items()
            if name.startswith(ENTRY_PREFIX)
        }

    def put_verdict(self, target_id: str, answer: str, login: str, helped: bool) -> None:
        self._add_to_set(KEY_QUESTIONS + target_id, "answers", answer)
        self._set_attribute(_verdict_key(target_id, answer), "v." + login, helped)

    def list_verdicts(self, target_id: str) -> dict[str, dict[str, bool]]:
        index = self._soft(KEY_QUESTIONS + target_id)
        out: dict[str, dict[str, bool]] = {}
        for answer in sorted(str(a) for a in index.get("answers") or ()):
            item = self._soft(_verdict_key(target_id, answer))
            votes = {name[2:]: bool(said) for name, said in item.items() if name.startswith("v.")}
            if votes:
                out[answer] = votes
        return out


#: What is said of a question after it is asked: kept beside its record, never inside it.
_SAID_OF_A_QUESTION = ("same", "answer", "hidden", "draft", "draft_state", "answered_at")


def _draft_key(target_id: str, draft_id: str) -> str:
    return f"{KEY_DRAFT}{target_id}#{draft_id}"


def _version_key(target_id: str, draft_id: str, n: int) -> str:
    return f"{_draft_key(target_id, draft_id)}#v{n}"


def _question_page_key(target_id: str, page: int) -> str:
    return f"{KEY_QUESTIONS}{target_id}#{page}"


def _verdict_key(target_id: str, answer: str) -> str:
    return f"{KEY_QUESTION_VERDICTS}{target_id}#{answer}"


def _question(record: dict[str, Any], *, same: Any, answer: Any, hidden: bool) -> Question:
    return Question(
        id=str(record["id"]),
        target_id=str(record["target_id"]),
        explanation=str(record["explanation"]),
        part=str(record["part"]),
        row=str(record["row"]),
        t=float(record["t"]),  # ``plain`` hands a whole number back as an int
        text=str(record["text"]),
        by=str(record["by"]),
        asked_at=str(record["asked_at"]),
        follows=_optional_str(record.get("follows")),
        same=tuple(sorted(str(s) for s in same or ())),
        answer=_optional_str(answer),
        hidden=hidden,
    )


def _optional(value: Any) -> str | None:
    return None if value is None else str(value)


def _identity(item: dict[str, Any]) -> Identity:
    return Identity(
        id=str(item["id"]),
        pseudonym=str(item["pseudonym"]),
        proof_kind=str(item["proof_kind"]),
        proof_reference=str(item["proof_reference"]),
        created=str(item["created"]),
        dco_version=_optional(item.get("dco_version")),  # absent on rows older than F25-R16
    )


def _claim(item: dict[str, Any]) -> Claim:
    return Claim(
        id=str(item["id"]),
        node_id=str(item["node_id"]),
        target_id=str(item["target_id"]),
        identity_id=str(item["identity_id"]),
        created=str(item["created"]),
        expires=str(item["expires"]),
        released=str(item["released"]) if item.get("released") else None,
    )


def _submission(record: dict[str, Any]) -> Submission:
    final = record.get("final_state")
    return Submission(
        id=str(record["id"]),
        kind=str(record["kind"]),
        node_id=str(record["node_id"]) if record.get("node_id") is not None else None,
        target_id=str(record["target_id"]),
        pr_number=int(record["pr_number"]),
        pr_url=str(record["pr_url"]),
        pseudonym=str(record["pseudonym"]),
        precheck_job_id=(
            str(record["precheck_job_id"]) if record.get("precheck_job_id") is not None else None
        ),
        created=str(record["created"]),
        closed=str(record["closed"]) if record.get("closed") is not None else None,
        final_state=dict(final) if isinstance(final, dict) else None,
        fingerprints=tuple(str(fp) for fp in record.get("fingerprints") or ()),
        defect_class=_optional_str(record.get("defect_class")),
        automation=(
            dict(record["automation"]) if isinstance(record.get("automation"), dict) else None
        ),
        expected_nodes=tuple(str(n) for n in record.get("expected_nodes") or ()),
    )


def _optional_str(value: Any) -> str | None:
    return str(value) if value is not None else None


def _check(record: dict[str, Any]) -> CheckLog:
    okay = record.get("okay")
    return CheckLog(
        id=str(record["id"]),
        created=str(record["created"]),
        caller_kind=str(record["caller_kind"]),
        caller=str(record["caller"]),
        target_id=str(record["target_id"]),
        node_id=_optional_str(record.get("node_id")),
        mode=str(record["mode"]),
        environment=_optional_str(record.get("environment")),
        content_sha256=str(record["content_sha256"]),
        content_bytes=int(record["content_bytes"]),
        outcome=str(record["outcome"]),
        okay=okay if isinstance(okay, bool) else None,
        error_count=int(record["error_count"]) if record.get("error_count") is not None else None,
        lint=[str(code) for code in record.get("lint") or []],
        axle_request_id=_optional_str(record.get("axle_request_id")),
        upstream_status=(
            int(record["upstream_status"]) if record.get("upstream_status") is not None else None
        ),
        latency_ms=int(record["latency_ms"]),
    )


def release(claim: Claim, when: datetime) -> Claim:
    return replace(claim, released=clock.render(when))


def build(settings: Any) -> Store:
    """The store the configuration names (C6)."""
    if settings.store == "dynamodb":
        return DynamoStore(
            identities=settings.table_identities,
            tokens=settings.table_tokens,
            claims=settings.table_claims,
        )
    return MemoryStore()
