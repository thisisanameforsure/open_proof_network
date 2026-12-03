"""F09-T84: an answer the function's host would refuse is refused by name instead.

On 2026-12-03 the live index of 945 targets was 4.7 MB. The service's answer carries a document
twice (text and structured content), Lambda escapes the body once more, and its limit on a
response is 6,291,556 bytes; so ``list_targets`` with ``full: true`` was a bare 500 naming
nothing, and the deploy's smoke failed on it.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from api_fakes import Harness
from mcp_client import McpClient

from opn_api.mcp import server

INDEX = "targets/index.json"


def grow_index(harness: Harness, rows: int, note: str) -> dict[str, Any]:
    """The fake host's index with ``rows`` copies of its first row, each carrying ``note``."""
    doc: dict[str, Any] = json.loads(harness.githost.files[INDEX])
    first = doc["targets"][0]
    doc["targets"] = [
        {**first, "target_id": f"target-{k}", "track": f"{note} {k}"} for k in range(rows)
    ]
    harness.githost.files[INDEX] = json.dumps(doc, ensure_ascii=False).encode()
    return doc


def wire_bytes(result: dict[str, Any]) -> int:
    """What the host carries: the body as a JSON string inside the function's own response."""
    return len(json.dumps(json.dumps(result)))


def test_an_answer_over_the_limit_is_refused_and_says_what_to_ask(harness: Harness) -> None:
    doc = grow_index(harness, 900, "∀ x ∈ ∃, " * 300)
    assert len(json.dumps(doc)) > server.ANSWER_LIMIT_BYTES // 3
    body = McpClient(harness).failed("list_targets", {"full": True})
    assert (body["error"], body["source"]) == ("answer-too-large", "adapter")
    assert "limit" in body["message"]
    assert "cursor" in body["message"]


def test_an_answer_under_the_limit_is_served_whole(harness: Harness) -> None:
    doc = grow_index(harness, 50, "small")
    assert McpClient(harness).ok("list_targets", {"full": True}) == doc


def test_the_paged_form_still_answers_when_the_whole_file_does_not(harness: Harness) -> None:
    grow_index(harness, 900, "∀ x ∈ ∃, " * 300)
    page = McpClient(harness).ok("list_targets", {"limit": 5, "fields": ["track"]})
    assert len(page["targets"]) == 5


@pytest.mark.parametrize("text", ["plain " * 2000, '"quoted" \\back\\ ' * 2000, "∃∀" * 4000])
def test_the_measure_is_never_under_what_the_host_carries(text: str) -> None:
    """Escapes count: a quote is four characters by the time it is sent, so a measure of the
    document alone would let through an answer the host refuses."""
    doc = {"text": text}
    result = {
        "content": [{"type": "text", "text": json.dumps(doc, ensure_ascii=False)}],
        "structuredContent": doc,
    }
    assert server.answer_bytes(doc) >= wire_bytes(result) - 200
