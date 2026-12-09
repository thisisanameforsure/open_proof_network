"""F13-T39: a checker that never answered is not a file that ran out of time (testers 2026-12-09).

From about 15:30Z to 15:55Z on 2026-12-09 every ``POST /check`` answered
``504 check-timeout``, a one-line ``1 + 1 = 2`` included, and the message told each of three
agents to retry once and then make the proof cheaper. The call log shows what had happened: both
logged calls (``01M9DQY3ER0YM81E8ZSHBJ2Z7C``, ``01M9DR5VG87D5E1X1RT03JA71R``) carry
``axle_request_id: null``, so the hosted checker sent nothing back within the budget; it never
said the file was slow. The agents spent the half hour stubbing and splitting files that were
fine. The checker's own ``LeanTimeout`` answer (it ran the file and the file was slow) and a
transport that heard nothing are two facts, and the answer now says which one it is.
"""

from __future__ import annotations

from typing import Any

from api_fakes import FakeAxle
from mcp_client import TARGET
from test_checks import PROOF, harness_with, post, refused, seed

from opn_api.axle import AxleError

LEAN_TIMEOUT = {
    "error": "lean worker timeout after 20.0s",
    "exit_status": -9,
    "error_type": "LeanTimeout",
    "info": {"request_id": "req-timeout"},
}


def answer_to(reply: Any) -> dict[str, Any]:
    h = harness_with(axle=FakeAxle(replies=[reply]))
    seed(h)
    return refused(post(h, {"target_id": TARGET, "content": PROOF}), 504, "check-timeout")


def test_no_answer_says_the_checker_did_not_answer_and_how_to_tell_which() -> None:
    doc = answer_to(AxleError("AXLE check failed: ReadTimeout", timed_out=True))
    assert doc["details"]["checker_answered"] is False
    message = doc["message"]
    assert "no answer" in message
    # the probe that tells a slow file from a slow checker, as the agents found it
    assert "one-line" in message
    assert not message.startswith("the check did not finish")


def test_the_checkers_own_timeout_still_blames_the_file() -> None:
    doc = answer_to(LEAN_TIMEOUT)
    assert doc["details"]["checker_answered"] is True
    assert doc["details"]["axle_request_id"] == "req-timeout"
    assert "exact?" in doc["message"]
    assert "no answer" not in doc["message"]
