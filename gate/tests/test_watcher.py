"""F12-T5: the watchers (R11, R12; AC8, AC9, AC20; Q1, Q16).

Every consequence of a drift signal is a flag and a freeze, never a downgrade: the tests hold
that line on both sides — the freeze reaches the products, the grade does not move, the status
is untouched — and that a host that cannot be read is a warning that writes nothing, because a
silent all-clear is the one answer a watcher must never give.
"""

from __future__ import annotations

import io
import json
import subprocess
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from email.message import Message
from pathlib import Path
from typing import Any

import pytest
import yaml
from harness import copy_graph, take_in

from opn_gate import fidelity, modes, products, qa, schemas, watch
from opn_gate.paths import Change
from opn_gate.watch import UpstreamError

REPO = "google-deepmind/formal-conjectures"
PATH = "FormalConjectures/ErdosProblems/68.lean"
PINNED = "c" * 40
HEAD = "d" * 40
SOURCE_URL = f"https://github.com/{REPO}/blob/{PINNED}/{PATH}"
ERDOS_URL = "https://www.erdosproblems.com/68"
DB_REPO, DB_PATH = "teorth/erdosproblems", "data/problems.yaml"
DB_HEAD = "e" * 40
WHEN = "2026-09-12T04:17:00Z"
UPSTREAM_TEXT = b"theorem erdos_68 : Irrational (\\sum n, 1 / (n ! - 1)) := by\n  sorry\n"
EDITED_TEXT = (
    b"theorem erdos_68 : Irrational (\\sum n in Set.Ici 2, 1 / (n ! - 1)) := by\n  sorry\n"
)
INJECTION = "<script>alert('drift')</script>"


def database(status: str, number: str = "68", last_update: str = "2025-10-18") -> bytes:
    """The site's own status database, in its published shape: a list of problems by number."""
    text: str = yaml.safe_dump(
        [
            {"number": "1", "status": {"state": "open", "last_update": "2025-08-31"}},
            {"number": number, "status": {"state": status, "last_update": last_update}},
        ]
    )
    return text.encode()


@dataclass
class FakeUpstream:
    """The seam, scripted: heads per repository, files per (repo, ref, path), pages per url.
    ``fail`` makes every call raise (an outage or a 401), ``down`` one repository's; ``calls`` is
    what was asked."""

    heads: dict[str, str] = field(default_factory=lambda: {REPO: HEAD, DB_REPO: DB_HEAD})
    files: dict[tuple[str, str, str], bytes] = field(
        default_factory=lambda: {
            (REPO, PINNED, PATH): UPSTREAM_TEXT,
            (REPO, HEAD, PATH): EDITED_TEXT,
        }
    )
    db: bytes | None = field(default_factory=lambda: database("open"))
    fail: str | None = None
    down: str | None = None
    calls: list[str] = field(default_factory=list)

    def head(self, repo: str) -> str:
        self.calls.append(f"head:{repo}")
        if self.fail or self.down == repo:
            raise UpstreamError(self.fail or f"{repo} is down")
        return self.heads[repo]

    def fetch(self, repo: str, ref: str, path: str) -> bytes | None:
        self.calls.append(f"fetch:{repo}:{ref[:4]}:{path}")
        if self.fail or self.down == repo:
            raise UpstreamError(self.fail or f"{repo} is down")
        if (repo, ref, path) == (DB_REPO, DB_HEAD, DB_PATH):
            return self.db
        return self.files.get((repo, ref, path))


def imported_target(tmp_path: Path, target_id: str = "erdos-68", **overrides: Any) -> Path:
    """A curated target imported from Formal Conjectures at ``PINNED``, as import-fc leaves it."""
    existing = tmp_path / "graph"
    root = existing if existing.exists() else copy_graph(tmp_path, publish=True)
    take_in(
        root,
        target_id=target_id,
        track="open",
        source={"kind": "formal-conjectures", "ref": PATH, "url": SOURCE_URL},
        provenance={
            "statement_source": "formal-conjectures",
            "author": "The Formal Conjectures Authors",
            "adversarially_reviewed": False,
            "upstream_commit": PINNED,
            "upstream_path": PATH,
        },
        sources=[
            {
                "kind": "formal-conjectures",
                "url": SOURCE_URL,
                "accessed": "2026-09-12",
                "licence": "Apache-2.0",
                "attribution": "The Formal Conjectures Authors",
                "quote_policy": "cite",
            }
        ],
        prior_art={"arxiv_query": None, "forum_url": ERDOS_URL, "summary": "Open since 1968."},
        **overrides,
    )
    return root


def index_row(root: Path, target_id: str) -> dict[str, Any]:
    prod = products.generate(root, rendered_from="5" * 40, commit_time=WHEN)
    doc = json.loads(prod.files[Path("targets/index.json")])
    return next(r for r in doc["targets"] if r["target_id"] == target_id)


# --- AC8: an upstream edit is flagged, requested, and frozen — never downgraded -------------------


def test_upstream_drift(tmp_path: Path) -> None:
    """AC8, R11: the path changed upstream — a revision request carrying the diff is opened,
    the drift flag is set, claimable becomes false with the reason named, and the fidelity
    grade is unchanged."""
    root = imported_target(tmp_path)
    target = root / "targets" / "erdos-68"
    grade_before = fidelity.target_grade(target)
    host = FakeUpstream()

    report = watch.watch(root, host, date=WHEN)
    assert report.exit_code == 0
    item = next(t for t in report.targets if t.target_id == "erdos-68")
    assert item.drift == "drifted" and item.head_commit == HEAD
    drift_rel, request_rel = item.written
    assert drift_rel == "targets/erdos-68/drift/20260912T041700Z-opn-watcher-upstream-edit.yaml"
    record = schemas.load_yaml(root / drift_rel, watch.DRIFT_SCHEMA)
    assert record["kind"] == "upstream-edit" and record["state"] == "flagged"
    assert record["upstream"] == {
        "repo": REPO,
        "path": PATH,
        "pinned_commit": PINNED,
        "head_commit": HEAD,
    }
    assert "-theorem erdos_68 : Irrational" in record["diff"]
    assert "+theorem erdos_68 : Irrational (\\sum n in Set.Ici 2" in record["diff"]
    assert record["statement_hash"] == qa.subject_hash(target, "root")

    request = schemas.load_yaml(root / request_rel, "revision-request/v2")
    assert request["defect_class"] == "upstream-drift" and request["node"] == "and-reassoc"
    assert request["contributor"] == watch.WATCHER
    assert "pinned " + PINNED[:12] in request["evidence"]["text"]
    assert "+theorem erdos_68" in request["evidence"]["text"]

    state = watch.drift_state(target, qa.subject_hash(target, "root"))
    assert state.frozen and state.edit is not None and state.resolved is None
    row = index_row(root, "erdos-68")
    assert row["claimable"] is False and "upstream-drift" in row["not_claimable"]
    assert fidelity.target_grade(target) == grade_before == "mechanical-only"
    assert row["fidelity"] == "mechanical-only"

    # The gate accepts the pair as a curator's pull request (R11; the watcher is listed).
    listed = modes.Curators((("watcher", "opn-watcher-bot"),))
    changes = [Change("A", drift_rel), Change("A", request_rel)]
    curated = modes.classify(changes, author="opn-watcher-bot", curators=listed)
    assert curated.mode == "curator", curated.problems
    assert modes.check(root, curated) == []
    # A person's own request does not ride along (F12-Q12's shape).
    personal = dict(request)
    personal["defect_class"] = "junk-value"
    other = "targets/erdos-68/nodes/and-reassoc/revisions/20260912T050000Z-alice.yaml"
    (root / other).write_text(yaml.safe_dump(personal), encoding="utf-8")
    mixed = modes.classify(
        [Change("A", drift_rel), Change("A", other)], author="opn-watcher-bot", curators=listed
    )
    assert [d.code for d in modes.check(root, mixed)] == ["defect-class"]


def test_a_second_run_does_not_flag_the_same_head_twice(tmp_path: Path) -> None:
    root = imported_target(tmp_path)
    host = FakeUpstream()
    first = watch.watch(root, host, date=WHEN)
    second = watch.watch(root, host, date="2026-09-13T04:17:00Z")
    assert len(first.targets[0].written) == 2 and second.targets[0].written == []
    assert any("already flagged" in n for n in second.targets[0].notes)
    # A further upstream move is a new flag.
    host.heads[REPO] = "e" * 40
    host.files[(REPO, "e" * 40, PATH)] = b"theorem erdos_68 : True := by\n  sorry\n"
    third = watch.watch(root, host, date="2026-09-14T04:17:00Z")
    assert len(third.targets[0].written) == 2


def test_an_unchanged_path_and_an_unpinned_target_write_nothing(tmp_path: Path) -> None:
    """R11: no difference, no record; a target the network authored is not watched."""
    root = imported_target(tmp_path)
    take_in(root, target_id="euclid-primes")  # no upstream pin
    host = FakeUpstream(
        files={(REPO, PINNED, PATH): UPSTREAM_TEXT, (REPO, HEAD, PATH): UPSTREAM_TEXT}
    )
    report = watch.watch(root, host, date=WHEN)
    by_id = {t.target_id: t for t in report.targets}
    assert by_id["erdos-68"].drift == "unchanged" and by_id["erdos-68"].written == []
    assert by_id["euclid-primes"].drift == "not watched"
    assert by_id["propositional"].drift == "not watched"  # pre-F11: no record at all
    assert not (root / "targets/erdos-68/drift").exists()
    assert index_row(root, "erdos-68")["not_claimable"] == []  # F14-R1: listed and unsigned is open


def test_one_head_fetch_per_repository(tmp_path: Path) -> None:
    """§6: one upstream fetch of the head per distinct source repository, never per target."""
    root = imported_target(tmp_path)
    imported_target(tmp_path, "erdos-69")
    host = FakeUpstream()
    watch.watch(root, host, date=WHEN)
    assert host.calls.count(f"head:{REPO}") == 1


def test_a_revision_lifts_the_flag_and_a_curator_can_clear_it(tmp_path: Path) -> None:
    """Q16: the flag is scoped to the root's hash — a D-8 revision changes it and the freeze
    lifts; a curator who judges the edit irrelevant appends a cleared record."""
    root = imported_target(tmp_path)
    target = root / "targets" / "erdos-68"
    watch.watch(root, FakeUpstream(), date=WHEN)
    current = qa.subject_hash(target, "root")
    assert watch.drift_state(target, current).frozen
    assert not watch.drift_state(target, "f" * 64).frozen, "a revised root is not flagged"

    flag = watch.drift_state(target, current).edit
    assert flag is not None
    with pytest.raises(ValueError, match="not a flagged drift record"):
        watch.clear_drift(target, "ghost.yaml", author="mike", date=WHEN, note="n")
    watch.clear_drift(
        target,
        flag.name,
        author="mike",
        date="2026-09-13T00:00:00Z",
        note="the upstream edit is a docstring change",
    )
    assert not watch.drift_state(target, current).frozen
    row = index_row(root, "erdos-68")
    assert row["claimable"] is True and row["not_claimable"] == []  # the freeze lifted (F14-R1)


# --- AC9: resolved elsewhere is a flag for dormancy, and the status is untouched ------------------


def test_resolved_elsewhere(tmp_path: Path) -> None:
    """AC9, R12: the source flips the problem to solved — the target is flagged for D-33
    dormancy with the citation attached; its status stays what the curator declared."""
    root = imported_target(tmp_path)
    target = root / "targets" / "erdos-68"
    host = FakeUpstream(
        files={(REPO, PINNED, PATH): UPSTREAM_TEXT, (REPO, HEAD, PATH): UPSTREAM_TEXT},
        db=database("solved", last_update=f"2026-09-10 {INJECTION}"),
    )
    report = watch.watch(root, host, date=WHEN)
    item = report.targets[0]
    assert item.statuses == [(ERDOS_URL, "solved")] and len(item.written) == 1
    record = schemas.load_yaml(root / item.written[0], watch.DRIFT_SCHEMA)
    assert record["kind"] == "resolved-elsewhere" and record["upstream"] is None
    assert record["citation"]["url"] == ERDOS_URL and record["citation"]["status"] == "solved"
    # The database's words are kept as data with any markup stripped; the site escapes it (R14).
    assert "alert('drift')" in record["citation"]["text"]
    assert "<script>" not in record["citation"]["text"]
    assert f"{DB_REPO}@{DB_HEAD[:12]}" in record["citation"]["text"]
    state = watch.drift_state(target, qa.subject_hash(target, "root"))
    assert state.resolved is not None and not state.frozen, "a notice freezes nothing (R12)"
    row = index_row(root, "erdos-68")
    assert row["status"] == "listed", "the status is never changed by the watcher (R12)"
    assert "upstream-drift" not in row["not_claimable"]
    # The same status on the next run is not a second flag.
    again = watch.watch(root, host, date="2026-09-13T04:17:00Z")
    assert again.targets[0].written == []


def test_statuses_are_read_from_the_site_database_in_one_fetch(tmp_path: Path) -> None:
    """F12-T9: the problem pages lost their status markup in 2026-10, so 315 pages were fetched a
    day, one at a time, for a status nobody read, and a single slow one turned the run red. The
    site's database is one file, read once however many targets name a problem in it."""
    root = imported_target(tmp_path)
    imported_target(tmp_path, "erdos-68-b")
    host = FakeUpstream()
    report = watch.watch(root, host, date=WHEN, dry_run=True)
    assert [t.statuses for t in report.targets if t.pin] == [[(ERDOS_URL, "open")]] * 2
    assert host.calls.count(f"head:{DB_REPO}") == 1
    assert host.calls.count(f"fetch:{DB_REPO}:{DB_HEAD[:4]}:{DB_PATH}") == 1


@pytest.mark.parametrize(
    ("state", "flagged"),
    [
        ("open", False),
        ("open (Lean)", False),
        ("falsifiable", False),
        ("verifiable", False),
        ("decidable", False),
        ("proved", True),
        ("disproved (Lean)", True),
        ("solved", True),
        ("independent", True),
    ],
)
def test_a_state_that_is_still_open_is_not_a_resolution(
    tmp_path: Path, state: str, flagged: bool
) -> None:
    """F12-T9: the database says of an open problem what would settle it (``falsifiable``: open,
    a finite counterexample would do); only a settled state is resolved elsewhere (R12)."""
    root = imported_target(tmp_path)
    report = watch.watch(root, FakeUpstream(db=database(state)), date=WHEN, dry_run=True)
    assert ("resolved-elsewhere" in report.render()) is flagged


def test_a_calibration_target_is_a_known_result_and_is_never_flagged(tmp_path: Path) -> None:
    """F12-T9: a calibration target is chosen because the literature settled it (F15-R14). The
    first readable run named erdos-753 and erdos-964; a flag would have made them dormant."""
    root = imported_target(tmp_path)
    record = next(root.glob("targets/*/target.yaml"))
    record.write_text(record.read_text(encoding="utf-8") + "calibration: true\n", encoding="utf-8")
    report = watch.watch(root, FakeUpstream(db=database("proved")), date=WHEN, dry_run=True)
    assert "status 'proved'" in report.render(), "the status is still reported"
    assert "resolved-elsewhere" not in report.render()


def test_a_status_that_cannot_be_read_is_never_an_all_clear(tmp_path: Path) -> None:
    """F12-T9, C7: a page with no badge was a note on a green run for two months, so R12 looked at
    nothing and said so to nobody. A database that is down, gone, in another shape, or silent on
    the problem is a problem, and the run exits 1."""
    root = imported_target(tmp_path)
    for host in (
        FakeUpstream(down=DB_REPO),
        FakeUpstream(db=None),
        FakeUpstream(db=b"problems: {}\n"),
        FakeUpstream(db=b"[unclosed"),
        FakeUpstream(db=database("solved", number="69")),
    ):
        report = watch.watch(root, host, date=WHEN, dry_run=True)
        assert report.exit_code == 1 and "not an all-clear" in report.render()
        assert report.targets[0].drift == "drifted", "the upstream comparison still ran"


class _Answers:
    """``urlopen`` scripted: each call raises or answers the next item."""

    def __init__(self, *items: Any) -> None:
        self.items, self.calls = list(items), 0

    def __call__(self, _request: Any, timeout: float) -> Any:
        self.calls += 1
        item = self.items.pop(0)
        if isinstance(item, BaseException):
            raise item
        return io.BytesIO(item)


def test_a_slow_fetch_is_tried_again_and_a_missing_file_is_not(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """F12-T9: one timeout among a thousand sequential reads is weather, not an outage: three
    tries with a pause between them. A 404 is an answer, and a host that never answers is still
    an error (AC20)."""
    pauses: list[float] = []
    host = watch.GitUpstreamHost(sleep=pauses.append)

    def answers(*items: Any) -> _Answers:
        scripted = _Answers(*items)
        monkeypatch.setattr(urllib.request, "urlopen", scripted)
        return scripted

    busy = urllib.error.HTTPError("u", 503, "busy", Message(), None)
    assert answers(TimeoutError(), busy, b"text") and host.fetch(REPO, HEAD, PATH) == b"text"
    assert len(pauses) == 2 and pauses == sorted(pauses)

    gone = answers(urllib.error.HTTPError("u", 404, "gone", Message(), None))
    assert host.fetch(REPO, HEAD, PATH) is None and gone.calls == 1

    refused = answers(urllib.error.HTTPError("u", 401, "no", Message(), None))
    with pytest.raises(UpstreamError, match="answered 401"):
        host.fetch(REPO, HEAD, PATH)
    assert refused.calls == 1, "a refusal is not weather"

    down = answers(*[TimeoutError()] * 3)
    with pytest.raises(UpstreamError, match="TimeoutError"):
        host.fetch(REPO, HEAD, PATH)
    assert down.calls == 3


# --- AC20: unreachable is a warning and a non-zero exit, never a false all-clear -----------------


def test_upstream_unreachable_is_a_warning_not_all_clear(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """AC20: the host raises, or answers 401 — the run exits non-zero with a logged warning,
    writes no drift flag and opens no revision request."""
    root = imported_target(tmp_path)
    for failure in ("git ls-remote failed: could not resolve host", "fetching answered 401"):
        with caplog.at_level("WARNING", logger="opn_gate.watch"):
            report = watch.watch(root, FakeUpstream(fail=failure), date=WHEN)
        assert report.exit_code == 1
        assert report.targets[0].drift == "unreachable" and report.targets[0].written == []
        assert failure in report.render() and "not an all-clear" in report.render()
        assert any(failure in r.getMessage() for r in caplog.records)
    assert not (root / "targets/erdos-68/drift").exists()
    assert not (root / "targets/erdos-68/nodes/and-reassoc/revisions").exists()
    # A path missing at the *pinned* commit is a defect of the pin, reported and left alone.
    gone = FakeUpstream(files={(REPO, HEAD, PATH): EDITED_TEXT})
    report = watch.watch(root, gone, date=WHEN)
    assert report.exit_code == 1 and "pinned commit" in report.targets[0].problems[0]


def test_dry_run_reports_and_writes_nothing(tmp_path: Path) -> None:
    """AC13's shape: the dry run says what it would do, writes nothing, exits 0."""
    root = imported_target(tmp_path)
    host = FakeUpstream(db=database("solved"))
    report = watch.watch(root, host, date=WHEN, dry_run=True)
    assert report.exit_code == 0
    notes = report.targets[0].notes
    assert any("would flag upstream-edit" in n for n in notes)
    assert any("would flag resolved-elsewhere" in n for n in notes)
    assert report.targets[0].written == []
    assert not (root / "targets/erdos-68/drift").exists()
    text = report.render()
    assert "dry run" in text and "drifted" in text and "solved" in text


def test_the_tool_runs_a_dry_run_and_commits_on_a_branch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The command line: a dry run exits 0 and writes the report; ``--branch`` commits what a
    live run wrote; a missing graph is a usage error."""
    import importlib.util  # noqa: PLC0415

    # gate/tools is a directory of scripts, not a package: load the tool by its file.
    tool = Path(__file__).resolve().parents[1] / "tools" / "watch_upstream.py"
    spec = importlib.util.spec_from_file_location("watch_upstream", tool)
    assert spec is not None and spec.loader is not None
    watch_upstream: Any = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(watch_upstream)

    root = imported_target(tmp_path)
    env = {
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@x",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@x",
    }
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    subprocess.run(["git", "-C", str(root), "init", "-q"], check=True)
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(root), "commit", "-q", "-m", "seed"], check=True)
    monkeypatch.setattr(watch, "GitUpstreamHost", FakeUpstream)

    out = tmp_path / "report.txt"
    assert (
        watch_upstream.main(["--graph", str(root), "--dry-run", "--out", str(out), "--date", WHEN])
        == 0
    )
    assert "would flag upstream-edit" in out.read_text()
    assert (
        watch_upstream.main(["--graph", str(root), "--date", WHEN, "--branch", "watcher/test"]) == 0
    )
    log = subprocess.run(
        ["git", "-C", str(root), "log", "--oneline", "-1"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert "watcher: " in log and "2 record(s)" in log
    branch = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "--abbrev-ref", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    assert branch == "watcher/test"
    assert watch_upstream.main(["--graph", str(tmp_path / "nowhere")]) == 2
    assert watch_upstream.main(["--graph", str(root), "--date", "yesterday"]) == 2


# --- F12-T11: the statement is compared, and the registry's own mark is read ----------------------


def root_statement(root: Path) -> str:
    target = root / "targets" / "erdos-68"
    path = target / "nodes" / qa.root_node(target) / "Statement.lean"
    return path.read_text(encoding="utf-8")


def registry_file(
    root: Path,
    *,
    category: str = "research open",
    before: str = "",
    after: str = "",
    respell: tuple[str, str] | None = None,
    doc: str = "",
    proof: str | None = None,
) -> bytes:
    """The registry's file for the fixture's root: the theorem the target was imported from, with
    its attributes, whatever stands beside it, and one respelling of it."""
    statement = root_statement(root)
    theorem = statement[statement.index("theorem ") :]
    if respell is not None:
        assert respell[0] in theorem
        theorem = theorem.replace(respell[0], respell[1], 1)
    link = f', formal_proof using lean4 at\n  "{proof}"' if proof else ""
    note = f"/-- {doc} -/\n" if doc else ""
    return (
        f"import Util\n\nnamespace Erdos68\n{before}\n{note}@[{'category ' + category}, "
        f"AMS 11{link}]\n{theorem}\n{after}\nend Erdos68\n"
    ).encode()


def registry(pinned: bytes, head: bytes, **more: Any) -> FakeUpstream:
    return FakeUpstream(files={(REPO, PINNED, PATH): pinned, (REPO, HEAD, PATH): head}, **more)


def root_type(root: Path) -> str:
    """The fixture root's conclusion, as its Statement.lean writes it."""
    text = root_statement(root)
    return text[text.index("theorem ") : text.index(":=")].split(":", 1)[1].strip()


def test_a_file_that_moved_around_the_statement_is_not_an_edit_of_it(tmp_path: Path) -> None:
    """R11, C7: 418 of 938 pinned files had moved by 2026-12-28 and about 350 of them say the same
    thing of our statement: a reference, an attribute, a theorem added beside it. Flagging each
    would have closed claiming on a third of the site over nothing."""
    root = imported_target(tmp_path)
    head = registry_file(
        root,
        doc="See [KK26].",
        before="/-- unrelated -/\ndef other (n : Nat) : Nat := n + 1\n",
        after="@[category research open]\ntheorem beside : other 1 = 2 := by\n  sorry\n",
    )
    report = watch.watch(root, registry(registry_file(root), head), date=WHEN)
    item = report.targets[0]
    assert item.written == [] and item.problems == []
    assert any("the statement reads as it did at the pin" in n for n in item.notes), item.notes
    assert index_row(root, "erdos-68")["claimable"] is True


def test_a_correction_of_the_statement_is_still_flagged(tmp_path: Path) -> None:
    """R11: the edit the watch exists for freezes compute as before, also when it reaches the
    statement through a definition of the file rather than its own text."""
    root = imported_target(tmp_path)
    conclusion = root_type(root)
    edited = registry_file(root, respell=(conclusion, f"True ∧ ({conclusion})"))
    report = watch.watch(root, registry(registry_file(root), edited), date=WHEN)
    assert next(Path(w).name for w in report.targets[0].written).endswith("upstream-edit.yaml")
    assert "upstream-drift" in index_row(root, "erdos-68")["not_claimable"]


def test_the_registrys_solved_mark_is_resolved_elsewhere(tmp_path: Path) -> None:
    """R12: Formal Conjectures marks a statement ``research solved`` and links the proof. 87 open
    targets carried the mark on 2026-12-28 and the watch read only the Erdős database, so nothing
    here said that a problem was settled. It is a notice: nothing freezes, no status moves."""
    root = imported_target(tmp_path)
    link = "https://palomar-registry.org/entry.html?id=PALOMAR-2026-11-27-000033"
    head = registry_file(
        root, category="research solved, question", doc="Yes: proved in [KK26].", proof=link
    )
    host = registry(registry_file(root), head)
    report = watch.watch(root, host, date=WHEN)
    (written,) = report.targets[0].written
    record = schemas.load_yaml(root / written, watch.DRIFT_SCHEMA)
    assert record["kind"] == "resolved-elsewhere"
    citation = record["citation"]
    assert citation["url"] == f"https://github.com/{REPO}/blob/{HEAD}/{PATH}"
    assert citation["status"] == "research solved"
    assert link in citation["text"] and "Yes: proved in [KK26]." in citation["text"]
    row = index_row(root, "erdos-68")
    assert row["claimable"] is True and row["status"] == "listed"
    # The same mark at a later head is not a second notice.
    host.heads[REPO] = "e" * 40
    host.files[(REPO, "e" * 40, PATH)] = head
    assert watch.watch(root, host, date="2026-09-13T04:17:00Z").targets[0].written == []


def test_a_statement_the_registry_now_denies_is_settled_and_not_an_edit(tmp_path: Path) -> None:
    """R11, R12: where the answer turned out to be no, the registry restates the theorem as its
    negation. That is an answer, not a correction: the network's statement stays the question as
    it was asked, refuted by a variant (D-12), so no revision is requested and nothing freezes."""
    root = imported_target(tmp_path)
    conclusion = root_type(root)
    head = registry_file(
        root, category="research solved", respell=(conclusion, f"¬ ({conclusion})")
    )
    report = watch.watch(root, registry(registry_file(root), head), date=WHEN)
    (written,) = report.targets[0].written
    citation = schemas.load_yaml(root / written, watch.DRIFT_SCHEMA)["citation"]
    assert citation["status"] == "research solved: the answer is no"
    assert "states the negation" in citation["text"]
    assert index_row(root, "erdos-68")["claimable"] is True


def test_the_registry_and_the_database_leave_one_notice(tmp_path: Path) -> None:
    """R12: a problem both sources settle gets one notice, the registry's, since it speaks of our
    statement and the database of the whole problem. Two would flag each other's every morning."""
    root = imported_target(tmp_path)
    host = registry(
        registry_file(root),
        registry_file(root, category="research solved"),
        db=database("proved (Lean)"),
    )
    (written,) = watch.watch(root, host, date=WHEN).targets[0].written
    record = schemas.load_yaml(root / written, watch.DRIFT_SCHEMA)
    assert record["citation"]["url"].startswith("https://github.com/")
    assert "proved (Lean)" in record["citation"]["text"], "the database's word rides along"
    assert watch.watch(root, host, date="2026-09-13T04:17:00Z").targets[0].written == []


def test_a_calibration_target_the_registry_marks_solved_is_not_flagged(tmp_path: Path) -> None:
    root = imported_target(tmp_path)
    record = root / "targets/erdos-68/target.yaml"
    record.write_text(record.read_text(encoding="utf-8") + "calibration: true\n", encoding="utf-8")
    host = registry(registry_file(root), registry_file(root, category="research solved"))
    assert watch.watch(root, host, date=WHEN).targets[0].written == []
