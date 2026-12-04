"""F40-T4 / AC7: what ``GET /session`` tells a steward, a curator and an asker (R21).

``questions`` lists, for a steward's targets and for a curator every target, those with
questions that have no answer: how many, and how many have a draft ready to read. ``answered``
lists, for anyone, their own questions answered in the last 30 days by an answer that is merged.
Both cost one read of the store per target that has questions, whatever the size of the graph,
and no read of the host that a session did not already make.

The fixture graph is ``test_explanation_questions``'s: ``alice`` an active steward of the one
target, the owner a listed curator, ``carol`` and ``bob`` neither.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from api_fakes import Harness
from test_explanation_questions import ANSWERED, HIDE, asked, post
from test_explanations import put_explanation, record
from test_glosses_route import CURATOR, TARGET, make_keys, make_tree
from test_session_host_reads import host_listings
from test_session_roles import session
from test_store_seam import dynamo
from test_studio_drafts import (
    PUBLISH,
    approval_key,
    draft_of,
    finish,
    jobs,
    result,
    studio_harness,
)
from test_studio_publish import merge
from test_web_session import sign_in

from opn_api import studio
from opn_api.store import MemoryStore, Question, Store

ELSEWHERE = "another-problem"  # a target that has a question and no steward
STUDIO_PAGE = f"/problems/{TARGET}/studio/"
VIDEO_PAGE = f"/problems/{TARGET}/#video"
SESSION_KEYS = {
    "signed_in", "login", "pseudonym", "curator", "stewards", "expires", "awaiting", "reviews",
    "questions", "answered",
}  # fmt: skip


@pytest.fixture(scope="module")
def keys(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    return make_keys(tmp_path_factory)


@pytest.fixture(scope="module")
def approval(tmp_path_factory: pytest.TempPathFactory) -> tuple[str, str]:
    return approval_key(tmp_path_factory)


@pytest.fixture
def tree(tmp_path: Path, keys: dict[str, Path]) -> Path:
    return make_tree(tmp_path, keys)


@pytest.fixture
def head(tree: Path) -> str:
    return put_explanation(tree, record(tree))


@pytest.fixture(params=["memory", "dynamodb"])
def store(request: pytest.FixtureRequest) -> Store:
    return MemoryStore() if request.param == "memory" else dynamo()


@pytest.fixture(autouse=True)
def no_poll_window(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(studio, "POLL_MIN_S", 0)


@pytest.fixture
def h(store: Store, tree: Path, head: str, approval: tuple[str, str]) -> Iterator[Harness]:
    harness = studio_harness(store, tree, {"OPN_API_APPROVAL_SIGNING_KEY": approval[0]})
    with harness.client:
        yield harness


def told(h: Harness, code: str) -> dict[str, Any]:
    """What a fresh sign-in's session says."""
    r = session(h, sign_in(h, code))
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "no-store"
    doc: dict[str, Any] = r.json()
    return doc


def asked_elsewhere(h: Harness, by: str = "dave") -> None:
    """A question on another target, written as the store keeps one."""
    h.store.add_question(
        Question(
            id="01JELSEWHERE0000000000000A",
            target_id=ELSEWHERE,
            explanation="9" * 64,
            part="p1",
            row="p1r1",
            t=3.0,
            text="A question on another problem altogether?",
            by=by,
            asked_at="2026-09-09T12:00:00Z",
        )
    )


def drafted(h: Harness, tree: Path, head: str, question: dict[str, Any]) -> str:
    """The question's job finishes and ``alice`` reads its draft; answers the draft's id."""
    job = next(j for j in jobs(h) if j["question"]["text"] == question["text"])
    finish(h, job, result(job, tree, head))
    alice = sign_in(h, "code_alice")
    stored = h.store.get_question(TARGET, question["id"])
    assert stored is not None and stored.draft is not None
    assert draft_of(h, alice, stored.draft)["state"] == "ready"
    return stored.draft


# --- the shape ----------------------------------------------------------------------------------


def test_the_session_gains_two_lists_and_a_signed_out_one_gains_nothing(h: Harness) -> None:
    doc = told(h, "code_carol")
    assert set(doc) == SESSION_KEYS
    assert doc["questions"] == [] and doc["answered"] == []
    assert session(h, None).json() == {"signed_in": False}


# --- AC7: questions waiting ---------------------------------------------------------------------


def test_a_steward_sees_their_target_s_waiting_questions_and_a_curator_every_target_s(
    h: Harness, tree: Path, head: str
) -> None:
    """AC7 (R21): a waiting question has no answer and is not hidden; ``to_read`` counts those
    whose draft is ready. The steward of one target sees that target, the curator every target
    that has one, and anyone else nothing."""
    carol, bob = sign_in(h, "code_carol"), sign_in(h, "code_bob")
    first = asked(h, carol, text="Why is the swap made before the regrouping?")
    asked(h, carol, text="Does the order of the two steps matter at all?")
    taken_back = asked(h, bob, text="A question its asker takes back again?")
    assert post(h, HIDE, bob, {"target_id": TARGET, "id": taken_back["id"]}).status_code == 200
    answered = asked(h, bob, text="A question that already has its answer?")
    h.store.answer_question(TARGET, answered["id"], "7" * 64, "2026-09-09T12:00:00Z")
    asked_elsewhere(h)

    here = {"target": TARGET, "waiting": 2, "to_read": 0, "page": STUDIO_PAGE}
    assert told(h, "code_alice")["questions"] == [here]
    drafted(h, tree, head, first)
    here = here | {"to_read": 1}
    assert told(h, "code_alice")["questions"] == [here]
    there = {
        "target": ELSEWHERE,
        "waiting": 1,
        "to_read": 0,
        "page": f"/problems/{ELSEWHERE}/studio/",
    }
    owner = told(h, "code_owner")
    assert owner["curator"] is True and owner["login"] == CURATOR
    assert owner["questions"] == [there, here]  # every target that has one, by id
    assert told(h, "code_carol")["questions"] == []  # an asker is no steward
    assert told(h, "code_bob")["questions"] == []


def test_a_target_whose_questions_all_have_answers_is_not_listed(
    h: Harness, tree: Path, head: str
) -> None:
    bob = sign_in(h, "code_bob")
    only = asked(h, bob)
    assert [row["waiting"] for row in told(h, "code_alice")["questions"]] == [1]
    h.store.answer_question(TARGET, only["id"], "7" * 64, "2026-09-09T12:00:00Z")
    assert told(h, "code_alice")["questions"] == []


# --- AC7: your question was answered ------------------------------------------------------------


def test_an_asker_sees_their_question_answered_only_once_the_answer_is_merged(
    h: Harness, tree: Path, head: str
) -> None:
    """AC7 (R21): published is not merged. The asker is told once the answer is on the record,
    for thirty days, and nobody else is told of it."""
    bob = sign_in(h, "code_bob")
    question = asked(h, bob, text="Why is the swap made before the regrouping?")
    draft_id = drafted(h, tree, head, question)
    alice = sign_in(h, "code_alice")
    r = post(h, PUBLISH, alice, {"target_id": TARGET, "id": draft_id})
    assert r.status_code == 201, r.text
    digest = r.json()["hash"]
    assert told(h, "code_bob")["answered"] == []  # an open pull request is not an answer
    assert told(h, "code_alice")["questions"] == []  # and it is no longer waiting

    merge(h, tree)
    mine = {"target": TARGET, "text": question["text"], "answer": digest, "page": VIDEO_PAGE}
    assert told(h, "code_bob")["answered"] == [mine]
    assert told(h, "code_alice")["answered"] == []  # the steward did not ask it
    assert told(h, "code_carol")["answered"] == []

    h.clock.advance(days=29)
    assert told(h, "code_bob")["answered"] == [mine]
    h.clock.advance(days=2)
    assert told(h, "code_bob")["answered"] == []  # thirty days, then it is gone


def test_a_question_answered_by_hand_is_listed_and_a_hidden_one_is_not(
    h: Harness, tree: Path, head: str
) -> None:
    """The steward's "this clip answers it" (F39) tells the asker as publishing does; a question
    its asker took back is in no list."""
    bob, carol = sign_in(h, "code_bob"), sign_in(h, "code_carol")
    first = asked(h, bob, text="Why is the swap made before the regrouping?")
    draft_id = drafted(h, tree, head, first)
    alice = sign_in(h, "code_alice")
    digest = post(h, PUBLISH, alice, {"target_id": TARGET, "id": draft_id}).json()["hash"]
    merge(h, tree)
    second = asked(h, carol, text="Is this the same swap as in the first step?")
    gone = asked(h, carol, text="A question its asker takes back again?")
    body = {"target_id": TARGET, "ids": [second["id"], gone["id"]], "answer": digest}
    assert post(h, ANSWERED, sign_in(h, "code_alice"), body).status_code == 200
    assert post(h, HIDE, carol, {"target_id": TARGET, "id": gone["id"]}).status_code == 200
    assert told(h, "code_carol")["answered"] == [
        {"target": TARGET, "text": second["text"], "answer": digest, "page": VIDEO_PAGE}
    ]


# --- what the two lists cost --------------------------------------------------------------------


def grown(h: Harness, extra: int) -> None:
    """``extra`` more targets in the index, none with a question."""
    index = json.loads(h.githost.files["targets/index.json"])
    index["targets"] = list(index["targets"]) + [
        {**index["targets"][0], "target_id": f"bulk-{i:04d}"} for i in range(extra)
    ]
    h.githost.files["targets/index.json"] = json.dumps(index).encode()
    h.context.files.clear()
    h.context.listings.clear()


@pytest.mark.parametrize("code", ["code_owner", "code_alice", "code_bob"])
def test_the_lists_cost_one_store_read_per_target_that_has_questions(
    h: Harness, tree: Path, head: str, code: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R21: with 300 more targets in the graph the session reads the questions of the two
    targets that have any, once each, and asks the host for no listing a session without the
    lists would not have asked for."""
    bob = sign_in(h, "code_bob")
    question = asked(h, bob, text="Why is the swap made before the regrouping?")
    draft_id = drafted(h, tree, head, question)
    alice = sign_in(h, "code_alice")
    assert post(h, PUBLISH, alice, {"target_id": TARGET, "id": draft_id}).status_code == 201
    merge(h, tree)
    asked_elsewhere(h)
    grown(h, 300)

    cookie = sign_in(h, code)
    read: list[str] = []
    real = h.store.list_questions

    def counted(target_id: str, limit: int) -> list[Question]:
        read.append(target_id)
        return real(target_id, limit)

    monkeypatch.setattr(h.store, "list_questions", counted)
    before = host_listings(h)
    doc = session(h, cookie).json()
    assert sorted(read) == [ELSEWHERE, TARGET]
    assert host_listings(h) - before <= 2  # what a signed-in session costs (F14-T33)
    if code == "code_bob":
        assert [row["answer"] for row in doc["answered"]] != []
    read.clear()
    before = host_listings(h)
    assert session(h, cookie).json() == doc
    assert host_listings(h) == before  # and nothing more at the same head
