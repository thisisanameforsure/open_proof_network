"""Fakes for the api's seams (conventions §1, §2): ``FakeGitHost`` and ``FakeClock``.

The store's fake is ``opn_api.store.MemoryStore`` itself — the local runner uses it too. The
fake host returns the structured records the seam defines; it never imitates GitHub's wire
format. It holds a fake access token only so a test can assert the string never reaches a
store or a log (AC5).

F06 adds the App-authenticated half of the seam: the fake records every branch push and
dispatch, and a test drives the polling state machine by putting a run — and, when the run
completes, an artifact — where the fake will find it.

F13 adds ``FakeAxle``: it records every check it is asked for and answers from a script — a body,
or an ``AxleError`` — so a route test never reaches the hosted checker.
"""

from __future__ import annotations

import hashlib
import io
import json
import subprocess
import threading
import time
import zipfile
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import samples  # gate/tests is on the path (pyproject [tool.pytest.ini_options])
from precheck.job import sign_service  # the signing the scratch workflow itself calls
from starlette.testclient import TestClient

from opn_api import config, identity
from opn_api.app import create_app
from opn_api.axle import AxleAnswer, AxleError
from opn_api.githost import (
    Author,
    Fetched,
    GitHostError,
    GitHubUser,
    HostBudget,
    OpenPullRequest,
    PullRequest,
    PullRequestState,
    RateLimitError,
    WorkflowRun,
)
from opn_api.store import MemoryStore
from opn_gate import schemas

FIXTURES = Path(__file__).resolve().parent / "fixtures"
FAKE_ACCESS_TOKEN = "gho_FAKE_ACCESS_TOKEN_NEVER_STORED"  # noqa: S105 — a sentinel, not a secret
PRECHECK_KEY_PATH = "keys/precheck.pub"
# The fixture graph's tutorial node, and a proof shaped the way the gate's path check wants one.
TUTORIAL_NODE = "tutorial-and-swap"
PROOF_PREFIX = "targets/propositional/nodes/"
TUTORIAL_PROOF = "import Nodes.X.Context\n\ntheorem x : True := trivial\n"
#: F29-R5 (D-12 v3.44): the declarations every partial opens with — its approach and the licence
#: of its words — which the service holds a partial to before any precheck (``partial-unlabelled``).
#: Prefixed to a fixture partial whose subject is something else.
PARTIAL_HEADER = (
    "-- approach: the tutorial's own proof, filed as a partial\n-- licence: CC-BY-4.0\n"
)
#: The lines sit inside the proof body: a proof restates the statement's header byte for byte
#: (F00-R19), and a use line is read only directly after the imports (``layout.split_uses``).
TUTORIAL_PARTIAL = (
    "import Nodes.X.Context\n\ntheorem x : True := by\n"
    + "".join(f"  {line}\n" for line in PARTIAL_HEADER.splitlines())
    + "  trivial\n"
)
#: F06-T14: the ``Statement.lean`` every fixture node carries in the fake tree.
FIXTURE_STATEMENT = "theorem OpnFixture.{name} : True := by\n  sorry\n"


@dataclass
class FakeClock:
    current: datetime = field(default_factory=lambda: datetime(2026, 9, 9, 12, 0, 0, tzinfo=UTC))

    def now(self) -> datetime:
        return self.current

    def advance(self, **kwargs: int) -> None:
        self.current += timedelta(**kwargs)


@dataclass
class Push:
    repo: str
    branch: str
    files: dict[str, str]
    base: str
    message: str
    author: Author | None = None
    committer: Author | None = None
    replace: bool = False


@dataclass
class OpenedPr:
    repo: str
    head: str
    base: str
    title: str
    body: str


@dataclass
class Dispatch:
    repo: str
    workflow: str
    ref: str
    inputs: dict[str, str]


@dataclass
class Comment:
    repo: str
    number: int
    body: str
    closed_before: list[int]
    pushes_before: int
    #: ``pull`` through comment_on_pull_request, ``issue`` through comment_on_issue (F26-Q17).
    kind: str = "pull"


@dataclass
class FakeGitHost:
    users: dict[str, GitHubUser] = field(default_factory=dict)
    files: dict[str, bytes] = field(default_factory=dict)
    exchanges: list[str] = field(default_factory=list)
    fetches: list[tuple[str, str | None]] = field(default_factory=list)
    tree_calls: list[str] = field(default_factory=list)  # F14-T33: list_tree, by ref
    tree_truncated: bool = False  # F14-T33: the host answers "truncated" for the whole tree
    unreachable: bool = False
    access_token: str = FAKE_ACCESS_TOKEN
    # The App-authenticated half (F06-R3, R5).
    pushes: list[Push] = field(default_factory=list)
    pulls: list[OpenedPr] = field(default_factory=list)
    dispatches: list[Dispatch] = field(default_factory=list)
    runs: dict[str, WorkflowRun] = field(default_factory=dict)  # branch -> run
    artifacts: dict[tuple[int, str], bytes] = field(default_factory=dict)  # (run, name) -> zip
    artifact_reads: int = 0  # latest_artifact calls (F07-T26: one per head commit)
    artifact_prefixes: list[str] = field(default_factory=list)  # F22-T24: which artifact each read
    # F05-T13: where ``main`` is, per the API. Empty means the API cannot say, so the service
    # reads by branch name, which is what every test written before it expects.
    head: str = ""
    head_failure: str = ""
    head_reads: int = 0
    refs: list[str] = field(default_factory=list)
    #: F06-T8: paths a given ref does not carry, so a test can put a file on ``main`` that the
    #: commit the products were rendered from lacks.
    absent_at: dict[str, set[str]] = field(default_factory=dict)
    #: A file's content at one ref, over ``files`` (F07-T36: a branch's proof beside main's).
    files_at: dict[str, dict[str, bytes]] = field(default_factory=dict)
    artifact_failure: str = ""
    app_failure: str | None = None  # when set, every App call raises it (R10, AC12)
    lookup_failure: str | None = None  # when set, only find_run raises (C7: a transient outage)
    pr_failure: str | None = None  # when set, the branch pushes and the pull request does not
    # A pull request's live state (F07-T16): what set_pull_request_state seeded, by number; every
    # read is counted in pull_lookups, and pr_lookup_failure makes only that read raise (C7).
    pull_states: dict[int, dict[str, Any]] = field(default_factory=dict)
    pull_lookups: list[int] = field(default_factory=list)
    pr_lookup_failure: str | None = None
    #: F07-T43: every pull request closed and branch deleted through the App (a withdrawal).
    closed_pulls: list[int] = field(default_factory=list)
    deleted_branches: list[str] = field(default_factory=list)
    #: F07-T39: a lookup's latency, the numbers whose lookup alone fails, and how many lookups
    #: were in flight at once at most, so a test can see the snapshot's concurrency directly.
    pull_latency_s: float = 0.0
    pull_failures: set[int] = field(default_factory=set)
    pulls_in_flight: int = 0
    pulls_max_in_flight: int = 0
    _pull_lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    #: F07-T47: the budget the host last reported (what ``budget()`` answers); and, when set,
    #: the budget every App call is refused with (``RateLimitError``, remaining 0) — GitHub's
    #: 403/429 with ``X-RateLimit-Remaining: 0``, as the seam's own error kind.
    budget_seen: HostBudget | None = None
    rate_limited: HostBudget | None = None
    #: F07-T47: every open-listing call, and a failure that makes only the listing raise.
    listing_calls: int = 0
    listing_failure: str | None = None
    #: F08-T26: which network commits descend from which, as ``(ancestor, commit) -> bool``; a
    #: pair the map does not hold is a host failure, and every question asked is recorded.
    ancestry: dict[tuple[str, str], bool] = field(default_factory=dict)
    ancestry_calls: list[tuple[str, str, str]] = field(default_factory=list)
    #: F06-T18: the newest commit that touched a path, as ``(ref, path) -> sha | None``; a pair
    #: the map does not hold is a host failure, as for ``ancestry``, so every test written
    #: before it sees the host unable to say.
    history: dict[tuple[str, str], str | None] = field(default_factory=dict)
    history_calls: list[tuple[str, str]] = field(default_factory=list)
    #: F06-T18: the paths a diff touched, as ``(base, head) -> paths | None`` (``None``: the
    #: host's list may be truncated); a pair the map does not hold is a host failure.
    diffs: dict[tuple[str, str], list[str] | None] = field(default_factory=dict)
    diff_calls: list[tuple[str, str]] = field(default_factory=list)
    #: F07-T64: every comment posted through the App, with how many closes and pushes the fake
    #: had seen when it arrived, so a test can tell a comment made before an act from one after.
    comments: list[Comment] = field(default_factory=list)
    comment_failure: str | None = None  # when set, only a comment raises (C7: never blocks)

    @classmethod
    def with_fixtures(cls, **users: GitHubUser) -> FakeGitHost:
        graph = (FIXTURES / "graph.json").read_bytes()
        return cls(
            users=dict(users),
            files={
                "frontier.json": (FIXTURES / "frontier.json").read_bytes(),
                "info.json": (FIXTURES / "info.json").read_bytes(),
                "targets/index.json": (FIXTURES / "targets-index.json").read_bytes(),
                "targets/propositional/graph.json": graph,
                # F06-T14: a node the products list is in the tree, as on the live graph, so a
                # precheck job pinned to a commit can be checked to carry its node.
                **{
                    f"{PROOF_PREFIX}{node['node_id']}/Statement.lean": FIXTURE_STATEMENT.format(
                        name=str(node["node_id"]).replace("-", "_")
                    ).encode()
                    for node in json.loads(graph)["nodes"]
                },
            },
        )

    def exchange_code(self, code: str, *, redirect_uri: str) -> GitHubUser:
        self.exchanges.append(code)
        user = self.users.get(code)
        if user is None:
            msg = "GitHub refused the code: bad_verification_code"
            raise GitHostError(msg)
        return user

    def head_sha(self, repo: str, branch: str) -> str:
        self.head_reads += 1
        if self.head_failure or not self.head:
            raise GitHostError(self.head_failure or "no head configured")
        return self.head

    def fetch_raw(self, repo: str, ref: str, path: str, *, etag: str | None) -> Fetched:
        self.fetches.append((path, etag))
        self.refs.append(ref)
        if self.unreachable:
            msg = f"fetching {path} failed: ConnectError"
            raise GitHostError(msg)
        at_ref = self.files_at.get(ref, {})
        body = (
            at_ref[path]
            if path in at_ref
            else None
            if path in self.absent_at.get(ref, ())
            else self.files.get(path)
        )
        if body is None:
            return Fetched(404, None, None)
        current = f'"{len(body)}-{hash(body) & 0xFFFF:x}"'
        if etag == current:
            return Fetched(304, etag, None)
        return Fetched(200, current, body)

    def list_dir(self, repo: str, ref: str, path: str) -> list[str] | None:
        """The files directly under ``path`` (F09-R6); ``None`` when nothing lives there.
        A ``.gitkeep`` marks an empty directory the way the graph's layout does."""
        self.fetches.append((path + "/", None))
        self.refs.append(ref)  # beside ``fetches``, so the two lists stay in step
        if self.unreachable:
            msg = f"listing {path} failed: ConnectError"
            raise GitHostError(msg)
        prefix = path.rstrip("/") + "/"
        # the tree at ``ref``, as ``fetch_raw`` reads it (F05-T15: a listing at a commit)
        absent = self.absent_at.get(ref, set())
        tree = {k for k in self.files if k not in absent} | set(self.files_at.get(ref, {}))
        names = sorted(
            {
                name.partition("/")[0]
                for name in (k.removeprefix(prefix) for k in tree if k.startswith(prefix))
            }
        )
        if not names:
            return None
        return [n for n in names if prefix + n in tree]

    def list_tree(self, repo: str, ref: str) -> dict[str, dict[str, str]] | None:
        """F14-T33: the whole tree at ``ref`` in one call, as ``list_dir`` reads it; ``None``
        while ``tree_truncated`` is set, as the host answers for a tree too large to send."""
        self.tree_calls.append(ref)
        if self.unreachable:
            msg = "listing the tree failed: ConnectError"
            raise GitHostError(msg)
        if self.tree_truncated:
            return None
        absent = self.absent_at.get(ref, set())
        tree = {k: v for k, v in self.files.items() if k not in absent}
        tree |= self.files_at.get(ref, {})
        dirs: dict[str, dict[str, str]] = {}
        for path in sorted(tree):
            parent, _, name = path.rpartition("/")
            blob = b"blob %d\0" % len(tree[path]) + tree[path]
            dirs.setdefault(parent, {})[name] = hashlib.sha1(blob).hexdigest()  # noqa: S324 — git's
        return dirs

    def last_commit(self, repo: str, ref: str, path: str) -> str | None:
        """F06-T18: the newest commit at ``ref`` that touched ``path``, from ``history``."""
        self.history_calls.append((ref, path))
        if self.unreachable or (ref, path) not in self.history:
            msg = f"GET /repos/{repo}/commits?path={path} failed: ConnectError"
            raise GitHostError(msg)
        return self.history[(ref, path)]

    def is_ancestor(self, repo: str, ancestor: str, commit: str) -> bool:
        """F08-T26: whether ``commit`` is ``ancestor`` or descends from it, from ``ancestry``."""
        self.ancestry_calls.append((repo, ancestor, commit))
        if (ancestor, commit) not in self.ancestry:
            msg = f"GET /repos/{repo}/compare/{ancestor[:12]}...{commit[:12]} failed: ConnectError"
            raise GitHostError(msg)
        return self.ancestry[(ancestor, commit)]

    def changed_paths(self, repo: str, base: str, head: str) -> list[str] | None:
        """F06-T18: the paths the diff from ``base`` to ``head`` touched, from ``diffs``; a pair
        the map does not hold is a host failure, as for ``ancestry``."""
        self.diff_calls.append((base, head))
        if self.unreachable or (base, head) not in self.diffs:
            msg = f"GET /repos/{repo}/compare/{base[:12]}...{head[:12]} failed: ConnectError"
            raise GitHostError(msg)
        found = self.diffs[(base, head)]
        return None if found is None else list(found)

    def _app_call(self) -> None:
        if self.app_failure:
            raise GitHostError(self.app_failure)
        if self.rate_limited is not None:
            self.budget_seen = self.rate_limited
            raise RateLimitError(self.rate_limited)

    def budget(self) -> HostBudget | None:
        return self.budget_seen

    def list_open_pull_requests(self, repo: str) -> list[OpenPullRequest]:
        """Every number the fake opened or a test seeded whose state is open (F07-T47)."""
        self.listing_calls += 1
        self._app_call()
        if self.listing_failure:
            raise GitHostError(self.listing_failure)
        numbers = set(self.pull_states) | set(range(1, len(self.pulls) + 1))
        out: list[OpenPullRequest] = []
        for number in sorted(numbers):
            s = self.pull_states.get(number) or {}
            if s.get("state", "open") == "open" and not s.get("merged", False):
                opened = self.pulls[number - 1].head if 1 <= number <= len(self.pulls) else ""
                out.append(
                    OpenPullRequest(
                        number,
                        f"https://github.com/{repo}/pull/{number}",
                        s.get("head_sha") or f"{number:040d}",
                        # F05-T18: the branch the fake opened it from, or the one a test seeded
                        head_ref=s.get("head_ref") or opened,
                        base_ref=s.get("base_ref") or "main",
                        draft=bool(s.get("draft")),
                        same_repo=s.get("same_repo", True),
                        updated_at=s.get("updated_at"),  # F07-T80
                    )
                )
        return out

    def push_branch(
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
        self._app_call()
        self.pushes.append(
            Push(repo, branch, dict(files), base, message, author, committer, replace)
        )
        return f"{len(self.pushes):040d}"

    def open_pull_request(
        self, repo: str, *, head: str, base: str, title: str, body: str
    ) -> PullRequest:
        self._app_call()
        if self.pr_failure:
            raise GitHostError(self.pr_failure)
        self.pulls.append(OpenedPr(repo, head, base, title, body))
        number = len(self.pulls)
        return PullRequest(number, f"https://github.com/{repo}/pull/{number}")

    def close_pull_request(self, repo: str, number: int) -> str | None:
        """Close ``number`` unmerged: from now on the host says closed. Answers the branch this
        fake opened it from; a number it never opened has none."""
        self._app_call()
        self.closed_pulls.append(number)
        seeded = dict(self.pull_states.get(number) or {})
        self.pull_states[number] = {**seeded, "state": "closed", "merged": False}
        return self.pulls[number - 1].head if 1 <= number <= len(self.pulls) else None

    def comment_on_pull_request(self, repo: str, number: int, body: str) -> None:
        self._app_call()
        if self.comment_failure:
            raise GitHostError(self.comment_failure)
        self.comments.append(Comment(repo, number, body, list(self.closed_pulls), len(self.pushes)))

    def comment_on_issue(self, repo: str, number: int, body: str) -> None:
        self._app_call()
        if self.comment_failure:
            raise GitHostError(self.comment_failure)
        self.comments.append(
            Comment(repo, number, body, list(self.closed_pulls), len(self.pushes), kind="issue")
        )

    def delete_branch(self, repo: str, branch: str) -> bool:
        self._app_call()
        if branch in self.deleted_branches:
            return False
        self.deleted_branches.append(branch)
        return True

    def dispatch_workflow(
        self, repo: str, workflow: str, *, ref: str, inputs: Mapping[str, str]
    ) -> None:
        self._app_call()
        self.dispatches.append(Dispatch(repo, workflow, ref, dict(inputs)))

    def find_run(self, repo: str, workflow: str, *, branch: str) -> WorkflowRun | None:
        self._app_call()
        if self.lookup_failure:
            raise GitHostError(self.lookup_failure)
        return self.runs.get(branch)

    def download_artifact(self, repo: str, run_id: int, name: str) -> bytes | None:
        self._app_call()
        return self.artifacts.get((run_id, name))

    def latest_artifact(self, repo: str, run_id: int, prefix: str) -> bytes | None:
        self._app_call()
        self.artifact_reads += 1
        self.artifact_prefixes.append(prefix)
        if self.artifact_failure:
            raise GitHostError(self.artifact_failure)
        names = sorted(n for (r, n) in self.artifacts if r == run_id and n.startswith(prefix))
        return self.artifacts[(run_id, names[-1])] if names else None

    def get_pull_request(self, repo: str, number: int) -> PullRequestState | None:
        """The seeded state; a pull request this fake opened and nobody seeded is open, not
        merged, with no runs and no reviews; any other number is unknown to the host."""
        self.pull_lookups.append(number)
        self._app_call()
        with self._pull_lock:
            self.pulls_in_flight += 1
            self.pulls_max_in_flight = max(self.pulls_max_in_flight, self.pulls_in_flight)
        try:
            if self.pull_latency_s:
                time.sleep(self.pull_latency_s)
        finally:
            with self._pull_lock:
                self.pulls_in_flight -= 1
        if self.pr_lookup_failure:
            raise GitHostError(self.pr_lookup_failure)
        if number in self.pull_failures:
            msg = f"GET /repos/{repo}/pulls/{number} returned 502"
            raise GitHostError(msg)
        seeded = self.pull_states.get(number)
        if seeded is None and not 1 <= number <= len(self.pulls):
            return None
        s = seeded or {}
        return PullRequestState(
            number=number,
            url=f"https://github.com/{repo}/pull/{number}",
            state=s.get("state", "open"),
            merged=s.get("merged", False),
            mergeable_state=s.get("mergeable_state", "unknown"),
            head_sha=s.get("head_sha") or f"{number:040d}",
            merge_commit_sha=s.get("merge_commit_sha"),
            runs=tuple(s.get("runs") or ()),
            reviews=tuple(s.get("reviews") or ()),
            merged_at=s.get("merged_at"),
            closed_at=s.get("closed_at"),
        )

    # --- what a test sets up ---------------------------------------------------------------------

    def set_pull_request_state(
        self,
        number: int,
        *,
        state: str = "open",
        merged: bool = False,
        mergeable_state: str = "unknown",
        head_sha: str | None = None,
        merge_commit_sha: str | None = None,
        runs: list[dict[str, Any]] | None = None,
        reviews: list[dict[str, Any]] | None = None,
        merged_at: str | None = None,
        closed_at: str | None = None,
        head_ref: str | None = None,
        draft: bool = False,
        updated_at: str | None = None,
    ) -> None:
        """What the host will say about pull request ``number`` from now on. Runs keep
        ``{name, status, conclusion, url, jobs}`` (``jobs`` ``[]`` unless given) and reviews
        ``{login, state}``, as the real host's reader shapes them."""
        self.pull_states[number] = {
            "state": state,
            "merged": merged,
            "mergeable_state": mergeable_state,
            "head_sha": head_sha,
            "merge_commit_sha": merge_commit_sha,
            "runs": [
                {
                    **{k: r.get(k) for k in ("name", "status", "conclusion", "url")},
                    "jobs": list(r.get("jobs") or []),  # the seam's shape (F07-T42)
                }
                for r in runs or []
            ],
            "reviews": [{k: r.get(k) for k in ("login", "state")} for r in reviews or []],
            # F05-T18: the host's own times, and what the open listing says of the branch
            "merged_at": merged_at,
            "closed_at": closed_at or merged_at,
            "head_ref": head_ref,
            "draft": draft,
            "updated_at": updated_at,  # F07-T80: what the open listing says of its last update
        }

    def start_run(self, branch: str, run_id: int = 4242) -> WorkflowRun:
        run = WorkflowRun(run_id, "in_progress", None, f"https://github.com/runs/{run_id}")
        self.runs[branch] = run
        return run

    def finish_run(
        self, branch: str, *, conclusion: str = "success", artifact: tuple[str, bytes] | None = None
    ) -> WorkflowRun:
        started = self.runs.get(branch) or self.start_run(branch)
        run = WorkflowRun(started.id, "completed", conclusion, started.url)
        self.runs[branch] = run
        if artifact is not None:
            self.artifacts[(run.id, artifact[0])] = artifact[1]
        return run


# --- a signed precheck result, as the scratch workflow would upload one --------------------------


@dataclass(frozen=True)
class PrecheckKey:
    """An ed25519 keypair standing in for C8 item 2, made the way the real one was."""

    private: Path
    public: str


def make_precheck_key(directory: Path, name: str = "precheck") -> PrecheckKey:
    key = directory / name
    subprocess.run(
        ["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key), "-C", "opn-precheck-test"],
        check=True,
    )
    return PrecheckKey(key, (directory / f"{name}.pub").read_text().strip())


def result_zip(
    *,
    job_id: str,
    node_id: str,
    graph_commit: str,
    bundle_digest: str,
    key: PrecheckKey | None,
    verdict: str = "pass",
    runner: str = "hosted",
    tamper: bool = False,
    statement_hash: str | None = None,
    holes: list[dict[str, Any]] | None = None,
) -> bytes:
    """The artifact zip the workflow uploads: one ``result.json`` whose attestation is signed by
    ``key`` as kind ``service``, through the very function the workflow calls (``precheck.sign``).

    ``key=None`` leaves it unsigned and ``tamper`` alters a field after signing, which is how the
    two refusal paths (AC7) are exercised.
    """
    doc = samples.attestation(
        node_id=node_id, graph_commit=graph_commit, runner=runner, verdict=verdict
    )
    if statement_hash is not None:  # F06-T10: the hash the run takes of the tree it checked out
        doc["statement_hash"] = statement_hash
    if key is not None:
        doc = sign_service(doc, key.private)
    if tamper:
        doc = {**doc, "verdict": "fail" if verdict == "pass" else "pass"}
    result = {
        "job_id": job_id,
        "node_id": node_id,
        "bundle_digest": bundle_digest,
        "verdict": verdict,
        "first_failing_step": None,
        "steps": doc["steps"],
        "attestation": doc,
    }
    if holes is not None:  # F06-T9: a partial's result names the holes its extractor found
        result["holes"] = holes
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("result.json", schemas.canonical_json(result))
    return buffer.getvalue()


def alice() -> GitHubUser:
    return GitHubUser(login="alice", id=1001, created_at="2015-03-01T00:00:00Z")


def bob() -> GitHubUser:
    return GitHubUser(login="bob", id=1002, created_at="2018-06-01T00:00:00Z")


TEST_ENV: dict[str, str] = {
    "OPN_API_GITHUB_APP_ID": "1",
    "OPN_API_GITHUB_CLIENT_ID": "Iv1.test",
    "OPN_API_GITHUB_CLIENT_SECRET": "client-secret-for-tests",
    "OPN_API_GITHUB_PRIVATE_KEY": "-----BEGIN TEST KEY-----",
    "OPN_API_TOKEN_SECRET": "token-secret-for-tests",
}


@dataclass
class Harness:
    settings: config.Settings
    store: MemoryStore
    githost: FakeGitHost
    clock: FakeClock
    client: TestClient
    app: Any
    axle: FakeAxle

    def token_for(self, code: str, pseudonym: str) -> str:
        """Drive the three-step GitHub flow and return the raw token."""
        start = self.client.get("/auth/github/start", follow_redirects=False)
        assert start.status_code == 302, start.text
        state = start.headers["location"].split("state=")[1].split("&")[0]
        cb = self.client.get(
            "/auth/github/callback",
            params={"code": code, "state": state},
            headers={"Accept": "application/json"},
        )
        assert cb.status_code == 200, cb.text
        issued = self.client.post(
            "/tokens",
            json={
                "proof": cb.json()["proof"],
                "pseudonym": pseudonym,
                "dco": {"version": identity.DCO_VERSION, "accepted": True},
            },
        )
        assert issued.status_code == 201, issued.text
        return str(issued.json()["token"])

    @property
    def context(self) -> Any:
        """The app's ``Context`` — the seams and the committed-file cache (R9)."""
        return self.app.state.context

    def auth(self, token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {token}"}

    def commit_precheck_key(self, public_key: str) -> None:
        """Put the precheck public key where the graph commits it (C8 item 2; F06-R5)."""
        self.githost.files[PRECHECK_KEY_PATH] = public_key.encode() + b"\n"
        self.context.files.pop(PRECHECK_KEY_PATH, None)

    def tutorial_job(
        self,
        key: PrecheckKey,
        *,
        node: str = TUTORIAL_NODE,
        token: str | None = None,
        verdict: str = "pass",
    ) -> dict[str, Any]:
        """Drive a precheck of the tutorial node all the way to ``done``, and answer the created
        job document — the ``{id, nonce}`` an agent turns into a token (F06-R7).

        ``token`` makes it an authenticated job (which then has no nonce, AC11) and ``verdict``
        makes it a failing one.
        """
        self.commit_precheck_key(key.public)
        headers = self.auth(token) if token else {}
        proof = f"{PROOF_PREFIX}{node}/Proof.lean"
        created = self.client.post(
            "/precheck",
            json={"node_id": node, "bundle": {proof: TUTORIAL_PROOF}},
            headers=headers,
        )
        assert created.status_code == 202, created.text
        doc: dict[str, Any] = created.json()
        artifact = result_zip(
            job_id=doc["id"],
            node_id=node,
            graph_commit=doc["graph_commit"],
            bundle_digest=doc["bundle_digest"],
            key=key,
            verdict=verdict,
        )
        self.githost.finish_run(f"job/{doc['id']}", artifact=(f"result-{doc['id']}", artifact))
        return doc


#: F25-R2: the automation block POST /submissions requires of every artifact (D-23 v3.37), for
#: every test whose subject is something else.
AUTOMATION: dict[str, Any] = {
    "method": "agent",
    "models": ["claude-fable-5-1"],
    "framework": "Claude Code 2.1",
}

#: What the fake checker answers when a test scripts nothing: a clean compile.
AXLE_OKAY: dict[str, Any] = {
    "okay": True,
    "failed_declarations": [],
    "lean_messages": {"errors": [], "warnings": [], "infos": []},
    "tool_messages": {"errors": [], "warnings": [], "infos": []},
    "info": {"request_id": "fake-request"},
}


@dataclass
class AxleCall:
    method: str  # "check" or "verify_proof"
    content: str
    environment: str
    timeout_s: float
    formal_statement: str | None = None


@dataclass
class FakeAxle:
    """The F13 seam's fake: answers from ``replies`` in order, then ``AXLE_OKAY``."""

    calls: list[AxleCall] = field(default_factory=list)
    replies: list[Any] = field(default_factory=list)  # a body, an AxleError, or a callable
    hosted: list[str] = field(default_factory=lambda: ["lean-4.33.0"])

    def _answer(self, call: AxleCall) -> AxleAnswer:
        self.calls.append(call)
        reply = self.replies.pop(0) if self.replies else AXLE_OKAY
        if callable(reply):  # F26-T19: a reply that reads the request (a nonce in the text)
            reply = reply(call)
        if isinstance(reply, AxleError):
            raise reply
        info = reply.get("info")
        rid = info.get("request_id") if isinstance(info, dict) else None
        return AxleAnswer(body=reply, request_id=rid, latency_ms=1)

    def check(self, content: str, *, environment: str, timeout_s: float) -> AxleAnswer:
        return self._answer(AxleCall("check", content, environment, timeout_s))

    def verify_proof(
        self, content: str, *, formal_statement: str, environment: str, timeout_s: float
    ) -> AxleAnswer:
        return self._answer(
            AxleCall("verify_proof", content, environment, timeout_s, formal_statement)
        )

    def environments(self) -> list[str]:
        return list(self.hosted)


def make_harness(env: dict[str, str] | None = None, **seams: Any) -> Harness:
    settings = config.load({**TEST_ENV, **(env or {})})
    store = seams.get("store") or MemoryStore()
    githost = seams.get("githost") or FakeGitHost.with_fixtures(code_alice=alice(), code_bob=bob())
    clock = seams.get("clock") or FakeClock()
    axle = seams.get("axle") or FakeAxle()
    app = create_app(settings, store=store, githost=githost, clock=clock, axle=axle)
    client = TestClient(app, raise_server_exceptions=False)
    return Harness(settings, store, githost, clock, client, app, axle)
