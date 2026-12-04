"""F14-T39 (2026-12-03): a cold ``initialize`` reads one target's graph, not every target's.

The instructions name the tutorial node (``mcp.auth.tutorial_phrase``). On a process that holds
nothing that was 826 raw reads at 824 targets, for one name, past the Lambda's 29 s on a bad day
(F14-Q20). The tutorial target is the one called ``tutorial``, so its graph is asked first; the
name still comes from the graph's own ``tutorial: true`` row, never from a constant, and when that
target is not there, or marks no node, every graph is read as before.
"""

from __future__ import annotations

import json

from api_fakes import Harness
from mcp_client import McpClient
from test_finding_graph_doc_serial import many_targets

from opn_api import precheck
from opn_api.mcp import auth

TARGETS = 50
TUTORIAL = "tutorial"


def seed(h: Harness, *, marked: str | None, listed: bool = True) -> list[str]:
    """``TARGETS`` targets, and ``tutorial`` when ``listed``; ``marked``'s node is the tutorial."""
    ids = many_targets(h, TARGETS)
    if listed:
        ids.append(TUTORIAL)
        index = json.loads(h.githost.files["targets/index.json"])
        index["targets"].append({**index["targets"][0], "target_id": TUTORIAL})
        h.githost.files["targets/index.json"] = json.dumps(index).encode()
    for t in ids:
        node = {"node_id": f"{t}-node", "status": "proved", "tutorial": t == marked}
        h.githost.files[f"targets/{t}/graph.json"] = json.dumps({"nodes": [node]}).encode()
    return ids


def graph_reads(h: Harness) -> list[str]:
    return [p for p, _ in h.githost.fetches if p.endswith("/graph.json")]


def instructions(h: Harness) -> str:
    return str(McpClient(h).initialize().instructions)


def test_a_cold_handshake_reads_the_tutorial_targets_graph_alone(harness: Harness) -> None:
    seed(harness, marked=TUTORIAL)
    assert "`tutorial-node` (target `tutorial`)" in instructions(harness)
    assert graph_reads(harness) == ["targets/tutorial/graph.json"]


def test_the_unauthenticated_refusal_reads_it_alone_too(harness: Harness) -> None:
    seed(harness, marked=TUTORIAL)
    assert "`tutorial-node`" in str(auth.unauthorized(harness.context)["message"])
    assert graph_reads(harness) == ["targets/tutorial/graph.json"]


def test_a_tutorial_target_that_marks_no_node_falls_back_to_every_graph(harness: Harness) -> None:
    seed(harness, marked="bulk-007")
    assert "`bulk-007-node` (target `bulk-007`)" in instructions(harness)
    assert len(set(graph_reads(harness))) == TARGETS + 1


def test_an_index_without_the_tutorial_target_falls_back_to_every_graph(harness: Harness) -> None:
    seed(harness, marked="bulk-007", listed=False)
    assert "`bulk-007-node` (target `bulk-007`)" in instructions(harness)
    assert "targets/tutorial/graph.json" not in graph_reads(harness)
    assert len(graph_reads(harness)) == TARGETS


def test_an_unreadable_tutorial_graph_gives_the_generic_words(harness: Harness) -> None:
    """As before: one unreadable graph and the name is not given (C7)."""
    seed(harness, marked=TUTORIAL)
    del harness.githost.files["targets/tutorial/graph.json"]
    assert auth.tutorial_phrase(harness.context) == auth.TUTORIAL_UNNAMED


def test_the_full_list_is_what_it_was(harness: Harness) -> None:
    seed(harness, marked=TUTORIAL)
    assert precheck.tutorial_nodes(harness.context) == ["tutorial/tutorial-node"]
    assert len(graph_reads(harness)) == TARGETS + 1
