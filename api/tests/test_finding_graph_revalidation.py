"""F14-T38 (2026-12-03): every MCP handshake after the window revalidated every ``graph.json``.

``initialize`` names the tutorial node (``mcp.auth.tutorial_phrase``), which reads every target's
``graph.json``. With 821 targets on the graph, each expired window (60 s) and each move of ``main``
put 821 conditional GETs in front of the answer, and at a new sha the raw host's CDN has none of
them: about 16 a second, past the Lambda's 29 s, every answer a 304. Three timeouts in a day.

What holds now, counted at the fake host: at the same head nothing is asked again (a raw URL at a
commit is immutable), and when the head moves one recursive tree read says which files changed, so
only those are fetched. With no tree to go by, the reads are exactly what they were (C7).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import pytest
from api_fakes import Harness
from mcp_client import McpClient
from test_finding_graph_doc_serial import many_targets

from opn_api import frontier, pending, precheck
from opn_api.app import ApiError
from opn_api.githost import GitHostError
from opn_api.mcp import reads as mcp_reads

OLD, NEW = "a" * 40, "b" * 40
TARGETS = 50
CHANGED = "bulk-007"


def graph_path(target_id: str) -> str:
    return f"targets/{target_id}/graph.json"


def set_status(h: Harness, target_id: str, status: str) -> None:
    h.githost.files[graph_path(target_id)] = json.dumps(
        {"nodes": [{"node_id": target_id, "status": status}]}
    ).encode()


@pytest.fixture
def warm(harness: Harness) -> Harness:
    """Every graph read once at ``OLD``; the counters then start at nothing."""
    harness.githost.head = OLD
    many_targets(harness, TARGETS)
    precheck.graph_doc(harness.context)
    assert len(graph_reads(harness)) == TARGETS  # a cold process still reads each file once
    reset(harness)
    return harness


def reset(h: Harness) -> None:
    h.githost.fetches.clear()
    h.githost.refs.clear()
    h.githost.tree_calls.clear()


def graph_reads(h: Harness) -> list[str]:
    return [p for p, _ in h.githost.fetches if p.endswith("/graph.json")]


def move(h: Harness) -> None:
    """``main`` moves by one commit that changes one target's graph."""
    set_status(h, CHANGED, "proved")
    h.githost.head = NEW
    frontier.expire(h.context)


def test_a_moved_head_reads_only_the_file_that_changed(warm: Harness) -> None:
    move(warm)
    doc = precheck.graph_doc(warm.context)
    assert doc[CHANGED][0]["status"] == "proved"
    assert len(doc) == TARGETS
    assert graph_reads(warm) == [graph_path(CHANGED)]
    assert warm.githost.tree_calls == [NEW]
    assert set(warm.githost.refs) == {NEW}, "nothing is read at another commit"


def test_an_expired_window_at_the_same_head_reads_nothing_again(warm: Harness) -> None:
    frontier.expire(warm.context)
    assert len(precheck.graph_doc(warm.context)) == TARGETS
    assert warm.githost.fetches == []
    assert warm.githost.tree_calls == []


def test_the_mcp_handshake_after_a_move_reads_only_the_file_that_changed(warm: Harness) -> None:
    """The call that timed out: a client's ``initialize`` and then ``get_target``."""
    move(warm)
    McpClient(warm).ok("server_info")
    assert graph_reads(warm) == [graph_path(CHANGED)]
    assert warm.githost.tree_calls == [NEW]


def test_a_second_answer_at_the_new_head_reads_nothing(warm: Harness) -> None:
    move(warm)
    precheck.graph_doc(warm.context)
    reset(warm)
    frontier.expire(warm.context)
    precheck.graph_doc(warm.context)
    assert warm.githost.fetches == []
    assert warm.githost.tree_calls == []


def truncated(h: Harness) -> None:
    h.githost.tree_truncated = True


def failing(h: Harness) -> None:
    def refuse(repo: str, ref: str) -> Any:
        h.githost.tree_calls.append(ref)
        msg = "GET /git/trees returned 502"
        raise GitHostError(msg)

    h.githost.list_tree = refuse  # type: ignore[method-assign]


@pytest.mark.parametrize("break_tree", [truncated, failing])
def test_without_a_tree_every_file_is_revalidated_as_before(
    warm: Harness, break_tree: Callable[[Harness], None]
) -> None:
    break_tree(warm)
    move(warm)
    doc = precheck.graph_doc(warm.context)
    assert doc[CHANGED][0]["status"] == "proved"
    assert sorted(graph_reads(warm)) == sorted(doc_paths())
    assert all(etag for path, etag in warm.githost.fetches if path.endswith("/graph.json"))


def test_a_head_that_was_never_known_keeps_the_window(harness: Harness) -> None:
    """No head, no immutable URL: the files age on the window and revalidate, with no tree."""
    many_targets(harness, TARGETS)
    precheck.graph_doc(harness.context)
    reset(harness)
    frontier.expire(harness.context)
    precheck.graph_doc(harness.context)
    assert sorted(graph_reads(harness)) == sorted(doc_paths())
    assert harness.githost.tree_calls == []


def doc_paths() -> list[str]:
    return [graph_path(f"bulk-{i:03d}") for i in range(TARGETS)]


def test_a_single_file_after_a_move_is_not_worth_a_tree(warm: Harness) -> None:
    """One conditional GET is cheaper than the whole tree; a tree already held is used."""
    move(warm)
    frontier.committed(warm.context, graph_path("bulk-001"))
    assert graph_reads(warm) == [graph_path("bulk-001")]
    assert warm.githost.tree_calls == []


def test_a_file_the_new_head_removed_is_not_served_as_fresh(warm: Harness) -> None:
    """The tree lacks the path, so the host is asked, and an optional read answers None."""
    path = graph_path("bulk-003")
    del warm.githost.files[path]
    warm.githost.head = NEW
    frontier.expire(warm.context)
    frontier.prefetch(warm.context, doc_paths())
    assert warm.githost.tree_calls == [NEW]
    assert graph_reads(warm) == [], "one file left to read is the caller's own read"
    assert mcp_reads.committed(warm.context, path, optional=True) is None
    assert pending.optional_committed(warm.context, path) is None
    assert graph_reads(warm) == [path, path]


def test_a_changed_file_that_cannot_be_read_is_retried_not_called_fresh(warm: Harness) -> None:
    """C7: the last good copy is served while the host is down, and the next read asks again."""
    move(warm)
    precheck.index_doc(warm.context)  # the head and the index are read; then the raw host fails
    original = warm.githost.fetch_raw

    def down(repo: str, ref: str, path: str, *, etag: str | None) -> Any:
        msg = "ConnectError"
        raise GitHostError(msg)

    warm.githost.fetch_raw = down  # type: ignore[method-assign]
    assert precheck.graph_doc(warm.context)[CHANGED][0]["status"] == "ready"
    warm.githost.fetch_raw = original  # type: ignore[method-assign]
    assert precheck.graph_doc(warm.context)[CHANGED][0]["status"] == "proved"


def test_every_committed_reader_reuses_a_file_at_the_same_head(warm: Harness) -> None:
    path = graph_path("bulk-001")
    for read in (frontier.committed, mcp_reads.committed, pending.optional_committed):
        frontier.expire(warm.context)
        assert read(warm.context, path) is not None
    assert warm.githost.fetches == []


def test_an_unreadable_graph_on_a_cold_process_is_still_an_outage(harness: Harness) -> None:
    harness.githost.head = OLD
    ids = many_targets(harness, TARGETS)
    del harness.githost.files[graph_path(ids[3])]
    with pytest.raises(ApiError) as caught:
        precheck.graph_doc(harness.context)
    assert caught.value.code == "graph-unreachable"
