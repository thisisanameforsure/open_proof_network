"""F14-T11L, F14-T40: the D-9 soundness screens over the live roots, a share of them each run.

    uv run python gate/tools/qa_screens.py --graph graph --slices 28 [--slice N | --target ID]
        [--budget-s 18000] [--workers 2] --out screens

``opn-gate qa screen`` tries to prove a root statement, its negation and ``False`` from its
hypotheses; a success is a *finding*, because a statement a tactic settles is not the conjecture
anybody meant (F12-R3). This runs it, in the step-3 sandbox, over one slice of the roots nobody
has settled. A target's slice is a hash of its id, so it does not move as targets arrive, and
``--slices`` runs in a row cover every one of them.

What each screen comes to, and what turns the run red (exit 1):

    clean       nothing was proved                                              green
    undecided   an attempt ran out of its budget; listed, and nobody has to act  green
    finding     a screen succeeded: a curator routes it (F12-R4)                  red
    broken      the screen could not judge the statement (it did not compile, or
                its copy of the goal did not elaborate)                           red
    not run     the time budget was spent before its turn (C7)                    red

A resolved target is skipped: its statement is proved, so the screen finding it provable says
nothing (the tutorial alone kept every run red from 2026-09-21 to 2026-11-16). A calibration
target is a known theorem and is skipped for the same reason.

It writes nothing to the graph: the records ``qa screen`` leaves are in this run's clone.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "gate"))

from opn_gate import qa  # noqa: E402 — gate/ on the path

CLEAN, UNDECIDED, FINDING, BROKEN, NOT_RUN = "clean", "undecided", "finding", "broken", "not run"
RED = (FINDING, BROKEN, NOT_RUN)
OUT_OF_TIME = (qa.NOTE_TIMEOUT, qa.NOTE_BUDGET)
DETAIL_CAP = 300


@dataclass(frozen=True)
class Screened:
    target: str
    outcome: str
    detail: str = ""


Run = Callable[[str], tuple[int, str, str]]


def slice_of(target_id: str, slices: int) -> int:
    return int(hashlib.sha256(target_id.encode()).hexdigest()[:8], 16) % slices


def chosen(index: dict[str, Any], *, only: str | None, which: int, slices: int) -> list[str]:
    """The targets this run screens: the one named, or the slice's unsettled roots."""
    rows = index["targets"]
    if only:
        return [r["target_id"] for r in rows if r["target_id"] == only]
    return sorted(
        r["target_id"]
        for r in rows
        if r["status"] != "resolved"
        and not r.get("calibration")
        and slice_of(r["target_id"], slices) == which
    )


def outcome_of(target: str, code: int, out: str, err: str) -> Screened:
    """What one ``qa screen`` run says. Anything it did not say plainly is ``broken`` (C7)."""
    try:
        doc = json.loads(out)
        checks = {c["check"]: c for c in doc["checks"]}
        findings, clean = list(doc["findings"]), bool(doc["clean"])
    except (ValueError, KeyError, TypeError):
        said = [line for line in err.splitlines() if line.strip()]
        return Screened(target, BROKEN, f"exit {code}: {said[-1] if said else 'no output'}")
    if findings:
        return Screened(target, FINDING, ", ".join(findings))
    if clean and code == 0:
        return Screened(target, CLEAN)
    short = {k: str(c.get("note") or "") for k, c in checks.items() if c["verdict"] != "pass"}
    if short and all(any(n in note for n in OUT_OF_TIME) for note in short.values()):
        return Screened(target, UNDECIDED, "out of time: " + ", ".join(short))
    detail = "; ".join(f"{k}: {note}" for k, note in short.items()) or f"exit {code}"
    return Screened(target, BROKEN, detail)


def screen_all(
    targets: Sequence[str],
    run: Run,
    *,
    budget_s: float,
    workers: int,
    clock: Callable[[], float] = time.monotonic,
) -> list[Screened]:
    """Every target's screen, none started once the budget is spent: the job reports what it did
    not reach, where a run cancelled at its cap had reported nothing for five weeks."""
    started = clock()

    def one(target: str) -> Screened:
        if clock() - started > budget_s:
            return Screened(target, NOT_RUN, "the time budget was spent")
        return outcome_of(target, *run(target))

    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(one, targets))


def summary(results: Sequence[Screened], title: str) -> str:
    """The run's page: the counts, then every row that is not clean."""
    counts = {o: sum(r.outcome == o for r in results) for o in (CLEAN, UNDECIDED, *RED)}
    lines = [
        f"## {title}",
        "",
        f"{len(results)} statements: " + ", ".join(f"{n} {o}" for o, n in counts.items()) + ".",
        "",
    ]
    rows = [r for r in results if r.outcome != CLEAN]
    if rows:
        lines += ["| target | outcome | detail |", "| --- | --- | --- |"]
        for r in sorted(rows, key=lambda r: (r.outcome not in RED, r.outcome, r.target)):
            detail = " ".join(r.detail.replace("|", "\\|").split())[:DETAIL_CAP]
            lines.append(f"| `{r.target}` | {r.outcome} | {detail} |")
    return "\n".join(lines) + "\n"


def runner(graph: Path, out: Path) -> Run:
    """``opn-gate qa screen`` in the image the target pins, its two streams kept in ``out``."""

    def run(target: str) -> tuple[int, str, str]:
        spec = json.loads((graph / "targets" / target / "gate-spec.json").read_text("utf-8"))
        image = spec.get("devcontainer_ref")
        if not image:
            return 2, "", "its gate-spec.json pins no image"
        done = subprocess.run(
            [
                *(sys.executable, "-m", "opn_gate.cli", "qa", "screen", target, "root"),
                *("--graph", str(graph), "--sandbox", "--image", image, "--no-build"),
            ],
            capture_output=True,
            text=True,
            check=False,
            env={**os.environ, "PYTHONPATH": str(ROOT / "gate")},  # config-exempt: a child's path
        )
        (out / f"screen-{target}.json").write_text(done.stdout, encoding="utf-8")
        (out / f"screen-{target}.err").write_text(done.stderr, encoding="utf-8")
        return done.returncode, done.stdout, done.stderr

    return run


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="qa_screens", description=__doc__.split("\n\n")[0])
    parser.add_argument("--graph", type=Path, required=True)
    parser.add_argument("--target", default="", help="screen only this target")
    parser.add_argument("--slices", type=int, default=28)
    parser.add_argument("--slice", type=int, help="which slice (default: by the day)")
    parser.add_argument("--budget-s", type=float, default=18000.0)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--summary", type=Path, help="append the summary to this file")
    args = parser.parse_args(argv)
    graph = args.graph.resolve()
    args.out.mkdir(parents=True, exist_ok=True)
    index = json.loads((graph / "targets" / "index.json").read_text(encoding="utf-8"))
    day = datetime.now(tz=UTC).toordinal()
    which = (day if args.slice is None else args.slice) % args.slices
    targets = chosen(index, only=args.target or None, which=which, slices=args.slices)
    if not targets and args.target:
        sys.stderr.write(f"qa_screens: no live target {args.target!r}\n")
        return 2
    title = args.target or f"slice {which} of {args.slices}"
    print(f"screening {len(targets)} statement(s), {title}", flush=True)
    results = screen_all(
        targets, runner(graph, args.out), budget_s=args.budget_s, workers=args.workers
    )
    text = summary(results, f"Soundness screens: {title}")
    print(text)
    if args.summary is not None:
        with args.summary.open("a", encoding="utf-8") as f:
            f.write(text)
    red = [r for r in results if r.outcome in RED]
    for r in red:
        print(f"::error::{r.target}: {r.outcome}: {' '.join(r.detail.split())[:DETAIL_CAP]}")
    return 1 if red else 0


if __name__ == "__main__":
    sys.exit(main())
