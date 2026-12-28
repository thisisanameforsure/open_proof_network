"""F14-T40: the scheduled soundness screens (``gate/tools/qa_screens.py`` and its workflow).

The job had never been green: from 2026-09-21 to 2026-11-16 the proved tutorial was its one
"finding", and from 2026-11-23, with 945 targets instead of 27, it was cancelled at its 90-minute
cap every week having reached the letter e. The tests hold what each of those was missing: a
target is skipped when it is settled, every other one has a turn, and what a run did not reach or
could not judge is said.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

from opn_gate import qa

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "qa-screens.yml"


def _load() -> Any:
    path = ROOT / "gate" / "tools" / "qa_screens.py"
    spec = importlib.util.spec_from_file_location("qa_screens", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


tool = _load()


def index(*rows: tuple[str, str, bool]) -> dict[str, Any]:
    return {"targets": [{"target_id": t, "status": s, "calibration": c} for t, s, c in rows]}


def screen(findings: tuple[str, ...] = (), **notes: str) -> str:
    """A ``qa screen`` document: a check named in ``notes`` is inconclusive, saying that."""
    checks = [
        {"check": c, "verdict": "pass", "note": None}
        for c in ("compile", "screen-statement", "screen-negation", "screen-false")
        if c.replace("-", "_") not in notes and c not in findings
    ]
    checks += [{"check": c, "verdict": "fail", "note": "proved"} for c in findings]
    checks += [
        {"check": c.replace("_", "-"), "verdict": "inconclusive", "note": n}
        for c, n in notes.items()
    ]
    return json.dumps(
        {"clean": not findings and not notes, "findings": list(findings), "checks": checks}
    )


def test_every_unsettled_target_has_a_turn_and_a_settled_one_none() -> None:
    ids = [f"t-{n}" for n in range(500)]
    rows = index(
        *((t, "listed", False) for t in ids),
        ("tutorial", "resolved", False),
        ("erdos-753", "listed", True),
    )
    turns = [tool.chosen(rows, only=None, which=n, slices=28) for n in range(28)]
    assert sorted(t for turn in turns for t in turn) == sorted(ids)
    assert max(len(turn) for turn in turns) < 45, "no day carries the whole load"
    # A target that arrives moves nobody else's turn.
    more = index(*((t, "listed", False) for t in [*ids, "aaa"]))
    for n, turn in enumerate(turns):
        assert set(tool.chosen(more, only=None, which=n, slices=28)) - {"aaa"} == set(turn)
    # A person who names a target gets it, settled or not.
    assert tool.chosen(rows, only="tutorial", which=0, slices=28) == ["tutorial"]


@pytest.mark.parametrize(
    ("code", "out", "outcome"),
    [
        (0, screen(), "clean"),
        (1, screen(findings=("screen-negation",)), "finding"),
        (1, screen(screen_false=qa.NOTE_TIMEOUT), "undecided"),
        (1, screen(screen_false=qa.NOTE_TIMEOUT, screen_negation=qa.NOTE_BUDGET), "undecided"),
        (1, screen(screen_false=qa.NOTE_TIMEOUT, screen_negation="goal-not-elaborated"), "broken"),
        (1, screen(compile=qa.NOTE_TIMEOUT, screen_false="the statement does not"), "broken"),
        (1, screen(), "broken"),
        (2, "", "broken"),
        (0, "{}", "broken"),
    ],
)
def test_only_a_plain_answer_is_green(code: int, out: str, outcome: str) -> None:
    """C7: an attempt that ran out of time is listed and asks nobody to act; anything the tool
    cannot read as an answer is broken, never clean."""
    got = tool.outcome_of("t", code, out, "opn-gate: docker is down\n")
    assert got.outcome == outcome
    if out == "":
        assert "docker is down" in got.detail


def test_a_spent_budget_is_reported_and_red(tmp_path: Path) -> None:
    """The run that was cancelled said nothing; one that stops itself names what it left."""
    now = iter(range(0, 10_000, 100))
    results = tool.screen_all(
        ["a", "b", "c", "d"],
        lambda _t: (0, screen(), ""),
        budget_s=250,
        workers=1,
        clock=lambda: float(next(now)),
    )
    assert [r.outcome for r in results] == ["clean", "clean", "not run", "not run"]
    text = tool.summary(results, "slice 3 of 28")
    assert "4 statements: 2 clean, 0 undecided, 0 finding, 0 broken, 2 not run." in text
    assert "`c`" in text and "`a`" not in text


@pytest.mark.parametrize(
    ("out", "exit_code"), [(screen(), 0), (screen(findings=("screen-statement",)), 1)]
)
def test_the_tool_end_to_end(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, out: str, exit_code: int
) -> None:
    graph = tmp_path / "graph"
    (graph / "targets").mkdir(parents=True)
    (graph / "targets" / "index.json").write_text(json.dumps(index(("abc", "listed", False))))
    monkeypatch.setattr(tool, "runner", lambda _g, _o: lambda _t: (exit_code, out, ""))
    page = tmp_path / "summary.md"
    args = ["--graph", str(graph), "--out", str(tmp_path / "o"), "--summary", str(page)]
    assert tool.main([*args, "--target", "abc"]) == exit_code
    assert "1 statements" in page.read_text()
    assert tool.main([*args, "--target", "ghost"]) == 2
    assert tool.main([*args, "--slices", "1", "--slice", "0"]) == exit_code


def test_the_job_outlives_the_budget_it_gives_the_tool() -> None:
    """The cap has to leave room for the image pull and the last screen, or the job is cancelled
    before it reports; and it holds no secret and no write (C8)."""
    doc = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    job = doc["jobs"]["screen"]
    step = next(s for s in job["steps"] if "qa_screens.py" in str(s.get("run")))
    budget = int(step["env"]["BUDGET_S"])
    assert budget + 30 * 60 <= int(job["timeout-minutes"]) * 60 <= 360 * 60
    assert doc["permissions"] == {"contents": "read"}
    assert "secrets." not in WORKFLOW.read_text(encoding="utf-8")
