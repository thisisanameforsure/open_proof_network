"""The api application (F05-R1, R5, R11, R13).

``create_app`` wires the routes table (``routes.py``) to handlers over one ``Context`` holding
the seams — ``Store``, ``GitHost``, ``Clock`` — and the configuration. Every handler has the
signature ``async (ctx, request) -> Response``; the binding applies, in order: the R13 gate
(503 while a table or parameter is missing), bearer authentication for authenticated routes
(R5), the per-identity write limit (R6), then the handler. Errors are ``ApiError`` and render
as ``{"error": code, "message": ...}``, plus ``details`` when the refusal carries them (F05-T9);
anything else is logged and becomes a 500 (C7).

Before any of that, ``BodyCap`` refuses a request body larger than ``settings.max_body_bytes``
with a 413 ``body-too-large`` (§6): the one place the cap is enforced, ahead of every parser.
The content type is deliberately not enforced (Q7).

Request logging (R11): method, route template, identity id (never the token), status and
duration, at INFO; no request or response body is logged above DEBUG.

The MCP server (F09) is mounted at ``/mcp`` beside the routes table, not in it: it is a lens
over those routes (D-28), and its session manager runs from this application's lifespan.
"""

from __future__ import annotations

import contextlib
import importlib
import logging
import threading
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from opn_api import auth, config, hostbudget, ratelimit
from opn_api import axle as axlemod
from opn_api import clock as clockmod
from opn_api import githost as githostmod
from opn_api import store as storemod
from opn_api.axle import Axle
from opn_api.clock import Clock
from opn_api.githost import GitHost, OpenPullRequest, PullRequestState, RateLimitError
from opn_api.routes import DCO_ACCEPT_HANDLER, ROUTES, RouteSpec
from opn_api.store import Claim, Store

log = logging.getLogger("opn_api")
access_log = logging.getLogger("opn_api.access")


class ApiError(Exception):
    """A response the handler chose: status, machine-readable code, human message, and — for a
    refusal whose reason is data as well as prose — ``details``, rendered only when given
    (F05-T9: a blocked node's cause and unproved dependencies, a listed node's reasons)."""

    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        *,
        headers: Mapping[str, str] | None = None,
        details: Mapping[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.headers = dict(headers or {})
        self.details = dict(details) if details is not None else None

    def response(self) -> JSONResponse:
        body: dict[str, Any] = {"error": self.code, "message": self.message}
        if self.details is not None:
            body["details"] = self.details
        return JSONResponse(body, self.status, headers=self.headers)


@dataclass
class CachedFile:
    """A committed file fetched from the graph, reused until ``max_stale_s`` then revalidated;
    while ``main`` is at ``ref`` it needs no revalidation at all (``frontier.fresh``)."""

    path: str
    body: bytes | None = None
    etag: str | None = None
    fetched_at: float = 0.0
    #: F14-T38: the commit this body is known to be the file at; ``None`` when it was read at the
    #: branch name, because the head was not known.
    ref: str | None = None


@dataclass
class CachedPull:
    """A pull request's live state read through the App (F07-T16), reused for
    ``pull_max_stale_s``; ``state`` is ``None`` when the host had no such pull request.
    ``read_at`` is the wall-clock time of the read, which the served block carries (F07-T47)."""

    number: int
    state: PullRequestState | None = None
    fetched_at: float = 0.0
    read_at: str | None = None
    #: F05-T18: where ``main`` was when this was read, so a head that moved since can be seen.
    main_head: str | None = None


@dataclass
class CachedListing:
    """The repository's open pull requests as the host last listed them (F07-T47), reused for
    ``pull_listing_max_stale_s``: one call reconciles the whole queue."""

    by_number: dict[int, OpenPullRequest]
    fetched_at: float
    read_at: str


@dataclass
class CachedDir:
    """A directory listing read through the Contents API (F07-T68), for the head ``ref`` it was
    read at: reused while ``main`` stays there, and served as the last listing when the App's
    budget is held."""

    ref: str
    names: list[str] | None
    fetched_at: float


@dataclass
class CachedTree:
    """The whole graph's file listing at ``ref`` from one recursive tree read (F14-T33), by
    directory, each name with its blob sha (F14-T38); ``dirs`` is ``None`` when the host truncated
    the tree, so listings fall back to one Contents call per directory for that head."""

    ref: str
    dirs: dict[str, dict[str, str]] | None
    fetched_at: float


@dataclass
class CachedClaims:
    """The claims table as one scan read it (F05-T20), reused for ``claims_max_stale_s``. Only
    the rows are kept: which claims are active is decided on every read, against the clock, so a
    claim still expires at its ``expires`` (R8)."""

    claims: list[Claim]
    pseudonyms: dict[str, str]
    fetched_at: float


@dataclass
class Context:
    settings: config.Settings
    store: Store
    githost: GitHost
    clock: Clock
    axle: Axle  # F13: the hosted fast checker (D-4 v3.14)
    missing: list[str] = field(default_factory=list)
    files: dict[str, CachedFile] = field(default_factory=dict)
    pulls: dict[int, CachedPull] = field(default_factory=dict)
    # F07-T26: a failed gate run's verdict, by the head commit it ran on. A verdict is a fact
    # about a commit, so it is read once; ``None`` is kept too (the run kept no artifact).
    verdicts: dict[str, dict[str, Any] | None] = field(default_factory=dict)
    # F07-T80: the head commits of idle pull requests whose gate was read red, by
    # ``(number, head)``: kept for the process's life (bounded), so an abandoned pull request
    # costs one state read, not one per window; a pull request that is pushed has a new head.
    idle_red_heads: set[tuple[int, str]] = field(default_factory=set)
    # F07-T92: idle pull requests whose gate was read and was not red, by ``(number, head,
    # updated_at)`` as the listing gave them, with when that was (monotonic).
    idle_not_red: dict[tuple[int, str, str], float] = field(default_factory=dict)
    # F05-T13: the commit ``main`` pointed to when last asked, and when that was. Every committed
    # file is read at it; ``None`` until the API has answered once.
    head: str | None = None
    head_checked_at: float | None = None
    # F13-R8, Q8: this application's in-flight cap on the hosted checker, made on first use. It
    # lives here rather than in a table keyed by id(ctx), because a collected Context's address
    # is reused by the next one (checks.slots).
    check_slots: threading.BoundedSemaphore | None = None
    # F07-T39, Q47: one lock per pull request, held while a record is reconciled (its live read,
    # a racer's conversion, its closing), so two threads never do that work twice for one pull
    # request; ``pr_locks_guard`` makes the table itself safe to grow from several threads.
    pr_locks: dict[int, threading.RLock] = field(default_factory=dict)
    pr_locks_guard: threading.Lock = field(default_factory=threading.Lock)
    # F07-T47: the open pull-request listing the snapshot reconciles against, refreshed by one
    # thread at a time.
    open_pulls: CachedListing | None = None
    listing_lock: threading.Lock = field(default_factory=threading.Lock)
    # F08-T26: whether a network commit descends from ``uses_from``, by ``(uses_from, pin)``. A
    # commit's ancestry never changes, so an answer the host gave is kept for the process's life.
    ancestry: dict[tuple[str, str], bool] = field(default_factory=dict)
    # F06-T18: whether the commits from a products commit to the newest change of a target's
    # nodes changed only words, by ``(products, nodes, target)``; commits never change, so kept.
    words_only: dict[tuple[str, str, str], bool] = field(default_factory=dict)
    # Whether a pinned network commit carries a file, by ``(pin, path)`` (``uses.pinned_has``):
    # a commit's files never change, so an answer the host gave is kept for the process's life.
    pinned_files: dict[tuple[str, str], bool] = field(default_factory=dict)
    # F07-T68: when each running precheck job last asked the host about its run (monotonic), so
    # polls of one job reach the host at most once per ``precheck_poll_min_s``.
    precheck_polls: dict[str, float] = field(default_factory=dict)
    # F07-T68: when a gate verdict's read last failed, by head commit (monotonic); it is not
    # asked again for ``verdict_retry_s``.
    verdict_failures: dict[str, float] = field(default_factory=dict)
    # F07-T68: whether a merged annex is missing from the products, by (merge commit, rendered
    # commit, annex directory): both commits are immutable, so the answer is kept.
    annex_unrendered: dict[tuple[str, str, str], bool] = field(default_factory=dict)
    # mcpfix (testers 2026-11-25): whether a merge commit is in the commit a target's products
    # were rendered from, by ``(merge, rendered)``: commits never change, so asked once per pair.
    render_ancestry: dict[tuple[str, str], bool] = field(default_factory=dict)
    # F07-T68: the MCP adapter's directory listings, by path, at the head they were read for.
    listings: dict[str, CachedDir] = field(default_factory=dict)
    # F14-T33: every listing above answered from one recursive tree read per head; F14-T38: and
    # which committed files a moved head changed.
    tree: CachedTree | None = None
    # F05-T20: the claims table as the registry last scanned it, with the holders' pseudonyms;
    # ``None`` until scanned, and again after a claim or a release through this process.
    claims_scan: CachedClaims | None = None
    # F39-T3: what the question routes read of a target's explanation (its head version's rows
    # and length, its merged answers), by target, kept while the names of the files it was read
    # from stand (``questions.Head``): a version and an answer are named for their bytes.
    explanation_heads: dict[str, Any] = field(default_factory=dict)
    # F40-T3: when each draft's pending job last asked the host about its run (monotonic), so
    # a steward's page reading one draft reaches the host at most once in ten seconds (§7).
    studio_polls: dict[str, float] = field(default_factory=dict)


Handler = Callable[[Context, Request], Awaitable[Response]]


def resolve(handler: str) -> Handler:
    module_name, _, function = handler.partition(":")
    module = importlib.import_module(f"opn_api.{module_name}")
    fn: Handler = getattr(module, function)
    return fn


def bind(ctx: Context, spec: RouteSpec) -> Callable[[Request], Awaitable[Response]]:
    fn = resolve(spec.handler)

    async def endpoint(request: Request) -> Response:
        request.state.route = spec.label
        if ctx.missing and spec.path != "/health":
            raise ApiError(503, "not-configured", "missing: " + ", ".join(ctx.missing))
        if not spec.web:
            return await _call(fn, ctx, spec, request)
        # F23-R3: a route the site calls with credentials answers its CORS on every response,
        # a refusal included, so the page can read why it was refused.
        cors = auth.cors_headers(ctx)
        try:
            response = await _call(fn, ctx, spec, request)
        except ApiError as exc:
            exc.headers.update(cors)
            raise
        response.headers.update(cors)
        return response

    return endpoint


async def _call(fn: Handler, ctx: Context, spec: RouteSpec, request: Request) -> Response:
    if spec.authenticated:
        identity = (
            auth.authenticate_web(ctx, request) if spec.web else auth.authenticate(ctx, request)
        )
        request.state.identity_id = identity.id
        request.state.identity = identity
        if spec.write and spec.handler != DCO_ACCEPT_HANDLER:
            # F25-R16 (Q24): a write needs the current sign-off; the accept route is how it is
            # given, so it is the one write judged without it. Before the limit: a refusal
            # that asks for a sign-off must not spend the hour's writes.
            from opn_api import identity as identity_module  # noqa: PLC0415 — identity imports app

            identity_module.check_dco_current(identity)
        ratelimit.check_write(ctx, identity.id)
    return await fn(ctx, request)


def preflight(ctx: Context, methods: str) -> Callable[[Request], Awaitable[Response]]:
    """F23-R3: the ``OPTIONS`` answer for a route the site calls with credentials. It allows the
    site's origin, its two headers and the route's methods; the browser then refuses anything
    else before the request is sent."""

    async def endpoint(request: Request) -> Response:
        headers = auth.cors_headers(ctx)
        if headers:
            headers |= {
                "Access-Control-Allow-Methods": methods,
                "Access-Control-Allow-Headers": auth.PREFLIGHT_HEADERS,
                "Access-Control-Max-Age": str(auth.PREFLIGHT_MAX_AGE_S),
            }
        return Response(status_code=204, headers=headers)

    return endpoint


def host_budget_refusal(ctx: Context, exc: RateLimitError) -> ApiError:
    """F07-T47: the host refused for budget, so the route that needed it to act answers
    ``503 host-budget-exhausted`` with ``Retry-After`` at the reset — never a 502 quoting the
    host's text with no time to come back."""
    now = ctx.clock.now().timestamp()
    return ApiError(
        503,
        "host-budget-exhausted",
        hostbudget.refusal_message(exc.budget, now),
        headers={"Retry-After": str(hostbudget.retry_after_s(exc.budget, now))},
    )


async def health(ctx: Context, request: Request) -> Response:
    """R13: 200 with the store kind, or 503 naming every missing table or parameter. F07-T47:
    the App's host budget as last seen (``null`` until an API answer has been read), and
    ``ok: false`` with 503 and ``Retry-After`` while it is known spent, so a service that can
    open nothing reads as down."""
    if ctx.missing:
        return JSONResponse({"ok": False, "missing": list(ctx.missing)}, 503)
    budget = ctx.githost.budget()
    now = ctx.clock.now().timestamp()
    body: dict[str, Any] = {
        "ok": True,
        "store": ctx.settings.store,
        "host_budget": hostbudget.describe(budget),
    }
    if budget is not None and hostbudget.exhausted(budget, now):
        return JSONResponse(
            {**body, "ok": False},
            503,
            headers={"Retry-After": str(hostbudget.retry_after_s(budget, now))},
        )
    return JSONResponse(body)


class AccessLog:
    """Pure-ASGI middleware: one INFO line per request (R11)."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        scope.setdefault("state", {})
        started = time.perf_counter()
        status = 0

        async def send_wrapper(message: Any) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = int(message["status"])
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            state = scope.get("state") or {}
            access_log.info(
                "%s %s identity=%s status=%d ms=%d",
                scope.get("method"),
                state.get("route", scope.get("path")),
                state.get("identity_id", "-"),
                status,
                int((time.perf_counter() - started) * 1000),
            )


class BodyCap:
    """Pure-ASGI middleware: refuse a request body over ``cap`` bytes with a 413 (F05 §6).

    A declared ``Content-Length`` over the cap is refused before the handler runs at all — no
    authentication, no rate-limit charge, no parsing. A body sent without a length (chunked)
    is counted as it streams and refused the moment it passes the cap; the error is raised
    inside the handler's ``request.body()`` and rendered by the ``ApiError`` handler like any
    other named refusal. Nothing else in the api needs to know the cap exists.
    """

    def __init__(self, app: Any, *, cap: int) -> None:
        self.app = app
        self.cap = cap

    def error(self) -> ApiError:
        return ApiError(
            413, "body-too-large", f"the request body exceeds the limit of {self.cap} bytes"
        )

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        declared = _content_length(scope)
        if declared is not None and declared > self.cap:
            await self.error().response()(scope, receive, send)
            return
        seen = 0

        async def counting_receive() -> Any:
            nonlocal seen
            message = await receive()
            if message["type"] == "http.request":
                seen += len(message.get("body", b""))
                if seen > self.cap:
                    raise self.error()
            return message

        await self.app(scope, counting_receive, send)


def _content_length(scope: Any) -> int | None:
    """The declared body length, or ``None`` when absent or not a number (then the body is
    counted as it arrives instead)."""
    for name, value in scope.get("headers", ()):
        if name == b"content-length":
            try:
                return int(value)
            except ValueError:
                return None
    return None


async def _api_error(request: Request, exc: Exception) -> Response:
    assert isinstance(exc, ApiError)
    return exc.response()


async def _unexpected(request: Request, exc: Exception) -> Response:
    log.error("unhandled %s on %s", type(exc).__name__, request.url.path, exc_info=exc)
    return JSONResponse({"error": "internal", "message": "internal error"}, 500)


async def _not_found(request: Request, exc: Exception) -> Response:
    return JSONResponse({"error": "not-found", "message": "no such route"}, 404)


def create_app(
    settings: config.Settings,
    *,
    store: Store | None = None,
    githost: GitHost | None = None,
    clock: Clock | None = None,
    axle: Axle | None = None,
) -> Starlette:
    """Build the application. Seams default to the real implementations the settings name."""
    missing = settings.missing()
    if store is None:
        try:
            store = storemod.build(settings)
        except Exception as exc:
            log.error("store unavailable: %s", type(exc).__name__)
            missing.append(f"store ({type(exc).__name__})")
            store = storemod.MemoryStore()
    if not missing:
        missing.extend(store.check())
    ctx = Context(
        settings=settings,
        store=store,
        githost=githost if githost is not None else githostmod.build(settings),
        clock=clock if clock is not None else clockmod.SystemClock(),
        axle=axle if axle is not None else axlemod.build(settings),
        missing=missing,
    )
    if missing:
        log.error("serving 503 until configured; missing: %s", ", ".join(missing))
    from opn_api.mcp import server as mcpmod  # noqa: PLC0415 — the adapter imports this module

    mcp = mcpmod.Mount(ctx, lambda: app)
    routes = [Route(r.path, bind(ctx, r), methods=[r.method], name=r.label) for r in ROUTES]
    web_methods: dict[str, list[str]] = {}
    for r in ROUTES:
        if r.web:
            web_methods.setdefault(r.path, []).append(r.method)
    routes.extend(
        Route(path, preflight(ctx, ", ".join(methods)), methods=["OPTIONS"])
        for path, methods in web_methods.items()
    )
    routes.append(Route(mcpmod.MCP_PATH, mcp, methods=["GET", "POST", "DELETE"], name="mcp"))

    @contextlib.asynccontextmanager
    async def lifespan(_: Starlette) -> AsyncIterator[None]:
        async with mcp.running():
            yield

    app = Starlette(
        routes=routes,
        middleware=[
            Middleware(AccessLog),
            Middleware(BodyCap, cap=settings.max_body_bytes),  # inside the log, so a 413 is logged
        ],
        exception_handlers={ApiError: _api_error, 404: _not_found, Exception: _unexpected},
        lifespan=lifespan,
    )
    app.state.context = ctx
    app.state.mcp = mcp
    return app
