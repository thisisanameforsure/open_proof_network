"""The ``GitHost`` seam (conventions §1): every call to GitHub goes through here.

F05 needs two calls: exchanging an OAuth code for the user's login and account age (R3), and
reading a committed file at the graph's ``main`` with ETag caching (R7, R9). The OAuth access
token GitHub returns lives inside ``exchange_code`` for one request and is dropped on return —
it is never stored, never returned, never logged (D-23; AC5).

F06 adds the four calls a precheck job needs (F06-R3, R5), all as the GitHub App: push the job
branch, dispatch the scratch repository's workflow, find the run that branch produced, and
download its result artifact. Authenticating as the App means an RS256 JWT traded for an
installation access token, which is cached in memory until shortly before it expires and, like
the OAuth token, is never stored, returned or logged (C8).
"""

from __future__ import annotations

import base64
import json
import logging
import threading
import time
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

log = logging.getLogger(__name__)

GITHUB_AUTHORIZE_URL = "https://github.com/login/oauth/authorize"
GITHUB_TOKEN_URL = "https://github.com/login/oauth/access_token"  # noqa: S105 — a URL
GITHUB_USER_URL = "https://api.github.com/user"
GITHUB_API = "https://api.github.com"
RAW_URL = "https://raw.githubusercontent.com/{repo}/{ref}/{path}"
#: Open connections the shared raw-host client keeps (F14-T27): one per prefetch worker, and more.
RAW_CONNECTIONS = 32
API_ACCEPT = "application/vnd.github+json"
API_VERSION = "2022-11-28"
TIMEOUT_S = 10.0
#: The compare API lists at most this many changed files for a whole comparison (its docs);
#: a list this long may be truncated, so ``changed_paths`` answers ``None`` for it.
COMPARE_FILES_MAX = 300
ARTIFACT_TIMEOUT_S = 30.0  # a result artifact is a zip from blob storage, not an API call
JWT_LIFETIME_S = 540  # GitHub caps an App JWT at ten minutes; stay inside it
JWT_BACKDATE_S = 60  # tolerate clock skew on GitHub's side
TOKEN_REFRESH_MARGIN_S = 300  # renew an installation token five minutes before it expires
BLOB_MODE = "100644"


class GitHostError(Exception):
    """The host refused or failed; the message is safe to log (no credential in it)."""


@dataclass(frozen=True)
class HostBudget:
    """What the host last said about the App's hourly budget (F07-T47): the ``X-RateLimit-*``
    headers GitHub puts on every API answer, and when they were read (unix seconds). ``None``
    fields are headers the answer did not carry."""

    remaining: int | None
    limit: int | None
    reset_at: float | None  # unix seconds; when the budget refills
    read_at: float  # unix seconds; when this was seen

    @property
    def reset_iso(self) -> str | None:
        if self.reset_at is None:
            return None
        return datetime.fromtimestamp(self.reset_at, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


RATE_LIMIT_STATUSES = (403, 429)


def budget_from(headers: Mapping[str, str], *, read_at: float) -> HostBudget | None:
    """The budget an answer's headers carry, or ``None`` when it carries no ``remaining``."""
    remaining = _header_int(headers, "X-RateLimit-Remaining")
    if remaining is None:
        return None
    return HostBudget(
        remaining=remaining,
        limit=_header_int(headers, "X-RateLimit-Limit"),
        reset_at=_header_int(headers, "X-RateLimit-Reset"),
        read_at=read_at,
    )


def _header_int(headers: Mapping[str, str], name: str) -> int | None:
    raw = headers.get(name)
    if raw is None:
        return None
    try:
        return int(raw)
    except ValueError:
        return None


class RateLimitError(GitHostError):
    """The host refused the call because the App's budget is spent (F07-T47): a 403 or 429
    carrying ``X-RateLimit-Remaining: 0``, which is how GitHub answers a primary rate limit.
    Its own kind, so a route can answer "come back at the reset" instead of a bare 502."""

    def __init__(self, budget: HostBudget, call: str = "") -> None:
        self.budget = budget
        where = f"{call}: " if call else ""
        limit = f" of {budget.limit}" if budget.limit is not None else ""
        refills = f"; it refills at {budget.reset_iso}" if budget.reset_iso else ""
        super().__init__(
            f"{where}GitHub's rate limit for the App is spent (0{limit} calls remaining){refills}"
        )


@dataclass(frozen=True)
class GitHubUser:
    login: str
    id: int
    created_at: str


@dataclass(frozen=True)
class Fetched:
    status: int  # 200, 304 or the host's error status
    etag: str | None
    body: bytes | None


@dataclass(frozen=True)
class Author:
    """One side of a commit's attribution: the author who wrote it, or the committer who
    carried it (F07-R2). Both are sent explicitly — GitHub copies the author into the committer
    when only one is given, which would make the contributor both."""

    name: str
    email: str
    date: str  # ISO 8601 with a Z suffix, as the api renders timestamps

    def as_dict(self) -> dict[str, str]:
        return {"name": self.name, "email": self.email, "date": self.date}


@dataclass(frozen=True)
class PullRequest:
    number: int
    url: str


@dataclass(frozen=True)
class OpenPullRequest:
    """One entry of the repository's open pull-request listing (F07-T47): enough to say a pull
    request is still open and where its head is, read for the whole queue in one call."""

    number: int
    url: str
    head_sha: str
    #: F05-T18: what the merge actor's ``candidates`` reads of each entry, from the same listing:
    #: the head branch, the base branch, whether it is a draft, and whether the head is in this
    #: repository (a fork's is not the service's).
    head_ref: str = ""
    base_ref: str = "main"
    draft: bool = False
    same_repo: bool = True
    #: F07-T80: the host's ``updated_at`` for the pull request (any push, comment or label moves
    #: it), from the same listing; ``None`` when the host did not say.
    updated_at: str | None = None


@dataclass(frozen=True)
class WorkflowRun:
    """One Actions run, as much of it as the polling state machine needs (F06-R5)."""

    id: int
    status: str  # queued | in_progress | completed (GitHub's vocabulary, not ours)
    conclusion: str | None  # success | failure | cancelled | … , only once completed
    url: str

    @property
    def completed(self) -> bool:
        return self.status == "completed"

    @property
    def succeeded(self) -> bool:
        return self.completed and self.conclusion == "success"


#: The graph's gate workflow and the prefix of its step 9 job (``.github/workflows/gate.yml``). A
#: review is a job of the same run, so a red run alone does not say the sandbox failed (F07-T22).
GATE_WORKFLOW = "gate"
STEP9_JOB_PREFIX = "step 9"
JOB_KEYS = ("name", "status", "conclusion")


@dataclass(frozen=True)
class PullRequestState:
    """A pull request's live state as the App reads it (F07-T16): open or closed, merged, what
    GitHub says about mergeability, the Actions runs on its head commit and its reviews.

    ``runs`` are ``{name, status, conclusion, url}`` and ``reviews`` ``{login, state}``, in
    GitHub's vocabulary — the service reports them and decides nothing from them. Every run
    carries ``jobs`` (F07-T42): ``{name, status, conclusion}`` of its latest attempt for a gate run
    that failed or has not finished on an open pull request, which is what tells a failed sandbox
    from a review not yet given, and ``[]`` for every other run, whose jobs are not read.
    """

    number: int
    url: str
    state: str  # open | closed
    merged: bool
    mergeable_state: str  # clean | blocked | behind | dirty | unknown | …
    head_sha: str
    merge_commit_sha: str | None
    runs: tuple[dict[str, Any], ...] = ()
    reviews: tuple[dict[str, Any], ...] = ()
    #: F05-T18: when the host says it merged, and when it closed (merged or not), in the host's
    #: own timestamps: what a record is closed with, instead of the time somebody first asked.
    merged_at: str | None = None
    closed_at: str | None = None

    @property
    def finished(self) -> bool:
        """Merged or closed: nothing about it will change that the service reports."""
        return self.merged or self.state == "closed"

    @property
    def waiting_on(self) -> str | None:
        """F07-T22: the one thing an open pull request waits for — ``gate`` (the run has not
        finished), ``step9-review`` (the sandbox passed and only the review job is red),
        ``gate-failed`` (nothing: the submission itself was refused), ``conflict`` (it conflicts
        with ``main`` and cannot merge as it stands, F07-T32), ``branch-update`` or ``merge`` —
        and ``None`` once it is merged or closed. Read from the newest gate run; a
        failed run whose jobs could not be read says ``gate-failed``, the run's own word."""
        if self.finished:
            return None
        if self.mergeable_state == "dirty":
            return "conflict"  # F07-T32: it can never merge as it stands; #150 said "merge"
        gate = next((r for r in self.runs if r.get("name") == GATE_WORKFLOW), None)
        if gate is None:
            return "gate"
        conclusion = gate.get("conclusion")
        if gate.get("status") != "completed":
            # F07-T32: the host reports a run complete minutes after its jobs end, so the jobs
            # are the gate's word while the run's own status lags.
            jobs = gate.get("jobs") or ()
            if not jobs or any(j.get("status") != "completed" for j in jobs):
                return "gate"
            red = any(j.get("conclusion") == "failure" for j in jobs)
            conclusion = "failure" if red else "success"
        if conclusion != "success":
            failed = [j for j in gate.get("jobs") or () if j.get("conclusion") == "failure"]
            only_review = bool(failed) and all(
                str(j.get("name") or "").startswith(STEP9_JOB_PREFIX) for j in failed
            )
            return "step9-review" if only_review else "gate-failed"
        return "branch-update" if self.mergeable_state == "behind" else "merge"

    def as_dict(self) -> dict[str, Any]:
        return {
            "waiting_on": self.waiting_on,
            "number": self.number,
            "url": self.url,
            "state": self.state,
            "merged": self.merged,
            "mergeable_state": self.mergeable_state,
            "head_sha": self.head_sha,
            "merge_commit_sha": self.merge_commit_sha,
            "runs": [dict(r) for r in self.runs],
            "reviews": [dict(r) for r in self.reviews],
        }


class GitHost(Protocol):
    def exchange_code(self, code: str, *, redirect_uri: str) -> GitHubUser:
        """Trade the OAuth ``code`` for the user's login and creation date; the access token
        is discarded before this returns (R3)."""
        ...

    def head_sha(self, repo: str, branch: str) -> str:
        """The commit ``branch`` points to, read without a CDN in between (F05-T13)."""
        ...

    def fetch_raw(self, repo: str, ref: str, path: str, *, etag: str | None) -> Fetched:
        """Read a committed file, honoring ``If-None-Match`` (R9)."""
        ...

    def list_dir(self, repo: str, ref: str, path: str) -> list[str] | None:
        """The names of the files directly under ``path`` at ``ref``, sorted; ``None`` when
        there is no such directory (F09-R6: a node's ``attempts/`` and ``annex/`` are listed,
        never guessed)."""
        ...

    def list_tree(self, repo: str, ref: str) -> dict[str, dict[str, str]] | None:
        """Every directory of the tree at ``ref`` that holds files, mapped to the names of the
        files directly under it, sorted, each with its blob sha (F14-T38), in one call; ``None``
        when the host truncated the tree, so the caller does without one (F14-T33)."""
        ...

    def last_commit(self, repo: str, ref: str, path: str) -> str | None:
        """The newest commit reachable from ``ref`` that touched ``path``, a file or a
        directory (F06-T18: which commit wrote a target's products, and which last changed its
        nodes); ``None`` when no commit touched it; a ``GitHostError`` when it cannot be asked.
        Read-only."""
        ...

    def is_ancestor(self, repo: str, ancestor: str, commit: str) -> bool:
        """Whether ``commit`` is ``ancestor`` or descends from it in ``repo`` (F08-T26: does a
        target's pinned gate understand use lines). ``False`` when the host knows neither
        commit; a ``GitHostError`` when it cannot be asked. Read-only."""
        ...

    def changed_paths(self, repo: str, base: str, head: str) -> list[str] | None:
        """Every path the diff from ``base`` to ``head`` adds, modifies, removes or renames (both
        names of a rename), so a caller can tell a words-only change from one to a node's
        statement (F06-T18's window). ``None`` when the list may be incomplete (GitHub shows at
        most 300 files); a ``GitHostError`` when it cannot be asked. Read-only."""
        ...

    def push_branch(  # noqa: PLR0913 — one argument per part of the commit being made
        self,
        repo: str,
        branch: str,
        files: Mapping[str, str],
        *,
        base: str,
        message: str,
        author: Author | None = None,
        committer: Author | None = None,
        replace: bool = False,
    ) -> str:
        """Create ``branch`` from ``base`` with ``files`` added, returning the commit sha. With
        ``replace`` the branch already exists and is moved to the new commit (F07-T36: a branch
        the service opened, rebuilt from ``base``); nothing else is ever force-moved.

        The tree is the base branch's tree plus these paths, so the branch carries the scratch
        repository's own workflow as ``base`` has it — the api never pushes runnable code
        (F06-R3, §7). ``author`` is who wrote it and ``committer`` is who carried it; both must
        be given, because GitHub copies the author into the committer otherwise (F07-R2).
        """
        ...

    def open_pull_request(
        self, repo: str, *, head: str, base: str, title: str, body: str
    ) -> PullRequest:
        """Open a pull request from ``head`` into ``base`` (F07-R2). The App never merges it."""
        ...

    def close_pull_request(self, repo: str, number: int) -> str | None:
        """Close pull request ``number`` unmerged (F07-T43, a holder's withdrawal; Pull requests:
        write, held since F07). Answers the head branch when it lives in ``repo`` — the branch the
        service pushed — and ``None`` when the head is elsewhere (a fork), so it is never deleted.
        The App never merges (F07-R2); this is the only other state change it makes to a PR."""
        ...

    def delete_branch(self, repo: str, branch: str) -> bool:
        """Delete ``branch`` (Contents: write, held since F07). ``True`` when it was deleted,
        ``False`` when the host has no such branch — a withdrawal repeated is not an error."""
        ...

    def dispatch_workflow(
        self, repo: str, workflow: str, *, ref: str, inputs: Mapping[str, str]
    ) -> None:
        """``workflow_dispatch`` the named workflow file at ``ref`` (F06-R3)."""
        ...

    def find_run(self, repo: str, workflow: str, *, branch: str) -> WorkflowRun | None:
        """The most recent run of ``workflow`` on ``branch``; ``None`` while there is none."""
        ...

    def download_artifact(self, repo: str, run_id: int, name: str) -> bytes | None:
        """The named artifact's zip, or ``None`` when the run produced no such artifact."""
        ...

    def latest_artifact(self, repo: str, run_id: int, prefix: str) -> bytes | None:
        """The newest artifact of the run whose name starts with ``prefix``, or ``None``."""
        ...

    def get_pull_request(self, repo: str, number: int) -> PullRequestState | None:
        """A pull request's live state, its reviews and the runs on its head commit, read as the
        App (F07-T16); ``None`` when the host has no such pull request. Read-only."""
        ...

    def list_open_pull_requests(self, repo: str) -> list[OpenPullRequest]:
        """Every open pull request of ``repo``, as the App, in one listing call per page of 100
        (F07-T47): the queue's open set, so the snapshot costs one call rather than one per
        record. Read-only."""
        ...

    def budget(self) -> HostBudget | None:
        """The App's budget as the host last reported it on any API answer (F07-T47), or
        ``None`` when no answer has been seen since the process started."""
        ...

    def comment_on_pull_request(self, repo: str, number: int, body: str) -> None:
        """Post ``body`` as a comment on pull request ``number``, as the App (F07-T64): the
        reason the service gives on the host before it closes or rewrites a pull request it
        opened. Pull requests: write covers it (the issue-comments endpoint, which serves pull
        requests too)."""
        ...

    def comment_on_issue(self, repo: str, number: int, body: str) -> None:
        """Post ``body`` as a comment on issue ``number``, as the App (F26-Q17): a review's
        tracking issue takes the notice of questions waiting. Issues: write, which the pull
        requests permission does not cover on a plain issue."""
        ...


#: F06-T12: what each call's installation token may do. A token request names the one repository
#: and exactly these permissions, so a read's token cannot write and no token reaches a repository
#: its call is not for (an empty request is the App's whole grant on every installed repository).
#: Metadata: read is implied by GitHub on every token. Each set is a sorted tuple of pairs, so it
#: can key the token cache.
Permissions = tuple[tuple[str, str], ...]
CONTENTS_READ: Permissions = (("contents", "read"),)  # refs, the Contents API, compare
CONTENTS_WRITE: Permissions = (("contents", "write"),)  # the Git Data API: trees, commits, refs
PULLS_READ: Permissions = (("pull_requests", "read"),)  # the open listing
PULLS_WRITE: Permissions = (("pull_requests", "write"),)  # open and close a pull request
ISSUES_WRITE: Permissions = (("issues", "write"),)  # a review's tracking issue (F26-Q17)
PULL_STATE: Permissions = (("actions", "read"), ("pull_requests", "read"))  # pull, reviews, runs
ACTIONS_READ: Permissions = (("actions", "read"),)  # runs, jobs, artifacts
ACTIONS_WRITE: Permissions = (("actions", "write"),)  # workflow_dispatch


class HttpxGitHost:
    def __init__(
        self, *, client_id: str, client_secret: str, app_id: str = "", private_key: str = ""
    ) -> None:
        self._client_id = client_id
        self._client_secret = client_secret
        self._app_id = app_id
        self._private_key = private_key
        # (repo, permissions) -> (installation access token, unix expiry). Memory only: never
        # stored (C8). F06-T12: one token per permission set, never shared between sets.
        self._installation_tokens: dict[tuple[str, Permissions], tuple[str, float]] = {}
        # F07-T39: the snapshot's lookups run on a pool, so a cold process asks for the token
        # from several threads at once; one mints it and the rest read the cache.
        self._token_lock = threading.Lock()
        # F07-T47: the budget the host last reported, from the headers of any API answer.
        self._budget: HostBudget | None = None
        # F14-T27: one client for the raw host, kept for the process. A client per file paid a
        # fresh SSL context and TLS handshake on every read, which on a Lambda's fraction of a
        # vCPU made 443 graph.json reads outrun 29 s even across 16 threads.
        self._raw: httpx.Client | None = None
        self._raw_lock = threading.Lock()

    def _raw_client(self) -> httpx.Client:
        with self._raw_lock:
            if self._raw is None:
                self._raw = httpx.Client(
                    timeout=TIMEOUT_S,
                    limits=httpx.Limits(max_connections=RAW_CONNECTIONS),
                )
            return self._raw

    def budget(self) -> HostBudget | None:
        return self._budget

    def _observe(self, resp: httpx.Response) -> None:
        """F07-T47: a response hook on every App-authenticated client. The answer's
        ``X-RateLimit-*`` headers are the budget's latest reading, and a 403 or 429 with none
        remaining is the host refusing for budget, raised as its own kind before any caller
        reads the status, so no route mistakes it for a permission or a transient."""
        budget = budget_from(resp.headers, read_at=time.time())
        if budget is None:
            return
        self._budget = budget
        if resp.status_code in RATE_LIMIT_STATUSES and budget.remaining == 0:
            raise RateLimitError(budget, f"{resp.request.method} {_path(str(resp.request.url))}")

    def exchange_code(self, code: str, *, redirect_uri: str) -> GitHubUser:
        with httpx.Client(timeout=TIMEOUT_S, headers={"Accept": "application/json"}) as http:
            try:
                exchange = http.post(
                    GITHUB_TOKEN_URL,
                    data={
                        "client_id": self._client_id,
                        "client_secret": self._client_secret,
                        "code": code,
                        "redirect_uri": redirect_uri,
                    },
                )
            except httpx.HTTPError as exc:
                msg = f"GitHub token exchange failed: {type(exc).__name__}"
                raise GitHostError(msg) from exc
            # Status first, then the body, and the body only through a guard: an edge proxy's
            # HTML 502 must become a GitHostError naming the call, never a JSONDecodeError
            # escaping to the boundary as a 500 (C7; F05-Q7).
            if exchange.status_code != 200:
                msg = f"GitHub refused the code: {_error_field(exchange, exchange.status_code)}"
                raise GitHostError(msg)
            payload = _json(exchange, "the token exchange") if exchange.content else {}
            access_token = payload.get("access_token")
            if not access_token:
                msg = f"GitHub refused the code: {payload.get('error', exchange.status_code)}"
                raise GitHostError(msg)
            try:
                user = http.get(
                    GITHUB_USER_URL, headers={"Authorization": f"Bearer {access_token}"}
                )
            except httpx.HTTPError as exc:
                msg = f"GitHub user lookup failed: {type(exc).__name__}"
                raise GitHostError(msg) from exc
            finally:
                del access_token  # one request, then gone (D-23)
        if user.status_code != 200:
            msg = f"GitHub user lookup returned {user.status_code}"
            raise GitHostError(msg)
        doc = _json(user, "the user lookup")
        try:
            return GitHubUser(
                login=str(doc["login"]), id=int(doc["id"]), created_at=str(doc["created_at"])
            )
        except (KeyError, TypeError, ValueError) as exc:
            msg = "GitHub user document is missing login, id or created_at"
            raise GitHostError(msg) from exc

    def head_sha(self, repo: str, branch: str) -> str:
        """The commit ``branch`` points to, from the API as the App (F05-T13). Not the raw host:
        that is a CDN which caches a branch path for minutes, and the point is to see past it."""
        with self._api(repo, CONTENTS_READ) as http:
            ref = _json(_send(http, "GET", f"{GITHUB_API}/repos/{repo}/git/ref/heads/{branch}"))
        sha = str((ref.get("object") or {}).get("sha") or "")
        if not sha:
            msg = f"{repo} has no {branch} branch"
            raise GitHostError(msg)
        return sha

    def fetch_raw(self, repo: str, ref: str, path: str, *, etag: str | None) -> Fetched:
        url = RAW_URL.format(repo=repo, ref=ref, path=path)
        headers = {"If-None-Match": etag} if etag else {}
        try:
            resp = self._raw_client().get(url, headers=headers)
        except httpx.HTTPError as exc:
            msg = f"fetching {path} from {repo}@{ref} failed: {type(exc).__name__}"
            raise GitHostError(msg) from exc
        if resp.status_code == 304:
            return Fetched(304, etag, None)
        if resp.status_code != 200:
            return Fetched(resp.status_code, None, None)
        return Fetched(200, resp.headers.get("ETag"), resp.content)

    def list_dir(self, repo: str, ref: str, path: str) -> list[str] | None:
        """The Contents API as the App (F09-R6): the raw host serves files, not listings, and
        the App's installation token has the rate budget an anonymous call lacks."""
        with self._api(repo, CONTENTS_READ) as http:
            try:
                resp = http.get(f"{GITHUB_API}/repos/{repo}/contents/{path}", params={"ref": ref})
            except httpx.HTTPError as exc:
                msg = f"listing {path} in {repo}@{ref} failed: {type(exc).__name__}"
                raise GitHostError(msg) from exc
        if resp.status_code == 404:
            return None
        if resp.status_code != 200:
            msg = f"GET /repos/{repo}/contents/{path} returned {resp.status_code}"
            raise GitHostError(msg)
        try:
            entries = resp.json()
        except ValueError as exc:
            msg = f"GitHub returned a non-JSON body for the listing of {path}"
            raise GitHostError(msg) from exc
        if not isinstance(entries, list):  # a file's path answers with an object
            return None
        return sorted(
            str(e["name"]) for e in entries if isinstance(e, dict) and e.get("type") == "file"
        )

    def list_tree(self, repo: str, ref: str) -> dict[str, dict[str, str]] | None:
        """The Git Trees API, recursive, as the App (F14-T33): one call for the whole graph,
        where a directory-by-directory walk costs one Contents call per directory."""
        with self._api(repo, CONTENTS_READ) as http:
            resp = _send(
                http,
                "GET",
                f"{GITHUB_API}/repos/{repo}/git/trees/{ref}",
                params={"recursive": "1"},
            )
        doc = _json(resp, f"GET /repos/{repo}/git/trees/{ref}")
        if doc.get("truncated") is not False:
            return None
        entries = doc.get("tree")
        if not isinstance(entries, list):
            msg = f"GET /repos/{repo}/git/trees/{ref} carried no tree"
            raise GitHostError(msg)
        dirs: dict[str, dict[str, str]] = {}
        for e in entries:
            if not isinstance(e, dict) or e.get("type") != "blob":
                continue
            parent, _, name = str(e.get("path", "")).rpartition("/")
            dirs.setdefault(parent, {})[name] = str(e.get("sha") or "")
        return {d: dict(sorted(names.items())) for d, names in dirs.items()}

    def last_commit(self, repo: str, ref: str, path: str) -> str | None:
        """The list-commits API filtered by path, newest first, one entry (F06-T18), as the App
        for the installation token's rate budget. An empty list is "nothing touched it"."""
        with self._api(repo, CONTENTS_READ) as http:
            resp = _send(
                http,
                "GET",
                f"{GITHUB_API}/repos/{repo}/commits",
                params={"sha": ref, "path": path, "per_page": 1},
            )
        try:
            commits = resp.json()
        except ValueError as exc:
            msg = f"GitHub returned a non-JSON body for the commits touching {path}"
            raise GitHostError(msg) from exc
        if not isinstance(commits, list):
            msg = f"GitHub returned no commit list for {path}"
            raise GitHostError(msg)
        if not commits:
            return None
        sha = commits[0].get("sha") if isinstance(commits[0], dict) else None
        if not isinstance(sha, str) or not sha:
            msg = f"GitHub returned a commit without a sha for {path}"
            raise GitHostError(msg)
        return sha

    def is_ancestor(self, repo: str, ancestor: str, commit: str) -> bool:
        """The compare API (``GET /repos/{repo}/compare/{ancestor}...{commit}``): ``identical``
        or ``ahead`` means ``commit`` contains ``ancestor``. As the App where it is installed on
        ``repo``; the network repository is public, so otherwise unauthenticated. One call per
        pair for the life of the process: the caller caches it, since ancestry never changes."""
        url = f"{GITHUB_API}/repos/{repo}/compare/{ancestor}...{commit}"
        params = {"per_page": 1}  # the status is all that is read; the commit list is not
        try:
            http = self._api(repo, CONTENTS_READ)
        except GitHostError:
            http = httpx.Client(
                timeout=TIMEOUT_S,
                headers={"Accept": API_ACCEPT, "X-GitHub-Api-Version": API_VERSION},
            )
        with http:
            try:
                resp = http.get(url, params=params)
            except httpx.HTTPError as exc:
                msg = f"GET {_path(url)} failed: {type(exc).__name__}"
                raise GitHostError(msg) from exc
        if resp.status_code == 404:
            return False
        if resp.status_code != 200:
            msg = f"GET {_path(url)} returned {resp.status_code}"
            raise GitHostError(msg)
        return _json(resp, "the commit comparison").get("status") in ("identical", "ahead")

    def changed_paths(self, repo: str, base: str, head: str) -> list[str] | None:
        """The compare API (``GET /repos/{repo}/compare/{base}...{head}``), as ``is_ancestor``
        asks it, read for its ``files``: the docs say the list is shown on the first page only
        and holds at most 300 files for the whole comparison, so 300 or more, or no list at all,
        is ``None`` (the caller stays conservative, C7). ``per_page=1`` pages the commits only.
        As the App, for the installation token's rate budget."""
        url = f"{GITHUB_API}/repos/{repo}/compare/{base}...{head}"
        with self._api(repo, CONTENTS_READ) as http:
            resp = _send(http, "GET", url, params={"per_page": 1})
        doc = _json(resp, "the commit comparison")
        files = doc.get("files")
        if not isinstance(files, list) or len(files) >= COMPARE_FILES_MAX:
            return None
        paths: list[str] = []
        for entry in files:
            name = entry.get("filename") if isinstance(entry, dict) else None
            if not isinstance(name, str) or not name:
                msg = f"GitHub returned a changed file without a name comparing {base[:12]}"
                raise GitHostError(msg)
            paths.append(name)
            previous = entry.get("previous_filename")
            if isinstance(previous, str) and previous:
                paths.append(previous)
        return paths

    # --- as the GitHub App (F06-R3, R5) ---------------------------------------------------------

    def _app_jwt(self) -> str:
        """An RS256 JWT signed with the App's private key (C8 item 3; F06-Q5)."""
        if not self._app_id or not self._private_key:
            msg = "the GitHub App id and private key are not configured"
            raise GitHostError(msg)
        try:
            key = serialization.load_pem_private_key(
                self._private_key.encode("utf-8"), password=None
            )
        except (ValueError, TypeError) as exc:
            # The message is the exception's type alone: a key-parsing error must not echo key
            # material into a log (C8).
            msg = f"the GitHub App private key cannot be read: {type(exc).__name__}"
            raise GitHostError(msg) from exc
        if not isinstance(key, rsa.RSAPrivateKey):
            msg = "the GitHub App private key is not an RSA key"
            raise GitHostError(msg)
        now = int(time.time())
        header = {"alg": "RS256", "typ": "JWT"}
        claims = {
            "iat": now - JWT_BACKDATE_S,
            "exp": now + JWT_LIFETIME_S,
            "iss": self._app_id,
        }
        signing_input = b".".join(
            _b64url(json.dumps(part, separators=(",", ":")).encode()) for part in (header, claims)
        )
        signature = key.sign(signing_input, padding.PKCS1v15(), hashes.SHA256())
        return (signing_input + b"." + _b64url(signature)).decode("ascii")

    def _installation_token(self, repo: str, permissions: Permissions) -> str:
        """The App's installation access token for ``repo`` with ``permissions`` and nothing
        more (F06-T12), cached per (repo, permissions) until it nearly expires. Minted under a
        lock, so threads that arrive together mint one token (F07-T39)."""
        with self._token_lock:
            return self._installation_token_locked(repo, permissions)

    def _installation_token_locked(self, repo: str, permissions: Permissions) -> str:
        cached = self._installation_tokens.get((repo, permissions))
        if cached is not None and cached[1] - TOKEN_REFRESH_MARGIN_S > time.time():
            return cached[0]
        jwt = self._app_jwt()
        headers = {
            "Authorization": f"Bearer {jwt}",
            "Accept": API_ACCEPT,
            "X-GitHub-Api-Version": API_VERSION,
        }
        with httpx.Client(
            timeout=TIMEOUT_S, headers=headers, event_hooks={"response": [self._observe]}
        ) as http:
            installation = _json(_send(http, "GET", f"{GITHUB_API}/repos/{repo}/installation"))
            installation_id = installation.get("id")
            if not installation_id:
                msg = f"the GitHub App is not installed on {repo}"
                raise GitHostError(msg)
            issued = _json(
                _send(
                    http,
                    "POST",
                    f"{GITHUB_API}/app/installations/{installation_id}/access_tokens",
                    json={
                        "repositories": [repo.split("/", 1)[-1]],
                        "permissions": dict(permissions),
                    },
                )
            )
        token = str(issued.get("token") or "")
        if not token:
            msg = f"GitHub issued no installation token for {repo}"
            raise GitHostError(msg)
        # An installation token lives an hour; trust the margin rather than parsing expires_at.
        self._installation_tokens[(repo, permissions)] = (token, time.time() + 3600)
        return token

    def _api(self, repo: str, permissions: Permissions) -> httpx.Client:
        """A client carrying an installation token for ``repo`` scoped to ``permissions``
        (F06-T12). The token is in memory and in this header only — never in a store, a response
        or a log (C8)."""
        return httpx.Client(
            timeout=TIMEOUT_S,
            headers={
                "Authorization": f"Bearer {self._installation_token(repo, permissions)}",
                "Accept": API_ACCEPT,
                "X-GitHub-Api-Version": API_VERSION,
            },
            event_hooks={"response": [self._observe]},  # F07-T47: the budget, every answer
        )

    def push_branch(  # noqa: PLR0913 — one argument per part of the commit being made
        self,
        repo: str,
        branch: str,
        files: Mapping[str, str],
        *,
        base: str,
        message: str,
        author: Author | None = None,
        committer: Author | None = None,
        replace: bool = False,
    ) -> str:
        with self._api(repo, CONTENTS_WRITE) as http:
            ref = _json(_send(http, "GET", f"{GITHUB_API}/repos/{repo}/git/ref/heads/{base}"))
            base_sha = str(ref.get("object", {}).get("sha") or "")
            if not base_sha:
                msg = f"{repo} has no {base} branch to base a job on"
                raise GitHostError(msg)
            base_commit = _json(
                _send(http, "GET", f"{GITHUB_API}/repos/{repo}/git/commits/{base_sha}")
            )
            tree = _json(
                _send(
                    http,
                    "POST",
                    f"{GITHUB_API}/repos/{repo}/git/trees",
                    json={
                        "base_tree": base_commit["tree"]["sha"],
                        "tree": [
                            {"path": path, "mode": BLOB_MODE, "type": "blob", "content": content}
                            for path, content in sorted(files.items())
                        ],
                    },
                )
            )
            payload: dict[str, Any] = {
                "message": message,
                "tree": tree["sha"],
                "parents": [base_sha],
            }
            if author is not None:
                payload["author"] = author.as_dict()
            if committer is not None:
                # Named, not omitted: the Git Data API copies the author into the committer when
                # none is given, so leaving it out made the contributor the committer too — the
                # opposite of R2. Checked against the live host, not assumed (F07-T6).
                payload["committer"] = committer.as_dict()
            commit = _json(
                _send(http, "POST", f"{GITHUB_API}/repos/{repo}/git/commits", json=payload)
            )
            if replace:
                _send(
                    http,
                    "PATCH",
                    f"{GITHUB_API}/repos/{repo}/git/refs/heads/{branch}",
                    json={"sha": commit["sha"], "force": True},
                )
            else:
                _send(
                    http,
                    "POST",
                    f"{GITHUB_API}/repos/{repo}/git/refs",
                    json={"ref": f"refs/heads/{branch}", "sha": commit["sha"]},
                )
        return str(commit["sha"])

    def open_pull_request(
        self, repo: str, *, head: str, base: str, title: str, body: str
    ) -> PullRequest:
        with self._api(repo, PULLS_WRITE) as http:
            doc = _json(
                _send(
                    http,
                    "POST",
                    f"{GITHUB_API}/repos/{repo}/pulls",
                    json={"head": head, "base": base, "title": title, "body": body},
                )
            )
        return PullRequest(number=int(doc["number"]), url=str(doc.get("html_url") or ""))

    def close_pull_request(self, repo: str, number: int) -> str | None:
        with self._api(repo, PULLS_WRITE) as http:
            doc = _json(
                _send(
                    http,
                    "PATCH",
                    f"{GITHUB_API}/repos/{repo}/pulls/{number}",
                    json={"state": "closed"},
                ),
                f"pull request #{number}",
            )
        head = doc.get("head")
        if not isinstance(head, dict):
            return None
        head_repo = head.get("repo")
        full_name = head_repo.get("full_name") if isinstance(head_repo, dict) else None
        ref = head.get("ref")
        return str(ref) if ref and full_name == repo else None

    def delete_branch(self, repo: str, branch: str) -> bool:
        url = f"{GITHUB_API}/repos/{repo}/git/refs/heads/{branch}"
        with self._api(repo, CONTENTS_WRITE) as http:
            try:
                resp = http.request("DELETE", url)
            except httpx.HTTPError as exc:
                msg = f"DELETE {_path(url)} failed: {type(exc).__name__}"
                raise GitHostError(msg) from exc
        if resp.status_code in (404, 422):  # "Reference does not exist": already gone
            return False
        if resp.status_code >= 400:
            detail = _error_field(resp, "", field="message")
            msg = (
                f"DELETE {_path(url)} returned {resp.status_code}{': ' + detail if detail else ''}"
            )
            raise GitHostError(msg)
        return True

    def dispatch_workflow(
        self, repo: str, workflow: str, *, ref: str, inputs: Mapping[str, str]
    ) -> None:
        with self._api(repo, ACTIONS_WRITE) as http:
            _send(
                http,
                "POST",
                f"{GITHUB_API}/repos/{repo}/actions/workflows/{workflow}/dispatches",
                json={"ref": ref, "inputs": dict(inputs)},
            )

    def find_run(self, repo: str, workflow: str, *, branch: str) -> WorkflowRun | None:
        with self._api(repo, ACTIONS_READ) as http:
            page = _json(
                _send(
                    http,
                    "GET",
                    f"{GITHUB_API}/repos/{repo}/actions/workflows/{workflow}/runs",
                    params={"branch": branch, "per_page": 1},
                )
            )
        runs = page.get("workflow_runs") or []
        if not runs:
            return None
        run = runs[0]
        return WorkflowRun(
            id=int(run["id"]),
            status=str(run.get("status") or ""),
            conclusion=str(run["conclusion"]) if run.get("conclusion") else None,
            url=str(run.get("html_url") or ""),
        )

    def latest_artifact(self, repo: str, run_id: int, prefix: str) -> bytes | None:
        """The newest artifact of the run whose name starts with ``prefix`` (F07-T26): the gate
        names its verdict ``gate-<pr>-<attempt>``, and only the run knows its attempt."""
        with self._api(repo, ACTIONS_READ) as http:
            listing = _json(
                _send(http, "GET", f"{GITHUB_API}/repos/{repo}/actions/runs/{run_id}/artifacts")
            )
            matching = [
                a
                for a in listing.get("artifacts") or []
                if isinstance(a, dict) and str(a.get("name") or "").startswith(prefix)
            ]
            if not matching:
                return None
            found = max(matching, key=lambda a: int(a.get("id") or 0))
            http.timeout = httpx.Timeout(ARTIFACT_TIMEOUT_S)
            zipped = _send(  # as download_artifact: the redirect drops Authorization (C8)
                http,
                "GET",
                f"{GITHUB_API}/repos/{repo}/actions/artifacts/{found['id']}/zip",
                follow_redirects=True,
            )
        return zipped.content

    def download_artifact(self, repo: str, run_id: int, name: str) -> bytes | None:
        with self._api(repo, ACTIONS_READ) as http:
            listing = _json(
                _send(http, "GET", f"{GITHUB_API}/repos/{repo}/actions/runs/{run_id}/artifacts")
            )
            found = next(
                (a for a in listing.get("artifacts") or [] if str(a.get("name")) == name), None
            )
            if found is None:
                return None
            http.timeout = httpx.Timeout(ARTIFACT_TIMEOUT_S)
            # This redirects to blob storage with a signed URL. Following it is safe because
            # httpx strips Authorization on a cross-origin redirect, so the installation token
            # is not handed to a storage host that has no business seeing it (C8).
            zipped = _send(
                http,
                "GET",
                f"{GITHUB_API}/repos/{repo}/actions/artifacts/{found['id']}/zip",
                follow_redirects=True,
            )
        return zipped.content

    def get_pull_request(self, repo: str, number: int) -> PullRequestState | None:
        """Three reads as the App (F07-T16): ``pulls/{n}`` (Pull requests: read, held for
        opening them), its ``reviews``, and ``actions/runs?head_sha=`` (Actions: read, held since
        F06) — not the check-runs API, whose Checks permission C8 does not list. One page of
        each (100 items) is Stage 0's volume."""
        base = f"{GITHUB_API}/repos/{repo}"
        with self._api(repo, PULL_STATE) as http:
            try:
                resp = http.get(f"{base}/pulls/{number}")
            except httpx.HTTPError as exc:
                msg = f"GET /repos/{repo}/pulls/{number} failed: {type(exc).__name__}"
                raise GitHostError(msg) from exc
            if resp.status_code == 404:
                return None
            if resp.status_code != 200:
                detail = _error_field(resp, "", field="message")
                msg = (
                    f"GET /repos/{repo}/pulls/{number} returned {resp.status_code}"
                    f"{': ' + detail if detail else ''}"
                )
                raise GitHostError(msg)
            pr = _json(resp, f"pull request #{number}")
            reviews = _json_list(
                _send(http, "GET", f"{base}/pulls/{number}/reviews", params={"per_page": 100}),
                f"the reviews of pull request #{number}",
            )
            head = pr.get("head")
            head_sha = str(head.get("sha") or "") if isinstance(head, dict) else ""
            page = (
                _json(
                    _send(
                        http,
                        "GET",
                        f"{base}/actions/runs",
                        params={"head_sha": head_sha, "per_page": 100},
                    )
                )
                if head_sha
                else {}
            )
            runs = [r for r in page.get("workflow_runs") or [] if isinstance(r, dict)]
            # F07-T22: one more read, and only where the run's colour is ambiguous.
            jobs: dict[Any, list[dict[str, Any]]] = {}
            if pr.get("state") == "open":
                for run in runs:
                    # a failed run (which job failed), or one the host has not called complete
                    # (whether its jobs have, F07-T32)
                    unfinished = run.get("status") != "completed"
                    if run.get("name") == GATE_WORKFLOW and (
                        run.get("conclusion") == "failure" or unfinished
                    ):
                        listing = _json(
                            _send(
                                http,
                                "GET",
                                f"{base}/actions/runs/{run.get('id')}/jobs",
                                params={"filter": "latest", "per_page": 100},
                            ),
                            f"the jobs of run {run.get('id')}",
                        )
                        jobs[run.get("id")] = [
                            {k: j.get(k) for k in JOB_KEYS}
                            for j in listing.get("jobs") or []
                            if isinstance(j, dict)
                        ]
        return PullRequestState(
            number=number,
            url=str(pr.get("html_url") or ""),
            state=str(pr.get("state") or ""),
            merged=bool(pr.get("merged")),
            mergeable_state=str(pr.get("mergeable_state") or "unknown"),
            head_sha=head_sha,
            merge_commit_sha=str(pr["merge_commit_sha"]) if pr.get("merge_commit_sha") else None,
            merged_at=str(pr["merged_at"]) if pr.get("merged_at") else None,
            closed_at=str(pr["closed_at"]) if pr.get("closed_at") else None,
            runs=tuple(
                {
                    "name": run.get("name"),
                    "status": run.get("status"),
                    "conclusion": run.get("conclusion"),
                    "url": run.get("html_url"),
                    # F07-T42: one shape, open or closed; [] where the jobs were not read
                    "jobs": jobs.get(run.get("id"), []),
                }
                for run in runs
            ),
            reviews=tuple(
                {
                    "login": (r.get("user") or {}).get("login")
                    if isinstance(r.get("user"), dict)
                    else None,
                    "state": r.get("state"),
                }
                for r in reviews
                if isinstance(r, dict)
            ),
        )

    def list_open_pull_requests(self, repo: str) -> list[OpenPullRequest]:
        """``GET /repos/{repo}/pulls?state=open`` as the App (F07-T47), a page of 100 at a time
        until a short page: one call for the whole queue at Stage 0's volume."""
        out: list[OpenPullRequest] = []
        with self._api(repo, PULLS_READ) as http:
            for page in range(1, LISTING_MAX_PAGES + 1):
                entries = _json_list(
                    _send(
                        http,
                        "GET",
                        f"{GITHUB_API}/repos/{repo}/pulls",
                        params={"state": "open", "per_page": LISTING_PAGE, "page": page},
                    ),
                    f"the open pull requests of {repo}",
                )
                for pr in entries:
                    if not isinstance(pr, dict) or pr.get("number") is None:
                        continue
                    out.append(open_pull_request_of(pr))
                if len(entries) < LISTING_PAGE:
                    break
        return out

    def comment_on_pull_request(self, repo: str, number: int, body: str) -> None:
        """``POST /repos/{repo}/issues/{number}/comments`` as the App (F07-T64). Pull requests:
        write covers the issue-comments endpoint on a pull request (F06-T12's scoping)."""
        with self._api(repo, PULLS_WRITE) as http:
            _send(
                http,
                "POST",
                f"{GITHUB_API}/repos/{repo}/issues/{number}/comments",
                json={"body": body},
            )

    def comment_on_issue(self, repo: str, number: int, body: str) -> None:
        """``POST /repos/{repo}/issues/{number}/comments`` on a plain issue, as the App, with a
        token scoped to Issues: write alone (F26-Q17; F06-T12's scoping)."""
        with self._api(repo, ISSUES_WRITE) as http:
            _send(
                http,
                "POST",
                f"{GITHUB_API}/repos/{repo}/issues/{number}/comments",
                json={"body": body},
            )


def open_pull_request_of(pr: dict[str, Any]) -> OpenPullRequest:
    """One entry of the host's open listing, with what the merge actor's ``candidates`` reads of
    it (F05-T18). A head whose repository the host no longer names (a deleted fork) is not this
    repository's."""
    head = pr.get("head") if isinstance(pr.get("head"), dict) else {}
    base = pr.get("base") if isinstance(pr.get("base"), dict) else {}
    assert isinstance(head, dict) and isinstance(base, dict)
    head_repo = (head.get("repo") or {}).get("full_name")
    base_repo = (base.get("repo") or {}).get("full_name")
    return OpenPullRequest(
        number=int(pr["number"]),
        url=str(pr.get("html_url") or ""),
        head_sha=str(head.get("sha") or ""),
        head_ref=str(head.get("ref") or ""),
        base_ref=str(base.get("ref") or ""),
        draft=bool(pr.get("draft")),
        same_repo=head_repo is not None and head_repo == base_repo,
        updated_at=str(pr["updated_at"]) if pr.get("updated_at") else None,
    )


LISTING_PAGE = 100
LISTING_MAX_PAGES = 10  # a thousand open pull requests is far beyond Stage 0's queue


def _b64url(raw: bytes) -> bytes:
    return base64.urlsafe_b64encode(raw).rstrip(b"=")


def _send(http: httpx.Client, method: str, url: str, **kwargs: Any) -> httpx.Response:
    """One GitHub API call. Every failure becomes a ``GitHostError`` naming the call, never the
    credential that made it (C8)."""
    try:
        resp = http.request(method, url, **kwargs)
    except httpx.HTTPError as exc:
        msg = f"{method} {_path(url)} failed: {type(exc).__name__}"
        raise GitHostError(msg) from exc
    if resp.status_code >= 400:
        detail = _error_field(resp, "", field="message")
        msg = f"{method} {_path(url)} returned {resp.status_code}{': ' + detail if detail else ''}"
        raise GitHostError(msg)
    return resp


def _json(resp: httpx.Response, call: str | None = None) -> dict[str, Any]:
    """The response body as an object, or a ``GitHostError`` naming the call (never the
    credential that made it). Every ``.json()`` in this module goes through here or through
    ``_error_field``: a body is untrusted input (conventions §4) and parsing it is guarded."""
    what = call or _path(str(resp.url))
    try:
        doc = resp.json()
    except ValueError as exc:
        msg = f"GitHub returned a non-JSON body for {what}"
        raise GitHostError(msg) from exc
    if not isinstance(doc, dict):
        msg = f"GitHub returned {type(doc).__name__}, not an object, for {what}"
        raise GitHostError(msg)
    return doc


def _json_list(resp: httpx.Response, call: str) -> list[Any]:
    """``_json`` for the endpoints that answer an array (a pull request's reviews)."""
    try:
        doc = resp.json()
    except ValueError as exc:
        msg = f"GitHub returned a non-JSON body for {call}"
        raise GitHostError(msg) from exc
    if not isinstance(doc, list):
        msg = f"GitHub returned {type(doc).__name__}, not an array, for {call}"
        raise GitHostError(msg)
    return doc


def _error_field(resp: httpx.Response, default: Any, *, field: str = "error") -> str:
    """The named field of an error body, for a message; ``default`` when the body is empty,
    not JSON, not an object or has no such field. Reading a diagnostic must never itself
    raise, so this guard swallows on purpose — the status is already the fact reported."""
    if not resp.content:
        return str(default)
    try:
        doc = resp.json()
    except ValueError:
        return str(default)
    if not isinstance(doc, dict) or not doc.get(field):
        return str(default)
    return str(doc[field])


def _path(url: str) -> str:
    return url.removeprefix(GITHUB_API)


def authorize_url(*, client_id: str, redirect_uri: str, state: str) -> str:
    """Where ``GET /auth/github/start`` sends the browser (R3)."""
    params = httpx.QueryParams(
        {"client_id": client_id, "redirect_uri": redirect_uri, "state": state}
    )
    return f"{GITHUB_AUTHORIZE_URL}?{params}"


def build(settings: Any) -> GitHost:
    return HttpxGitHost(
        client_id=settings.github_client_id or "",
        client_secret=settings.github_client_secret or "",
        app_id=settings.github_app_id or "",
        private_key=settings.github_private_key or "",
    )
