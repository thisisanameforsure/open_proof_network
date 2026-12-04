"""F40-T8: the deploy smoke asks the Studio once, signed out, and wants to be refused.

A draft holds a viewer's question and an answer nobody has signed (F40-R4), so the one thing a
deploy must never do is answer the Studio to a caller with no session. The smoke cannot sign in,
which is exactly the caller to try: ``GET /studio`` must answer ``401 not-signed-in``. A 404 is
a failure too, since it means the deploy does not carry the route. The predicate is held to the
refusal the service really builds, so a reworded code fails here and not at a deploy
(2026-10-12), and the smoke prints the status and the code only, never a body.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest
from api_fakes import Harness

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import smoke

BASE = "https://service.example"


def answering(status: int, body: Any) -> Any:
    def call(url: str, **_: Any) -> tuple[int, Any]:
        assert url == f"{BASE}/studio?target_id={smoke.STUDIO_TARGET}"
        return status, body

    return call


def test_the_smoke_accepts_the_refusal_the_service_gives_a_signed_out_caller(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    response = harness.client.get("/studio", params={"target_id": smoke.STUDIO_TARGET})
    monkeypatch.setattr(smoke, "call", answering(response.status_code, response.json()))
    problems: list[str] = []
    smoke.studio_closed(BASE, problems)
    assert response.status_code == 401
    assert problems == []


@pytest.mark.parametrize(
    ("status", "body"),
    [
        (200, {"schema": "studio/v1", "questions": [{"text": "a viewer's words"}]}),
        (404, {"error": "not-found"}),
        (401, {"error": "unauthorized"}),
        (403, {"error": "not-a-steward"}),
        (500, "Internal Server Error"),
    ],
)
def test_the_smoke_reports_a_studio_that_answers_anything_else(
    status: int, body: Any, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(smoke, "call", answering(status, body))
    problems: list[str] = []
    smoke.studio_closed(BASE, problems)
    assert len(problems) == 1
    assert str(status) in problems[0]
    # a body is never repeated: on the day this fails it may be a viewer's question
    said = capsys.readouterr().out + problems[0]
    assert "a viewer's words" not in said


def test_the_read_only_smoke_asks_the_studio(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[str] = []

    def call(url: str, **_: Any) -> tuple[int, Any]:
        asked.append(url.removeprefix(BASE))
        return 200, {"ok": True, "entries": [], "nodes": {}}

    monkeypatch.setattr(smoke, "call", call)
    smoke.read_only(BASE, [])
    assert f"/studio?target_id={smoke.STUDIO_TARGET}" in asked
