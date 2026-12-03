"""F14-T38 (2026-12-03): the deploy smoke asked ``get_target`` for every target, 821 sessions in
series, to find the tutorial node. The walk lasted three minutes, longer than the service's cache
window, so it met the handshake's revalidation of every graph on the way and failed two deploys.
The service already names the node in its instructions; the smoke reads the name there and asks for
that one target, which must agree.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from api_fakes import Harness
from mcp_client import TARGET, McpClient
from test_finding_graph_doc_serial import many_targets
from test_mcpfix_wa2_smoke import Shim

from opn_api.mcp import auth, server

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import smoke_mcp


class Counting(Shim):
    def __init__(self, harness: Harness) -> None:
        super().__init__(harness)
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def call(self, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        self.calls.append((name, arguments or {}))
        return super().call(name, arguments)


def graphs(h: Harness, tutorial: int | None) -> list[str]:
    """Forty targets with a schema-valid graph each; the one at ``tutorial`` marks its node."""
    doc = json.loads(h.githost.files[f"targets/{TARGET}/graph.json"])
    ids = many_targets(h)
    for i, target_id in enumerate(ids):
        node = {**doc["nodes"][0], "node_id": f"lesson-{i}", "tutorial": i == tutorial}
        h.githost.files[f"targets/{target_id}/graph.json"] = json.dumps(
            {**doc, "target_id": target_id, "nodes": [node]}
        ).encode()
    return ids


def find(h: Harness, ids: list[str], instructions: str) -> tuple[str | None, list[str], Counting]:
    client, problems = Counting(h), list[str]()
    found = smoke_mcp.find_tutorial(client, instructions, ids, problems)  # type: ignore[arg-type]
    return found, problems, client


def test_the_smoke_asks_for_the_tutorial_target_alone(harness: Harness) -> None:
    ids = graphs(harness, tutorial=11)
    instructions = str(McpClient(harness).initialize().instructions)
    found, problems, client = find(harness, ids, instructions)
    assert (found, problems) == ("lesson-11", [])
    assert client.calls == [("get_target", {"target_id": ids[11]})]


def test_a_named_node_its_graph_does_not_mark_is_a_problem(harness: Harness) -> None:
    ids = graphs(harness, tutorial=None)
    phrase = f"the tutorial node `lesson-11` (target `{ids[11]}`)"
    found, problems, _ = find(harness, ids, server.instructions(phrase))
    assert found is None
    assert any("lesson-11" in p for p in problems), problems


def test_instructions_that_name_no_tutorial_node_are_a_problem(harness: Harness) -> None:
    ids = graphs(harness, tutorial=None)
    found, problems, client = find(harness, ids, server.instructions(auth.TUTORIAL_UNNAMED))
    assert found is None
    assert problems
    assert len(client.calls) == 0
