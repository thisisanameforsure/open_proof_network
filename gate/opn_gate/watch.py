"""The watchers (F12-R11, R12; D-10 v3.12): an inherited statement is watched at its pin.

The registries the network inherits from correct roughly one statement in ten, most found by
provers after merge, so a pinned copy goes stale in silence — and a problem can be resolved
somewhere else while the frontier works on it. Two checks, each with one consequence and
neither with authority over a grade:

- **Upstream edit.** For each target whose provenance names an upstream path and commit, the
  statement in the path at the pinned commit is compared with the one at upstream head
  (``registry_text``, F12-T11): a registry's file moves for a reference or an attribute far more
  often than its statement does. A statement that differs, or cannot be found, opens a
  D-8 revision request carrying the diff, writes a ``drift/v1`` record that flags the target,
  and freezes proving compute: the products derive ``claimable: false`` while the flag stands
  (``drift_state``). The fidelity grade does not move — D-9 downgrades on a *confirmed* defect,
  and an upstream edit is a signal.
- **Resolved elsewhere.** For each source that publishes the problem's status, a flip away
  from open writes a ``resolved-elsewhere`` record with the citation attached: the registry's own
  ``research solved`` mark on our statement, or the Erdős site's database. It never changes
  the target's status: dormancy is a curator's declaration (D-33), and this is the notice.

The flag is scoped to the root's statement hash at the time: a D-8 revision changes the hash
and lifts it, and a curator who judges the edit irrelevant appends a ``cleared`` record
(F12-Q16). Everything fetched is untrusted text — capped here, escaped at render, never
interpolated into a command (F12 §7).

Upstream is reached through one seam, ``UpstreamHost``, so the fast tier fakes it. A host that
cannot be reached is a warning and a non-zero exit, and writes nothing: silence must never read
as an all-clear (AC20, C7). The real host reads public repositories unauthenticated — the head
commit through ``git ls-remote`` and the file through the raw content host, a slow answer tried
again (F12 §7, C5). An Erdős problem's status comes from the site's own database, one file on a
public repository, since its pages stopped carrying it (F12-T9).
"""

from __future__ import annotations

import difflib
import html
import logging
import re
import subprocess
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

import yaml

from opn_gate import config, intake, layout, qa, registry_text, schemas

log = logging.getLogger(__name__)

DRIFT_SCHEMA = "drift/v1"
DRIFT_DIR = "drift"
REVISION_SCHEMA = "revision-request/v2"
UPSTREAM_DRIFT = "upstream-drift"
WATCHER = "opn-watcher"
KIND_EDIT = "upstream-edit"
KIND_RESOLVED = "resolved-elsewhere"
FLAGGED = "flagged"
CLEARED = "cleared"
DIFF_CAP = 16384  # drift/v1's cap on the diff
EVIDENCE_CAP = 2000  # revision-request's cap on the evidence text
SUFFIXES: tuple[str, ...] = (".yaml", ".yml")
RAW_URL = "https://raw.githubusercontent.com/{repo}/{ref}/{path}"
FETCH_TIMEOUT_S = 30
#: F12-T9: the pauses between tries of a read that timed out or found the host busy. A daily run
#: makes about two thousand reads in a row, and one slow answer is not an outage.
RETRY_PAUSES_S: tuple[float, ...] = (5.0, 20.0)
_GITHUB_REPO_RE = re.compile(r"^https?://github\.com/(?P<repo>[^/]+/[^/#?]+)")
_ERDOS_URL_RE = re.compile(r"^https?://(?:www\.)?erdosproblems\.com/(?P<number>\d+)?")
#: erdosproblems.com's own status database (F12-T9): what its pages render from. The pages went
#: client-side in 2026-10 (F14-Q15) and carry no status a fetch can read.
ERDOS_DB_REPO = "teorth/erdosproblems"
ERDOS_DB_PATH = "data/problems.yaml"
#: The states that leave a problem unsettled, the database's "(Lean)" suffix aside: ``falsifiable``,
#: ``verifiable`` and ``decidable`` say what kind of finite check would settle an open problem.
OPEN_STATES: frozenset[str] = frozenset({"open", "falsifiable", "verifiable", "decidable"})
_LEAN_SUFFIX_RE = re.compile(r"\s*\(lean\)\s*$", re.I)
_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
_SHA_IN_URL_RE = re.compile(r"/[0-9a-f]{40}/")
#: Added to the registry's category where it now states the negation of what was imported.
ANSWER_NO = ": the answer is no"


class UpstreamError(RuntimeError):
    """Upstream could not be read; the message carries no credential."""


class UpstreamHost(Protocol):
    """Everything the watcher asks of the outside world."""

    def head(self, repo: str) -> str:
        """The commit at the repository's default branch."""

    def fetch(self, repo: str, ref: str, path: str) -> bytes | None:
        """The file at ``ref``, or ``None`` when it does not exist there."""


class GitUpstreamHost:
    """The real seam: ``git ls-remote`` for the head, the raw content host for files.
    Unauthenticated, read-only. A read that times out or finds the host busy is tried again
    (``RETRY_PAUSES_S``); an answer, a refusal included, is final."""

    def __init__(
        self,
        *,
        git: str = "git",
        timeout_s: int = FETCH_TIMEOUT_S,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.git = git
        self.timeout_s = timeout_s
        self.sleep = sleep

    def head(self, repo: str) -> str:
        for pause in (*RETRY_PAUSES_S, None):
            try:
                return self._head(repo)
            except (UpstreamError, subprocess.TimeoutExpired) as exc:
                if pause is None:
                    if isinstance(exc, UpstreamError):
                        raise
                    msg = f"git ls-remote {repo} timed out"
                    raise UpstreamError(msg) from exc
                log.info("watcher: %s: trying again in %s s", repo, pause)
                self.sleep(pause)
        raise AssertionError  # unreachable: the last try returns or raises

    def _head(self, repo: str) -> str:
        proc = subprocess.run(
            [self.git, "ls-remote", f"https://github.com/{repo}", "HEAD"],
            capture_output=True,
            text=True,
            check=False,
            timeout=self.timeout_s,
            env=config.child_environment(drop=config.GIT_REPO_VARIABLES),
        )
        if proc.returncode != 0:
            msg = f"git ls-remote {repo} failed: {proc.stderr.strip()[:200]}"
            raise UpstreamError(msg)
        sha = proc.stdout.split()[0] if proc.stdout.split() else ""
        if not _SHA_RE.match(sha):
            msg = f"git ls-remote {repo} answered no commit"
            raise UpstreamError(msg)
        return sha

    def fetch(self, repo: str, ref: str, path: str) -> bytes | None:
        url = RAW_URL.format(repo=repo, ref=ref, path=path)
        request = urllib.request.Request(url, headers={"User-Agent": "opn-watcher"})  # noqa: S310
        for pause in (*RETRY_PAUSES_S, None):
            try:
                with urllib.request.urlopen(request, timeout=self.timeout_s) as resp:  # noqa: S310
                    body: bytes = resp.read()
                    return body
            except urllib.error.HTTPError as exc:
                if exc.code == 404:
                    return None
                if pause is None or exc.code < 500:
                    msg = f"fetching {url} answered {exc.code}"
                    raise UpstreamError(msg) from exc
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                if pause is None:
                    msg = f"fetching {url} failed: {exc.__class__.__name__}"
                    raise UpstreamError(msg) from exc
            log.info("watcher: %s: trying again in %s s", url, pause)
            self.sleep(pause)
        raise AssertionError  # unreachable: the last try returns or raises


# --- the drift record --------------------------------------------------------------------------


@dataclass(frozen=True)
class DriftRecord:
    kind: str
    state: str
    statement_hash: str
    date: str
    author: str
    upstream: dict[str, str] | None = None
    citation: dict[str, str] | None = None
    diff: str | None = None
    clears: str | None = None
    note: str | None = None
    path: Path | None = None

    @property
    def name(self) -> str:
        return self.path.name if self.path is not None else "<unwritten>"

    def as_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "schema": DRIFT_SCHEMA,
            "kind": self.kind,
            "state": self.state,
            "statement_hash": self.statement_hash,
            "date": self.date,
            "author": self.author,
            "upstream": self.upstream,
            "citation": self.citation,
            "diff": self.diff,
        }
        if self.clears is not None:
            out["clears"] = self.clears
        if self.note is not None:
            out["note"] = self.note
        return out


@dataclass(frozen=True)
class DriftState:
    """What stands on a target for the root's current statement (R11, R14)."""

    statement_hash: str
    edit: DriftRecord | None  # a flagged, uncleared upstream edit
    resolved: DriftRecord | None  # a flagged, uncleared resolved-elsewhere notice

    @property
    def frozen(self) -> bool:
        """R11: compute is frozen while an upstream edit stands."""
        return self.edit is not None

    def as_dict(self) -> dict[str, Any] | None:
        current = self.edit or self.resolved
        if current is None:
            return None
        return {
            "kind": current.kind,
            "date": current.date,
            "record": current.name,
            "upstream": current.upstream,
            "citation": current.citation,
            "frozen": self.frozen,
        }


def drift_dir(target_dir: Path) -> Path:
    return target_dir / DRIFT_DIR


def load_drift(target_dir: Path) -> list[DriftRecord]:
    """Every drift record, oldest first by name; one that does not validate raises, because a
    flag derives claimability (C7: a broken flag is not silently no flag)."""
    directory = drift_dir(target_dir)
    if not directory.is_dir():
        return []
    out: list[DriftRecord] = []
    for path in sorted(p for p in directory.iterdir() if p.is_file() and p.suffix in SUFFIXES):
        doc = schemas.load_yaml(path, DRIFT_SCHEMA)
        out.append(
            DriftRecord(
                kind=str(doc["kind"]),
                state=str(doc["state"]),
                statement_hash=str(doc["statement_hash"]),
                date=str(doc["date"]),
                author=str(doc["author"]),
                upstream=doc.get("upstream"),
                citation=doc.get("citation"),
                diff=doc.get("diff"),
                clears=doc.get("clears"),
                note=doc.get("note"),
                path=path,
            )
        )
    return out


def drift_state(target_dir: Path, statement_hash: str) -> DriftState:
    """The latest flagged record of each kind for this hash that no later record clears."""
    records = load_drift(target_dir)
    cleared = {r.clears for r in records if r.state == CLEARED and r.clears}
    latest: dict[str, DriftRecord] = {}
    for record in records:
        if record.state != FLAGGED or record.statement_hash != statement_hash:
            continue
        if record.name in cleared:
            continue
        latest[record.kind] = record
    return DriftState(statement_hash, latest.get(KIND_EDIT), latest.get(KIND_RESOLVED))


def write_drift(target_dir: Path, record: DriftRecord) -> Path:
    doc = schemas.validate(record.as_dict(), DRIFT_SCHEMA)
    stamp = record.date.replace("-", "").replace(":", "")
    path = drift_dir(target_dir) / f"{stamp}-{record.author}-{record.kind}.yaml"
    if path.exists():
        msg = f"{path} already exists; drift records are append-only"
        raise ValueError(msg)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(doc, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return path


def clear_drift(target_dir: Path, name: str, *, author: str, date: str, note: str) -> Path:
    """A curator's clearing of a flag they judged irrelevant (F12-Q16)."""
    flagged = {r.name: r for r in load_drift(target_dir) if r.state == FLAGGED}
    if name not in flagged:
        msg = f"{name} is not a flagged drift record of {target_dir.name}"
        raise ValueError(msg)
    record = DriftRecord(
        kind=flagged[name].kind,
        state=CLEARED,
        statement_hash=flagged[name].statement_hash,
        date=date,
        author=author,
        clears=name,
        note=note,
    )
    return write_drift(target_dir, record)


# --- reading a target's provenance --------------------------------------------------------------


@dataclass(frozen=True)
class Pin:
    repo: str
    path: str
    commit: str


def repo_of(url: str | None) -> str | None:
    """``owner/name`` from a GitHub url, or ``None``."""
    if not url:
        return None
    m = _GITHUB_REPO_RE.match(url)
    return m.group("repo") if m else None


def pin_of(doc: dict[str, Any]) -> Pin | None:
    """R11: the upstream path and commit a target's provenance names, with the repository from
    its source url; ``None`` for a target the network authored."""
    provenance = doc.get("provenance") or {}
    path, commit = provenance.get("upstream_path"), provenance.get("upstream_commit")
    if not (isinstance(path, str) and isinstance(commit, str) and _SHA_RE.match(commit)):
        return None
    candidates = [
        doc.get("source", {}).get("url"),
        *(s.get("url") for s in doc.get("sources") or []),
    ]
    for url in candidates:
        repo = repo_of(url if isinstance(url, str) else None)
        if repo is not None:
            return Pin(repo, path, commit)
    return None


def status_pages(doc: dict[str, Any]) -> list[str]:
    """R12: the source pages that publish a status — erdosproblems.com, by url."""
    urls: list[str] = []
    for source in doc.get("sources") or []:
        url = source.get("url")
        if source.get("kind") == "erdos" and isinstance(url, str):
            urls.append(url)
    forum = (doc.get("prior_art") or {}).get("forum_url")
    if isinstance(forum, str) and _ERDOS_URL_RE.match(forum) and forum not in urls:
        urls.append(forum)
    return urls


def problem_number(url: str) -> str | None:
    """The problem an erdosproblems.com url names, or ``None`` when it names none."""
    m = _ERDOS_URL_RE.match(url)
    return m.group("number") if m else None


def is_open(state: str) -> bool:
    """Whether a database state leaves the problem unsettled (``OPEN_STATES``)."""
    return _LEAN_SUFFIX_RE.sub("", state).strip().casefold() in OPEN_STATES


@dataclass(frozen=True)
class StatusDatabase:
    """erdosproblems.com's status database at one commit: problem number to (state, updated)."""

    commit: str
    rows: dict[str, tuple[str, str]]

    def citation(self, number: str) -> str:
        """What a resolved-elsewhere record quotes: the row, and where it was read."""
        state, updated = self.rows[number]
        line = f"problem {number}: {state}, last updated {updated or 'unknown'}"
        where = f"{ERDOS_DB_REPO}@{self.commit[:12]} {ERDOS_DB_PATH}"
        return f"{line} ({where})"[:EVIDENCE_CAP]


def parse_database(raw: bytes, commit: str) -> StatusDatabase:
    """The database's rows; ``UpstreamError`` when it is not the published shape, because a file
    that reads as no rows would be a run that checked nothing and said all was well (C7)."""
    try:
        doc = yaml.safe_load(raw.decode("utf-8", errors="replace"))
    except yaml.YAMLError as exc:
        msg = f"{ERDOS_DB_PATH} does not parse: {exc.__class__.__name__}"
        raise UpstreamError(msg) from exc
    rows: dict[str, tuple[str, str]] = {}
    for item in doc if isinstance(doc, list) else []:
        status = item.get("status") if isinstance(item, dict) else None
        if isinstance(status, dict) and item.get("number") and status.get("state"):
            state, updated = (
                html.unescape(re.sub(r"<[^>]+>", "", str(status.get(key) or ""))).strip()[:100]
                for key in ("state", "last_update")
            )
            rows[str(item["number"])] = (state, updated)
    if not rows:
        msg = f"{ERDOS_DB_PATH} holds no problem with a status; its shape has changed"
        raise UpstreamError(msg)
    return StatusDatabase(commit, rows)


def read_database(host: UpstreamHost) -> StatusDatabase:
    """The database at its repository's head, through the seam the statements are read by."""
    commit = host.head(ERDOS_DB_REPO)
    raw = host.fetch(ERDOS_DB_REPO, commit, ERDOS_DB_PATH)
    if raw is None:
        msg = f"{ERDOS_DB_PATH} does not exist in {ERDOS_DB_REPO} at {commit[:12]}"
        raise UpstreamError(msg)
    return parse_database(raw, commit)


def unified_diff(pinned: bytes | None, head: bytes | None, path: str) -> str:
    before = (pinned or b"").decode("utf-8", errors="replace").splitlines(keepends=True)
    after = (head or b"").decode("utf-8", errors="replace").splitlines(keepends=True)
    text = "".join(difflib.unified_diff(before, after, f"pinned/{path}", f"head/{path}"))
    if len(text) > DIFF_CAP:
        text = text[: DIFF_CAP - 40] + "\n[diff truncated at 16 KiB]\n"
    return text


# --- the run --------------------------------------------------------------------------------------


@dataclass
class TargetReport:
    target_id: str
    pin: Pin | None = None
    head_commit: str | None = None
    changed: bool | None = None  # None: not compared
    statuses: list[tuple[str, str]] = field(default_factory=list)  # (url, status)
    written: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)

    @property
    def drift(self) -> str:
        """The upstream comparison's result, or why there is none. A status page that could
        not be read is a warning beside it, not a verdict on the pin."""
        if self.pin is None:
            return "not watched"
        if self.changed is None:
            return "unreachable"
        return "drifted" if self.changed else "unchanged"


@dataclass
class Report:
    date: str
    dry_run: bool
    targets: list[TargetReport] = field(default_factory=list)

    @property
    def problems(self) -> list[str]:
        return [f"{t.target_id}: {p}" for t in self.targets for p in t.problems]

    @property
    def exit_code(self) -> int:
        return 1 if self.problems else 0

    def render(self) -> str:
        lines = [f"opn watcher {self.date} ({'dry run' if self.dry_run else 'live'})"]
        for t in self.targets:
            where = (
                f"{t.pin.repo}:{t.pin.path} @ {t.pin.commit[:12]}" if t.pin else "no upstream pin"
            )
            head = f" -> {t.head_commit[:12]}" if t.head_commit else ""
            lines.append(f"  {t.target_id:<24} {t.drift:<12} {where}{head}")
            lines.extend(f"      status {status!r} at {url}" for url, status in t.statuses)
            lines.extend(f"      wrote {w}" for w in t.written)
            lines.extend(f"      note: {n}" for n in t.notes)
            lines.extend(f"      WARNING: {p}" for p in t.problems)
        if self.problems:
            lines.append(
                "WARNING: upstream could not be read for some targets; nothing was "
                "written for them and this is not an all-clear (F12-AC20)"
            )
        return "\n".join(lines) + "\n"


class _Statuses:
    """The status database, read once a run and only if a target names a problem in it; a
    failure is kept and answered to every target that asks, so each is reported (AC20)."""

    def __init__(self, host: UpstreamHost) -> None:
        self.host = host
        self.database: StatusDatabase | None = None
        self.error: UpstreamError | None = None

    def read(self) -> StatusDatabase:
        if self.database is None and self.error is None:
            try:
                self.database = read_database(self.host)
            except UpstreamError as exc:
                log.warning("watcher: the status database cannot be read: %s", exc)
                self.error = exc
        if self.database is None:
            assert self.error is not None
            raise self.error
        return self.database


def watch(
    graph_root: Path,
    host: UpstreamHost,
    *,
    date: str,
    dry_run: bool = False,
    targets: list[str] | None = None,
) -> Report:
    """R11, R12 over every curated target (or the ones named). One head fetch per repository
    (§6). A target whose upstream cannot be read is reported and left untouched (AC20)."""
    report = Report(date=date, dry_run=dry_run)
    heads: dict[str, str] = {}
    statuses = _Statuses(host)
    directory = graph_root / "targets"
    ids = targets or (
        sorted(p.name for p in directory.iterdir() if p.is_dir()) if directory.is_dir() else []
    )
    for target_id in ids:
        target_dir = directory / target_id
        item = TargetReport(target_id)
        report.targets.append(item)
        doc = intake.load_doc(target_dir)
        if doc is None:
            item.notes.append("no target record (pre-F11); not watched")
            continue
        pin = pin_of(doc)
        item.pin = pin
        try:
            root_hash = qa.subject_hash(target_dir, "root")
        except Exception as exc:  # a defective graph: named, and nothing written (C7)
            item.problems.append(f"the root cannot be read: {exc}")
            continue
        state = drift_state(target_dir, root_hash)
        notices: list[Notice] = []
        if pin is not None:
            try:
                if pin.repo not in heads:
                    heads[pin.repo] = host.head(pin.repo)
                head = heads[pin.repo]
                item.head_commit = head
                pinned = host.fetch(pin.repo, pin.commit, pin.path)
                current = pinned if head == pin.commit else host.fetch(pin.repo, head, pin.path)
            except UpstreamError as exc:
                log.warning("watcher: %s: upstream unreachable: %s", target_id, exc)
                item.problems.append(str(exc))
                continue
            if pinned is None:
                item.problems.append(
                    f"{pin.path} does not exist at the pinned commit {pin.commit[:12]}"
                )
                continue
            item.changed = pinned != current
            reading = _read_registry(target_dir, pin, head, pinned, current)
            notices += [reading.notice] if reading.notice else []
            if item.changed and reading.verdict == registry_text.SAME:
                item.notes.append("path changed; the statement reads as it did at the pin")
            elif item.changed and not reading.solved:
                _flag_edit(
                    target_dir,
                    item,
                    pin=pin,
                    head=head,
                    pinned=pinned,
                    current=current,
                    root_hash=root_hash,
                    state=state,
                    date=date,
                    dry_run=dry_run,
                )
        notices += _read_statuses(item, status_pages(doc), statuses)
        if notices and not doc.get("calibration"):
            _flag_resolved(
                target_dir,
                item,
                Notice.of(notices),
                root_hash=root_hash,
                state=state,
                date=date,
                dry_run=dry_run,
            )
    return report


@dataclass(frozen=True)
class Notice:
    """What a source says of a problem it lists as settled (R12): one per target and run. The
    registry's comes first, since it speaks of our statement and a database of the whole problem;
    another source's words ride along in its text."""

    url: str
    status: str
    text: str

    @classmethod
    def of(cls, notices: list[Notice]) -> Notice:
        text = "\n".join(n.text for n in notices)
        return cls(notices[0].url, notices[0].status, text[:EVIDENCE_CAP])

    def repeats(self, record: DriftRecord | None) -> bool:
        """Whether ``record`` already says this. The commit in a registry's url moves every day
        and says nothing new."""
        citation = (record.citation if record else None) or {}
        return citation.get("status") == self.status and _SHA_IN_URL_RE.sub(
            "/", str(citation.get("url"))
        ) == _SHA_IN_URL_RE.sub("/", self.url)


@dataclass(frozen=True)
class RegistryReading:
    """One target's statement in the registry's file: how it compares with the pin, and the
    notice its ``solved`` mark makes."""

    verdict: str | None  # None: the statement could not be found in the pinned file
    notice: Notice | None = None

    @property
    def solved(self) -> bool:
        return self.notice is not None


def _read_registry(
    target_dir: Path, pin: Pin, head: str, pinned: bytes, current: bytes | None
) -> RegistryReading:
    """R11, R12 (F12-T11): the imported statement at the pin and at head, read as text. A file
    that is not Lean, or a statement not found in it, is compared by its bytes as before."""
    if current is None or not pin.path.endswith(".lean"):
        return RegistryReading(None)
    statement = target_dir / "nodes" / qa.root_node(target_dir) / "Statement.lean"
    before, after = registry_text.read(pinned), registry_text.read(current)
    declaration = registry_text.locate(before, statement.read_bytes())
    if declaration is None:
        return RegistryReading(None)
    verdict = registry_text.compare(before, after, declaration)
    now = registry_text.find(declaration, after)
    if now is None or not now.solved:
        return RegistryReading(verdict)
    says = {
        registry_text.SAME: "The statement reads as it was imported.",
        registry_text.NEGATED: "It now states the negation of the imported statement.",
    }.get(verdict, "It now reads differently from the imported statement: compare the two.")
    lines = [f"{now.name} is marked {now.category!r} ({pin.repo}@{head[:12]} {pin.path}). {says}"]
    lines += [f"Formal proof: {url}" for url in now.formal_proofs]
    if now.doc:
        lines.append(f"The registry's note: {now.doc}")
    status = str(now.category) + (ANSWER_NO if verdict == registry_text.NEGATED else "")
    url = f"https://github.com/{pin.repo}/blob/{head}/{pin.path}"
    return RegistryReading(verdict, Notice(url, status[:100], "\n".join(lines)[:EVIDENCE_CAP]))


def _read_statuses(item: TargetReport, urls: list[str], statuses: _Statuses) -> list[Notice]:
    """R12: each source page's status, from the site's database; a settled one is a notice, and
    one that cannot be read is a problem, never silence (C7, F12-T9). A calibration target is a
    known result by definition (F15-R14): the caller reports its status and flags nothing."""
    notices: list[Notice] = []
    for url in urls:
        number = problem_number(url)
        if number is None:
            item.notes.append(f"{url} names no problem number; no status to read")
            continue
        try:
            database = statuses.read()
        except UpstreamError as exc:
            item.problems.append(f"no status for {url}: {exc}")
            continue
        if number not in database.rows:
            item.problems.append(f"no status for {url}: the site's database has no such row")
            continue
        status = database.rows[number][0]
        item.statuses.append((url, status))
        if not is_open(status):
            notices.append(Notice(url, status, database.citation(number)))
    return notices


def _flag_edit(  # noqa: PLR0913 — the facts of one flag
    target_dir: Path,
    item: TargetReport,
    *,
    pin: Pin,
    head: str,
    pinned: bytes,
    current: bytes | None,
    root_hash: str,
    state: DriftState,
    date: str,
    dry_run: bool,
) -> None:
    if state.edit is not None and (state.edit.upstream or {}).get("head_commit") == head:
        item.notes.append(f"already flagged by {state.edit.name}")
        return
    diff = unified_diff(pinned, current, pin.path)
    removed = current is None
    if dry_run:
        item.notes.append(
            f"would flag upstream-edit ({'path removed upstream' if removed else 'path changed'}, "
            f"{len(diff)} bytes of diff) and open a revision request"
        )
        return
    record = DriftRecord(
        kind=KIND_EDIT,
        state=FLAGGED,
        statement_hash=root_hash,
        date=date,
        author=WATCHER,
        upstream={
            "repo": pin.repo,
            "path": pin.path,
            "pinned_commit": pin.commit,
            "head_commit": head,
        },
        diff=diff,
        note="the path removed upstream" if removed else None,
    )
    graph_root = target_dir.parents[1]
    written = write_drift(target_dir, record)
    item.written.append(written.relative_to(graph_root).as_posix())
    item.written.append(_revision_request(target_dir, pin, head, diff, date=date))


def _revision_request(target_dir: Path, pin: Pin, head: str, diff: str, *, date: str) -> str:
    """R11: the D-8 request the flag opens, carrying the diff (capped; the record has it whole).
    A curator acts on it by versioning the root (F08-R9) or clears the flag (Q16)."""
    graph_root = target_dir.parents[1]
    root = qa.root_node(target_dir)
    head_line = (
        f"upstream {pin.repo} changed {pin.path} between the pinned {pin.commit[:12]} and head "
        f"{head[:12]} (D-10 v3.12). The full diff is in the target's drift record. "
    )
    text = (head_line + diff)[:EVIDENCE_CAP]
    doc = {
        "schema": REVISION_SCHEMA,
        "node": root,
        "contributor": WATCHER,
        "defect_class": UPSTREAM_DRIFT,
        "evidence": {"text": text},
        "date": date[:10],
    }
    schemas.validate(doc, REVISION_SCHEMA)
    stamp = date.replace("-", "").replace(":", "")
    path = (
        layout.graph_nodes_dir(graph_root, target_dir.name)
        / root
        / "revisions"
        / f"{stamp}-{WATCHER}.yaml"
    )
    if path.exists():
        msg = f"{path} already exists; revision requests are append-only"
        raise ValueError(msg)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(doc, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return path.relative_to(graph_root).as_posix()


def _flag_resolved(  # noqa: PLR0913 — the facts of one flag
    target_dir: Path,
    item: TargetReport,
    notice: Notice,
    *,
    root_hash: str,
    state: DriftState,
    date: str,
    dry_run: bool,
) -> None:
    url, status = notice.url, notice.status
    if state.resolved is not None and notice.repeats(state.resolved):
        item.notes.append(f"already flagged by {state.resolved.name}")
        return
    if dry_run:
        item.notes.append(f"would flag resolved-elsewhere ({status!r} at {url}) for D-33 dormancy")
        return
    record = DriftRecord(
        kind=KIND_RESOLVED,
        state=FLAGGED,
        statement_hash=root_hash,
        date=date,
        author=WATCHER,
        citation={"url": url, "status": status[:100], "text": notice.text},
        note="flagged for D-33 dormancy: the curator decides; the status is untouched (R12)",
    )
    written = write_drift(target_dir, record)
    item.written.append(written.relative_to(target_dir.parents[1]).as_posix())
    log.warning("watcher: %s is %s at %s — flagged for D-33 dormancy", target_dir.name, status, url)
