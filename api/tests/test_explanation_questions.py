"""F39-T3 / AC4, AC5 (R5, R6, R7; D-35 v3.56): viewers' questions on an explanation.

A signed-in person asks a question about one line of a settled target's explanation video, at
the second they were watching. The service holds it as soft state, as it holds a claim: nothing
of it is on the graph, and losing it loses no record. Six routes, all the site's own (the web
session of F23, and its cross-site rule: the cookie counts only with the site's ``Origin`` and
``X-OPN-Web: 1``):

* ``GET /explanations/questions?target_id=`` is public; the cookie fills the reader's own fields.
* ``POST /explanations/questions`` asks; ``/same`` says "I have this question too";
  ``/hide`` takes one down (the asker, a steward of the target, a curator); ``/answered`` records
  which merged answer answers which questions (a steward or curator); ``/verdict`` says whether
  an answer answered it.

Every route test runs on both stores (the memory store and the DynamoDB one over the seam's
fake table), so the two cannot drift (conventions §1). No question's text reaches a model, and
no MCP operation reads or writes one (R7, AC5). Synthetic words only.
"""

from __future__ import annotations

import ast
import json
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from api_fakes import Harness, make_harness
from test_explanation_answers import answer, put_answer
from test_explanations import publish, put_explanation, record
from test_glosses_route import CURATOR, TARGET, make_keys, make_tree
from test_store_seam import both, dynamo  # noqa: F401 — both: the both-stores fixture, by name
from test_web_session import ENV, SITE, sign_in, web_headers

from opn_api import questions, routes
from opn_api import store as storemod
from opn_api.githost import GitHubUser
from opn_api.mcp import bijection
from opn_api.mcp.server import TOOLS
from opn_api.store import MemoryStore, Question, Store
from opn_gate import codes, models

ROUTE = "/explanations/questions"
SAME = f"{ROUTE}/same"
HIDE = f"{ROUTE}/hide"
ANSWERED = f"{ROUTE}/answered"
VERDICT = f"{ROUTE}/verdict"
WRITES = (ROUTE, SAME, HIDE, ANSWERED, VERDICT)
TEXT = "Why swap before regrouping here?"
ROW = "p2r1"  # the theorem's row of the fixture explanation; ``p1r1`` is the lemma's


@pytest.fixture(scope="module")
def keys(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    return make_keys(tmp_path_factory)


@pytest.fixture
def tree(tmp_path: Path, keys: dict[str, Path]) -> Path:
    """The propositional fixture: ``alice`` an active steward, one listed curator."""
    return make_tree(tmp_path, keys)


@pytest.fixture
def head(tree: Path) -> str:
    """The target's explanation, merged: rows ``p1r1`` and ``p2r1``, 42 seconds."""
    return put_explanation(tree, record(tree))


def harness_on(store: Store, env: dict[str, str] | None = None) -> Harness:
    h = make_harness({**ENV, **(env or {})}, store=store)
    h.githost.users["code_owner"] = GitHubUser(CURATOR, 7, "2015-01-01T00:00:00Z")
    h.githost.users["code_carol"] = GitHubUser("carol", 1003, "2019-01-01T00:00:00Z")
    return h


@pytest.fixture(params=["memory", "dynamodb"])
def store(request: pytest.FixtureRequest) -> Store:
    return MemoryStore() if request.param == "memory" else dynamo()


@pytest.fixture
def h(store: Store, tree: Path, head: str) -> Iterator[Harness]:
    """The service over the tree with its explanation merged, on each store in turn."""
    harness = harness_on(store)
    publish(harness, tree)
    with harness.client:
        yield harness


def ask(h: Harness, cookie: str | None, **over: Any) -> Any:
    body = {"target_id": TARGET, "row": ROW, "t": 12.5, "text": TEXT} | over
    return h.client.post(ROUTE, json=body, headers=web_headers(cookie) if cookie else {})


def asked(h: Harness, cookie: str, **over: Any) -> dict[str, Any]:
    r = ask(h, cookie, **over)
    assert r.status_code == 201, r.text
    question: dict[str, Any] = r.json()["question"]
    return question


def post(h: Harness, path: str, cookie: str | None, body: dict[str, Any]) -> Any:
    return h.client.post(path, json=body, headers=web_headers(cookie) if cookie else {})


def listing(h: Harness, cookie: str | None = None, target: str = TARGET) -> dict[str, Any]:
    headers = web_headers(cookie) if cookie else {}
    r = h.client.get(ROUTE, params={"target_id": target}, headers=headers)
    assert r.status_code == 200, r.text
    doc: dict[str, Any] = r.json()
    return doc


def refused(r: Any, status: int, code: str) -> dict[str, Any]:
    assert r.status_code == status, r.text
    body: dict[str, Any] = r.json()
    assert body["error"] == code, body
    return body


def nothing_stored(h: Harness) -> None:
    assert h.store.list_questions(TARGET, 200) == []
    assert h.store.list_verdicts(TARGET) == {}
    assert listing(h)["questions"] == []


def write_bodies(question_id: str = "q-0-01JABCDEFGHJKMNPQRSTVWXYZ0") -> dict[str, dict[str, Any]]:
    return {
        ROUTE: {"target_id": TARGET, "row": ROW, "t": 12.5, "text": TEXT},
        SAME: {"target_id": TARGET, "id": question_id},
        HIDE: {"target_id": TARGET, "id": question_id},
        ANSWERED: {"target_id": TARGET, "ids": [question_id], "answer": "a" * 64},
        VERDICT: {"target_id": TARGET, "answer": "a" * 64, "helped": True},
    }


# --- AC4: a signed-out caller writes nothing ------------------------------------------------------


@pytest.mark.parametrize("path", WRITES)
def test_a_signed_out_write_is_401_and_stores_nothing(h: Harness, path: str) -> None:
    """AC4: no cookie, so 401 ``not-signed-in`` on every write, and nothing is stored. The
    refusal answers the site's CORS, so the page can read why."""
    r = post(h, path, None, write_bodies()[path])
    body = refused(r, 401, "not-signed-in")
    assert "sign in" in body["message"].lower()
    r = h.client.post(path, json=write_bodies()[path], headers={"Origin": SITE, "X-OPN-Web": "1"})
    refused(r, 401, "not-signed-in")
    assert r.headers["access-control-allow-origin"] == SITE
    nothing_stored(h)


@pytest.mark.parametrize("path", WRITES)
def test_the_cookie_counts_only_from_the_sites_own_page(h: Harness, path: str) -> None:
    """F23-R3, as every route the site calls with the cookie: another origin's page, or a
    request without the marker header, is signed out whatever cookie it carries."""
    cookie = sign_in(h, "code_bob")
    body = write_bodies()[path]
    elsewhere = web_headers(cookie, origin="https://evil.example")
    refused(h.client.post(path, json=body, headers=elsewhere), 401, "not-signed-in")
    unmarked = web_headers(cookie, marked=False)
    refused(h.client.post(path, json=body, headers=unmarked), 401, "not-signed-in")
    nothing_stored(h)


@pytest.mark.parametrize("path", WRITES)
def test_a_bearer_token_is_not_a_sign_in(h: Harness, path: str) -> None:
    """R5, R7: a question is asked by a person signed in on the site. A token, which is what an
    agent holds, asks nothing."""
    token = h.token_for("code_bob", "bob")
    r = h.client.post(path, json=write_bodies()[path], headers=h.auth(token))
    refused(r, 401, "not-signed-in")
    nothing_stored(h)


# --- AC4: asking ----------------------------------------------------------------------------------


def test_a_question_appears_in_the_list_under_the_askers_login(h: Harness, head: str) -> None:
    """AC4, R5: published under the session's GitHub login, pinned to the row and the second,
    with the head version's hash and the row's part."""
    cookie = sign_in(h, "code_bob")
    r = ask(h, cookie, text=f"  {TEXT}  ")
    assert r.status_code == 201, r.text
    assert r.headers["cache-control"] == "no-store"
    question = r.json()["question"]
    assert question["id"].startswith("q-")
    assert question == {
        "id": question["id"],
        "explanation": head,
        "part": "p2",
        "row": ROW,
        "t": 12.5,
        "text": TEXT,  # trimmed
        "by": "bob",
        "asked_at": "2026-09-09T12:00:00Z",
        "same": 1,
        "i_same": False,
        "mine": True,
        "answer": None,
        "follows": None,
    }
    public = listing(h)
    assert public == {
        "target_id": TARGET,
        "explanation": head,
        "signed_in": False,
        "login": None,
        "may_moderate": False,
        "questions": [question | {"mine": False}],
        "verdicts": {},
    }
    mine = listing(h, cookie)
    assert (mine["signed_in"], mine["login"], mine["may_moderate"]) == (True, "bob", False)
    assert mine["questions"] == [question]


def test_the_list_is_public_and_answers_the_sites_cors(h: Harness) -> None:
    """The list is read by the page with the cookie, so it answers the credentialed CORS and is
    never cached; a cookie from another origin's page reads as signed out."""
    cookie = sign_in(h, "code_bob")
    asked(h, cookie)
    r = h.client.get(ROUTE, params={"target_id": TARGET}, headers=web_headers(cookie))
    assert r.headers["access-control-allow-origin"] == SITE
    assert r.headers["access-control-allow-credentials"] == "true"
    assert r.headers["cache-control"] == "no-store"
    elsewhere = h.client.get(
        ROUTE, params={"target_id": TARGET}, headers=web_headers(cookie, origin="https://x.example")
    ).json()
    assert (elsewhere["signed_in"], elsewhere["login"]) == (False, None)
    assert [q["mine"] for q in elsewhere["questions"]] == [False]
    for path in (ROUTE, *WRITES):
        pre = h.client.options(path, headers={"Origin": SITE})
        assert pre.status_code == 204, path
        assert "X-OPN-Web" in pre.headers["access-control-allow-headers"]


def test_a_steward_and_a_curator_may_moderate(h: Harness) -> None:
    assert listing(h, sign_in(h, "code_alice"))["may_moderate"] is True  # the target's steward
    assert listing(h, sign_in(h, "code_owner"))["may_moderate"] is True  # a listed curator
    assert listing(h, sign_in(h, "code_carol"))["may_moderate"] is False


def test_the_list_names_its_target(h: Harness) -> None:
    refused(h.client.get(ROUTE), 400, "target-id-missing")
    refused(h.client.get(ROUTE, params={"target_id": "no-such"}), 404, "target-unknown")
    cookie = sign_in(h, "code_bob")
    refused(ask(h, cookie, target_id="no-such"), 404, "target-unknown")
    refused(ask(h, cookie, target_id=None), 400, "target-id-missing")
    refused(ask(h, cookie, extra=1), 400, "unknown-field")
    nothing_stored(h)


# --- R5: the rules of a question, one by one ------------------------------------------------------


@pytest.mark.parametrize(
    ("over", "rule"),
    [
        ({"text": None}, "text"),
        ({"text": 7}, "text"),
        ({"text": "Too short"}, "10"),  # nine characters
        ({"text": "   Why so?   "}, "10"),  # counted after trimming
        ({"text": "x" * 301}, "300"),
        ({"text": "Why swap first?\nAnd why regroup?"}, "one line"),
        ({"text": "Why swap first?\u2028And regroup?"}, "one line"),
        ({"text": "Why swap\x07 before regrouping?"}, "control"),
        ({"text": "Why swap\tbefore regrouping?"}, "control"),
        ({"t": None}, "t"),
        ({"t": "12"}, "t"),
        ({"t": True}, "t"),
        ({"t": -0.5}, "0"),
        ({"t": 42.5}, "42"),  # the video is 42 seconds long
        ({"row": None}, "row"),
        ({"row": 3}, "row"),
        ({"follows": 3}, "follows"),
    ],
)
def test_a_question_that_breaks_a_rule_is_refused_naming_it(
    h: Harness, over: dict[str, Any], rule: str
) -> None:
    """R5: 400 ``question-invalid``, the message saying which rule; nothing is stored."""
    body = refused(ask(h, sign_in(h, "code_bob"), **over), 400, "question-invalid")
    assert rule in body["message"], body
    nothing_stored(h)


def test_the_edges_of_the_rules_are_inside(h: Harness) -> None:
    cookie = sign_in(h, "code_bob")
    assert asked(h, cookie, text="x" * 10, t=0)["t"] == 0
    assert asked(h, cookie, text="é" * 300, t=42)["text"] == "é" * 300  # characters, not bytes
    assert asked(h, cookie, text="Is 3 < 5 & why ∧ here?", t=7)["text"] == "Is 3 < 5 & why ∧ here?"


def test_a_row_the_head_explanation_lacks_is_404(h: Harness) -> None:
    refused(ask(h, sign_in(h, "code_bob"), row="p9r9"), 404, "row-unknown")
    nothing_stored(h)


def test_a_target_with_no_explanation_takes_no_question(store: Store, tree: Path) -> None:
    """409 ``no-explanation``; its list is empty and says so with a null hash."""
    h = harness_on(store)
    publish(h, tree)
    with h.client:
        refused(ask(h, sign_in(h, "code_bob")), 409, "no-explanation")
        doc = listing(h)
        assert (doc["explanation"], doc["questions"], doc["verdicts"]) == (None, [], {})


def test_follows_names_a_merged_answer(store: Store, tree: Path, head: str) -> None:
    """R5: a follow-up names the answer that did not answer it; an answer not on the record is
    404 ``answer-unknown``."""
    merged = put_answer(tree, answer(tree, head))
    h = harness_on(store)
    publish(h, tree)
    with h.client:
        cookie = sign_in(h, "code_bob")
        refused(ask(h, cookie, follows="f" * 64), 404, "answer-unknown")
        assert h.store.list_questions(TARGET, 200) == []
        assert asked(h, cookie, follows=merged)["follows"] == merged
        assert listing(h)["questions"][0]["follows"] == merged


# --- AC4: the rate limit --------------------------------------------------------------------------


def test_the_eleventh_question_in_the_hour_is_429(h: Harness) -> None:
    """AC4: ten an hour per login; the eleventh is refused with ``Retry-After`` and not stored.
    A refused question spends none of the ten, and another login has its own."""
    cookie = sign_in(h, "code_bob")
    for _ in range(3):
        refused(ask(h, cookie, text="short"), 400, "question-invalid")
    for n in range(10):
        asked(h, cookie, text=f"Question number {n} about this line?")
    r = ask(h, cookie, text="An eleventh question about this line?")
    refused(r, 429, "rate-limited")
    assert int(r.headers["retry-after"]) > 0
    assert len(listing(h)["questions"]) == 10
    asked(h, sign_in(h, "code_carol"))
    h.clock.advance(hours=1)
    asked(h, cookie, text="An eleventh question, an hour later?")


def test_the_thirty_first_question_in_the_day_is_429(h: Harness) -> None:
    """R5: thirty a day per login, whatever the hours."""
    cookie = sign_in(h, "code_bob")
    for hour in range(3):
        for n in range(10):
            asked(h, cookie, text=f"Question {n} of hour {hour} about this line?")
        h.clock.advance(hours=1)
    refused(ask(h, cookie, text="A thirty-first question today?"), 429, "rate-limited")
    assert len(h.store.list_questions(TARGET, 200)) == 30


# --- AC4, R6: the same question -------------------------------------------------------------------


def test_a_second_same_by_one_person_counts_once(h: Harness) -> None:
    """AC4: the count is of people who have the question, the asker among them: saying it twice
    counts once, and the asker's own "same" does not count them twice."""
    bob, carol, alice = (sign_in(h, c) for c in ("code_bob", "code_carol", "code_alice"))
    q = asked(h, bob)
    body = {"target_id": TARGET, "id": q["id"]}
    assert post(h, SAME, carol, body).json() == {"same": 2}
    assert post(h, SAME, carol, body).json() == {"same": 2}
    assert post(h, SAME, bob, body).json() == {"same": 2}  # the asker, already counted
    r = post(h, SAME, alice, body)
    assert (r.status_code, r.json()) == (200, {"same": 3})
    (as_carol,) = listing(h, carol)["questions"]
    assert (as_carol["same"], as_carol["i_same"], as_carol["mine"]) == (3, True, False)
    (as_bob,) = listing(h, bob)["questions"]
    assert (as_bob["same"], as_bob["i_same"], as_bob["mine"]) == (3, False, True)
    (public,) = listing(h)["questions"]
    assert (public["same"], public["i_same"], public["mine"]) == (3, False, False)


def test_same_and_hide_name_a_listed_question(h: Harness) -> None:
    cookie = sign_in(h, "code_carol")
    for path in (SAME, HIDE):
        unknown = {"target_id": TARGET, "id": "q-0-01JABCDEFGHJKMNPQRSTVWXYZ0"}
        refused(post(h, path, cookie, unknown), 404, "question-unknown")
        nonsense = {"target_id": TARGET, "id": "nonsense"}
        refused(post(h, path, cookie, nonsense), 404, "question-unknown")
        refused(post(h, path, cookie, {"target_id": TARGET, "id": 7}), 400, "arguments-invalid")
        refused(post(h, path, cookie, {"target_id": TARGET}), 400, "arguments-invalid")
        refused(post(h, path, cookie, {"target_id": "no-such", "id": "q"}), 404, "target-unknown")


# --- AC4, R6: hiding ------------------------------------------------------------------------------


def test_a_stranger_cannot_hide_a_question_and_a_steward_can(h: Harness) -> None:
    """AC4: 403 ``not-yours`` for anyone but the asker, a steward of the target or a curator;
    a hidden question leaves the list, and takes no "same" any more."""
    bob, carol, alice = (sign_in(h, c) for c in ("code_bob", "code_carol", "code_alice"))
    q = asked(h, bob)
    body = {"target_id": TARGET, "id": q["id"]}
    refused(post(h, HIDE, carol, body), 403, "not-yours")
    assert [x["id"] for x in listing(h)["questions"]] == [q["id"]]
    r = post(h, HIDE, alice, body)
    assert (r.status_code, r.json()) == (200, {"hidden": True})
    assert listing(h)["questions"] == []
    assert listing(h, bob)["questions"] == []  # hidden from its asker as well
    refused(post(h, SAME, carol, body), 404, "question-unknown")
    assert post(h, HIDE, alice, body).json() == {"hidden": True}  # hiding twice is no error


def test_the_asker_and_a_curator_can_hide(h: Harness) -> None:
    bob, owner = sign_in(h, "code_bob"), sign_in(h, "code_owner")
    mine, other = asked(h, bob), asked(h, bob, text="A second question about this line?")
    assert post(h, HIDE, bob, {"target_id": TARGET, "id": mine["id"]}).json() == {"hidden": True}
    assert post(h, HIDE, owner, {"target_id": TARGET, "id": other["id"]}).json() == {"hidden": True}
    assert listing(h)["questions"] == []


# --- the list -------------------------------------------------------------------------------------


def test_the_list_is_by_row_then_newest_first(h: Harness) -> None:
    """Rows in the explanation's order; within a row, the newest question first."""
    cookie = sign_in(h, "code_bob")
    first = asked(h, cookie, text="The first question on the theorem?")
    h.clock.advance(seconds=5)
    lemma = asked(h, cookie, row="p1r1", text="A question on the lemma's line?")
    h.clock.advance(seconds=5)
    second = asked(h, cookie, text="The second question on the theorem?")
    assert [q["id"] for q in listing(h)["questions"]] == [lemma["id"], second["id"], first["id"]]
    assert [q["part"] for q in listing(h)["questions"]] == ["p1", "p2", "p2"]


def test_the_list_holds_at_most_its_cap(h: Harness, monkeypatch: pytest.MonkeyPatch) -> None:
    """At most 200 of one target (here 3, the cap lowered): the newest are the ones listed."""
    monkeypatch.setattr(questions, "LIST_MAX", 3)
    cookie = sign_in(h, "code_bob")
    made = []
    for n in range(5):
        made.append(asked(h, cookie, text=f"Question number {n} about this line?")["id"])
        h.clock.advance(seconds=1)
    assert [q["id"] for q in listing(h)["questions"]] == made[:1:-1]


def test_a_question_on_a_row_the_current_explanation_lacks_is_not_listed(
    h: Harness, tree: Path, head: str
) -> None:
    """A later version of the explanation that drops a row drops its questions from the list;
    one on a row that is still there stays, naming the version it was asked on."""
    cookie = sign_in(h, "code_bob")
    kept = asked(h, cookie, row="p1r1", text="A question on the lemma's line?")
    asked(h, cookie)  # on p2r1
    later = record(tree, supersedes=head, title="Why conjunction regroups, again")
    later["parts"][1]["rows"][0]["id"] = "p2r9"
    new_head = put_explanation(tree, later)
    publish(h, tree)
    doc = listing(h)
    assert doc["explanation"] == new_head
    assert [(q["id"], q["explanation"]) for q in doc["questions"]] == [(kept["id"], head)]
    refused(ask(h, cookie), 404, "row-unknown")  # the old row takes no new question
    assert asked(h, cookie, row="p2r9")["explanation"] == new_head


# --- R6: which answer answers which questions -----------------------------------------------------


@pytest.fixture
def answered_h(store: Store, tree: Path, head: str) -> Iterator[tuple[Harness, str]]:
    """The service over a tree with one merged answer; answers the harness and that hash."""
    merged = put_answer(tree, answer(tree, head))
    harness = harness_on(store)
    publish(harness, tree)
    with harness.client:
        yield harness, merged


def test_a_steward_records_which_answer_answers_which_questions(
    answered_h: tuple[Harness, str],
) -> None:
    """R6: a steward of the target or a curator sets ``answer`` on each listed question; anyone
    else is 403 ``not-a-steward``; an answer not on the record is 404 ``answer-unknown``."""
    h, merged = answered_h
    bob, carol, alice, owner = (
        sign_in(h, c) for c in ("code_bob", "code_carol", "code_alice", "code_owner")
    )
    one, two = asked(h, bob), asked(h, carol, text="Does the order of the swap matter?")
    three = asked(h, carol, text="A third question, left unanswered?")
    body = {"target_id": TARGET, "ids": [one["id"], two["id"]], "answer": merged}
    refused(post(h, ANSWERED, carol, body), 403, "not-a-steward")
    refused(post(h, ANSWERED, bob, body), 403, "not-a-steward")  # not even the asker
    assert {q["answer"] for q in listing(h)["questions"]} == {None}
    refused(post(h, ANSWERED, alice, body | {"answer": "f" * 64}), 404, "answer-unknown")
    r = post(h, ANSWERED, alice, body)
    assert (r.status_code, r.json()) == (200, {"answered": 2})
    by_id = {q["id"]: q["answer"] for q in listing(h)["questions"]}
    assert by_id == {one["id"]: merged, two["id"]: merged, three["id"]: None}
    # A curator may too; an id that is no question of the target is passed over, not an error.
    unknown = "q-0-01JABCDEFGHJKMNPQRSTVWXYZ0"
    r = post(h, ANSWERED, owner, body | {"ids": [three["id"], unknown]})
    assert (r.status_code, r.json()) == (200, {"answered": 1})
    assert {q["answer"] for q in listing(h)["questions"]} == {merged}


@pytest.mark.parametrize(
    "over",
    [{"ids": []}, {"ids": "q-1"}, {"ids": [7]}, {"ids": None}, {"answer": None}, {"answer": 7}],
)
def test_answered_refuses_a_malformed_body(
    answered_h: tuple[Harness, str], over: dict[str, Any]
) -> None:
    h, merged = answered_h
    q = asked(h, sign_in(h, "code_bob"))
    body = {"target_id": TARGET, "ids": [q["id"]], "answer": merged} | over
    refused(post(h, ANSWERED, sign_in(h, "code_alice"), body), 400, "arguments-invalid")
    assert listing(h)["questions"][0]["answer"] is None


# --- R6: did this answer it? ----------------------------------------------------------------------


def test_a_verdict_counts_once_per_person_and_the_latest_is_kept(
    answered_h: tuple[Harness, str],
) -> None:
    """R6: any signed-in person says whether an answer answered the question, once per answer;
    saying it again replaces what they said."""
    h, merged = answered_h
    bob, carol = sign_in(h, "code_bob"), sign_in(h, "code_carol")
    body = {"target_id": TARGET, "answer": merged, "helped": True}
    r = post(h, VERDICT, bob, body)
    assert (r.status_code, r.json()) == (200, {"yes": 1, "no": 0})
    assert post(h, VERDICT, bob, body).json() == {"yes": 1, "no": 0}
    assert post(h, VERDICT, carol, body | {"helped": False}).json() == {"yes": 1, "no": 1}
    assert listing(h)["verdicts"] == {merged: {"yes": 1, "no": 1, "mine": None}}
    assert listing(h, bob)["verdicts"] == {merged: {"yes": 1, "no": 1, "mine": "yes"}}
    assert post(h, VERDICT, bob, body | {"helped": False}).json() == {"yes": 0, "no": 2}
    assert listing(h, bob)["verdicts"] == {merged: {"yes": 0, "no": 2, "mine": "no"}}
    assert listing(h, carol)["verdicts"] == {merged: {"yes": 0, "no": 2, "mine": "no"}}


def test_a_verdict_names_a_merged_answer(answered_h: tuple[Harness, str]) -> None:
    h, merged = answered_h
    cookie = sign_in(h, "code_bob")
    body = {"target_id": TARGET, "answer": merged, "helped": True}
    refused(post(h, VERDICT, cookie, body | {"answer": "f" * 64}), 404, "answer-unknown")
    refused(post(h, VERDICT, cookie, body | {"answer": 7}), 400, "arguments-invalid")
    refused(post(h, VERDICT, cookie, body | {"helped": "yes"}), 400, "arguments-invalid")
    refused(post(h, VERDICT, cookie, body | {"helped": None}), 400, "arguments-invalid")
    assert listing(h)["verdicts"] == {}


# --- the store, both halves of the seam -----------------------------------------------------------


def question(n: int, **over: Any) -> Question:
    fields: dict[str, Any] = {
        "id": f"01JABCDEFGHJKMNPQRSTVWX{n:03d}",  # a bare ULID
        "target_id": TARGET,
        "explanation": "e" * 64,
        "part": "p2",
        "row": ROW,
        "t": 12.0,
        "text": f"Question number {n} about this line?",
        "by": "Bob",
        "asked_at": f"2026-12-04T10:00:{n:02d}Z",
    }
    return Question(**(fields | over))


def test_the_stores_keep_a_question_as_given(both: Store) -> None:  # noqa: F811 — the fixture
    """What goes in comes out, on both stores: a whole number of seconds stays a float, an
    astral character stays itself, and another target's questions are another list."""
    asked_ = question(1, t=12, text="Why is \U0001d53d here, and ∧ there?", follows="f" * 64)
    kept = both.add_question(asked_)
    assert kept.id == f"q-0-{asked_.id}"
    assert kept == replace(asked_, id=kept.id)
    assert isinstance(kept.t, float)
    got = both.get_question(TARGET, kept.id)
    assert got == kept and isinstance(got.t, float)
    assert both.list_questions(TARGET, 200) == [kept]
    assert both.list_questions("another-target", 200) == []
    assert both.get_question("another-target", kept.id) is None
    assert both.get_question(TARGET, "q-0-01JABCDEFGHJKMNPQRSTVWXYZ0") is None
    assert both.get_question(TARGET, "nonsense") is None
    fractional = both.add_question(question(2, t=143.2))
    assert both.get_question(TARGET, fractional.id).t == 143.2  # type: ignore[union-attr]


def test_the_stores_page_a_long_list_alike(both: Store, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    """Questions do not expire and a target may hold many: the DynamoDB store keeps them a page
    to an item, and the list reads newest first across pages, hidden ones left out, up to its
    limit, as the memory store does."""
    monkeypatch.setattr(storemod, "QUESTIONS_PER_PAGE", 2)
    made = [both.add_question(question(n)) for n in range(7)]
    assert len({q.id for q in made}) == 7
    both.hide_question(TARGET, made[5].id)
    both.hide_question(TARGET, made[5].id)  # twice is once
    newest_first = [q.id for q in reversed(made) if q.id != made[5].id]
    assert [q.id for q in both.list_questions(TARGET, 200)] == newest_first
    assert [q.id for q in both.list_questions(TARGET, 4)] == newest_first[:4]
    hidden = both.get_question(TARGET, made[5].id)
    assert hidden is not None and hidden.hidden is True
    for q in made:
        assert both.get_question(TARGET, q.id) is not None


def test_the_stores_count_same_and_answers_alike(both: Store) -> None:  # noqa: F811
    kept = both.add_question(question(1))
    other = both.add_question(question(2))
    both.add_question_same(TARGET, kept.id, "carol")
    both.add_question_same(TARGET, kept.id, "carol")
    both.add_question_same(TARGET, kept.id, "alice")
    both.answer_question(TARGET, kept.id, "a" * 64)
    both.answer_question(TARGET, kept.id, "b" * 64)  # the latest is kept
    got = both.get_question(TARGET, kept.id)
    assert got is not None
    assert (got.same, got.answer, got.hidden) == (("alice", "carol"), "b" * 64, False)
    untouched = both.get_question(TARGET, other.id)
    assert untouched is not None
    assert (untouched.same, untouched.answer, untouched.hidden) == ((), None, False)
    assert both.list_questions(TARGET, 200) == [untouched, got]


def test_the_stores_keep_the_latest_verdict_alike(both: Store) -> None:  # noqa: F811
    one, two = "a" * 64, "b" * 64
    assert both.list_verdicts(TARGET) == {}
    both.put_verdict(TARGET, one, "bob", True)
    both.put_verdict(TARGET, one, "carol", False)
    both.put_verdict(TARGET, one, "bob", False)
    both.put_verdict(TARGET, two, "bob", True)
    assert both.list_verdicts(TARGET) == {one: {"bob": False, "carol": False}, two: {"bob": True}}
    assert both.list_verdicts("another-target") == {}


# --- the routes' table, and the catalog -----------------------------------------------------------


def test_the_six_routes_are_the_sites_own() -> None:
    """Each is a route the site calls with the cookie (credentialed CORS, a preflight), reads
    its own session rather than a bearer, belongs to F39, and has its line in the index."""
    table = {r.label: r for r in routes.ROUTES}
    for label in (f"GET {ROUTE}", *(f"POST {p}" for p in WRITES)):
        spec = table[label]
        assert (spec.web, spec.authenticated, spec.feature) == (True, False, "F39"), label
        assert spec.d35 in routes.D35_OWNED_BY_F39, label
        assert label in routes.PURPOSES, label
    assert not table[f"GET {ROUTE}"].write
    assert all(table[f"POST {p}"].write for p in WRITES)


def test_the_new_refusals_are_in_the_catalog() -> None:
    for code in (
        "not-signed-in",
        "question-invalid",
        "question-unknown",
        "row-unknown",
        "no-explanation",
        "answer-unknown",
        "not-yours",
        "not-a-steward",
    ):
        assert codes.CATALOG[code].source == "api", code


# --- AC5, restated by F40-R3: a question reaches one drafting job, no model here, no MCP ---------

#: Everything ``opn_api.questions`` may import: the standard library, the web framework, the
#: service's own session, store and graph-reading modules, the gate's two readers of the
#: explanation's records, and (F40-R1) the Studio module that starts a question's draft. No model
#: client, no hosted checker, no HTTP client, no MCP.
ALLOWED_IMPORTS = frozenset(
    {
        "__future__",
        "dataclasses",
        "hashlib",
        "math",
        "tempfile",
        "pathlib",
        "typing",
        "unicodedata",
        "starlette.requests",
        "starlette.responses",
        "opn_api",
        "opn_api.app",
        "opn_api.appends",
        "opn_api.auth",
        "opn_api.identity",
        "opn_api.pending",
        "opn_api.ratelimit",
        "opn_api.session",
        "opn_api.store",
        "opn_gate",
        "opn_gate.answers",
        "opn_gate.explanations",
    }
)
#: What ``from opn_api import …`` and ``from opn_gate import …`` may name.
ALLOWED_NAMES = frozenset(
    {
        "appends",
        "auth",
        "identity",
        "pending",
        "ratelimit",
        "session",
        "studio",
        "answers",
        "explanations",
    }
)

#: The repository the drafting job runs in, as this test configures it.
STUDIO_REPO = "example/opn-studio"


def imports_of(path: Path) -> tuple[set[str], set[str]]:
    """Every module a source file imports, and every name it takes from a package root."""
    modules: set[str] = set()
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            modules |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, "a relative import hides what it reaches"
            modules.add(str(node.module))
            if node.module in ("opn_api", "opn_gate"):
                names |= {alias.name for alias in node.names}
    return modules, names


#: Where a model client, the hosted checker, an HTTP client or the MCP adapter would come from.
FORBIDDEN_ORIGINS = (
    "opn_gate.models",
    "opn_api.axle",
    "opn_api.mcp",
    "httpx",
    "urllib",
    "requests",
    "anthropic",
    "openai",
)


def test_no_question_reaches_a_model_or_the_mcp(
    store: Store, tree: Path, head: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F39-AC5 as F40-R3 restates it (F40-AC6). Three facts. The module's own imports are an
    allow-list with no model client, no hosted checker, no HTTP client and nothing of the MCP in
    it, and no name it holds comes from one; the one name F40 added is the Studio module that
    starts a question's draft. No MCP operation names a question route. And with all six routes
    driven on a service that may start drafting jobs, the gate's model client (the only one in
    the repository) was never built or called, the hosted checker was never called, no pull
    request was opened, and the only thing the host was sent is the one job's input: a
    ``draft/`` branch of the studio repository holding ``job/input.json``, which carries the
    viewer's words and not who asked them."""
    source = Path(questions.__file__)
    modules, names = imports_of(source)
    assert modules <= ALLOWED_IMPORTS, sorted(modules - ALLOWED_IMPORTS)
    assert names <= ALLOWED_NAMES, sorted(names - ALLOWED_NAMES)
    text = source.read_text(encoding="utf-8")
    assert "import_module" not in text and "__import__" not in text
    for name, value in vars(questions).items():
        origin = str(getattr(value, "__module__", None) or getattr(value, "__name__", ""))
        assert not origin.startswith(FORBIDDEN_ORIGINS), (name, origin)

    modelled: list[str] = []
    for method in ("__init__", "complete"):
        monkeypatch.setattr(
            models.HttpxModelClient, method, lambda *a, _m=method, **k: modelled.append(_m)
        )

    labels = {f"GET {ROUTE}", *(f"POST {p}" for p in WRITES)}
    for row in bijection.TABLE:
        assert not set(row.routes) & labels, row
        assert not any(ROUTE in entry for entry in row.routes), row
    assert not any("explanation_question" in t.name or "ask_question" in t.name for t in TOOLS)
    mcp_dir = Path(bijection.__file__).parent
    for module in sorted(mcp_dir.glob("*.py")):
        assert ROUTE not in module.read_text(encoding="utf-8"), module.name

    merged = put_answer(tree, answer(tree, head))
    h = harness_on(store, {"OPN_API_STUDIO_REPO": STUDIO_REPO})
    h.githost.head = "c" * 40  # the commit a job's input names; unknown, no job starts
    publish(h, tree)
    with h.client:
        bob, alice = sign_in(h, "code_bob"), sign_in(h, "code_alice")
        said = ask(h, bob)
        assert said.status_code == 201 and said.json()["drafting"] is True
        q = said.json()["question"]
        one = {"target_id": TARGET, "id": q["id"]}
        assert post(h, SAME, alice, one).status_code == 200
        answered = {"target_id": TARGET, "ids": [q["id"]], "answer": merged}
        assert post(h, ANSWERED, alice, answered).status_code == 200
        verdict = {"target_id": TARGET, "answer": merged, "helped": True}
        assert post(h, VERDICT, bob, verdict).status_code == 200
        assert len(listing(h, bob)["questions"]) == 1
        assert post(h, HIDE, alice, one).status_code == 200
    assert modelled == []
    assert h.axle.calls == []
    assert h.githost.pulls == []
    (push,) = h.githost.pushes
    assert push.repo == STUDIO_REPO and push.branch.startswith("draft/")
    assert list(push.files) == ["job/input.json"]
    sent = json.loads(push.files["job/input.json"])
    assert sent["question"] == {"text": TEXT, "part": q["part"], "row": ROW, "t": 12.5}
    assert "bob" not in push.files["job/input.json"] and "bob" not in push.message
    (dispatch,) = h.githost.dispatches
    assert dispatch.repo == STUDIO_REPO and dispatch.inputs == {"job_id": sent["id"]}
