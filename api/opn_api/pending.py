"""Pending submissions (F07-T16; D-28 reads, C7): what the service opened, and how it is doing.

A pull request the service opens is recorded (``record``) with what it was — its kind, node,
target, pseudonym and the precheck it stood on. ``GET /submissions/{id}`` answers by the record's
ULID or by the pull-request number, padded or not, with the pull request's live state read from
the host through the App (read-only), and the attestation its merge wrote once there is one.
``GET /submissions.json`` lists every record no live read has found finished.

The live state is cached in ``Context.pulls`` for ``pull_max_stale_s``. A host failure serves the
last state it read, marked ``stale`` with the ``read_at`` of when it was true, with
``pull_request_error`` set — never a 5xx, never a silent success (C7). A live read that finds the
pull request merged or closed closes the record with that state, so a finished pull request never
costs another host call.

F07-T47: no read here spends the host once the App's budget is at or below the reserve kept for
writes (``host_budget_reserve``), and a refusal for budget names the reset and carries
``Retry-After``. The listing reconciles the whole queue against one open-pull-request listing per
``pull_listing_max_stale_s`` (``GitHost.list_open_pull_requests``) rather than one read per
record, which is what let eighteen pollers spend the hour's budget.

The record is operational, not evidentiary (C9): what merged is what the graph's attestations
say, and a pull request opened by hand is answered from its attestation alone.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from opn_api import clock as clockmod
from opn_api import frontier, hostbudget
from opn_api.app import ApiError, CachedFile, CachedListing, CachedPull
from opn_api.githost import (
    GATE_WORKFLOW,
    GitHostError,
    HostBudget,
    OpenPullRequest,
    PullRequest,
    PullRequestState,
    RateLimitError,
)
from opn_api.store import Submission
from opn_gate import layout, schemas

if TYPE_CHECKING:
    from opn_api.app import Context
    from opn_api.store import Identity

log = logging.getLogger(__name__)

#: The host's open pull requests by number (F07-T47).
Listing = dict[int, OpenPullRequest]

#: The kinds whose merge writes ``attestations/<n>.json``: ``POST /submissions``' artifact types
#: (``submissions.ARTIFACT_TYPES``, asserted equal in the tests — not imported, because
#: ``submissions`` will call ``record``). Every other kind merges on path and schema checks alone.
ATTESTING_KINDS: tuple[str, ...] = ("proof", "counterexample", "vacuity", "reduction", "partial")
#: The gate's attestation file name: the merged pull request's number, zero-padded to six
#: (``opn_gate.postmerge.attestation_id``, F07-Q8).
ATTESTATION_WIDTH = 6
ULID_RE = re.compile(r"^[0-9A-HJKMNP-TV-Z]{26}$")
NUMBER_RE = re.compile(r"^[0-9]+$")
MAX_NUMBER_DIGITS = 12  # after the leading zeros: no pull request on any graph is near this

NOTE_NO_ATTESTATION = "no-attestation-for-mode"  # the kind merges without a build
NOTE_NOT_MERGED = "not-merged"  # the host says the pull request has not merged
NOTE_PENDING = "attestation-pending"  # merged; the post-merge job has not committed it yet
NOTE_UNKNOWN = "pull-request-unavailable"  # the host could not say, and main has no attestation
HTTP_OK = 200


# --- the record ----------------------------------------------------------------------------------


def record(  # noqa: PLR0913 — one opened pull request, described
    ctx: Context,
    identity: Identity,
    *,
    submission_id: str,
    kind: str,
    target_id: str,
    node_id: str | None,
    pr: PullRequest,
    precheck_job_id: str | None = None,
    fingerprints: tuple[str, ...] | list[str] = (),
    defect_class: str | None = None,
    automation: dict[str, Any] | None = None,
    expected_nodes: tuple[str, ...] | list[str] = (),
) -> Submission | None:
    """Remember a pull request the service just opened. The pull request exists whatever happens
    here, so a store failure is logged and the caller still answers 201 with its number: the
    record is advisory and the pull request is the truth (C7, C9)."""
    submission = Submission(
        id=submission_id,
        kind=kind,
        node_id=node_id,
        target_id=target_id,
        pr_number=pr.number,
        pr_url=pr.url,
        pseudonym=identity.pseudonym,
        precheck_job_id=precheck_job_id,
        created=clockmod.render(ctx.clock.now()),
        fingerprints=tuple(fingerprints),
        defect_class=defect_class,
        automation=automation,
        expected_nodes=tuple(expected_nodes),
    )
    try:
        ctx.store.put_submission(submission)
    except Exception as exc:  # any store failure: the pull request is open regardless
        log.error(
            "submission %s (pull request #%d) was opened but not recorded: %s",
            submission_id,
            pr.number,
            type(exc).__name__,
        )
        return None
    return submission


def document(submission: Submission) -> dict[str, Any]:
    """A record as the routes serve it: every field but the state that closed it, which the
    answer carries as ``pull_request`` instead."""
    doc = asdict(submission)
    doc.pop("final_state")
    doc.pop("fingerprints")  # the service's own index, not part of the answer (F07-T35)
    doc.pop("defect_class")  # likewise (F08-T18): the claim's own file says its class
    doc.pop("expected_nodes")  # likewise (testers 2026-10-09b, C6): the receipt's holes say it
    # F05-T18: the name every write route uses (``POST /submissions``, ``/precheck``, the
    # receipt). ``kind`` stays, and is the only one that speaks for a record that is not an
    # artifact of ``POST /submissions`` (an annex, a witness, a proposal): there this is null.
    doc["artifact_type"] = submission.kind if submission.kind in ATTESTING_KINDS else None
    return doc


# --- a node that is not in the products yet (F08-T11) --------------------------------------------

#: F06-T20: how long to wait before asking again for something the post-merge job has not
#: rendered yet. Measured over 91 merges on 2026-11-19 (engineering/evidence/F07/task-87.txt):
#: the products land a median of about 14 minutes after a merge (p75 16, p90 about 36), not the
#: three to six minutes of 2026-09-20 that the old flat 240 s was set from. When the service knows
#: when the merge it waits on happened, the wait is what is left of the median, between a floor
#: and a ceiling; otherwise one flat wait. Retune these when the median moves.
PRODUCTS_MEDIAN_S = 840
PRODUCTS_RETRY_MIN_S = 60
PRODUCTS_RETRY_MAX_S = 600
PRODUCTS_RETRY_FLAT_S = 300
NOT_RENDERED = (
    "a node merged in the last few minutes appears once the post-merge job has rendered the "
    "products, usually about fourteen minutes after the merge and sometimes much longer"
)
WAITING_ON_PRODUCTS = "products"


def products_retry_after_s(ctx: Context, merged_at: str | None) -> int:
    """The ``Retry-After`` of a ``products-pending``: ``max(60, min(600, 840 - seconds since the
    merge))`` when the merge time is known and readable, else the flat 300."""
    if merged_at:
        try:
            merged = clockmod.parse(merged_at)
        except ValueError:
            merged = None
        if merged is not None:
            since = (ctx.clock.now() - merged).total_seconds()
            left = int(PRODUCTS_MEDIAN_S - since)
            return max(PRODUCTS_RETRY_MIN_S, min(PRODUCTS_RETRY_MAX_S, left))
    return PRODUCTS_RETRY_FLAT_S


def products_pending(
    ctx: Context,
    message: str,
    details: dict[str, Any] | None = None,
    *,
    merged_at: str | None = None,
) -> ApiError:
    """F06-T20 (bug B8): every ``409 products-pending``, built in one place. ``Retry-After`` was a
    header only, and an agent reading the JSON body polled blindly, so the body carries the same
    number as ``details.retry_after_s`` (``products_retry_after_s``: from ``merged_at``, the merge
    being waited on, when the caller knows it), and ``details.graph_commit``: the commit the
    service's products were read at (``ctx.head``; ``null`` before the first read), unless the
    refusal names the commit it was judged against itself (F06-T14, F06-T18)."""
    wait = products_retry_after_s(ctx, merged_at)
    return ApiError(
        409,
        "products-pending",
        message,
        details={"graph_commit": ctx.head, **(details or {}), "retry_after_s": wait},
        headers={"Retry-After": str(wait)},
    )


def unknown_node(ctx: Context, node_id: str, where: str = "") -> ApiError:
    """What to answer for a node the products do not carry. The service recorded every proposal
    it opened (T16), so it can tell three cases apart instead of saying "not a node" to all of
    them: ``409 node-pending`` (its pull request is open: named, with what it waits for),
    ``409 products-pending`` (merged; the products are not rendered yet) and ``404 node-unknown``
    (nobody proposed it, or the proposal was closed unmerged). A host that cannot be read still
    names the pull request (C7)."""
    unknown = ApiError(
        404, "node-unknown", f"{node_id} is not a node of this graph{where}; {NOT_RENDERED}"
    )
    found = ctx.store.get_submission_by_node(node_id)
    hole: str | None = None
    if found is None:
        # Testers 2026-10-09b (C6): a hole child is proposed by nobody; the partial whose hole
        # is expected to become it (F06-T15) answers for it as a proposal answers for its node.
        found = ctx.store.get_submission_expecting(node_id)
        if found is None:
            return unknown
        hole = expected_hole_name(ctx, found, node_id)
    details: dict[str, Any] = {"pr_number": found.pr_number, "pr_url": found.pr_url}
    if hole is not None:
        details["hole"] = hole
    what_it_is = (
        f"{node_id} is the hole `{hole}` of pull request #{found.pr_number}"
        if hole is not None
        else f"{node_id} is proposed in pull request #{found.pr_number}"
    )
    state = None if found.closed is not None else live_state(ctx, found.pr_number)[0]
    merged = (found.final_state or {}).get("merged") if state is None else state.merged
    if merged:
        became = (
            f"{node_id} is the hole `{hole}` of pull request #{found.pr_number}, merged, which "
            "the post-merge job writes as a node"
            if hole is not None
            else f"{node_id} merged as pull request #{found.pr_number}"
        )
        merged_at = (
            state.merged_at
            if state is not None
            else (found.final_state or {}).get("merged_at") or found.closed
        )
        return products_pending(
            ctx, f"{became}; {NOT_RENDERED}. Retry shortly.", details, merged_at=merged_at
        )
    if found.closed is not None or (state is not None and state.finished):
        return unknown  # closed unmerged: the node never entered the graph
    waiting = state.waiting_on if state is not None else None
    what = f", which is waiting on: {waiting}" if waiting else ""
    if waiting in GATE_GREEN:
        # F06-T10: this route still needs the merged node, but a precheck does not
        after = (
            "a proof can be prechecked against the proposal already (POST /precheck runs at its "
            "head commit); submit it, and append anything else, once the proposal has merged"
        )
    else:
        after = (
            "nothing can be appended or submitted against it until that merges, and a proof "
            "can be prechecked against it once the proposal's gate is green"
        )
    return ApiError(
        409,
        "node-pending",
        f"{what_it_is}{what}; {after}",
        details={**details, "waiting_on": waiting},
    )


def expected_hole_name(ctx: Context, found: Submission, node_id: str) -> str | None:
    """The name of the hole of ``found``'s precheck that is expected to become ``node_id``, from
    the job's result; ``None`` when the job cannot be read (the id still names the partial)."""
    job = ctx.store.get_job(found.precheck_job_id) if found.precheck_job_id else None
    result = (job or {}).get("result") or {}
    for h in result.get("holes") or []:
        if isinstance(h, dict) and h.get("expected_node_id") == node_id:
            return str(h.get("name"))
    return None


#: F06-T10: the ``waiting_on`` values that mean the proposal's gate concluded success, so its head
#: is a tree the gate admitted and a proof can be prechecked against it before it merges.
GATE_GREEN: tuple[str, ...] = ("merge", "branch-update")


@dataclass(frozen=True)
class GreenProposal:
    """F06-T10: an open proposal whose gate is green, as a precheck or a check reads it — the
    record, the head commit the gate passed, and the node's files there."""

    submission: Submission
    head_sha: str
    statement: str  # Statement.lean at the head, as committed
    context: str | None  # Context.lean at the head, when it has one
    meta: str | None  # META.yaml at the head, for the deps it declares

    @property
    def statement_hash(self) -> str:
        """The hash the gate and the products take of the tree's ``Statement.lean``
        (``layout.Statement.statement_hash`` over the file as ``read_text`` reads it)."""
        text = self.statement.replace("\r\n", "\n").replace("\r", "\n")
        return schemas.content_hash(text.encode("utf-8"))

    def reference(self) -> dict[str, Any]:
        """What a job records about the proposal it ran against."""
        return {
            "pr_number": self.submission.pr_number,
            "pr_url": self.submission.pr_url,
            "head_sha": self.head_sha,
        }


def green_proposal(ctx: Context, node_id: str) -> GreenProposal | None:
    """The open proposal of ``node_id`` when its gate is green, else ``None`` — and ``None`` too
    whenever the host cannot say for certain (a failed read, a missing statement), so the caller
    answers ``node-pending`` as before rather than run against a tree nobody checked (C7)."""
    found = ctx.store.get_submission_by_node(node_id)
    if found is None or found.closed is not None:
        return None
    state, error = live_state(ctx, found.pr_number)
    if state is None or error is not None or state.waiting_on not in GATE_GREEN:
        return None
    node_dir = f"targets/{found.target_id}/nodes/{node_id}/"
    texts: dict[str, str | None] = {}
    for name in ("Statement.lean", "Context.lean", "META.yaml"):
        try:
            got = ctx.githost.fetch_raw(
                ctx.settings.graph_repo, state.head_sha, node_dir + name, etag=None
            )
        except GitHostError as exc:
            log.warning("pull request #%d: %s not read: %s", found.pr_number, name, exc)
            return None
        body = got.body if got.status == HTTP_OK else None
        texts[name] = body.decode("utf-8", errors="replace") if body is not None else None
    statement = texts["Statement.lean"]
    if statement is None:
        return None
    return GreenProposal(
        found, state.head_sha, statement, texts["Context.lean"], texts["META.yaml"]
    )


# --- the live state (C7) -------------------------------------------------------------------------


def pr_lock(ctx: Context, number: int) -> threading.RLock:
    """F07-T39: the lock for one pull request's reconciliation, made on first use."""
    with ctx.pr_locks_guard:
        return ctx.pr_locks.setdefault(number, threading.RLock())


def live_state(ctx: Context, number: int) -> tuple[PullRequestState | None, str | None]:
    """The pull request's state and, when it is not a fresh answer from the host, why. Under
    the pull request's lock, so two threads asking at once make one lookup (F07-T39)."""
    with pr_lock(ctx, number):
        return _live_state(ctx, number)


def superseded(ctx: Context, cached: CachedPull) -> bool:
    """F05-T18: whether something the service read *after* this state says it no longer holds,
    so that serving it as fresh would be serving what the service already knows to be wrong
    (#332 read ``open, waiting_on gate, stale: false`` for 84 s after its merge). Three facts,
    none of which costs a read here:

    * the open listing, read later, no longer carries the pull request: it has merged or closed;
    * the listing carries it at another head: its branch moved, and the cached checks are a
      commit's that is no longer its head;
    * ``main`` has moved since, and the state said its gate was green: it is the one that merged,
      or it is behind now.

    A state that already says finished is never superseded, and a listing or a head read
    *before* the state says nothing about it: after one re-read on evidence, the same evidence
    does not ask for another."""
    state = cached.state
    if state is None or state.finished:
        return False
    listing = ctx.open_pulls
    if listing is not None and listing.fetched_at > cached.fetched_at:
        entry = listing.by_number.get(cached.number)
        if entry is None or (entry.head_sha and entry.head_sha != state.head_sha):
            return True
    moved = cached.main_head is not None and ctx.head is not None and ctx.head != cached.main_head
    return moved and state.waiting_on in GATE_GREEN


def _live_state(ctx: Context, number: int) -> tuple[PullRequestState | None, str | None]:
    cached = newest_snapshot(ctx, number)
    now = time.monotonic()
    if (
        cached is not None
        and now - cached.fetched_at < ctx.settings.pull_max_stale_s
        and not superseded(ctx, cached)
    ):
        return cached.state, None if cached.state is not None else _unknown(ctx, number)
    last = cached.state if cached is not None else None
    hold = budget_hold(ctx)
    if hold is not None:
        return last, hold
    try:
        state = ctx.githost.get_pull_request(ctx.settings.graph_repo, number)
    except RateLimitError as exc:
        log.warning("pull request #%d: %s", number, exc)
        return last, budget_message(ctx, exc.budget)
    except GitHostError as exc:
        log.warning("pull request #%d: %s", number, exc)
        return last, f"the pull request's live state could not be read from the host: {exc}"
    # fetched_at is taken after the read, so a listing read before it is not evidence against it
    remember_pull(ctx, number, state)
    return state, None if state is not None else _unknown(ctx, number)


# --- one snapshot for every instance (mcpfix, testers 2026-11-25) ---------------------------------

#: The store key of a pull request's last live read, written through on every read so that every
#: instance of the service serves the newest one any of them made: ``read_at`` had gone backwards
#: between two calls that landed on two instances (t257 item 5, t257b item 13).
PULL_SNAPSHOT_KEY = "pullstate#"
#: How long a stored snapshot is kept: long past the window, so an instance whose own copy is
#: older still finds the newer one; a snapshot past the window is a fallback, never fresh.
PULL_SNAPSHOT_TTL_S = 3600


def _state_doc(state: PullRequestState | None) -> dict[str, Any] | None:
    return None if state is None else asdict(state)


def _state_of(doc: Any) -> PullRequestState | None:
    if not isinstance(doc, dict):
        return None
    return PullRequestState(
        number=int(doc["number"]),
        url=str(doc["url"]),
        state=str(doc["state"]),
        merged=bool(doc["merged"]),
        mergeable_state=str(doc["mergeable_state"]),
        head_sha=str(doc["head_sha"]),
        merge_commit_sha=doc.get("merge_commit_sha"),
        runs=tuple(dict(r) for r in doc.get("runs") or ()),
        reviews=tuple(dict(r) for r in doc.get("reviews") or ()),
        merged_at=doc.get("merged_at"),
        closed_at=doc.get("closed_at"),
    )


def remember_pull(ctx: Context, number: int, state: PullRequestState | None) -> CachedPull:
    """Keep a live read in this process's cache and write it through to the shared store (a
    store failure is logged: the read still serves, C7)."""
    read_at = clockmod.render(ctx.clock.now())
    cached = CachedPull(number, state, time.monotonic(), read_at, ctx.head)
    ctx.pulls[number] = cached
    try:
        ctx.store.put_ephemeral(
            f"{PULL_SNAPSHOT_KEY}{number}",
            {"state": _state_doc(state), "read_at": read_at, "main_head": ctx.head},
            ctx.clock.now() + timedelta(seconds=PULL_SNAPSHOT_TTL_S),
        )
    except Exception as exc:  # any store failure: the read is still this process's to serve
        log.warning("pull request #%d: snapshot not shared: %s", number, type(exc).__name__)
    return cached


def _stored_pull(ctx: Context, number: int) -> CachedPull | None:
    """The snapshot another instance (or this one) last wrote, its monotonic ``fetched_at`` set
    from its wall-clock age so the window judges it as it would its own read."""
    try:
        doc = ctx.store.get_ephemeral(f"{PULL_SNAPSHOT_KEY}{number}", ctx.clock.now())
    except Exception as exc:  # any store failure: this process's own copy stands
        log.warning("pull request #%d: shared snapshot not read: %s", number, type(exc).__name__)
        return None
    if not doc or not isinstance(doc.get("read_at"), str):
        return None
    try:
        state = _state_of(doc.get("state"))
        age = (ctx.clock.now() - clockmod.parse(doc["read_at"])).total_seconds()
    except (KeyError, TypeError, ValueError) as exc:
        log.warning("pull request #%d: shared snapshot unreadable: %s", number, exc)
        return None
    main_head = doc.get("main_head")
    return CachedPull(
        number,
        state,
        time.monotonic() - max(0.0, age),
        doc["read_at"],
        main_head if isinstance(main_head, str) else None,
    )


def _read_time(cached: CachedPull) -> datetime | None:
    try:
        return clockmod.parse(cached.read_at) if cached.read_at else None
    except ValueError:
        return None


def newest_snapshot(ctx: Context, number: int) -> CachedPull | None:
    """This process's copy, or the shared one when it is strictly newer, kept as this process's
    copy, so ``read_at`` never moves backwards from one instance to the next. A process with no
    copy of its own reads the host (which is newer than anything stored); a copy without a
    ``read_at`` was written by a route that just acted on the pull request (a withdrawal) and
    stands."""
    local = ctx.pulls.get(number)
    if local is None or local.read_at is None:
        return local
    mine = _read_time(local)
    stored = _stored_pull(ctx, number)
    theirs = _read_time(stored) if stored is not None else None
    if stored is None or theirs is None or (mine is not None and theirs <= mine):
        return local
    ctx.pulls[number] = stored
    return stored


def forget_pull(ctx: Context, number: int) -> None:
    """Drop what this process and the shared store know of the pull request, so the next read
    on any instance asks the host (its head moved, or it is about to)."""
    ctx.pulls.pop(number, None)
    try:
        ctx.store.drop_ephemeral(f"{PULL_SNAPSHOT_KEY}{number}")
    except Exception as exc:  # any store failure: the window still bounds the old copy
        log.warning("pull request #%d: shared snapshot not dropped: %s", number, type(exc).__name__)


def _unknown(ctx: Context, number: int) -> str:
    return f"the host has no pull request #{number} on {ctx.settings.graph_repo}"


# --- the host budget (F07-T47) --------------------------------------------------------------------


def budget_hold(ctx: Context) -> str | None:
    """Why a read must not spend the host now, or ``None``: the budget the host last reported
    is at or below the reserve kept for writes and has not refilled."""
    budget = ctx.githost.budget()
    if budget is None:
        return None
    now = ctx.clock.now().timestamp()
    if hostbudget.held(budget, now, ctx.settings.host_budget_reserve):
        return budget_message(ctx, budget)
    return None


#: F07-T68: the most entries a per-commit answer table keeps before it starts again; the tables
#: are caches, so forgetting costs one host read, and an unbounded one is a leak a poller grows.
MAX_REMEMBERED = 4096


def forget_old(table: dict[str, float], window_s: int) -> None:
    """Drop the entries of a ``key -> monotonic`` table older than ``window_s`` once it is large,
    so a table of recent host reads cannot grow without bound (F07-T68)."""
    if len(table) < MAX_REMEMBERED:
        return
    cutoff = time.monotonic() - window_s
    for key, at in list(table.items()):
        if at < cutoff:
            del table[key]
    if len(table) >= MAX_REMEMBERED:
        table.clear()


def budget_message(ctx: Context, budget: HostBudget) -> str:
    return hostbudget.read_message(
        budget, ctx.clock.now().timestamp(), ctx.settings.host_budget_reserve
    )


def retry_after(ctx: Context) -> dict[str, str]:
    """``Retry-After`` for a read served stale because of the budget: the seconds to its reset.
    Empty when the budget is not what held the read."""
    budget = ctx.githost.budget()
    now = ctx.clock.now().timestamp()
    if budget is None or not hostbudget.held(budget, now, ctx.settings.host_budget_reserve):
        return {}
    return {"Retry-After": str(hostbudget.retry_after_s(budget, now))}


def pull_block(
    state: PullRequestState, *, read_at: str | None, stale: bool, age_s: int | None = None
) -> dict[str, Any]:
    """A pull request's state as a route serves it: the host's words plus when they were read
    and whether they are the last the host would give (F07-T47) — a stale block is never
    mistaken for a live one, and ``waiting_on`` is what was true at ``read_at``. mcpfix:
    ``age_s``, the seconds since ``read_at`` when the route served it."""
    return {**state.as_dict(), "read_at": read_at, "stale": stale, "age_s": age_s}


def cached_block(
    ctx: Context, number: int, state: PullRequestState | None, error: str | None
) -> dict[str, Any] | None:
    """The block for ``state`` as ``live_state`` answered it: ``read_at`` from the cache entry
    it came from, stale when the answer was not fresh from the host."""
    if state is None:
        return None
    cached = ctx.pulls.get(number)
    read_at = cached.read_at if cached is not None and cached.state is state else None
    read = _read_time(cached) if cached is not None and read_at is not None else None
    age = max(0, int((ctx.clock.now() - read).total_seconds())) if read is not None else None
    # mcpfix: stale is also a snapshot older than the window, whatever served it; the error, when
    # there is one, still says why the host was not asked (pull_request_error)
    old = age is not None and age > ctx.settings.pull_max_stale_s
    return pull_block(state, read_at=read_at, stale=error is not None or old, age_s=age)


# --- the attestation ------------------------------------------------------------------------------


def attestation_path(number: int) -> str:
    return f"attestations/{number:0{ATTESTATION_WIDTH}d}.json"


def optional_committed(ctx: Context, path: str) -> bytes | None:
    """``frontier.committed`` for a file that may not exist yet: ``None`` on the host's 404
    instead of a 503, because an attestation that has not been written is an answer, not an
    outage. Same cache, same window, same freshness generation (F05-T10)."""
    frontier.generation(ctx)
    cached = ctx.files.setdefault(path, CachedFile(path))
    now = time.monotonic()
    head = ctx.head  # the commit this read is of, whatever another thread learns meanwhile
    if cached.body is not None and frontier.fresh(ctx, cached, now):
        return cached.body
    try:
        got = ctx.githost.fetch_raw(  # F05-T30: at main's sha, as frontier.committed reads
            ctx.settings.graph_repo, head or ctx.settings.graph_branch, path, etag=cached.etag
        )
    except GitHostError as exc:
        log.warning("%s: %s", path, exc)
        got = None
    if got is not None and got.status == 200 and got.body is not None:
        cached.body, cached.etag, cached.fetched_at = got.body, got.etag, now
        cached.ref = head
        return got.body
    if got is not None and got.status == 304 and cached.body is not None:
        cached.fetched_at, cached.ref = now, head
        return cached.body
    if got is not None and got.status == 404:
        ctx.files.pop(path, None)
        return None
    if cached.body is not None:
        return cached.body  # the last good copy (C7)
    ctx.files.pop(path, None)
    raise ApiError(503, "graph-unreachable", f"cannot read {path} from the graph")


def attestation_doc(raw: bytes, path: str) -> dict[str, Any]:
    try:
        doc = json.loads(raw)
    except ValueError as exc:
        raise ApiError(502, "attestation-unparseable", f"{path} is not JSON") from exc
    if not isinstance(doc, dict):
        raise ApiError(502, "attestation-unparseable", f"{path} is not one object")
    return doc


# --- the merge queue (F05-T18) --------------------------------------------------------------------

#: The branches the service opens pull requests from, and the curator's ``intake/`` branches of
#: the bulk load (F14-T22), which are the ones the merge actor takes (``SERVICE_PREFIXES`` in the
#: graph's ``merge.yml``; held equal by ``gate/tests/test_finding_queue_order_is_the_actors.py``).
SERVICE_PREFIXES: tuple[str, ...] = ("propose/", "append/", "submit/", "intake/")
QUEUE_BASE = "main"
#: How the position is to be read, said in the answer because the position alone overstates it.
QUEUE_ORDER = (
    "pull-request number, oldest first, over the open pull requests the merge actor takes "
    "(non-draft, on a branch the service opened, against main), counted in the pull request's "
    "own lane: the merge actor runs one lane per target in parallel (F07-T56), and each target's "
    "lane in two halves that do not wait for each other (F07-T81): words and reports (an append/ "
    "pull request whose every file is one no building verdict reads: postmortems, glosses, "
    "explainers and their signatures, literature records, approach records) and everything else "
    "on the target (proofs, partials, proposals, witnesses, and appends such as an annex, which a "
    "skeleton cites, a shelving or a review record). So only the pull requests on the same "
    "target in the same half, and any whose target the service does not know (the actor holds "
    "every lane for one it cannot place), are ahead of it. Within a lane the actor merges the "
    "first one whose gate is green and passes over a red, conflicting or "
    "behind-and-still-running one, so a position is an upper bound on the merges ahead, not a "
    "count of them; consecutive green appends may merge as one batch. Left out of ahead, "
    "position and of (F07-T80), though the actor still lists them: a witness whose slot main "
    "already fills, and one whose gate failed and that has been idle longer than the service's "
    "window (OPN_API_QUEUE_IDLE_RED_DAYS); and one the service has already seen merge or close "
    "while the listing, read once a window, still carries it (F07-T86)"
)
QUEUE_NOTE = (
    "each entry's queue.waiting_on is what the service last read for that pull request, with "
    "when; null means not read (GET /submissions/<id> reads it), never that it waits on nothing. "
    "queue.order is the actor's order across every lane; each entry's position counts its own "
    "lane: its target's (the record's target_id) and, within it, its half (words and reports, "
    "by the record's kind, on an append/ branch; or everything else), or every lane for one the "
    "service cannot place"
)
#: The lane of a pull request the service cannot place in one target: every lane, as the merge
#: actor's ``EVERY_LANE`` (the graph's ``merge.yml``, F07-T56).
EVERY_LANE = "*"
#: F07-T83: the two halves of a target's lane in the merge actor (F07-T81/T82, the graph's
#: ``merge.yml``): words and reports, an ``append/`` pull request whose every path has an inert
#: role (``inert_role``: one no building verdict reads), and everything else on the target, the
#: building pull requests and every other append. Neither half holds the other back.
APPEND_PREFIX = "append/"  # ``submissions.APPEND_BRANCH_PREFIX``, asserted equal in the tests
SUB_WORDS = "words"
SUB_BUILD = "build"
#: F07-T83: the record kinds whose route writes only files ``merge.yml``'s ``inert_role`` calls
#: inert (F07-T81), on a node: a postmortem (``attempts/<name>.yaml``), a gloss or explainer
#: (``gloss/``, ``explainer/``) and a steward's signature of one (``approval``, under the same
#: directories), a literature record and its confirmation (``literature/``). A gloss or explainer
#: with no node (a target's or a definition module's) is outside every node, which ``inert_role``
#: does not take. Every other kind is building: an annex (a skeleton's step 2 reads the annex it
#: cites), a shelving, review records, steward and panel records, a display name, a defect claim,
#: a revision request, a gloss withdrawal (``withdrawals/``), and any kind not named here.
WORDS_KINDS_ON_NODE: frozenset[str] = frozenset(
    {"postmortem", "gloss", "explainer", "approval", "literature", "literature-confirmation"}
)
#: ... and on a target: an approach record (``approaches/<name>.yaml``).
WORDS_KINDS_ON_TARGET: frozenset[str] = frozenset({"approach-record"})


def is_words_kind(kind: str, node_id: str | None) -> bool:
    """F07-T83, T84: whether a record of ``kind`` (on ``node_id``, or on the target when
    ``None``) is words and reports in the actor's sense (``WORDS_KINDS_ON_NODE``). Keyed on the
    record's kind, which decided its route and so its files, rather than on the paths."""
    if node_id is None:
        return kind in WORDS_KINDS_ON_TARGET
    return kind in WORDS_KINDS_ON_NODE


def sub_lane(record: Submission | None, entry: OpenPullRequest | None) -> str:
    """F07-T83, T84: the half of its target's lane a pull request is in. Words only for a record
    whose kind is words (``is_words_kind``) and, where the open listing carries the pull request,
    whose branch the host says is ``append/`` (the actor's other half of the rule); building for
    anything else, a pull request with no record included (it is unplaced anyway)."""
    if record is None or not is_words_kind(record.kind, record.node_id):
        return SUB_BUILD
    if entry is not None and entry.head_ref and not entry.head_ref.startswith(APPEND_PREFIX):
        return SUB_BUILD
    return SUB_WORDS


#: The most pull requests an answer names as ahead; ``position`` says how many there are.
MAX_AHEAD = 50
#: F07-T70: the most finished submissions ``GET /submissions/mine`` names, newest first.
MAX_RECENT_MINE = 20


def queue_order(listed: Listing) -> list[int]:
    """The merge actor's queue over the host's open listing: its own ``candidates``, in its
    order. Nothing here asks the host anything; whether a pull request is green is the actor's
    to read, one pull request at a time, and is not known here for the queue as a whole."""
    return sorted(
        entry.number
        for entry in listed.values()
        if not entry.draft
        and entry.same_repo
        and entry.base_ref == QUEUE_BASE
        and entry.head_ref.startswith(SERVICE_PREFIXES)
    )


def last_read(ctx: Context, number: int) -> tuple[str | None, str | None]:
    """``waiting_on`` for a pull request as the service last read it, and when: from the cache
    of per-id reads, whatever its age, and never a read of its own. ``(None, None)`` when
    nobody has asked about it since the process started."""
    cached = ctx.pulls.get(number)
    if cached is None or cached.state is None:
        return None, None
    return cached.state.waiting_on, cached.read_at


#: F07-T83: a pull request's place in the merge actor's lanes: its target and its half of it
#: (``SUB_APPEND`` or ``SUB_BUILD``); ``UNPLACED`` for one the service cannot place in one target.
Lane = tuple[str, str]
UNPLACED: Lane = (EVERY_LANE, EVERY_LANE)


def lane_queue(order: list[int], lanes: dict[int, Lane], number: int) -> list[int]:
    """F07-T69, T83: the part of the actor's ``order`` that shares ``number``'s lane — the pull
    requests on its target in the same half (words and reports, or the rest), and every one the
    service cannot place, which the actor lets hold every lane. A pull request that cannot itself
    be placed waits for the whole queue, as the actor's does (``merge.yml``: "waits until it is
    first")."""
    lane = lanes.get(number, UNPLACED)
    if lane == UNPLACED:
        return list(order)
    return [n for n in order if lanes.get(n, UNPLACED) in (lane, UNPLACED)]


def place(
    ctx: Context, listed: Listing, records: dict[int, Submission], order: list[int]
) -> tuple[dict[int, Lane], set[int]]:
    """F07-T83, T86: each pull request of ``order`` in its lane, and the ones that have finished.

    The lane is the record's target and its half (``sub_lane``: the record's kind, checked
    against the listing's branch). A pull request with no open record is looked up once in the
    store: a record there that is closed means a per-id read has already seen it merge or
    close while the listing, read up to a window ago, still carries it, so it is ahead of
    nobody (B17 b: counted in every lane until the next listing, it moved positions 8, 9, 8).
    One with no record at all is one the service cannot place, ``UNPLACED``."""
    lanes: dict[int, Lane] = {}
    finished: set[int] = set()
    for number in order:
        record = records.get(number)
        if record is None:
            record = ctx.store.get_submission_by_pr(number)
            if record is not None and record.closed is not None:
                finished.add(number)
                continue
        if record is None:
            lanes[number] = UNPLACED
        else:
            lanes[number] = (record.target_id, sub_lane(record, listed.get(number)))
    return lanes, finished


#: F07-T80: the ``waiting_on`` of a pull request whose own submission the gate refused.
GATE_FAILED = "gate-failed"


def slot_filled(ctx: Context, record: Submission | None) -> bool:
    """F07-T80 (a): ``record`` is a witness the service opened for a node whose slot ``main``
    already fills (``graph.witness_is_stub``'s reading: a file with no ``sorry`` token), so the
    pull request has nothing left to add. Read through the committed-file cache at main's head
    (``optional_committed``), no API call; a file that cannot be read changes nothing (C7)."""
    if record is None or record.kind != "witness" or record.node_id is None:
        return False
    path = f"targets/{record.target_id}/nodes/{record.node_id}/Witness.lean"
    try:
        raw = optional_committed(ctx, path)
    except ApiError:
        return False
    return raw is not None and not layout.mentions_sorry(raw.decode("utf-8", "replace"))


#: F07-T92: how many idle pull requests one answer asks the host about. A state read is four
#: host calls and about 2.3 s live, and the function is stopped at 29 s: one round on the pool
#: (``reconcile_concurrency``), whatever the queue's length.
IDLE_READS_PER_ANSWER = 8
#: F07-T92: how long an idle pull request read as not red is taken to be so. Its gate can be run
#: again without the pull request moving, so the word is not kept for ever; a push, a review or a
#: comment moves ``updated_at``, and then it is not idle at all.
IDLE_NOT_RED_S = 3600


def idle(ctx: Context, entry: OpenPullRequest | None) -> bool:
    """F07-T80 (b), the free half: the listing says the pull request has not been updated for
    longer than ``queue_idle_red_days``."""
    if entry is None or not entry.updated_at:
        return False
    try:
        updated = clockmod.parse(entry.updated_at)
    except ValueError:
        return False
    return ctx.clock.now() - updated > timedelta(days=ctx.settings.queue_idle_red_days)


def idle_reds(ctx: Context, entries: list[OpenPullRequest]) -> set[int]:
    """F07-T80 (b): which of these idle pull requests have a gate that failed at the head the
    listing names. The gate's word costs a state read, cached as every state is
    (``live_state``), and the word is remembered: a red head for the process's life
    (``idle_red_heads``), one that is not red for ``IDLE_NOT_RED_S`` as the listing gave it
    (``idle_not_red``), so an abandoned pull request costs one read per process and a waiting
    one a read an hour, not one per window.

    F07-T92: an answer asks about at most ``IDLE_READS_PER_ANSWER`` it has no word on, together
    on the pool the unlisted records are read on (F07-T39), so its time does not grow with the
    queue. One not asked about, one the host cannot describe and one whose head moved stay in
    the queue: the position stays an upper bound (C7), and a later answer asks."""
    now = time.monotonic()
    red: set[int] = set()
    unknown: list[OpenPullRequest] = []
    for entry in entries:
        seen = ctx.idle_not_red.get((entry.number, entry.head_sha, entry.updated_at or ""))
        if (entry.number, entry.head_sha) in ctx.idle_red_heads:
            red.add(entry.number)
        elif seen is None or now - seen >= IDLE_NOT_RED_S:
            unknown.append(entry)
    ask = unknown[:IDLE_READS_PER_ANSWER]
    width = min(ctx.settings.reconcile_concurrency, len(ask))
    if width > 1:
        with ThreadPoolExecutor(width, thread_name_prefix="idle") as pool:
            reads = list(pool.map(lambda e: live_state(ctx, e.number), ask))
    else:
        reads = [live_state(ctx, e.number) for e in ask]
    for entry, (state, _) in zip(ask, reads, strict=True):
        if state is None or state.head_sha != entry.head_sha:
            continue  # no word on the head the listing names
        if state.waiting_on == GATE_FAILED:
            if len(ctx.idle_red_heads) >= MAX_REMEMBERED:
                ctx.idle_red_heads.clear()
            ctx.idle_red_heads.add((entry.number, entry.head_sha))
            red.add(entry.number)
        else:
            if len(ctx.idle_not_red) >= MAX_REMEMBERED:
                ctx.idle_not_red.clear()
            ctx.idle_not_red[(entry.number, entry.head_sha, entry.updated_at or "")] = now
    return red


def passed_over(
    ctx: Context, listed: Listing, records: dict[int, Submission], order: list[int]
) -> set[int]:
    """F07-T80: the pull requests of ``order`` no answer names as ahead of another (the
    owner, 2026-11-19: drop them from ``ahead`` only, close nothing). The merge actor passes over
    both anyway; ``queue_order`` stays the actor's own list."""
    filled = {n for n in order if slot_filled(ctx, records.get(n))}
    waiting = [listed[n] for n in order if n not in filled and idle(ctx, listed.get(n))]
    return filled | idle_reds(ctx, waiting)


def entry_queue(
    ctx: Context,
    number: int,
    order: list[int] | None,
    lanes: dict[int, Lane],
    aside: set[int] | frozenset[int] = frozenset(),
) -> dict[str, Any]:
    """One open submission's place: ``position`` from 1 in its own lane, ``of`` how many share
    that lane (F07-T69; its target's half, F07-T83), and what it was last read to be waiting on.
    ``position`` is null for a pull request the actor does not take, and both are null when the
    host has never been listed."""
    waiting, read_at = last_read(ctx, number)
    queued = [n for n in lane_queue(order or [], lanes, number) if n == number or n not in aside]
    position = queued.index(number) + 1 if order is not None and number in queued else None
    return {
        "position": position,
        "of": len(queued) if order is not None else None,
        "waiting_on": waiting,
        "waiting_on_read_at": read_at,
    }


def queue_block(
    ctx: Context, found: Submission, pull: dict[str, Any] | None
) -> dict[str, Any] | None:
    """``GET /submissions/<id>``'s ``queue``: where an open pull request stands and what is
    ahead of it, from the open listing the service reads once per window for every caller
    (``open_listing``), so it costs this answer no host call of its own. ``None`` once the pull
    request has merged or closed. With no listing at all the position is null and ``stale`` is
    true (C7): a host that cannot be listed is said, never guessed around."""
    if found.closed is not None or (pull is not None and pull.get("state") != "open"):
        return None
    listed, error, read_at = open_listing(ctx)
    if listed is None:
        return {
            "position": None,
            "of": None,
            "ahead": [],
            "order": QUEUE_ORDER,
            "read_at": None,
            "stale": True,
        }
    records = {s.pr_number: s for s in ctx.store.list_open_submissions()}
    number = found.pr_number
    records[number] = found  # its own record, whatever the open index says
    whole = queue_order(listed)
    lanes, finished = place(ctx, listed, records, whole)
    order = lane_queue([n for n in whole if n not in finished], lanes, number)
    aside = passed_over(ctx, listed, records, [n for n in order if n != number])
    order = [n for n in order if n not in aside]
    position = order.index(number) + 1 if number in order else None
    before = order[: position - 1] if position is not None else []
    ahead = []
    for other in before[:MAX_AHEAD]:
        record = records.get(other)
        waiting, waiting_read_at = last_read(ctx, other)
        ahead.append(
            {
                "pr_number": other,
                # the service's record of it, when it opened it and the record is still open
                "id": record.id if record is not None else None,
                "kind": record.kind if record is not None else None,
                "node_id": record.node_id if record is not None else None,
                "target_id": record.target_id if record is not None else None,
                "waiting_on": waiting,
                "waiting_on_read_at": waiting_read_at,
            }
        )
    return {
        "position": position,
        "of": len(order),
        "ahead": ahead,
        "order": QUEUE_ORDER,
        "read_at": read_at,
        "stale": error is not None,
    }


def top_state(found: Submission | None, pull: dict[str, Any] | None) -> str | None:
    """One word at the top of the answer (testers 2026-10-01, A12: "there is no plain merged
    state at the top"): ``open``, ``merged`` or ``closed``; null when the host could not say."""
    if pull is None:
        return None
    if pull.get("merged"):
        return "merged"
    return "open" if pull.get("state") == "open" else "closed"


# --- GET /submissions/{id} ------------------------------------------------------------------------


def parse_id(raw: str) -> tuple[str | None, int | None]:
    """A ULID, or a pull-request number with any number of leading zeros."""
    if NUMBER_RE.match(raw):
        digits = raw.lstrip("0")
        if len(digits) > MAX_NUMBER_DIGITS:
            raise unknown(raw)
        return None, int(digits or "0")
    if ULID_RE.match(raw.upper()):
        return raw.upper(), None
    raise ApiError(
        400,
        "submission-id-invalid",
        "a submission id is the ULID POST /submissions answered or the pull-request number",
    )


def unknown(raw: str) -> ApiError:
    return ApiError(
        404,
        "submission-unknown",
        f"{raw} is neither a pull request the service opened nor one the graph has attested",
    )


def final_state(found: Submission) -> dict[str, Any] | None:
    """The state that closed a record, in today's shape. A record closed before F07-T42 kept runs
    without ``jobs`` (the host added the key only where it read the jobs), so a merged submission
    read back in a different shape from an open one; every run carries the key now, ``[]`` where
    nothing was read, old records included."""
    state = found.final_state
    runs = (state or {}).get("runs")
    if state is None or not isinstance(runs, list):
        return state
    # mcpfix (verifier VB, N4): the closing read is the host's last word, so it has no age
    state = {**state, "age_s": None} if "age_s" in state else state
    return {
        **state,
        "runs": [
            {**run, "jobs": list(run.get("jobs") or [])} if isinstance(run, dict) else run
            for run in runs
        ],
        # F07-T47: a record closed before the block carried them was read when it was closed
        "read_at": state.get("read_at", found.closed),
        "stale": bool(state.get("stale", False)),
    }


def reconcile(
    ctx: Context,
    found: Submission,
    first: tuple[PullRequestState | None, str | None] | None = None,
) -> tuple[Submission, dict[str, Any] | None, str | None]:
    """The record with the host's last word on it, closing it when the pull request has finished.

    Shared by ``GET /submissions/{id}`` and ``GET /submissions.json`` since 2026-09-16. It used
    to live inside ``answer`` alone, so only the submission somebody named was ever reconciled
    and the list kept merged pull requests for ever (#66-#69 sat open for two days). A record
    the host cannot describe is left open with the reason, never silently dropped (C7).

    F07-T39: ``first`` is a live read the caller already made (the snapshot's concurrent
    lookups), and the whole reconciliation holds the pull request's lock, so a losing racer is
    converted once however many readers arrive together.
    """
    with pr_lock(ctx, found.pr_number):
        return _reconcile(ctx, found, first)


def _reconcile(
    ctx: Context,
    found: Submission,
    first: tuple[PullRequestState | None, str | None] | None,
) -> tuple[Submission, dict[str, Any] | None, str | None]:
    if found.closed is not None:
        return found, final_state(found), None
    state, error = first if first is not None else live_state(ctx, found.pr_number)
    from opn_api import racers  # noqa: PLC0415 — racers reads the duplicate rule, which reads this

    if state is not None and error is None and racers.convert(ctx, found, state):
        # F07-T36: a losing racer was moved to its alternate path; read the new state
        state, error = live_state(ctx, found.pr_number)
    block = cached_block(ctx, found.pr_number, state, error)
    if state is not None and error is None and state.finished and block is not None:
        block = {**block, "age_s": None}  # the host's last word: no age (verifier VB, N4)
        closed = ctx.store.close_submission(
            found.id, closed=closed_time(ctx, state), final_state=block
        )
        found = closed or found
        if state.merged:
            note_merged(ctx, found.pr_number)
    return found, block, error


# --- what merged a moment ago (mcpfix, testers 2026-11-25) ----------------------------------------

#: How long a merge is remembered as recent: past the products' p90 of about 36 minutes with room
#: for a slow render; a merge the products already carry is set aside by whoever reads it.
RECENT_MERGE_S = 6 * 3600


def note_merged(ctx: Context, number: int) -> None:
    """Remember that a record's pull request merged, for the routes that say what is merged and
    not yet rendered. Advisory: a store failure is logged (C7)."""
    try:
        ctx.store.note_merged(number, ctx.clock.now() + timedelta(seconds=RECENT_MERGE_S))
    except Exception as exc:  # any store failure: the record itself is closed regardless
        log.warning("pull request #%d: merge not remembered: %s", number, type(exc).__name__)


def recent_merges(ctx: Context) -> list[Submission]:
    """The service's records whose pull requests merged within ``RECENT_MERGE_S``, oldest first;
    nothing when the store cannot say (C7). ``closed`` is when the host says each merged."""
    try:
        numbers = ctx.store.recently_merged(ctx.clock.now())
    except Exception as exc:  # any store failure: nothing is known to be pending
        log.warning("recent merges not read: %s", type(exc).__name__)
        return []
    out: list[Submission] = []
    for number in numbers:
        try:
            found = ctx.store.get_submission_by_pr(number)
        except Exception as exc:  # any store failure: that record is not known
            log.warning("pull request #%d: record not read: %s", number, type(exc).__name__)
            continue
        if (
            found is not None
            and found.closed is not None
            and (found.final_state or {}).get("merged")
        ):
            out.append(found)
    return out


def closed_time(ctx: Context, state: PullRequestState) -> str:
    """F05-T18: when the host says the pull request merged or closed, in the record's own
    timestamp shape; the time of this read only when the host gave none, or one that is not that
    shape. ``closed`` had been the moment somebody first asked (#360 merged at 18:19:10Z and read
    ``closed: 19:50:21Z``), and every merge time an agent took from this route was late. The
    block's ``read_at`` still says when it was read."""
    for stamp in (state.merged_at, state.closed_at):
        if stamp:
            try:
                return clockmod.render(clockmod.parse(stamp))
            except ValueError:
                log.warning("pull request #%d: unreadable close time %r", state.number, stamp)
    return clockmod.render(ctx.clock.now())


# --- why the gate said no (F07-T26) --------------------------------------------------------------

GATE_ARTIFACT_PREFIX = "gate-"  # the graph's gate.yml: gate-<pr>-<attempt>
RUN_ID_RE = re.compile(r"/actions/runs/(\d+)")
MAX_VERDICT_BYTES = 256 * 1024


def _verdict_document(zipped: bytes) -> dict[str, Any] | None:
    """The one JSON document in the artifact that carries a verdict: ``admission.json`` for a
    proposal, the verdict for a proof. Anything unreadable is no verdict, never an error (C7)."""
    import io  # noqa: PLC0415
    import zipfile  # noqa: PLC0415

    try:
        with zipfile.ZipFile(io.BytesIO(zipped)) as archive:
            for name in sorted(archive.namelist()):
                info = archive.getinfo(name)
                if not name.endswith(".json") or info.file_size > MAX_VERDICT_BYTES:
                    continue
                doc = json.loads(archive.read(name))
                if isinstance(doc, dict) and "verdict" in doc and "diagnostic" in doc:
                    return doc
    except (zipfile.BadZipFile, ValueError, KeyError) as exc:
        log.warning("gate artifact unreadable: %s", exc)
    return None


def gate_verdict(ctx: Context, number: int, pull: dict[str, Any] | None) -> dict[str, Any] | None:
    """Why the gate refused an open pull request, in the gate's own words, or ``None``. The
    service said ``waiting_on: gate-failed`` and nothing else, and the reason sat in a run log an
    HTTP or MCP contributor cannot read. The gate run keeps its verdict as an artifact; it is read
    once per head commit. The diagnostic is the gate's, quoted as data: it can carry a fragment of
    the contributor's own Lean (a hazard's location), and nothing here interprets it (D-28)."""
    if pull is None or pull.get("waiting_on") != "gate-failed":
        return None
    sha = str(pull.get("head_sha") or "")
    if sha in ctx.verdicts:
        return ctx.verdicts[sha]
    out: dict[str, Any] | None = None
    gate = next((r for r in pull.get("runs") or [] if r.get("name") == GATE_WORKFLOW), None)
    found = RUN_ID_RE.search(str((gate or {}).get("url") or ""))
    if found is not None:
        # F07-T68: an anonymous read, so held at the reserve like the live state beside it, and
        # a failed read is not repeated for ``verdict_retry_s``: every poll of a refused pull
        # request asked again, each ask one or two API calls.
        failed_at = ctx.verdict_failures.get(sha)
        if failed_at is not None and time.monotonic() - failed_at < ctx.settings.verdict_retry_s:
            return None
        if budget_hold(ctx) is not None:
            return None  # not cached: the budget refills
        try:
            zipped = ctx.githost.latest_artifact(
                ctx.settings.graph_repo, int(found.group(1)), f"{GATE_ARTIFACT_PREFIX}{number}-"
            )
        except GitHostError as exc:
            log.warning("pull request #%d: the gate's artifact could not be read: %s", number, exc)
            if sha:
                forget_old(ctx.verdict_failures, ctx.settings.verdict_retry_s)
                ctx.verdict_failures[sha] = time.monotonic()
            return None  # cached as a failure only: a read after the window may reach the host
        ctx.verdict_failures.pop(sha, None)
        doc = _verdict_document(zipped) if zipped is not None else None
        if doc is not None:
            out = {
                "verdict": doc.get("verdict"),
                "first_failing": doc.get("first_failing_step") or doc.get("first_failing_check"),
                "diagnostic": doc.get("diagnostic"),
            }
    if sha:
        ctx.verdicts[sha] = out
    return out


CLASSIFY_ARTIFACT_PREFIX = "classify-"  # the graph's gate.yml (F22-T24): classify-<pr>-<attempt>
#: The cache key of a head commit's report beside its verdict, in the same per-app table.
REPORT_KEY = "report:"


def _classification_document(zipped: bytes) -> dict[str, Any] | None:
    """``classification.json`` from the artifact; anything unreadable is none, never an error."""
    import io  # noqa: PLC0415
    import zipfile  # noqa: PLC0415

    try:
        with zipfile.ZipFile(io.BytesIO(zipped)) as archive:
            info = archive.getinfo("classification.json")
            if info.file_size > MAX_VERDICT_BYTES:
                return None
            doc = json.loads(archive.read("classification.json"))
            return doc if isinstance(doc, dict) else None
    except (zipfile.BadZipFile, ValueError, KeyError) as exc:
        log.warning("classification artifact unreadable: %s", exc)
    return None


def _finished_gate_run(pull: dict[str, Any] | None) -> int | None:
    """The id of the pull request's finished gate run, or ``None`` while none has finished."""
    gate = next((r for r in (pull or {}).get("runs") or [] if r.get("name") == GATE_WORKFLOW), None)
    found = RUN_ID_RE.search(str((gate or {}).get("url") or ""))
    if gate is None or gate.get("status") != "completed" or found is None:
        return None
    return int(found.group(1))


def _read_report(ctx: Context, number: int, run_id: int, key: str) -> dict[str, Any] | None:
    """The classification artifact of ``run_id`` as a report. A failed read is remembered under
    ``key`` for the retry window and raised, so the caller caches nothing for it."""
    try:
        zipped = ctx.githost.latest_artifact(
            ctx.settings.graph_repo, run_id, f"{CLASSIFY_ARTIFACT_PREFIX}{number}-"
        )
    except GitHostError as exc:
        log.warning("pull request #%d: the classification could not be read: %s", number, exc)
        forget_old(ctx.verdict_failures, ctx.settings.verdict_retry_s)
        ctx.verdict_failures[key] = time.monotonic()
        raise
    ctx.verdict_failures.pop(key, None)
    doc = _classification_document(zipped) if zipped is not None else None
    if doc is None:
        return None
    ok = doc.get("ok")
    return {
        "ok": ok if isinstance(ok, bool) else None,
        "warnings": [w for w in doc.get("warnings") or [] if isinstance(w, dict)],
        "problems": [p for p in doc.get("problems") or [] if isinstance(p, dict)],
    }


def gate_report(ctx: Context, number: int, pull: dict[str, Any] | None) -> dict[str, Any] | None:
    """F22-T24: the gate's classification of the head, read once per head commit from the gate
    run's ``classify-<pr>-`` artifact, for any pull request whose gate run has finished: a green
    words pull request's warnings were in the run log only. Quoted as data (D-28), and held to the
    same budget and retry window as ``gate_verdict``."""
    run_id = _finished_gate_run(pull)
    sha = str((pull or {}).get("head_sha") or "")
    key = REPORT_KEY + sha
    if run_id is None or not sha:
        return None
    if key in ctx.verdicts:
        return ctx.verdicts[key]
    failed_at = ctx.verdict_failures.get(key)
    recent = failed_at is not None and time.monotonic() - failed_at < ctx.settings.verdict_retry_s
    if recent or budget_hold(ctx) is not None:
        return None  # not cached: the window passes and the budget refills
    try:
        out = _read_report(ctx, number, run_id, key)
    except GitHostError:
        return None
    ctx.verdicts[key] = out
    return out


def waiting_on_products(
    ctx: Context, found: Submission, pull: dict[str, Any] | None
) -> dict[str, Any] | None:
    """F05-T13: a merged proposal whose node the products do not carry yet is waiting on the
    post-merge job, and says so, instead of reading as finished while every call on the node
    answers ``products-pending``. F05-T15: so is a merged annex the products' commit lacks, and a
    merged witness whose node still reads ``witness-missing``, the two other things precheck
    answers ``products-pending`` for. F06-T20 (bug B8): so is a merged partial while a node its
    record expects (``Submission.expected_nodes``, the holes it makes) is not in the products,
    since every call on that hole answers ``products-pending`` until it is. A merged postmortem
    or approach record waits on nothing. A graph that cannot be read changes nothing (C7)."""
    from opn_api.store import proposes  # noqa: PLC0415

    if pull is None or not pull.get("merged"):
        return pull
    if proposes(found):
        waits = _node_unrendered
    elif found.kind == "annex" and found.node_id is not None:
        waits = _annex_unrendered
    elif found.kind == "witness" and found.node_id is not None:
        waits = _witness_unrendered
    elif found.expected_nodes:
        waits = _holes_unrendered
    elif found.kind == "shelving":
        waits = _merge_unrendered  # F31-T16: the drawing changes only when the products do
    else:
        return pull
    try:
        waiting = waits(ctx, found, pull)
    except (ApiError, GitHostError, ValueError, KeyError) as exc:
        log.warning("pull request #%d: products not compared: %s", found.pr_number, exc)
        return pull
    return {**pull, "waiting_on": WAITING_ON_PRODUCTS} if waiting else pull


def merge_rendered(ctx: Context, found: Submission, merge: str) -> bool | None:
    """mcpfix: whether the target's products carry the merge ``merge``: it is the commit the
    target's ``graph.json`` was rendered from, or an ancestor of it. ``None`` when that cannot
    be said (the graph unread, the host unable to compare, its budget held at the reserve), which
    the callers read as "nothing known to lag" (C7). Kept per pair: commits never change."""
    from opn_api import precheck  # noqa: PLC0415 — precheck imports this module

    try:
        rendered = precheck.rendered_from(ctx, found.target_id)
    except (ApiError, ValueError, KeyError) as exc:
        log.warning("%s: products commit unknown: %s", found.target_id, exc)
        return None
    if merge == rendered:
        return True
    key = (merge, rendered)
    if key in ctx.render_ancestry:
        return ctx.render_ancestry[key]
    if budget_hold(ctx) is not None:
        return None
    try:
        answer = ctx.githost.is_ancestor(ctx.settings.graph_repo, merge, rendered)
    except GitHostError as exc:
        log.warning("pull request #%d: render not compared: %s", found.pr_number, exc)
        return None
    if len(ctx.render_ancestry) >= MAX_REMEMBERED:
        ctx.render_ancestry.clear()
    ctx.render_ancestry[key] = answer
    return answer


def awaits_render(ctx: Context, found: Submission) -> bool:
    """mcpfix (testers 2026-11-25): a merged record whose work the products do not show yet:
    what ``waiting_on_products`` says of its kind (a proposal's node, an annex, a witness, a
    partial's holes), or, for any kind, a merge commit the target's products were not rendered
    from. A record not merged, or one the products' commit cannot be compared with, awaits
    nothing (C7)."""
    pull = final_state(found)
    if not (pull or {}).get("merged"):
        return False
    if (waiting_on_products(ctx, found, pull) or {}).get("waiting_on") == WAITING_ON_PRODUCTS:
        return True
    merge = (pull or {}).get("merge_commit_sha")
    if not isinstance(merge, str) or not merge:
        return False
    rendered = merge_rendered(ctx, found, merge)
    if rendered:
        # the products carry it: nothing will ask about this merge again, so the index of recent
        # merges stays as short as the render lag, not the whole window (C7: advisory)
        try:
            ctx.store.forget_merged(found.pr_number)
        except Exception as exc:  # any store failure: the window still bounds the entry
            log.warning("pull request #%d: not forgotten: %s", found.pr_number, type(exc).__name__)
    return rendered is False


def _merge_unrendered(ctx: Context, found: Submission, pull: dict[str, Any]) -> bool:
    """F31-T16: the target's products were rendered from a commit that does not carry this
    merge. A merge that cannot be compared is not said to wait (C7)."""
    merge = pull.get("merge_commit_sha")
    return isinstance(merge, str) and bool(merge) and merge_rendered(ctx, found, merge) is False


def _node_unrendered(ctx: Context, found: Submission, pull: dict[str, Any]) -> bool:
    from opn_api import precheck  # noqa: PLC0415 — precheck imports this module

    return not any(
        node.get("node_id") == found.node_id
        for nodes in precheck.graph_doc(ctx).values()
        for node in nodes
    )


def _holes_unrendered(ctx: Context, found: Submission, pull: dict[str, Any]) -> bool:
    """F06-T20: a node the partial's holes are expected to become is not in the products yet."""
    from opn_api import precheck  # noqa: PLC0415 — precheck imports this module

    rendered = {node.get("node_id") for nodes in precheck.graph_doc(ctx).values() for node in nodes}
    return any(node_id not in rendered for node_id in found.expected_nodes)


def _annex_unrendered(ctx: Context, found: Submission, pull: dict[str, Any]) -> bool:
    """The merge commit carries an annex on the node that the commit the target's products were
    rendered from does not: the commit ``precheck.check_cited_annex`` pins a skeleton to. The
    record does not keep the annex's hash, so the node's two ``annex/`` listings are compared;
    both are at immutable commits."""
    from opn_api import precheck  # noqa: PLC0415 — precheck imports this module

    merge = pull.get("merge_commit_sha")
    if not merge:
        return False
    rendered = precheck.rendered_from(ctx, found.target_id)
    directory = f"targets/{found.target_id}/nodes/{found.node_id}/annex"
    # F07-T68: both listings are at immutable commits, so the answer is kept for that pair; and
    # an anonymous read, so held at the reserve (the caller then changes nothing, C7).
    key = (str(merge), rendered, directory)
    known = ctx.annex_unrendered.get(key)
    if known is not None:
        return known
    hold = budget_hold(ctx)
    if hold is not None:
        raise GitHostError(hold)
    repo = ctx.settings.graph_repo
    merged = ctx.githost.list_dir(repo, str(merge), directory) or []
    shown = ctx.githost.list_dir(repo, rendered, directory) or []
    answer = bool(set(merged) - set(shown))
    if len(ctx.annex_unrendered) >= MAX_REMEMBERED:
        ctx.annex_unrendered.clear()
    ctx.annex_unrendered[key] = answer
    return answer


def _witness_unrendered(ctx: Context, found: Submission, pull: dict[str, Any]) -> bool:
    """The node still reads ``witness-missing`` and ``main`` has the filled slot, the test
    precheck refuses on (``precheck.witness_awaits_render``)."""
    from opn_api import precheck  # noqa: PLC0415 — precheck imports this module

    for node in precheck.graph_doc(ctx).get(found.target_id, []):
        if node.get("node_id") == found.node_id:
            facts = precheck.facts_of(found.target_id, node)
            return precheck.witness_awaits_render(ctx, str(found.node_id), facts)
    return False


def answer(ctx: Context, raw: str) -> dict[str, Any]:
    submission_id, number = parse_id(raw)
    found = (
        ctx.store.get_submission(submission_id)
        if submission_id is not None
        else ctx.store.get_submission_by_pr(number or 0)
    )
    if found is None:
        return hand_opened(ctx, raw, number)

    # F05-T18: the two facts a cached state is held against, each read at most once per window
    # for every caller: where main is, and which pull requests the host still lists as open.
    if found.closed is None:
        frontier.pin_head(ctx)
        open_listing(ctx)
    found, pull, error = reconcile(ctx, found)
    pull = waiting_on_products(ctx, found, pull)

    path: str | None = None
    attestation: dict[str, Any] | None = None
    if found.kind not in ATTESTING_KINDS:
        note: str | None = NOTE_NO_ATTESTATION
    elif pull is not None and not pull["merged"]:
        note = NOTE_NOT_MERGED
    else:
        candidate = attestation_path(found.pr_number)
        raw_doc = optional_committed(ctx, candidate)
        if raw_doc is not None:
            path, attestation, note = candidate, attestation_doc(raw_doc, candidate), None
        else:
            note = NOTE_PENDING if pull is not None else NOTE_UNKNOWN
            if pull is not None and pull.get("merged"):
                # F05-T18: merged and not yet attested is the post-merge job still to commit,
                # which the guide calls ``products``; it read null (A12)
                pull = {**pull, "waiting_on": WAITING_ON_PRODUCTS}
    out = {
        "submission": document(found),
        "state": top_state(found, pull),
        "queue": queue_block(ctx, found, pull),
        "pull_request": pull,
        "pull_request_error": error,
        "gate_verdict": gate_verdict(ctx, found.pr_number, pull),
        "gate_report": gate_report(ctx, found.pr_number, pull),
        "attestation_path": path,
        "attestation": attestation,
        "attestation_note": note,
    }
    from opn_api.store import proposes  # noqa: PLC0415

    if proposes(found):
        out["proposed_statement"], out["proposed_statement_error"] = proposed_statement(
            ctx, found, pull
        )
    out.update(hole_outcomes(ctx, found, attestation))
    return out


# --- F09-T72 (D-12 v3.38): what a partial's holes became -----------------------------------------


def hole_outcomes(
    ctx: Context, found: Submission, attestation: dict[str, Any] | None
) -> dict[str, Any]:
    """A partial's holes as its receipt named them (F06-T15), each with ``became``: the node the
    post-merge job made of it as the products record it — a new child, or for a hole that
    restated a node under another branch, that node, now a lemma of this one (D-12 v3.38).

    Testers 2026-10-09b (C1): the agent read "merged, pass" six times and had to infer from an
    unchanged ``deps`` that its hole had been recognised as another branch's node. The products
    say it: ``graph.json``'s ``decompositions[].holes[].node`` resolves a restating hole to the
    lemma's node (graph/v8). The decomposition is this submission's by the record's own facts —
    the attestation's ``artifact_hash`` against the committed partial file, and the hole names —
    never by a file name's pseudonym. ``became`` is null while the pull request is open
    (restatement is decided at the merge, by step 4 against the tree as it is then), and until
    the products carry the decomposition. Only a partial whose precheck named its holes carries
    the key, as only such a receipt does."""
    from opn_api import submissions  # noqa: PLC0415 — submissions imports this module

    if found.kind != "partial" or found.node_id is None or not found.precheck_job_id:
        return {}
    job = ctx.store.get_job(found.precheck_job_id)
    if job is None:
        return {}
    block = submissions.hole_rows(job.get("result"), str(job.get("graph_commit")))
    if not block:
        return {}
    names = [str(h["name"]) for h in block["holes"]]
    became: dict[str, str | None] = {}
    if attestation is not None:
        try:
            became = _decomposition_nodes(ctx, found, names, attestation)
        except (ApiError, GitHostError, ValueError, KeyError, TypeError) as exc:
            log.warning(
                "pull request #%d: holes not matched to the products: %s", found.pr_number, exc
            )
    block["holes"] = [{**h, "became": became.get(str(h["name"]))} for h in block["holes"]]
    return block


def _decomposition_nodes(
    ctx: Context, found: Submission, names: list[str], attestation: dict[str, Any]
) -> dict[str, str | None]:
    """Hole name to node for the one decomposition of the node whose partial file is the one the
    attestation names and whose holes are these, in this order; empty when the products carry
    none such (graph/v8 ``decompositions``; an older product has no key and matches nothing).

    Testers 2026-10-14 (B1): the match was by ``artifact_hash``, which the gate writes only for a
    ``Proof.lean`` or an alternate, so every partial's attestation carries null and no merged
    partial ever resolved. Step 2's ``partial-submission`` diagnostic names the file, the same
    fact the products' ``decompositions[].partial`` is written from (``graph.merged_partials``)."""
    path = _partial_path(attestation)
    raw = optional_committed(ctx, f"targets/{found.target_id}/graph.json")
    if path is None or raw is None:
        return {}
    doc = json.loads(raw)
    row = next((n for n in doc.get("nodes", []) if n.get("node_id") == found.node_id), None)
    for decomposition in (row or {}).get("decompositions") or []:
        holes = decomposition.get("holes") or []
        if decomposition.get("partial") != path or [h.get("name") for h in holes] != names:
            continue
        return {str(h["name"]): h.get("node") for h in holes}
    return {}


def _partial_path(attestation: dict[str, Any]) -> str | None:
    """The partial file an attestation's step 2 took, from its ``partial-submission`` diagnostic;
    ``None`` for an attestation that is not a partial's."""
    for step in attestation.get("steps") or []:
        d = step.get("diagnostic") if isinstance(step, dict) else None
        if isinstance(d, dict) and d.get("code") == "partial-submission":
            details = d.get("details")
            path = details.get("path") if isinstance(details, dict) else None
            if isinstance(path, str):
                return path
    return None


#: F07-T41: how much of a proposed ``Statement.lean`` an answer carries. A statement is a few
#: hundred bytes; the cap only keeps a pathological branch from swelling every read of it.
PROPOSED_STATEMENT_MAX_BYTES = 16 * 1024


def proposed_statement(
    ctx: Context, found: Submission, pull: dict[str, Any] | None
) -> tuple[dict[str, Any] | None, str | None]:
    """F07-T41: the statement a proposal proposes, read from its branch at the pull request's head
    commit (the record keeps what the pull request was, not what it says), so a contributor can
    see whether another open proposal is the same statement without leaving the network. It
    rides beside the ``submission`` document, never in it: ``GET /submissions.json`` lists those
    documents and must equal them. ``None`` with the reason when the host cannot say (C7)."""
    head = str((pull or {}).get("head_sha") or "")
    if not head:
        return None, "the pull request's head commit is not known, so its branch was not read"
    path = f"targets/{found.target_id}/nodes/{found.node_id}/Statement.lean"
    try:
        got = ctx.githost.fetch_raw(ctx.settings.graph_repo, head, path, etag=None)
    except GitHostError as exc:
        log.warning("pull request #%d: statement not read: %s", found.pr_number, exc)
        return None, f"the proposed statement could not be read from the host: {exc}"
    if got.status != 200 or got.body is None:
        return None, f"{path} at {head[:12]} answered {got.status}"
    raw = got.body
    return {
        "path": path,
        "head_sha": head,
        # a cut through a multi-byte character drops it rather than inventing a replacement
        "text": raw[:PROPOSED_STATEMENT_MAX_BYTES].decode("utf-8", errors="ignore"),
        "truncated": len(raw) > PROPOSED_STATEMENT_MAX_BYTES,
    }, None


def hand_opened(ctx: Context, raw: str, number: int | None) -> dict[str, Any]:
    """No record: a pull request opened by hand is answered once the graph has attested it.
    Without an attestation the id is unknown — the service does not look up pull requests it
    never opened and nothing merged, which would let anyone spend the App's rate budget."""
    if number is None or number <= 0:
        raise unknown(raw)
    path = attestation_path(number)
    raw_doc = optional_committed(ctx, path)
    if raw_doc is None:
        raise unknown(raw)
    state, error = live_state(ctx, number)
    block = cached_block(ctx, number, state, error)
    return {
        "submission": None,
        "state": top_state(None, block),
        "queue": None,  # not a pull request the service opened: the actor does not take it
        "pull_request": block,
        "pull_request_error": error,
        "attestation_path": path,
        "attestation": attestation_doc(raw_doc, path),
        "attestation_note": None,
    }


async def get_submission(ctx: Context, request: Request) -> Response:
    doc = answer(ctx, str(request.path_params["submission_id"]))
    # F31-T16: the site's page follows a record it filed, as it reads the listing (F22-T8)
    return JSONResponse(doc, headers=retry_after(ctx) | site_headers(ctx))


# --- GET /submissions.json ------------------------------------------------------------------------


def open_listing(ctx: Context) -> tuple[Listing | None, str | None, str | None]:
    """The host's open pull requests by number, why that is not fresh (``None`` when it is), and
    when it was read (F07-T47). One listing call per ``pull_listing_max_stale_s``, refreshed by
    one thread at a time; a host that cannot be read, or a budget that must not be spent, leaves
    the last listing standing with the reason (C7)."""
    with ctx.listing_lock:
        return _open_listing(ctx)


def _open_listing(ctx: Context) -> tuple[Listing | None, str | None, str | None]:
    cached = ctx.open_pulls
    now = time.monotonic()
    if cached is not None and now - cached.fetched_at < ctx.settings.pull_listing_max_stale_s:
        return cached.by_number, None, cached.read_at
    last = cached.by_number if cached is not None else None
    last_read = cached.read_at if cached is not None else None
    hold = budget_hold(ctx)
    if hold is not None:
        return last, hold, last_read
    try:
        listed = ctx.githost.list_open_pull_requests(ctx.settings.graph_repo)
    except RateLimitError as exc:
        log.warning("the open pull requests were not listed: %s", exc)
        return last, budget_message(ctx, exc.budget), last_read
    except GitHostError as exc:
        log.warning("the open pull requests were not listed: %s", exc)
        return last, f"the open pull requests could not be listed from the host: {exc}", last_read
    read_at = clockmod.render(ctx.clock.now())
    ctx.open_pulls = CachedListing({p.number: p for p in listed}, now, read_at)
    return ctx.open_pulls.by_number, None, read_at


def listed_state(entry: OpenPullRequest) -> PullRequestState:
    """What the listing says of an open pull request, as a state ``reconcile`` can read: open,
    not merged, its head. Never cached in ``Context.pulls`` and never served — the by-id route
    reads the full state (runs, reviews, mergeability) itself."""
    return PullRequestState(
        number=entry.number,
        url=entry.url,
        state="open",
        merged=False,
        mergeable_state="unknown",
        head_sha=entry.head_sha,
        merge_commit_sha=None,
    )


def snapshot(ctx: Context, filters: dict[str, str] | None = None) -> dict[str, Any]:
    """The open records, each the ``submission`` document its own route carries, and ``host``:
    when the queue was last reconciled against the host and whether that is stale.

    F31-T16: and ``awaiting_render``, the merged records the products do not show yet, which a
    page that filed one follows until it is drawn. ``filters`` (the route's own) narrow that
    list before any of it is compared with the products; ``open`` is narrowed by the route.

    Each is reconciled against the host first, so "open" means the host still calls it open and
    not merely that nobody has asked; a record the host cannot describe stays listed (C7).

    F07-T47: the host's open pull requests are read as one listing per window (F07-T39 had put
    one three-call read per record on a pool; eighteen pollers of this route then spent the
    App's hourly budget). A record the listing carries is open and costs nothing; one it lacks
    has finished, or is unknown, and is read once in full — on the pool, since those reads are
    what remain — and closed with the state that read found. With no listing at all, every
    record stays listed as it is, with the reason in ``host.error``.
    """
    records = ctx.store.list_open_submissions()
    listed, error, read_at = open_listing(ctx)
    still_open: list[Submission] = []
    firsts: dict[int, tuple[PullRequestState | None, str | None]] = {}
    if listed is not None:
        unlisted = [s for s in records if s.pr_number not in listed]
        width = min(ctx.settings.reconcile_concurrency, len(unlisted))
        if width > 1:
            with ThreadPoolExecutor(width, thread_name_prefix="reconcile") as pool:
                reads = list(pool.map(lambda s: live_state(ctx, s.pr_number), unlisted))
        else:
            reads = [live_state(ctx, s.pr_number) for s in unlisted]
        firsts = dict(zip((s.pr_number for s in unlisted), reads, strict=True))
    for submission in records:
        record = submission
        if listed is not None:
            entry = listed.get(submission.pr_number)
            first = firsts[submission.pr_number] if entry is None else (listed_state(entry), None)
            record, _, _ = reconcile(ctx, submission, first)
        if record.closed is None:
            still_open.append(record)
    # F05-T18: each entry's place in the merge actor's order, from the same listing; the list
    # itself is in that order, the pull requests the actor does not take after the ones it does
    order = queue_order(listed) if listed is not None else None
    rank = {number: index for index, number in enumerate(order or [])}
    still_open.sort(key=lambda s: (rank.get(s.pr_number, len(rank)), s.pr_number))
    by_number = {s.pr_number: s for s in still_open}
    lanes: dict[int, Lane] = {}
    aside: set[int] = set()
    if listed is not None and order:
        lanes, aside = place(ctx, listed, by_number, order)
        aside |= passed_over(ctx, listed, by_number, [n for n in order if n not in aside])
    for s in still_open:  # one the actor does not take still names its own lane's count
        lanes.setdefault(s.pr_number, (s.target_id, sub_lane(s, (listed or {}).get(s.pr_number))))
    open_now = [
        {**document(s), "queue": entry_queue(ctx, s.pr_number, order, lanes, aside)}
        for s in still_open
    ]
    return {
        "snapshot_at": clockmod.render(ctx.clock.now()),
        "queue": {"order": order, "description": QUEUE_ORDER, "note": QUEUE_NOTE},
        "open": open_now,
        "awaiting_render": awaiting_render(ctx, filters or {}),
        "host": {"read_at": read_at, "stale": error is not None, "error": error},
    }


def awaiting_render(ctx: Context, filters: dict[str, str]) -> list[dict[str, Any]]:
    """F31-T16: the merged records the products do not show yet (``awaits_render``), each as
    ``open`` gives a record with ``queue`` null, in pull-request order. Read from the service's
    own index of recent merges, so a pull request opened by hand, or one nobody has read since
    it merged, is not known here. The filters are applied first, so a page asking about one
    target's shelvings costs the host a comparison for those alone."""
    out: list[dict[str, Any]] = []
    for found in recent_merges(ctx):
        doc = {**document(found), "queue": None}  # merged: no place in the queue
        if matches(doc, filters) and awaits_render(ctx, found):
            out.append(doc)
    return out


#: F22-T8: the filters ``GET /submissions.json`` takes, equality only; ``kind=words`` is a gloss
#: or an explainer, the words of a subject (F21-R5).
SUBMISSION_FILTERS: tuple[str, ...] = ("target", "node", "kind")
#: mcpfix (testers 2026-11-25, qa-ea): every kind a route records, the one union of the sets the
#: modules keep for their own rules (``duplicates.WORDS_KINDS``/``PROOF_KINDS``/``APPEND_KINDS``,
#: ``ATTESTING_KINDS``, ``store.PROPOSAL_KINDS``, ``WORDS_KINDS_ON_*``), which a test holds to
#: each of them and to every ``kind=`` the routes pass. A ``kind`` filter outside it is refused.
SUBMISSION_KINDS: tuple[str, ...] = (
    # POST /submissions' artifact types (ATTESTING_KINDS), and a proof of a pair (F26)
    "proof",
    "counterexample",
    "vacuity",
    "reduction",
    "partial",
    "pair-proof",
    # proposals (store.PROPOSAL_KINDS) and a witness
    "speculative",
    "variant",
    "witness",
    # appends
    "annex",
    "postmortem",
    "approach-record",
    "gloss",
    "explainer",
    "gloss-withdrawal",
    "approval",
    "literature",
    "literature-confirmation",
    "defect-claim",
    "revision-request",
    "display-name",
    "explanation",  # F38-R5: a building append under the target (F38-Q5)
    "explanation-answer",  # F39-R4: beside the explanation, a building append as it is
    # stewards, panels, shelvings, registrations
    "steward",
    "motion",
    "vote",
    "writeup",
    "shelving",
    "registration",
    # groupings (F35-R12; D-37 v3.53)
    "grouping",
    "grouping-signature",
    # formalization reviews (F26)
    "review",
    "candidate",
    "review-answer",
    "review-signature",
)
WORDS_FILTER = "words"
_FILTER_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_FILTER_KIND_RE = re.compile(r"^[a-z][a-z-]*$")


def submission_filters(request: Request) -> dict[str, str]:
    """F22-T8: the request's filters, each checked; a filter the route does not take, or a
    value that cannot name anything, is refused by the catalogued code that names it."""
    query = request.query_params
    unknown_filters = sorted(k for k in query if k not in SUBMISSION_FILTERS)
    if unknown_filters:
        raise ApiError(
            400,
            "filter-unknown",
            f"no such filter: {', '.join(unknown_filters)}; GET /submissions.json takes "
            + ", ".join(SUBMISSION_FILTERS),
            details={"unknown": unknown_filters, "accepted": list(SUBMISSION_FILTERS)},
        )
    out = {k: query[k] for k in SUBMISSION_FILTERS if k in query}
    if "target" in out and not _FILTER_ID_RE.match(out["target"]):
        raise ApiError(400, "target-id-invalid", "target must match ^[a-z0-9][a-z0-9-]*$")
    if "node" in out and not _FILTER_ID_RE.match(out["node"]):
        raise ApiError(400, "node-id-invalid", "node must match ^[a-z0-9][a-z0-9-]*$")
    if "kind" in out and (
        not _FILTER_KIND_RE.match(out["kind"])
        or out["kind"] not in (WORDS_FILTER, *SUBMISSION_KINDS)
    ):
        raise ApiError(
            400,
            "filter-unknown",
            f"kind is {WORDS_FILTER} (a gloss or an explainer) or one submission kind: "
            + ", ".join(SUBMISSION_KINDS),
            details={"accepted_kinds": [WORDS_FILTER, *SUBMISSION_KINDS]},
        )
    return out


def known_filter_target(ctx: Context, target_id: str) -> None:
    """mcpfix (testers 2026-11-25, qa-ea): a ``target`` the graph's ``targets/index.json`` does
    not list is ``404 not-found``, as the list tools answer for one, rather than an empty list a
    typo cannot be told from."""
    from opn_api import session  # noqa: PLC0415 — session reads the MCP adapter, which reads this

    if target_id not in session.target_ids(ctx):
        raise ApiError(
            404,
            "not-found",
            f"no target {target_id} in targets/index.json at main",
            details={"target": target_id},
        )


def matches(entry: dict[str, Any], filters: dict[str, str]) -> bool:
    kind = filters.get("kind")
    kinds = {"gloss", "explainer"} if kind == WORDS_FILTER else {kind}
    return (
        ("target" not in filters or entry.get("target_id") == filters["target"])
        and ("node" not in filters or entry.get("node_id") == filters["node"])
        and (kind is None or entry.get("kind") in kinds)
    )


def site_headers(ctx: Context) -> dict[str, str]:
    """F22-T8: the site's origin may read this listing from a page (a node's words in review);
    one configured origin, on this route only (``OPN_API_SITE_ORIGIN``)."""
    origin = ctx.settings.site_origin
    return {"Access-Control-Allow-Origin": origin, "Vary": "Origin"} if origin else {}


async def get_submissions(ctx: Context, request: Request) -> Response:
    filters = submission_filters(request)
    if "target" in filters:
        known_filter_target(ctx, filters["target"])
    doc = snapshot(ctx, filters)
    if filters:
        doc["open"] = [e for e in doc["open"] if matches(e, filters)]
    return JSONResponse(doc, headers=retry_after(ctx) | site_headers(ctx))


# --- GET /submissions/mine (F07-T70) --------------------------------------------------------------


def mine(ctx: Context, pseudonym: str) -> dict[str, Any]:
    """The caller's own submissions: ``open``, each the listing's own entry (the record and its
    place in its lane of the queue, reconciled against the same host listing as
    ``GET /submissions.json``), and ``recent``, the ``MAX_RECENT_MINE`` most recently finished,
    newest first, each with how it ended (``state``: merged or closed). What ``GET /claims/mine``
    is for claims (F05-T14): a lost receipt never loses a pull request. A record finished before
    the per-pseudonym index existed is not in ``recent`` until it is next written."""
    wanted = pseudonym.lower()
    listed = snapshot(ctx)
    open_now = [e for e in listed["open"] if str(e["pseudonym"]).lower() == wanted]
    for entry in open_now:
        # Testers 2026-10-09b (C4): the caller's own open submissions are few, so one the service
        # has never read by id is read now (cached for the window, as the by-id route reads it)
        # rather than answered ``waiting_on: null``; the listing of everyone's still reads
        # nothing of its own.
        if entry["queue"]["waiting_on_read_at"] is None:
            live_state(ctx, int(entry["pr_number"]))
            waiting, read_at = last_read(ctx, int(entry["pr_number"]))
            entry["queue"] = {
                **entry["queue"],
                "waiting_on": waiting,
                "waiting_on_read_at": read_at,
            }
    finished = [s for s in ctx.store.list_submissions_by(pseudonym) if s.closed is not None]
    # newest first: by when it finished, then by number (ULIDs made in one millisecond do not
    # sort by time; the host numbers pull requests in the order they were opened)
    finished.sort(key=lambda s: (str(s.closed), s.pr_number), reverse=True)
    recent = [
        {**document(s), "state": top_state(s, final_state(s))} for s in finished[:MAX_RECENT_MINE]
    ]
    return {
        "pseudonym": pseudonym,
        "snapshot_at": listed["snapshot_at"],
        "open": open_now,
        "recent": recent,
        "host": listed["host"],
    }


async def get_my_submissions(ctx: Context, request: Request) -> Response:
    identity: Identity = request.state.identity
    return JSONResponse(mine(ctx, identity.pseudonym), headers=retry_after(ctx))
