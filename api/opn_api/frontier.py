"""The claim overlay (F05-R9; D-25, D-35): ``GET /frontier.json`` and ``GET /claims.json``.

``committed`` fetches a file at the graph's ``main`` through the ``GitHost`` seam, reusing it
for ``frontier_max_stale_s`` seconds and revalidating by ETag after that, or not at all while
``main`` is at the commit it was read at (``fresh``, F14-T38); a fetch failure serves the last
good copy with a warning, or 503 when there is none (C7). All entries share one freshness
generation keyed on ``info.json``'s ETag (``generation``). ``registry`` turns the claims table into
the per-node ``{active, history_count}`` shape, treating a claim past its expiry, or on a node its
target's ``graph.json`` calls proved, as released on every read (R8: no background job, no write).
"""

from __future__ import annotations

import contextlib
import functools
import hashlib
import json
import logging
import time
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING, Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from opn_api import clock as clockmod
from opn_api.app import ApiError, CachedClaims, CachedFile, CachedTree
from opn_api.githost import GitHostError
from opn_api.store import Claim
from opn_gate import schemas

if TYPE_CHECKING:
    from opn_api.app import Context

log = logging.getLogger(__name__)

FRONTIER_PATH = "frontier.json"
#: The generation marker (F05-T10): every committed file follows this one to a new commit.
INFO_PATH = "info.json"
#: The frontier versions this service will serve. A product names its own version and
#: several are live at once (D-34, F11-R4), so what is pinned is the set: a graph that
#: published something outside it is refused rather than passed through unvalidated.
FRONTIER_SCHEMAS: tuple[str, ...] = (
    "frontier/v1",
    "frontier/v2",
    "frontier/v3",
    "frontier/v4",  # F03-T16: status, cause, needs; the live graph serves v3 until its re-pin
    "frontier/v5",  # F03-T18 (D-12 v3.35): circular, literature, literature_proposed
    "frontier/v6",  # F08-T42 (D-12 v3.43): no `circular`; v5 is served until the re-pin
    "frontier/v7",  # F03-T21 (D-25 v3.45): literature.disputes
    "frontier/v8",  # F08-T44 (D-30 v3.46): relation refutes; v7 is served until the re-pin
)
CLAIMS_SCHEMA = "claims/v1"
EMPTY_CLAIMS: dict[str, Any] = {"active": [], "history_count": 0}


def generation(ctx: Context) -> None:
    """One freshness generation for every committed file (F05-R9, F05-T10).

    ``info.json`` is the marker: its cache entry is revalidated once per window (a 304 costs
    nothing), and a 200 carrying a new ETag means ``main`` moved, so every other entry is
    marked stale at once and revalidates by its own ETag on its next use. Without it each
    file aged on its own clock and ``/frontier.json`` served the commit before a merge while
    ``/info.json`` served the one after. A marker that cannot be read invalidates nothing:
    each entry keeps its last good copy (C7)."""
    pin_head(ctx)
    with contextlib.suppress(ApiError):  # logged by committed; the file read decides (C7)
        committed(ctx, INFO_PATH)


def pin_head(ctx: Context) -> None:
    """F05-T13: once per window, ask the API where ``main`` is, and read every file at that
    commit. The raw host is a CDN that caches a *branch* path for minutes, beyond anything this
    cache controls: a merged node stayed invisible for 6 to 13 minutes and a witnessed hole was
    still refused ``witness-missing`` after ``main`` said ``ready``. A raw URL at a commit sha is
    immutable, so it is never stale, and every product in one answer comes from one commit. A
    head that moved ages every entry at once. An API that cannot be reached keeps the last head,
    or the branch name when there never was one (C7)."""
    now = time.monotonic()
    checked = ctx.head_checked_at
    if checked is not None and now - checked < ctx.settings.frontier_max_stale_s:
        return
    ctx.head_checked_at = now
    try:
        head = ctx.githost.head_sha(ctx.settings.graph_repo, ctx.settings.graph_branch)
    except GitHostError as exc:
        log.warning(
            "the graph's head could not be read, serving %s: %s", ctx.head or "the branch", exc
        )
        return
    if head != ctx.head:
        ctx.head = head
        stale_all_but(ctx, "", now)


def expire(ctx: Context) -> None:
    """Age the head check and every entry past the window, relative to now (tests, and any
    caller that knows the graph just moved). An entry read at the commit the head check finds
    ``main`` still at is fresh all the same (``fresh``)."""
    now = time.monotonic()
    ctx.head_checked_at = now - (ctx.settings.frontier_max_stale_s + 1)
    stale_all_but(ctx, "", now)


def stale_all_but(ctx: Context, keep: str, now: float) -> None:
    """Age every entry but ``keep`` past the window, relative to *now*: ``time.monotonic()``
    counts from boot, so an epoch of 0.0 can still be inside the window on a fresh host."""
    aged = now - (ctx.settings.frontier_max_stale_s + 1)
    for path, entry in list(ctx.files.items()):  # a copy: other threads may add (F07-T39)
        if path != keep:
            entry.fetched_at = min(entry.fetched_at, aged)
    for listed in list(ctx.listings.values()):  # F07-T68: the MCP listings share the generation
        listed.fetched_at = min(listed.fetched_at, aged)
    if ctx.tree is not None:  # F14-T33: and so does the tree that answers them
        ctx.tree.fetched_at = min(ctx.tree.fetched_at, aged)


def blob_sha(body: bytes) -> str:
    """The id git gives a file of these bytes, as a tree entry names it."""
    return hashlib.sha1(b"blob %d\0" % len(body) + body, usedforsecurity=False).hexdigest()


def fresh(ctx: Context, entry: CachedFile, now: float) -> bool:
    """Whether ``entry``'s body may be served without asking the host (F14-T38). With ``main``'s
    head known, files are read at that commit and a raw URL at a commit is immutable, so a body
    read there is fresh however old it is; and a body read at an earlier head is fresh when the
    tree held for this head (``tree``) gives the path the blob sha of those bytes. It costs no host
    call. With the head unknown the entry ages on the window, as it always did (C7)."""
    if entry.body is None:
        return False
    head = ctx.head
    if head is None:
        return now - entry.fetched_at < ctx.settings.frontier_max_stale_s
    if entry.ref == head:
        return True
    held = ctx.tree
    if held is None or held.ref != head or held.dirs is None:
        return False
    parent, _, name = entry.path.rpartition("/")
    if held.dirs.get(parent, {}).get(name) != blob_sha(entry.body):
        return False
    entry.fetched_at, entry.ref = now, head
    return True


def tree(ctx: Context, ref: str, now: float) -> dict[str, dict[str, str]] | None:
    """F14-T33: the graph's files by directory at ``ref``, each with its blob sha, from one
    recursive tree read kept for the head as a listing is; ``None`` when the tree cannot serve, so
    the caller lists the one directory, or revalidates each file. A walk over every target
    (``GET /session``'s roles) is then one host call, where one Contents call per directory outgrew
    the gateway's window at 443 targets. A tree the host truncated, a held budget or a failed read
    all fall back to that."""
    from opn_api import pending  # noqa: PLC0415 — pending imports this module

    kept = ctx.tree
    if (
        kept is not None
        and kept.ref == ref
        and (ctx.head is not None or now - kept.fetched_at < ctx.settings.frontier_max_stale_s)
    ):
        return kept.dirs
    if pending.budget_hold(ctx) is not None:
        return None
    try:
        dirs = ctx.githost.list_tree(ctx.settings.graph_repo, ref)
    except GitHostError as exc:
        log.warning("the graph's tree at %s could not be read, doing without it: %s", ref, exc)
        return None
    ctx.tree = CachedTree(ref, dirs, now)
    return dirs


def committed(ctx: Context, path: str) -> bytes:
    if path != INFO_PATH:
        generation(ctx)
    else:
        pin_head(ctx)
    cached = ctx.files.setdefault(path, CachedFile(path))
    now = time.monotonic()
    head = ctx.head  # the commit this read is of, whatever another thread learns meanwhile
    if cached.body is not None and fresh(ctx, cached, now):
        return cached.body
    try:
        got = ctx.githost.fetch_raw(
            ctx.settings.graph_repo, head or ctx.settings.graph_branch, path, etag=cached.etag
        )
    except GitHostError as exc:
        got = None
        log.warning("%s: %s", path, exc)
    if got is not None and got.status == 200 and got.body is not None:
        if path == INFO_PATH and got.etag != cached.etag:
            stale_all_but(ctx, INFO_PATH, now)
        cached.body, cached.etag, cached.fetched_at = got.body, got.etag, now
        cached.ref = head
    elif got is not None and got.status == 304 and cached.body is not None:
        cached.fetched_at, cached.ref = now, head
    elif got is not None:
        log.warning("%s: graph returned %d", path, got.status)
    if cached.body is None:
        raise ApiError(503, "graph-unreachable", f"cannot read {path} from the graph")
    return cached.body


#: How many committed files ``prefetch`` reads at once. The raw host opens one HTTPS connection
#: per file, about 65 ms each from the Lambda; 443 targets read in series were 29 s (2026-11-24).
PREFETCH_WORKERS = 16
#: F14-T38: how many held files must await revalidation before ``prefetch`` reads the whole tree
#: to learn which of them changed. The tree is one call of about 11 MB (38,000 entries, two
#: seconds, 2026-12-03); below this many, two rounds of the pool's conditional GETs are cheaper.
TREE_MIN_FILES = 2 * PREFETCH_WORKERS


def prefetch(ctx: Context, paths: Iterable[str]) -> None:
    """Warm the committed-file cache for ``paths`` concurrently, so a caller that then reads each
    one through ``committed`` finds it fresh (graph-doc-serial, 2026-11-24: after the bulk load,
    a cold ``graph_doc`` was 443 reads in series and every ``POST /check`` timed out).

    F14-T38: when ``main`` moved and many held files await revalidation, one tree read at the new
    head settles the unchanged ones and only the rest are fetched: at 821 targets a conditional GET
    each, all answered 304, outran the 29 s again. Without a tree each is revalidated as before.

    The generation is settled once, before any thread starts, so the threads only read files.
    A file that cannot be read is left alone here: the caller's own ``committed`` read reports
    it, exactly as it would have without the prefetch (C7)."""
    generation(ctx)
    now = time.monotonic()

    def stale(path: str) -> bool:
        entry = ctx.files.get(path)
        return entry is None or not fresh(ctx, entry, now)

    wanted = [path for path in dict.fromkeys(paths) if stale(path)]
    held = sum(1 for p in wanted if p in ctx.files and ctx.files[p].body is not None)
    if ctx.head is not None and held >= TREE_MIN_FILES and tree(ctx, ctx.head, now) is not None:
        wanted = [path for path in wanted if stale(path)]
    if len(wanted) < 2:  # one file needs no pool
        return

    def read(path: str) -> None:
        with contextlib.suppress(ApiError):
            committed(ctx, path)

    with ThreadPoolExecutor(max_workers=min(PREFETCH_WORKERS, len(wanted))) as pool:
        list(pool.map(read, wanted))


def is_active(claim: Claim, now: str) -> bool:
    """Unreleased and not past ``expires`` (string comparison is safe: one fixed format). The
    store's view alone; ``live`` also releases a claim whose node is proved."""
    return claim.released is None and claim.expires > now


#: The one status that releases a claim (owner, 2026-10-28: "released after proven"). Blocked,
#: shelved, abandoned and superseded nodes keep their claims until they expire.
PROVED = "proved"


@functools.lru_cache(maxsize=64)
def proved_in(body: bytes) -> frozenset[str]:
    """The ids of the rows ``graph.json`` calls proved, parsed once per body: the cache hands
    back the same bytes object until the graph moves, and a bytes object keeps its hash."""
    doc = json.loads(body)
    rows = doc.get("nodes", []) if isinstance(doc, dict) else []
    return frozenset(
        str(n["node_id"]) for n in rows if isinstance(n, dict) and n.get("status") == PROVED
    )


def proved_nodes(ctx: Context, target_ids: Iterable[str]) -> frozenset[tuple[str, str]]:
    """``(target_id, node_id)`` for every proved node of the given targets, read from each
    target's committed ``graph.json`` through the committed-file cache: one read per target per
    window, whatever the number of claims. A graph that cannot be read proves nothing, so its
    claims stay as the store has them (C7)."""
    out: set[tuple[str, str]] = set()
    for target_id in sorted(set(target_ids)):
        path = f"targets/{target_id}/graph.json"
        try:
            ids = proved_in(committed(ctx, path))
        except (ApiError, ValueError) as exc:
            log.warning("claims on %s read without its graph: %s", target_id, exc)
            continue
        out.update((target_id, node_id) for node_id in ids)
    return frozenset(out)


def live(ctx: Context, claims: Iterable[Claim]) -> list[Claim]:
    """The claims that count as held now (F05-R8): unreleased, not past ``expires``, and on a
    node that is not proved. Both releases are lazy: nothing is written, and a claim released
    either way stops being listed with its ``released`` left null (owner, 2026-10-28)."""
    now = clockmod.render(ctx.clock.now())
    held = [c for c in claims if is_active(c, now)]
    if not held:
        return held
    proved = proved_nodes(ctx, {c.target_id for c in held})
    return [c for c in held if (c.target_id, c.node_id) not in proved]


def claims_scan(ctx: Context) -> CachedClaims:
    """F05-T20: the claims table as last scanned, reused for ``claims_max_stale_s``. A scan is a
    paged ``Scan`` of every claim ever made (R9 counts released and expired ones), and it was
    made on every anonymous ``/frontier.json`` and ``/claims.json``. ``claims.invalidate`` drops
    it after a write through this process; another process sees the write within the window."""
    kept = ctx.claims_scan
    now = time.monotonic()
    if kept is not None and now - kept.fetched_at < ctx.settings.claims_max_stale_s:
        return kept
    pseudonyms = dict(kept.pseudonyms) if kept is not None else {}
    ctx.claims_scan = CachedClaims(ctx.store.list_claims(), pseudonyms, now)
    return ctx.claims_scan


def registry(ctx: Context) -> dict[str, dict[str, Any]]:
    """Per node: ``active`` [{pseudonym, expires}] and ``history_count`` (R9). Which claims are
    active is decided here, against the clock and the graph, on every read, over the kept scan
    (F05-T20); a claim on a proved node counts in ``history_count`` and is listed nowhere."""
    scan = claims_scan(ctx)
    active = {id(c) for c in live(ctx, scan.claims)}
    names = scan.pseudonyms  # an identity's pseudonym never changes, so it is kept with the scan
    out: dict[str, dict[str, Any]] = {}
    for claim in scan.claims:
        entry = out.setdefault(claim.node_id, {"active": [], "history_count": 0})
        entry["history_count"] += 1
        if id(claim) not in active:
            continue
        if claim.identity_id not in names:
            identity = ctx.store.get_identity(claim.identity_id)
            names[claim.identity_id] = identity.pseudonym if identity else "?"
        entry["active"].append({"pseudonym": names[claim.identity_id], "expires": claim.expires})
    for entry in out.values():
        entry["active"].sort(key=lambda a: (str(a["expires"]), str(a["pseudonym"])))
    return dict(sorted(out.items()))


def overlay(doc: dict[str, Any], reg: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """The committed frontier with only the ``claims`` fields replaced (AC15)."""
    out = dict(doc)
    out["entries"] = [
        {**e, "claims": dict(reg.get(str(e["node_id"]), EMPTY_CLAIMS))} for e in doc["entries"]
    ]
    return out


def read_at(ctx: Context, doc: dict[str, Any]) -> dict[str, Any]:
    """F05-T30 (testers 2026-10-09, B3): the service's ``rendered_from`` is the commit it read
    the tree at — ``main``'s sha, where every file is read (F05-T13) — not the merge commit the
    products were labelled with, which lacks whatever the bot commit wrote beside them (a merged
    partial's holes). The committed label stands when the API never said where ``main`` is (C7),
    and a precheck is still pinned by it (``precheck.rendered_from``)."""
    return {**doc, "rendered_from": ctx.head} if ctx.head else doc


def validate_frontier(doc: dict[str, Any]) -> dict[str, Any]:
    """Validate against the version the document declares, constrained to the set above."""
    declared = str(doc.get("schema"))
    if declared not in FRONTIER_SCHEMAS:
        msg = (
            f"frontier.json declares {declared!r}; this service serves "
            f"{', '.join(FRONTIER_SCHEMAS)}"
        )
        raise schemas.SchemaError(msg)
    return schemas.validate(doc, declared)


def committed_frontier(ctx: Context) -> dict[str, Any]:
    doc: dict[str, Any] = json.loads(committed(ctx, FRONTIER_PATH))
    return doc


#: mcpfix (testers 2026-11-25): the record kinds whose merge changes whether a frontier entry is
#: claimable: an artifact of ``POST /submissions`` on its node (``pending.ATTESTING_KINDS``).
PENDING_RENDER_KINDS: frozenset[str] = frozenset(
    {"proof", "counterexample", "vacuity", "reduction", "partial"}
)
#: The record kinds that write a subject's words (``duplicates.WORDS_KINDS``).
WORDS_RENDER_KINDS: frozenset[str] = frozenset({"gloss", "explainer"})


def pending_render(ctx: Context) -> dict[str, dict[str, Any]]:
    """mcpfix (testers 2026-11-25, t257b item 5): per node, the newest merged artifact the
    products do not carry yet, as ``{pr, kind, merged_at}``: a node whose proof merged a minute
    ago is not claimable work, whatever the committed frontier still says. Read from the
    service's own records (``pending.recent_merges``); a pull request opened by hand, or one
    nobody has read since it merged, is not known here."""
    from opn_api import pending  # noqa: PLC0415 — pending imports this module

    out: dict[str, dict[str, Any]] = {}
    for found in pending.recent_merges(ctx):
        if found.kind not in PENDING_RENDER_KINDS or not found.node_id:
            continue
        if not pending.awaits_render(ctx, found):
            continue
        out[found.node_id] = {"pr": found.pr_number, "kind": found.kind, "merged_at": found.closed}
    return dict(sorted(out.items()))


def pending_words(ctx: Context, target_id: str) -> set[str]:
    """mcpfix (testers 2026-11-25, t883 item 10): the subject keys (``duplicates.words_key``)
    of ``target_id`` whose gloss or explainer has merged and is not in the products yet, so a
    list of the words a target needs can leave them out until the render lands."""
    from opn_api import pending  # noqa: PLC0415 — pending imports this module

    keys: set[str] = set()
    prefix = f"words:{target_id}:"
    for found in pending.recent_merges(ctx):
        if found.kind not in WORDS_RENDER_KINDS or found.target_id != target_id:
            continue
        if pending.awaits_render(ctx, found):
            keys.update(k for k in found.fingerprints if k.startswith(prefix))
    return keys


def pending_overlay(doc: dict[str, Any], waiting: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """The validated frontier with each waiting entry's ``claimable`` false. ``frontier/v8`` is
    closed and hash-pinned (D-34), so what each entry waits on is not added here: the served
    document must validate whatever is pending (the deploy smoke of 946b9a22 caught a top-level
    ``pending_render`` key live); the MCP's ``list_frontier`` answers that map in its own shape."""
    if not waiting:
        return doc
    out = dict(doc)
    out["entries"] = [
        {**e, "claimable": False} if str(e.get("node_id")) in waiting else e for e in doc["entries"]
    ]
    return out


async def get_frontier(ctx: Context, request: Request) -> Response:
    doc = read_at(ctx, overlay(committed_frontier(ctx), registry(ctx)))
    return JSONResponse(pending_overlay(validate_frontier(doc), pending_render(ctx)))


def snapshot(ctx: Context) -> dict[str, Any]:
    """``claims.json``: the registry alone, the shape the post-merge job commits (R10, Q3)."""
    return {
        "schema": CLAIMS_SCHEMA,
        "snapshot_at": clockmod.render(ctx.clock.now()),
        "nodes": registry(ctx),
    }


async def get_claims(ctx: Context, request: Request) -> Response:
    return JSONResponse(schemas.validate(snapshot(ctx), CLAIMS_SCHEMA))
