"""F07-T91 replay: re-decide every recorded update of a merged proof or proposal with the shipped
pick.py (the graph branch ``f07-t91-cone``, first in the tests' REFS).

For each update: main's first-parent commits between the branch's previous base and the update,
the pull request's own diff, and the graph.json main carried at the update. Prints how many updates
were stale before and would be stale after.

Inputs, from ``gh`` against the graph (2026-12-01):
  merged400.json  gh pr list --state merged -L 400
                  --json number,headRefName,mergeCommit,createdAt,mergedAt
  prcommits.tsv   for each merged propose/ and submit/ pull request,
                  gh api repos/<graph>/pulls/<n>/commits:
                  number, sha, parents (comma-joined), subject

Run from the network repo root:
  PYTHONPATH=gate OPN_GRAPH_CHECKOUT=<graph checkout> uv run --frozen python \
      engineering/evidence/F07/task-91-replay.py <dir holding the inputs>
"""

from __future__ import annotations

import collections
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, "gate/tests")
from test_finding_merge_actor_workflow import load_doc, load_pick

GRAPH = os.environ["OPN_GRAPH_CHECKOUT"]


def git(*args: str) -> str:
    return subprocess.run(
        ["git", "-C", GRAPH, *args], capture_output=True, text=True, check=False
    ).stdout


def main(inputs: Path) -> None:
    pick = load_pick(load_doc())
    merged = {x["number"]: x for x in json.loads((inputs / "merged400.json").read_text())}
    rows: dict[int, list[tuple[str, list[str]]]] = collections.defaultdict(list)
    for line in (inputs / "prcommits.tsv").read_text().splitlines():
        number, sha, parents, _subject = line.split("\t")
        rows[int(number)].append((sha, parents.split(",")))
    out: collections.Counter[tuple[str, bool, bool]] = collections.Counter()
    for number, commits in sorted(rows.items()):
        merge = merged[number]["mergeCommit"]["oid"]
        files = git("diff", "--name-only", f"{merge}^1", merge).split()
        updates = [parents[1] for _sha, parents in commits if len(parents) == 2]
        if not updates:
            continue
        lane = pick["lane_of_paths"](files)
        previous = git("merge-base", commits[0][0], updates[0]).strip()
        for at in updates:
            walk = [
                git("diff", "--name-only", f"{c}^1", c).split()
                for c in git("rev-list", "--first-parent", f"{previous}..{at}").split()
            ]

            def graph_of(target: str, at: str = at) -> Any:
                try:
                    return json.loads(git("show", f"{at}:targets/{target}/graph.json"))
                except ValueError:
                    return None

            before = pick["stale_count"](walk, lane)
            after = pick["stale_count"](walk, lane, pick["spare_for"](files, graph_of))
            kind = "lone proof" if pick["proof_node"](files) else "other"
            out[(kind, before > 0, after > 0)] += 1
            previous = at
    for (kind, before, after), count in sorted(out.items()):
        print(count, kind, "stale before" if before else "fresh before",
              "stale after" if after else "fresh after")  # fmt: skip


if __name__ == "__main__":
    main(Path(sys.argv[1]))
