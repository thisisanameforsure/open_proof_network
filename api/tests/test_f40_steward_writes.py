"""F40-T11 / AC15 (R23, R25): a steward writes the answer the drafter declined.

``POST /studio/drafts`` with ``write`` starts a ``write`` job carrying the steward's words, 12
to 240 of them; the draft it makes is version 1 by that steward, of kind ``write``, and is read,
changed and published as any draft is. A ``draft`` job's input is exactly what it was, since the
studio's job reads its input strictly. Fixtures are ``test_studio_drafts``'s; every test runs on
both stores.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
import test_studio_drafts as sd
from api_fakes import Harness
from test_explanation_questions import TEXT, post, refused
from test_glosses_route import TARGET
from test_web_session import sign_in

from opn_api.store import Store

# test_studio_drafts's fixtures, by name, for pytest
keys = sd.keys
tree = sd.tree
head = sd.head
store = sd.store
no_poll_window = sd.no_poll_window


@pytest.fixture
def h(store: Store, tree: Path, head: str) -> Iterator[Harness]:
    harness = sd.studio_harness(store, tree)
    with harness.client:
        yield harness


def words(n: int) -> str:
    """``n`` words of a steward's answer, a sentence of them."""
    return " ".join(["swapping"] * (n - 1)) + " regroups."


def declined(h: Harness) -> tuple[dict[str, object], str, str]:
    """A question whose draft the drafter declined: the question, the draft id, alice's cookie."""
    q, job, draft_id = sd.started(h)
    sd.finish(h, job, sd.unready(job, "declined", "This cannot be answered from the record."))
    alice = sign_in(h, "code_alice")
    assert sd.draft_of(h, alice, draft_id)["state"] == "declined"
    return q, draft_id, alice


def test_a_steward_writes_the_answer_to_a_declined_question(
    h: Harness, tree: Path, head: str
) -> None:
    """AC15: a ``write`` job with the steward's words and nothing of a draft or a request; the
    draft waits for it, and once collected its version 1 is the steward's, of kind ``write``."""
    q, old, alice = declined(h)
    text = words(40)
    r = post(h, sd.DRAFTS, alice, {"target_id": TARGET, "question": q["id"], "write": text})
    assert r.status_code == 202, r.text
    doc = r.json()["draft"]
    assert doc["id"] != old and doc["state"] == "queued"
    assert doc["pending"]["kind"] == "write"
    job = sd.jobs(h)[-1]
    assert job["kind"] == "write"
    assert job["written"] == {"text": text}
    assert (job["draft"], job["request"]) == (None, None)
    assert job["question"]["text"] == TEXT
    assert "carol" not in json.dumps(job).casefold()  # R3 holds for a steward's job too
    made = sd.result(job, tree, head) | {"what": "Made the clip from the words."}
    made["record"] = made["record"] | {"drafted_with": None}  # R26: the script is a person's
    sd.finish(h, job, made)
    ready = sd.draft_of(h, alice, doc["id"])
    assert ready["state"] == "ready", ready
    [version] = ready["versions"]
    assert (version["n"], version["by"], version["kind"]) == (1, "alice", "write")


def test_a_draft_job_s_input_is_as_it_was(h: Harness) -> None:
    """The studio reads its input strictly: no ``written`` key on a job that has no words."""
    _, job, _ = sd.started(h)
    assert "written" not in job


@pytest.mark.parametrize("n", [11, 241])
def test_too_few_or_too_many_words_are_refused_and_nothing_starts(h: Harness, n: int) -> None:
    q, _, alice = declined(h)
    before = len(sd.jobs(h))
    body = {"target_id": TARGET, "question": q["id"], "write": words(n)}
    refused(post(h, sd.DRAFTS, alice, body), 400, "draft-invalid")
    assert len(sd.jobs(h)) == before


@pytest.mark.parametrize("bad", [None, 12, ["swapping"] * 20, "   "])
def test_words_that_are_not_text_are_refused(h: Harness, bad: object) -> None:
    q, _, alice = declined(h)
    before = len(sd.jobs(h))
    body = {"target_id": TARGET, "question": q["id"], "write": bad}
    refused(post(h, sd.DRAFTS, alice, body), 400, "draft-invalid")
    assert len(sd.jobs(h)) == before


def test_a_question_with_a_live_draft_takes_no_written_one(h: Harness) -> None:
    """R1 holds: while the drafter's draft is queued, the steward's words wait for it to end."""
    q, _, _ = sd.started(h)
    alice = sign_in(h, "code_alice")
    body = {"target_id": TARGET, "question": q["id"], "write": words(20)}
    refused(post(h, sd.DRAFTS, alice, body), 409, "draft-exists")


def test_a_failed_write_says_so_and_may_be_written_again(h: Harness) -> None:
    q, _, alice = declined(h)
    body = {"target_id": TARGET, "question": q["id"], "write": words(20)}
    first = post(h, sd.DRAFTS, alice, body).json()["draft"]
    job = sd.jobs(h)[-1]
    why = "The clip could not be split into rows without changing your words."
    sd.finish(h, job, sd.unready(job, "failed", why))
    failed = sd.draft_of(h, alice, first["id"])
    assert failed["state"] == "failed" and why in failed["reason"]
    again = post(h, sd.DRAFTS, alice, body)
    assert again.status_code == 202, again.text
    assert sd.jobs(h)[-1]["kind"] == "write"
