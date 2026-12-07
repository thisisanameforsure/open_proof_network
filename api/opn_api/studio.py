"""The Steward Studio's drafts (F40-R1 to R6; D-35 v3.57): what a draft is, its drafting job
and its versions. ``studio_drafts`` holds the routes; this module holds what they share with
``questions`` (a question that is accepted starts one draft).

**A draft is soft state** (C9, F40-Q1), as a claim and a question are: it lives in the store,
nothing of it is on the graph until a steward publishes it, and losing it loses no record.

**The job (R2, F40-Q2) is the precheck's shape.** Starting one pushes a branch
``draft/<job id>`` holding ``job/input.json`` (``studio-job/v1``) to the studio repository and
dispatches its workflow on that branch with ``inputs={"job_id": …}``. Nothing is sent back to
this service: when a steward's page reads the draft, the service looks the branch's run up and,
once it has finished, takes the artifact ``result-<job id>`` (one file, ``result.json``,
``studio-result/v1``, at most 1 MiB). The service holds no inbound credential for the job.

**What reaches the job (R3).** The question's text, the row it is pinned to and the second it
was asked at; the commit the record was read at; the answers already merged at that part. Never
the asker's login or name. This module calls no model and imports no HTTP client: it reaches
the host through the application's one seam (``ctx.githost``).

**Where a draft is kept.** ``store.put_draft`` holds the draft's own record: its state, its
pending job, and one small entry per version (who, when, what kind, what changed in words).
Each version's body (the answer, the scene's source and the clip's record) is an item of its
own (``store.add_draft_version``), written once and never rewritten or deleted (R5).

**Rendered.** A version's body carries its *render*: the record, warnings and scene hash of the
job that built its clip. A version is rendered while its rows are that record's rows and its
scene is byte for byte the scene that clip was drawn from. A change of words keeps the render
(the question and the written answer are not in the clip); a restored version brings its own.

**The caps (R1, §7).** A start is written as a named entry under the target's day, and the
last 24 hours are counted from the two days that cover them; a job's reported dollars are
written under its month, by job id, so a result read twice is counted once. Both keys name
their own window, so nothing depends on an expiry (the 2026-10-29 lesson).
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import re
import tempfile
import time
import zipfile
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from opn_api import clock as clockmod
from opn_api import frontier, pending, session
from opn_api import identity as identitymod
from opn_api.app import ApiError, host_budget_refusal
from opn_api.githost import GitHostError, RateLimitError, WorkflowRun
from opn_api.glosses import HostVerifier
from opn_api.store import Question
from opn_gate import answers as answersmod
from opn_gate import explanations, schemas

if TYPE_CHECKING:
    from opn_api.app import Context

log = logging.getLogger(__name__)

JOB_SCHEMA = "studio-job/v1"
RESULT_SCHEMA = "studio-result/v1"
BRANCH_PREFIX = "draft/"
#: The studio repository's branch a job's branch is cut from.
BASE_BRANCH = "main"
INPUT_PATH = "job/input.json"
RESULT_FILE = "result.json"
MAX_RESULT_BYTES = 1024 * 1024  # §7: a result is at most 1 MiB
#: §7: one host read per draft in this many seconds.
POLL_MIN_S = 10
#: §7: a job has thirty minutes.
JOB_TIMEOUT_S = 30 * 60
#: §7: a draft holds at most this many versions.
MAX_VERSIONS = 50
#: R21: an asker is told their question was answered for this many days.
ANSWERED_DAYS = 30
#: §7: a request in words is at most this long.
ASK_MAX = 500
WHY_MAX = 500
WHAT_MAX = 500
REASON_MAX = 1000
WARNINGS_MAX = 50
#: §5: the dollars one job may spend.
BUDGET = {"model": 4.0, "voice": 0.5}
#: What a started job counts as against the month's ceiling until its result is collected and
#: says what it spent (R1). A job's dollars are known only when a steward's page reads the draft,
#: so without this a problem nobody looks after would never reach the ceiling. Measured drafts
#: cost $0.25 to $0.70; one dollar leans high, and a failed run that reports nothing keeps it.
START_ESTIMATE_USD = 1.0
DAY = timedelta(hours=24)

DRAFTER = "drafter"
#: What a job is for, and what kind of change made a version. Not kinds of submission
#: (``pending.SUBMISSION_KINDS``): nothing here is a pull request.
JOB_DRAFT = "draft"
JOB_REVISE = "revise"
# R23-R25: a steward's own words made into the clip; like a draft, it makes the first version
JOB_WRITE = "write"
FIRST_KINDS = frozenset({JOB_DRAFT, JOB_WRITE})
WRITE_WORDS = (12, 240)  # the steward's words, fewest and most (R23)
VERSION_WORDS = "words"
VERSION_RESTORE = "restore"
QUEUED, DRAFTING, READY = "queued", "drafting", "ready"
DECLINED, FAILED, PUBLISHED, DISCARDED = "declined", "failed", "published", "discarded"
#: The states in which a question's draft may be started again (R6).
ENDED = (DECLINED, FAILED, DISCARDED)
WARNING_KINDS = ("overrun", "overlap", "formula", "other")
YAML_SUFFIXES = (".yaml", ".yml")

DRAFT_ID_RE = re.compile(r"^d-[0-9A-HJKMNP-TV-Z]{26}$")
HASH_RE = re.compile(r"^[0-9a-f]{64}$")

RESULT_KEYS = frozenset(
    {"schema", "id", "status", "reason", "same_as", "what", "answer", "scene", "record", "report"}
)
ANSWER_KEYS = frozenset({"at", "question", "text", "statements", "rows"})
RECORD_KEYS = frozenset(
    {
        "read_at",
        "at",
        "statements",
        "voice",
        "row_pause",
        "media",
        "rows",
        "licence",
        "drafted_with",
        "asked_by",
    }
)
#: The order an ``explanation-answer/v1`` record is written in (its schema's own).
RECORD_ORDER = (
    "schema",
    "target",
    "supersedes",
    "author",
    "drafted_with",
    "date",
    "licence",
    "read_at",
    "at",
    "question",
    "asked_by",
    "text",
    "statements",
    "voice",
    "row_pause",
    "media",
    "rows",
)


# --- refusals -----------------------------------------------------------------------------------


def invalid(message: str, field: str | None = None) -> ApiError:
    details = {"field": field} if field is not None else None
    return ApiError(400, "draft-invalid", message, details=details)


def capped(message: str, cap: str) -> ApiError:
    return ApiError(429, "drafts-capped", message, details={"cap": cap})


def unknown_draft(raw: Any) -> ApiError:
    return ApiError(
        404, "draft-unknown", "That draft is not on this problem.", details={"id": str(raw)}
    )


def not_ready(message: str) -> ApiError:
    return ApiError(409, "draft-not-ready", message)


def busy() -> ApiError:
    return ApiError(
        409,
        "draft-busy",
        "A change to this draft is being made now. Wait for it to finish, then try again.",
    )


def not_started(message: str) -> ApiError:
    return ApiError(502, "dispatch-failed", message, details={"retry_after_s": 60})


# --- the caps (R1) ------------------------------------------------------------------------------


def day_key(target_id: str, when: datetime) -> str:
    return f"studiostarts#{target_id}#{when:%Y-%m-%d}"


def month_key(when: datetime) -> str:
    return f"studiospend#{when:%Y-%m}"


def starts_in_last_day(ctx: Context, target_id: str) -> int:
    """The drafting jobs ``target_id`` started in the 24 hours before now: the entries of the
    two days that cover them, counted by their own times."""
    now = ctx.clock.now()
    cutoff = clockmod.render(now - DAY)
    return sum(
        1
        for day in (now - DAY, now)
        for at in ctx.store.entries(day_key(target_id, day)).values()
        if str(at) > cutoff
    )


def month_spend(ctx: Context) -> float:
    """The dollars of the jobs started this calendar month: what each reported when it was
    collected, and ``START_ESTIMATE_USD`` for one not collected yet."""
    spent = ctx.store.entries(month_key(ctx.clock.now())).values()
    return float(round(sum(float(v) for v in spent if isinstance(v, (int, float))), 6))


def check_open(ctx: Context) -> None:
    """Whether any job may start now: drafting is on, the studio is configured, and the month's
    recorded spend is under its ceiling. The refusal says which."""
    settings = ctx.settings
    if settings.studio_drafts_per_day == 0:
        raise capped("Drafting is turned off, so no draft can be started.", "off")
    if not settings.studio_repo:
        raise not_started("Drafting is not set up on this service yet, so no draft was started.")
    ceiling = settings.studio_month_ceiling_usd
    if month_spend(ctx) >= ceiling:
        raise capped(
            f"Drafting has spent this month's ceiling of ${ceiling:g}. It starts again next month.",
            "month",
        )


def reserve(ctx: Context, target_id: str, job_id: str, now: datetime) -> None:
    """Count this start against the target's day, or refuse it: the entry is written first and
    counted second, so two starts at once cannot both take the last place."""
    limit = ctx.settings.studio_drafts_per_day
    key = day_key(target_id, now)
    ctx.store.set_entry(key, job_id, clockmod.render(now), now + 3 * DAY)
    if starts_in_last_day(ctx, target_id) > limit:
        ctx.store.drop_entry(key, job_id)
        raise capped(
            f"This problem has had its {limit} drafts for the day. Try again later, or tomorrow.",
            "day",
        )


# --- the record a job reads ---------------------------------------------------------------------


def _copy_yaml(ctx: Context, root: Path, directory: str) -> None:
    for name in session.listing(ctx, directory):
        if not name.endswith(YAML_SUFFIXES):
            continue
        body = pending.optional_committed(ctx, f"{directory}/{name}")
        if body is None:
            continue
        dest = root / directory / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(body)


def shown_answers(ctx: Context, target_id: str) -> list[dict[str, Any]]:
    """The target's merged answers the page shows at a row of the current explanation, by the
    gate's own reader (``answers.shown``), each with who signed it: ``hash``, ``part``, ``row``,
    ``question``, ``text``, ``asked_by``, ``author``, ``signed_by``.

    Signers are read by the gate's reader too (``answers.signatures``) over a scratch tree of
    the host's files, each signature verified in Python (``HostVerifier``: the function has no
    ``ssh-keygen``, F06-Q6). Whether a signer may sign is the gate's to check, at the merge."""
    chain = f"targets/{target_id}/{explanations.EXPLANATION_DIR}"
    beside = f"{chain}/{answersmod.ANSWERS_DIR}"
    signed = f"{beside}/{answersmod.SIGNED_DIR}"
    with tempfile.TemporaryDirectory(prefix="opn-studio-") as tmp:
        root = Path(tmp)
        for directory in (chain, beside, signed):
            _copy_yaml(ctx, root, directory)
        target_dir = root / "targets" / target_id
        showing = answersmod.shown(target_dir) if target_dir.is_dir() else answersmod.Showing()
        signers = answersmod.signatures(target_dir, HostVerifier()) if showing.at else {}
    out: list[dict[str, Any]] = []
    for found in showing.at:
        doc = found.answer.doc
        out.append(
            {
                "hash": found.answer.hash,
                "part": found.part,
                "row": found.row,
                "question": str(doc["question"]),
                "text": str(doc["text"]),
                "asked_by": str(doc["asked_by"]),
                "author": str(doc["author"]),
                "signed_by": signers.get(found.answer.hash, []),
            }
        )
    return out


# --- starting a job (R2) ------------------------------------------------------------------------


def branch_of(job_id: str) -> str:
    return BRANCH_PREFIX + job_id


def artifact_of(job_id: str) -> str:
    return f"result-{job_id}"


def job_input(  # noqa: PLR0913 — one argument per field of the job's input
    *,
    job_id: str,
    kind: str,
    question: Question,
    graph_commit: str,
    answered_here: list[dict[str, Any]],
    draft: dict[str, Any] | None,
    request: dict[str, Any] | None,
    written: str | None = None,
) -> dict[str, Any]:
    """``studio-job/v1`` (§5). The asker is not in it (R3): ``question.by`` is never read here.
    ``written`` is a key of a ``write`` job's input alone: the studio reads its input strictly,
    so every other job's is exactly what it was before the kind existed."""
    doc: dict[str, Any] = {
        "schema": JOB_SCHEMA,
        "id": job_id,
        "kind": kind,
        "target": question.target_id,
        "graph_commit": graph_commit,
        "budget": dict(BUDGET),
        "question": {
            "text": question.text,
            "part": question.part,
            "row": question.row,
            "t": question.t,
        },
        "answered_here": answered_here,
        "draft": draft,
        "request": request,
    }
    if written is not None:
        doc["written"] = {"text": written}
    return doc


def start_job(  # noqa: PLR0913 — one job, every input it may carry by name
    ctx: Context,
    question: Question,
    *,
    kind: str,
    draft: dict[str, Any] | None = None,
    request: dict[str, Any] | None = None,
    written: str | None = None,
    by: str | None = None,
) -> dict[str, Any]:
    """Start one job for ``question`` and answer it as a draft's ``pending``; or refuse with
    nothing running and nothing counted: 429 ``drafts-capped`` (drafting off, the month's
    ceiling, the day's cap), 502 ``dispatch-failed`` (no studio repository, the record's commit
    unknown, the host refusing), 503 when the host's budget is spent."""
    check_open(ctx)
    settings = ctx.settings
    frontier.pin_head(ctx)
    graph_commit = ctx.head  # the commit every committed file is read at (F05-T13)
    if graph_commit is None:
        raise not_started(
            "The record's current commit could not be read, so no draft was started. Try again "
            "in a minute."
        )
    here = [
        {"hash": a["hash"], "question": a["question"], "text": a["text"]}
        for a in shown_answers(ctx, question.target_id)
        if a["part"] == question.part
    ]
    now = ctx.clock.now()
    job_id = identitymod.new_ulid(now)
    reserve(ctx, question.target_id, job_id, now)
    doc = job_input(
        job_id=job_id,
        kind=kind,
        question=question,
        graph_commit=graph_commit,
        answered_here=here,
        draft=draft,
        request=request,
        written=written,
    )
    branch = branch_of(job_id)
    # counted before it runs; ``collect`` replaces this with what the job reports, by job id
    ctx.store.set_entry(month_key(now), job_id, START_ESTIMATE_USD, None)
    try:
        ctx.githost.push_branch(
            settings.studio_repo,
            branch,
            {INPUT_PATH: json.dumps(doc, ensure_ascii=False, indent=2) + "\n"},
            base=BASE_BRANCH,
            message=f"draft job {job_id}",
        )
        ctx.githost.dispatch_workflow(
            settings.studio_repo, settings.studio_workflow, ref=branch, inputs={"job_id": job_id}
        )
    except GitHostError as exc:
        # A branch that was pushed and not dispatched stays where it is, as a precheck's does:
        # the studio repository clears old job branches, and one more call could fail too (C7).
        log.warning("draft job %s could not be started: %s", job_id, exc)
        ctx.store.drop_entry(day_key(question.target_id, now), job_id)
        ctx.store.drop_entry(month_key(now), job_id)
        if isinstance(exc, RateLimitError):
            raise host_budget_refusal(ctx, exc) from exc
        raise not_started(
            "The drafting job could not be started. Nothing is running for it, so trying again "
            "is safe."
        ) from exc
    job = {
        "job": job_id,
        "kind": kind,
        "since": clockmod.render(now),
        "ask": request.get("ask") if request else None,
        "run": None,
    }
    if by is not None:  # whose version the job's result will be (R25); the drafter's otherwise
        job["by"] = by
    return job


# --- a draft's record ---------------------------------------------------------------------------


def load(ctx: Context, target_id: str, raw: Any) -> dict[str, Any]:
    """The draft ``raw`` names on this target, or 404 ``draft-unknown``."""
    if not isinstance(raw, str) or DRAFT_ID_RE.match(raw) is None:
        raise unknown_draft(raw)
    record = ctx.store.get_draft(target_id, raw)
    if record is None:
        raise unknown_draft(raw)
    return record


def save(ctx: Context, before: dict[str, Any] | None, after: dict[str, Any]) -> dict[str, Any]:
    """Write a draft that changed, and its state beside its question when that changed."""
    if before == after:
        return after
    ctx.store.put_draft(after["target_id"], after["id"], after)
    if before is None or before["state"] != after["state"]:
        ctx.store.set_question_draft(
            after["target_id"], after["question"], after["id"], after["state"]
        )
    return after


def begin(
    ctx: Context, question: Question, *, written: str | None = None, by: str | None = None
) -> dict[str, Any]:
    """R1, R2: start the question's draft: one job, then the draft that waits for it. A job
    that could not be started leaves no draft. With ``written``, the steward ``by`` wrote the
    answer and the job makes the clip from their words (R23)."""
    if written is None:
        job = start_job(ctx, question, kind=JOB_DRAFT)
    else:
        job = start_job(ctx, question, kind=JOB_WRITE, written=written, by=by)
    record: dict[str, Any] = {
        "id": "d-" + identitymod.new_ulid(ctx.clock.now()),
        "target_id": question.target_id,
        "question": question.id,
        "explanation": question.explanation,
        "state": QUEUED,
        "reason": None,
        "same_as": None,
        "version": 0,
        "versions": [],
        "kept": {},
        "pending": job,
        "published": None,
    }
    return save(ctx, None, record)


def begin_for_asked(ctx: Context, question: Question) -> bool:
    """R1: a question was accepted, so one draft starts for it. Whether it did: whatever stops
    it (a cap, the ceiling, drafting off or not set up, the host), the question stands, and a
    steward may start its draft by hand."""
    try:
        begin(ctx, question)
    except ApiError as exc:
        log.info("no draft started for %s: %s", question.id, exc.code)
        return False
    except Exception as exc:  # the store or the host, unexpectedly: the ask still answers 201
        log.error("no draft started for %s: %s", question.id, type(exc).__name__)
        return False
    return True


def body_of(ctx: Context, record: dict[str, Any], n: int | None = None) -> dict[str, Any] | None:
    """Version ``n``'s body (the current version's by default), or ``None`` for no version."""
    wanted = record["version"] if n is None else n
    if not wanted:
        return None
    return ctx.store.get_draft_version(record["target_id"], record["id"], int(wanted))


def scene_hash(scene: str) -> str:
    return hashlib.sha256(scene.encode("utf-8")).hexdigest()


def is_rendered(body: dict[str, Any] | None) -> bool:
    """Whether the clip the body carries is a clip of this body: the same rows, and the scene
    it was drawn from byte for byte."""
    render = (body or {}).get("render")
    return (
        body is not None
        and isinstance(render, dict)
        and render["record"]["rows"] == body["answer"]["rows"]
        and render["scene_sha256"] == scene_hash(body["scene"])
    )


def document(ctx: Context, record: dict[str, Any]) -> dict[str, Any]:
    """DRAFT (§5): the draft as a steward's page reads it."""
    body = body_of(ctx, record)
    rendered = is_rendered(body)
    render = body["render"] if body is not None and rendered else None
    kept = record["kept"].get(str(render["of"]), {}) if render else {}
    job = record["pending"]
    return {
        "id": record["id"],
        "target_id": record["target_id"],
        "question": record["question"],
        "state": record["state"],
        "reason": record["reason"],
        "same_as": record["same_as"],
        "version": record["version"],
        "versions": record["versions"],
        "answer": body["answer"] if body is not None else None,
        "at_explanation": render["record"]["at"]["explanation"]
        if render
        else record["explanation"],
        "media": render["record"]["media"] if render else None,
        "warnings": [
            {**warning, "kept": kept.get(str(index))}
            for index, warning in enumerate(render["warnings"] if render else [])
        ],
        "pending": None
        if job is None
        else {"kind": job["kind"], "since": job["since"], "ask": job["ask"], "run": job["run"]},
        "published": record["published"],
    }


def add_version(  # noqa: PLR0913 — one argument per field of a version
    ctx: Context,
    record: dict[str, Any],
    body: dict[str, Any],
    *,
    by: str,
    kind: str,
    what: str,
    ask: str | None = None,
    changes: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """R5: one more version, by ``by``, and the draft now at it (with ``changes`` to its record,
    when the version is a job's). The body is written first and once; a draft someone else
    changed in the same moment is 409 ``draft-busy``."""
    n = len(record["versions"]) + 1
    if not ctx.store.add_draft_version(record["target_id"], record["id"], n, body):
        raise busy()
    entry = {
        "n": n,
        "by": by,
        "at": clockmod.render(ctx.clock.now()),
        "kind": kind,
        "ask": ask,
        "what": what,
        "rendered": is_rendered(body),
    }
    after = {
        **record,
        **(changes or {}),
        "versions": [*record["versions"], entry],
        "version": n,
        "reason": None,
    }
    return save(ctx, record, after)


def check_room(record: dict[str, Any]) -> None:
    if len(record["versions"]) >= MAX_VERSIONS:
        raise invalid(
            f"A draft holds at most {MAX_VERSIONS} versions, and this one has them. Publish it, "
            "or discard it and start the question's draft again."
        )


def check_changeable(record: dict[str, Any]) -> None:
    """A change needs a ready draft with no job running on it."""
    state = record["state"]
    if state != READY:
        said = {
            QUEUED: "This draft is still being made.",
            DRAFTING: "This draft is still being made.",
            DECLINED: "The drafter declined this question, so there is no draft to change.",
            FAILED: "This draft failed, so there is nothing to change. Start it again.",
            PUBLISHED: "This draft has been published.",
            DISCARDED: "This draft was discarded.",
        }
        raise not_ready(said.get(state, "This draft is not ready."))
    if record["pending"] is not None:
        raise busy()


# --- what the session says (R21) ----------------------------------------------------------------


def merged_names(ctx: Context, target_id: str) -> frozenset[str]:
    """The hashes of the target's merged answers, from the names alone: one listing through the
    per-head cache, and no file read (an answer is named for its bytes)."""
    directory = f"targets/{target_id}/{explanations.EXPLANATION_DIR}/{answersmod.ANSWERS_DIR}"
    return frozenset(
        name.rsplit(".", 1)[0]
        for name in session.listing(ctx, directory)
        if name.endswith((".yaml", ".yml"))
    )


def answered_since(question: Question, since: datetime) -> bool:
    """Whether the question's answer was recorded at or after ``since``. One recorded before
    the service kept the time (F40-T4) is dated by when it was asked."""
    try:
        return clockmod.parse(question.answered_at or question.asked_at) >= since
    except ValueError:
        return False


def told(
    ctx: Context, login: str | None, *, curator: bool, stewarded: list[str], limit: int
) -> dict[str, list[dict[str, Any]]]:
    """R21: the two lists ``GET /session`` carries for the person signed in.

    ``questions``: for each target they steward (every target, for a curator) that has questions
    with no answer, how many, and how many of those have a draft ready to read. A hidden question
    is in no count. ``answered``: their own questions whose answer is merged and was recorded in
    the last ``ANSWERED_DAYS`` days.

    The cost is one read of the store's list of targets that have questions and one read of each
    such target's questions, shared by both lists, whatever the size of the graph; and one
    listing, through the per-head cache, of each target on which the caller has an answered
    question of their own. The counts are over the ``limit`` newest questions of a target, the
    most any list of questions shows."""
    out: dict[str, list[dict[str, Any]]] = {"questions": [], "answered": []}
    if login is None:
        return out
    me = login.casefold()
    since = ctx.clock.now() - timedelta(days=ANSWERED_DAYS)
    for target_id in ctx.store.question_targets():
        listed = ctx.store.list_questions(target_id, limit)
        waiting = [q for q in listed if q.answer is None]
        if waiting and (curator or target_id in stewarded):
            out["questions"].append(
                {
                    "target": target_id,
                    "waiting": len(waiting),
                    "to_read": sum(1 for q in waiting if q.draft_state == READY),
                    "page": f"/problems/{target_id}/studio/",
                }
            )
        own = [
            q
            for q in listed
            if q.answer is not None and q.by.casefold() == me and answered_since(q, since)
        ]
        merged = merged_names(ctx, target_id) if own else frozenset()
        out["answered"].extend(
            {
                "target": target_id,
                "text": q.text,
                "answer": q.answer,
                "page": f"/problems/{target_id}/#video",
            }
            for q in own
            if q.answer in merged
        )
    return out


# --- collecting a job's result (R2, R6) ---------------------------------------------------------


class ResultError(Exception):
    """The artifact is not a result this service will take; the words say which, for the page."""


def read_result(zipped: bytes) -> dict[str, Any]:
    """``result.json`` out of the artifact zip, refusing anything oversized or unreadable."""
    try:
        with zipfile.ZipFile(io.BytesIO(zipped)) as archive:
            info = next((i for i in archive.infolist() if i.filename == RESULT_FILE), None)
            if info is None:
                msg = "The drafting job's result could not be read: its file is missing."
                raise ResultError(msg)
            if info.file_size > MAX_RESULT_BYTES:
                msg = "The drafting job's result is larger than 1 MiB, so it was not read."
                raise ResultError(msg)
            raw = archive.read(info)
    except (zipfile.BadZipFile, OSError) as exc:
        msg = "The drafting job's result could not be read: it is not a readable archive."
        raise ResultError(msg) from exc
    try:
        doc = json.loads(raw)
    except ValueError as exc:
        msg = "The drafting job's result could not be read: it is not valid JSON."
        raise ResultError(msg) from exc
    if not isinstance(doc, dict):
        msg = "The drafting job's result could not be read: it is not an object."
        raise ResultError(msg)
    return doc


def _malformed(why: str) -> ResultError:
    return ResultError(f"The drafting job's result could not be read: {why}.")


def _words(value: Any, name: str, cap: int, *, empty: bool = False) -> str:
    if not isinstance(value, str) or len(value) > cap or (not empty and not value.strip()):
        raise _malformed(f"{name} is not text of at most {cap} characters")
    return value


def record_document(  # noqa: PLR0913 — one argument per field the result's record lacks
    target_id: str,
    record: dict[str, Any],
    *,
    author: str,
    date: str,
    question: str,
    text: str,
) -> dict[str, Any]:
    """The ``explanation-answer/v1`` record a draft publishes (R18): the job's ``record`` plus
    the fields only the publisher knows, in the schema's order. It was asked by viewers."""
    doc = {
        **record,
        "schema": answersmod.SCHEMA,
        "target": target_id,
        "supersedes": None,
        "author": author,
        "date": date,
        "question": question,
        "text": text,
        "asked_by": answersmod.VIEWERS,
    }
    return {key: doc[key] for key in RECORD_ORDER if key in doc}


def checked_report(report: Any) -> dict[str, Any]:
    if (
        not isinstance(report, dict)
        or set(report) != {"warnings", "seconds", "dollars"}
        or not isinstance(report["warnings"], list)
        or len(report["warnings"]) > WARNINGS_MAX
    ):
        raise _malformed("its report is not a list of warnings, the seconds and the dollars")
    warnings = []
    for warning in report["warnings"]:
        if not isinstance(warning, dict) or set(warning) != {"row", "kind", "text"}:
            raise _malformed("a warning is not a row, a kind and a text")
        row = warning["row"]
        if not (row is None or isinstance(row, str)) or warning["kind"] not in WARNING_KINDS:
            raise _malformed("a warning names no row or kind this service knows")
        text = _words(warning["text"], "a warning's text", WHY_MAX)
        warnings.append({"row": row, "kind": warning["kind"], "text": text})
    dollars = report["dollars"]
    if not isinstance(dollars, dict) or set(dollars) != {"model", "voice"}:
        raise _malformed("its report does not say the dollars spent on the model and the voice")
    for value in (report["seconds"], *dollars.values()):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value < 1e9:
            raise _malformed("its report holds a number that is not zero or more")
    return {
        "warnings": warnings,
        "seconds": float(report["seconds"]),
        "dollars": float(dollars["model"]) + float(dollars["voice"]),
    }


def checked_result(doc: dict[str, Any], job_id: str, target_id: str) -> dict[str, Any]:
    """The result, held to §5: the keys it defines and no other, this job's id, and, when it is
    ready, an answer whose rows are the rows of a record that would be a valid answer. Answers
    ``{"status", "reason", "same_as", "what", "answer", "scene", "record", "report"}`` with the
    report checked (``None`` when a failed or declined job sent none)."""
    if doc.get("schema") != RESULT_SCHEMA:
        raise _malformed(f"it is not a {RESULT_SCHEMA} document")
    if set(doc) != RESULT_KEYS:
        odd = sorted(set(doc) ^ RESULT_KEYS)
        raise _malformed(f"it does not hold exactly the keys of a result ({', '.join(odd)})")
    if doc["id"] != job_id:
        msg = "The drafting job's result is for another job, so it was not used."
        raise ResultError(msg)
    status = doc["status"]
    if status not in (READY, DECLINED, FAILED):
        raise _malformed("its status is not ready, declined or failed")
    reason = doc["reason"]
    if reason is not None:
        reason = _words(reason, "its reason", REASON_MAX).strip()
    same_as = doc["same_as"]
    if same_as is not None and not (isinstance(same_as, str) and HASH_RE.match(same_as)):
        raise _malformed("same_as is not the hash of an answer")
    what = doc["what"]
    what = "" if what is None else _words(what, "what changed", WHAT_MAX, empty=True).strip()
    report = doc["report"]
    out: dict[str, Any] = {
        "status": status,
        "reason": reason,
        "same_as": same_as,
        "what": what,
        "answer": None,
        "scene": None,
        "record": None,
        "report": None if report is None and status != READY else checked_report(report),
    }
    if status != READY:
        return out
    return {**out, **checked_draft(doc, target_id)}


def checked_draft(doc: dict[str, Any], target_id: str) -> dict[str, Any]:
    """What a ready result drafted, as ``{"answer", "scene", "record"}``: an answer of the
    shape a draft holds, the scene it was rendered from, and a record that would be a valid
    answer once it has an author, whose rows, line and statements are the answer's."""
    answer, scene, record = doc["answer"], doc["scene"], doc["record"]
    if not isinstance(answer, dict) or set(answer) != ANSWER_KEYS:
        raise _malformed("a ready result has no answer of the shape a draft holds")
    if not isinstance(scene, str) or not scene.strip():
        raise _malformed("a ready result has no scene")
    if not isinstance(record, dict) or set(record) != RECORD_KEYS:
        raise _malformed("a ready result has no record of the clip it built")
    candidate = record_document(
        target_id,
        record,
        author=DRAFTER,
        date="2026-01-01",
        question=answer["question"],
        text=answer["text"],
    )
    found = schemas.violations(candidate, answersmod.SCHEMA)
    if found:
        raise _malformed(
            f"its record would not be a valid answer ({found[0].path}: {found[0].message})"
        )
    if answersmod.structure_problems("the result", candidate):
        raise _malformed("its record's rows or the line it answers are not consistent")
    at = record["at"]
    if answer["rows"] != record["rows"]:
        raise _malformed("the rows of its answer are not the rows its clip was built from")
    if answer["at"] != {"part": at["part"], "row": at["row"]}:
        raise _malformed("its answer and its record name different lines of the video")
    if answer["statements"] != [s["id"] for s in record["statements"]]:
        raise _malformed("its answer and its record name different statements")
    return {"answer": answer, "scene": scene, "record": record}


def may_poll(ctx: Context, draft_id: str) -> bool:
    """§7: whether this read of ``draft_id`` may ask the host: not inside ``POLL_MIN_S`` of the
    last one that did, and not while the App's budget is held for writes."""
    now = time.monotonic()
    last = ctx.studio_polls.get(draft_id)
    if last is not None and now - last < POLL_MIN_S:
        return False
    if pending.budget_hold(ctx) is not None:
        return False
    pending.forget_old(ctx.studio_polls, POLL_MIN_S)
    ctx.studio_polls[draft_id] = now
    return True


def advance(ctx: Context, record: dict[str, Any]) -> dict[str, Any]:
    """R2: a steward's page read this draft, so look its pending job's run up, and when the run
    has finished take its result. A host that cannot be read leaves the draft as it is (C7); a
    job older than thirty minutes that has not finished has failed (§7)."""
    job = record["pending"]
    settings = ctx.settings
    if job is None or not settings.studio_repo or not may_poll(ctx, record["id"]):
        return record
    try:
        run = ctx.githost.find_run(
            settings.studio_repo, settings.studio_workflow, branch=branch_of(job["job"])
        )
    except GitHostError as exc:
        log.warning("draft %s: cannot read the run: %s", record["id"], exc)
        return record
    if run is not None and run.completed:
        return collect(ctx, record, run)
    age = ctx.clock.now() - clockmod.parse(job["since"])
    if age > timedelta(seconds=JOB_TIMEOUT_S):
        return ended(ctx, record, FAILED, "The drafting job did not finish in 30 minutes.")
    if run is None:
        return record  # dispatched, and the run is not visible yet
    state = DRAFTING if job["kind"] in FIRST_KINDS else record["state"]
    return save(ctx, record, {**record, "state": state, "pending": {**job, "run": run.url}})


def ended(
    ctx: Context,
    record: dict[str, Any],
    how: str,
    reason: str,
    same_as: str | None = None,
) -> dict[str, Any]:
    """R6: the pending job made no version. A first draft is then ``failed`` or ``declined``,
    with the reason. A requested change that failed leaves the draft at the version it had,
    ready as it was, and says the change was not made and why."""
    ctx.studio_polls.pop(record["id"], None)
    if record["pending"]["kind"] in FIRST_KINDS:
        after = {**record, "state": how, "reason": reason, "same_as": same_as, "pending": None}
    else:
        after = {**record, "reason": f"The change was not made. {reason}", "pending": None}
    return save(ctx, record, after)


def collect(  # noqa: PLR0911 — one return per way a run can end
    ctx: Context, record: dict[str, Any], run: WorkflowRun
) -> dict[str, Any]:
    """The run has finished: take its artifact, or say why there is no draft (R6)."""
    job = record["pending"]
    job_id = str(job["job"])
    try:
        zipped = ctx.githost.download_artifact(
            ctx.settings.studio_repo, run.id, artifact_of(job_id)
        )
    except GitHostError as exc:
        log.warning("draft %s: cannot download the result: %s", record["id"], exc)
        return record
    if zipped is None:
        why = (
            "The drafting run finished and left no result."
            if run.succeeded
            else "The drafting run failed and left no result."
        )
        return ended(ctx, record, FAILED, why)
    try:
        result = checked_result(read_result(zipped), job_id, record["target_id"])
    except ResultError as exc:
        log.warning("draft %s: %s", record["id"], exc)
        return ended(ctx, record, FAILED, str(exc))
    report = result["report"]
    if report is not None:  # by job id, so the same result read twice is counted once
        month = month_key(clockmod.parse(job["since"]))
        ctx.store.set_entry(month, job_id, report["dollars"], None)
    if result["status"] == DECLINED:
        why = result["reason"] or "The drafter declined this question."
        return ended(ctx, record, DECLINED, why, result["same_as"])
    if result["status"] == FAILED or not run.succeeded:
        why = result["reason"] or "The drafting run failed."
        return ended(ctx, record, FAILED, f"The drafting job failed. {why}")
    assert report is not None  # a ready result always carries one (checked_result)
    n = len(record["versions"]) + 1
    body = {
        "answer": result["answer"],
        "scene": result["scene"],
        "render": {
            "of": n,
            "record": result["record"],
            "warnings": report["warnings"],
            "seconds": report["seconds"],
            "scene_sha256": scene_hash(result["scene"]),
        },
    }
    ctx.studio_polls.pop(record["id"], None)
    try:
        return add_version(
            ctx,
            record,
            body,
            by=str(job.get("by") or DRAFTER),
            kind=job["kind"],
            ask=job["ask"],
            what=result["what"] or "Drafted an answer.",
            changes={"state": READY, "same_as": None, "pending": None},
        )
    except ApiError:  # another read collected this job in the same moment: theirs stands
        return ctx.store.get_draft(record["target_id"], record["id"]) or record
