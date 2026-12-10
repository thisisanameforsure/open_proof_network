"""F03-T24: one render loads each target once (testers 2026-12-09).

A hole merged at 11:40:34Z on 2026-12-09 (#2936) was answered ``products-pending`` for about
fourteen minutes. Two of the jobs in that path each re-render the products of the whole graph
(945 targets): the post-merge job's products step took 2m49s, and render.yml's took 2m48s to
3m33s a pass and started again from scratch each time ``main`` moved under it (render
48297490519: three passes, twelve minutes). Profiled at the pin (network f8135d30, the live graph
at origin/main): ``graph.load_target`` ran 8,488 times for 945 targets, nine loads a target, most
through ``qa.root_node`` (7,543 calls), which loads the whole target to read its root id, and
``fidelity`` grades that call it per record. 2026-11-24 made each attestation parse once; the
target was still rebuilt from its files nine times.

Within one ``products.generate`` nothing is written, so a target loaded once is the target. The
memo lives only for that call: anything else that loads a target (the gate's checks, the
post-merge job's other steps) loads it afresh, as it always did. Counted at ``graph.load_nodes``,
the seam that reads a target's node files, never by the clock.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any

import pytest
from harness import TARGET, copy_graph

from opn_gate import graph, products, qa


@pytest.fixture
def loads(monkeypatch: pytest.MonkeyPatch) -> Counter[str]:
    seen: Counter[str] = Counter()
    real = graph.load_nodes

    def counted(graph_root: Path, target_id: str, *args: Any, **kwargs: Any) -> Any:
        seen[target_id] += 1
        return real(graph_root, target_id, *args, **kwargs)

    monkeypatch.setattr(graph, "load_nodes", counted)
    return seen


def test_a_render_loads_each_target_once(tmp_path: Path, loads: Counter[str]) -> None:
    root = copy_graph(tmp_path, publish=True)
    products.generate(root, rendered_from="0" * 40, commit_time="2026-12-09T12:00:00Z")
    assert loads[TARGET] == 1, f"{TARGET} loaded {loads[TARGET]} times in one render"


def test_outside_a_render_every_call_loads_afresh(tmp_path: Path, loads: Counter[str]) -> None:
    """The memo is the render's: a check that loads a target twice reads its files twice, so a
    file changed between the two is seen."""
    root = copy_graph(tmp_path, publish=True)
    products.generate(root, rendered_from="0" * 40, commit_time="2026-12-09T12:00:00Z")
    before = loads[TARGET]
    qa.root_node(root / "targets" / TARGET)
    qa.root_node(root / "targets" / TARGET)
    assert loads[TARGET] == before + 2
