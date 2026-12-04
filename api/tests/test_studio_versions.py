"""F40-T3 / AC4: a draft's versions (R5).

Every change to a draft is a new version naming who made it, when, what kind of change it was
and what changed, in words. A steward changes the words by hand, asks the drafter for a change
(a job), or restores an earlier version, which makes a new one; nothing deletes a version. The
fixtures and the job helpers are ``test_studio_drafts``'s.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from api_fakes import Harness
from test_explanation_questions import post, refused
from test_explanations import put_explanation, record
from test_glosses_route import TARGET, make_keys, make_tree
from test_store_seam import dynamo
from test_studio_drafts import (
    ANSWER_TEXT,
    DISCARD,
    DRAFTS,
    KEEP,
    PUBLISH,
    RESTORE,
    REVISE,
    ROWS,
    SCENE,
    WORDS,
    board,
    draft_of,
    finish,
    jobs,
    over,
    read,
    ready,
    result,
    started,
    studio_harness,
    unready,
)
from test_web_session import sign_in

from opn_api import studio
from opn_api.store import MemoryStore, Store

NEW_QUESTION = "Why is the swap done before the regrouping?"
NEW_TEXT = "Swap first: then a single regrouping finishes it."
SLOWER_ROWS = [ROWS[0] | {"narration": "Swap first. Then you regroup only once."}, ROWS[1]]
OVERRUN = {"row": "r2", "kind": "overrun", "text": "The narration runs past the picture."}


@pytest.fixture(scope="module")
def keys(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    return make_keys(tmp_path_factory)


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
def h(store: Store, tree: Path, head: str) -> Iterator[Harness]:
    harness = studio_harness(store, tree)
    with harness.client:
        yield harness


def changed(h: Harness, path: str, cookie: str, body: dict[str, Any], status: int = 200) -> Any:
    r = post(h, path, cookie, body)
    assert r.status_code == status, r.text
    assert r.headers["cache-control"] == "no-store"
    return r.json()["draft"]


def revised(
    h: Harness, tree: Path, head: str, cookie: str, draft_id: str, **changes: Any
) -> dict[str, Any]:
    """The newest job (a revise) finishes with a new clip, and ``cookie``'s read collects it."""
    job = jobs(h)[-1]
    assert job["kind"] == "revise"
    new = result(job, tree, head, what="Slowed the first row.", **changes)
    new["answer"] = new["answer"] | {"rows": SLOWER_ROWS}
    media = {"video": "7" * 64, "manifest": "8" * 64, "captions": "9" * 64, "seconds": 35.25}
    new["record"] = new["record"] | {"rows": SLOWER_ROWS, "media": media}
    finish(h, job, new)
    return draft_of(h, cookie, draft_id)


# --- AC4 ----------------------------------------------------------------------------------------


def test_words_a_request_and_a_restore_make_four_versions_and_the_fourth_is_the_first(
    h: Harness, tree: Path, head: str
) -> None:
    """AC4: a ready draft; its words are changed; a change is requested and collected; version
    1 is restored. Four versions in order, each naming who and what, and the fourth equals the
    first: the same answer, the same clip."""
    alice, draft_id, first = ready(h, tree, head)
    one = {"target_id": TARGET, "id": draft_id}

    h.clock.advance(minutes=1)
    second = changed(h, WORDS, alice, one | {"question": NEW_QUESTION, "text": NEW_TEXT})
    assert second["version"] == 2
    assert second["answer"] == first["answer"] | {"question": NEW_QUESTION, "text": NEW_TEXT}
    assert second["media"] == first["media"]  # the clip is the same: words are not in it

    h.clock.advance(minutes=1)
    asked_for = "Say the first row more slowly."
    pending = changed(h, REVISE, alice, one | {"ask": asked_for}, status=202)
    assert pending["state"] == "ready" and pending["version"] == 2
    assert pending["pending"] == {
        "kind": "revise",
        "since": "2026-09-09T12:02:00Z",
        "ask": asked_for,
        "run": None,
    }
    job = jobs(h)[-1]
    assert job["kind"] == "revise"
    assert job["draft"] == {"answer": second["answer"], "scene": SCENE}
    assert job["request"] == {"ask": asked_for, "rows": None}
    assert job["question"]["text"] != NEW_QUESTION  # the viewer's own words, as they asked

    h.clock.advance(minutes=5)
    third = revised(h, tree, head, alice, draft_id)
    assert third["version"] == 3 and third["pending"] is None and third["state"] == "ready"
    assert third["answer"]["rows"] == SLOWER_ROWS
    assert third["media"]["video"] == "7" * 64

    h.clock.advance(minutes=1)
    fourth = changed(h, RESTORE, alice, one | {"version": 1})
    assert fourth["version"] == 4
    assert fourth["versions"] == [
        {
            "n": 1,
            "by": "drafter",
            "at": "2026-09-09T12:00:00Z",
            "kind": "draft",
            "ask": None,
            "what": "Drafted an answer in two rows.",
            "rendered": True,
        },
        {
            "n": 2,
            "by": "alice",
            "at": "2026-09-09T12:01:00Z",
            "kind": "words",
            "ask": None,
            "what": "Changed the question and the written answer.",
            "rendered": True,
        },
        {
            "n": 3,
            "by": "drafter",
            "at": "2026-09-09T12:07:00Z",
            "kind": "revise",
            "ask": asked_for,
            "what": "Slowed the first row.",
            "rendered": True,
        },
        {
            "n": 4,
            "by": "alice",
            "at": "2026-09-09T12:08:00Z",
            "kind": "restore",
            "ask": None,
            "what": "Restored version 1.",
            "rendered": True,
        },
    ]
    for key in ("answer", "media", "warnings", "at_explanation", "state"):
        assert fourth[key] == first[key], key
    assert draft_of(h, alice, draft_id) == fourth
    # nothing was deleted: version 3 can still be restored, as a fifth
    fifth = changed(h, RESTORE, alice, one | {"version": 3})
    assert fifth["version"] == 5 and fifth["answer"]["rows"] == SLOWER_ROWS
    assert [v["n"] for v in fifth["versions"]] == [1, 2, 3, 4, 5]


def test_edited_rows_go_to_the_job_as_the_request_and_a_curator_s_change_names_them(
    h: Harness, tree: Path, head: str
) -> None:
    """R8's input: edited narration travels as ``request.rows`` with no ask; the version it makes
    is the drafter's, and a change made by hand names the login that made it."""
    _, draft_id, _ = ready(h, tree, head)
    owner = sign_in(h, "code_owner")
    one = {"target_id": TARGET, "id": draft_id}
    edit = [{"id": "r1", "narration": SLOWER_ROWS[0]["narration"], "screen": ROWS[0]["screen"]}]
    pending = changed(h, REVISE, owner, one | {"rows": edit}, status=202)
    assert pending["pending"]["ask"] is None
    assert jobs(h)[-1]["request"] == {"ask": None, "rows": edit}
    third = revised(h, tree, head, owner, draft_id)
    assert [(v["kind"], v["by"], v["ask"]) for v in third["versions"]] == [
        ("draft", "drafter", None),
        ("revise", "drafter", None),
    ]
    reworded = changed(h, WORDS, owner, one | {"text": NEW_TEXT})
    assert reworded["versions"][-1]["by"] == "thisisanameforsure"
    assert reworded["versions"][-1]["what"] == "Changed the written answer."
    assert reworded["answer"]["question"] == third["answer"]["question"]


def test_while_a_change_is_being_made_another_is_refused(h: Harness, tree: Path, head: str) -> None:
    """R5: one job at a time. While a revise is pending, another revise, a change of words and a
    restore are 409 ``draft-busy``, and so is publishing 409 ``draft-not-ready``."""
    alice, draft_id, _ = ready(h, tree, head)
    one = {"target_id": TARGET, "id": draft_id}
    changed(h, REVISE, alice, one | {"ask": "Slower."}, status=202)
    refused(post(h, REVISE, alice, one | {"ask": "Faster."}), 409, "draft-busy")
    refused(post(h, WORDS, alice, one | {"text": NEW_TEXT}), 409, "draft-busy")
    refused(post(h, RESTORE, alice, one | {"version": 1}), 409, "draft-busy")
    refused(post(h, PUBLISH, alice, one), 409, "draft-not-ready")
    assert len(jobs(h)) == 2
    assert revised(h, tree, head, alice, draft_id)["version"] == 2


@pytest.mark.parametrize("how", ["failed", "declined", "run-failed"])
def test_a_change_that_fails_leaves_the_draft_at_the_version_it_had(
    h: Harness, tree: Path, head: str, how: str
) -> None:
    """R6: a revise that fails or is declined makes no version. The draft stays ready at the
    version it had and says why the change was not made; the next change clears that."""
    alice, draft_id, first = ready(h, tree, head)
    one = {"target_id": TARGET, "id": draft_id}
    changed(h, REVISE, alice, one | {"ask": "Draw it as a tree."}, status=202)
    job = jobs(h)[-1]
    if how == "run-failed":
        finish(h, job, None, conclusion="failure")
    else:
        finish(h, job, unready(job, how, "The scene could not be drawn that way."))
    after = draft_of(h, alice, draft_id)
    assert after["state"] == "ready" and after["version"] == 1 and after["pending"] is None
    assert "change was not made" in after["reason"]
    if how != "run-failed":
        assert "could not be drawn" in after["reason"]
    assert after | {"reason": None} == first
    cleared = changed(h, WORDS, alice, one | {"text": NEW_TEXT})
    assert cleared["reason"] is None and cleared["version"] == 2


# --- warnings -----------------------------------------------------------------------------------


def test_a_warning_is_kept_with_a_reason_and_stays_kept_for_that_clip(
    h: Harness, tree: Path, head: str
) -> None:
    """R17's service half: a warning is kept by its index with a reason. The reason belongs to
    the clip the warning is about: words changed on top keep it, a new clip starts clean, and
    restoring the first clip's version finds it kept still."""
    report = {"warnings": [OVERRUN], "seconds": 300.0, "dollars": {"model": 0.3, "voice": 0.01}}
    alice, draft_id, first = ready(h, tree, head, report=report)
    one = {"target_id": TARGET, "id": draft_id}
    assert first["warnings"] == [OVERRUN | {"kept": None}]
    kept = changed(h, KEEP, alice, one | {"warning": 0, "why": "The pause reads well."})
    assert kept["warnings"] == [OVERRUN | {"kept": "The pause reads well."}]
    assert kept["version"] == 1  # keeping a warning is no new version
    assert changed(h, WORDS, alice, one | {"text": NEW_TEXT})["warnings"] == kept["warnings"]
    changed(h, REVISE, alice, one | {"ask": "Slower."}, status=202)
    third = revised(h, tree, head, alice, draft_id, report=report)
    assert third["warnings"] == [OVERRUN | {"kept": None}]
    assert changed(h, RESTORE, alice, one | {"version": 1})["warnings"] == kept["warnings"]
    for bad in ({"warning": 1}, {"warning": -1}, {"warning": "0"}, {"warning": True}, {"why": ""}):
        body = one | {"warning": 0, "why": "Fine."} | bad
        refused(post(h, KEEP, alice, body), 400, "draft-invalid")
    refused(post(h, KEEP, alice, one | {"warning": 0, "why": "x" * 501}), 400, "draft-invalid")


# --- refusals -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "body",
    [
        {},  # neither given
        {"question": "Too short"},
        {"question": "x" * 301},
        {"question": "Two lines\nare not one question."},
        {"question": 7},
        {"text": ""},
        {"text": "   "},
        {"text": "x" * 4001},
        {"text": ["words"]},
    ],
)
def test_words_out_of_bounds_are_refused_and_make_no_version(
    h: Harness, tree: Path, head: str, body: dict[str, Any]
) -> None:
    alice, draft_id, first = ready(h, tree, head)
    refused(
        post(h, WORDS, alice, {"target_id": TARGET, "id": draft_id} | body), 400, "draft-invalid"
    )
    assert draft_of(h, alice, draft_id) == first


@pytest.mark.parametrize(
    "body",
    [
        {},  # neither an ask nor rows
        {"ask": ""},
        {"ask": "x" * 501},
        {"ask": 7},
        {"rows": []},
        {"rows": "r1"},
        {"rows": [{"id": "r9", "narration": "A row the draft has not.", "screen": "s"}]},
        {"rows": [{"id": "r1", "narration": "", "screen": "s"}]},
        {"rows": [{"id": "r1", "narration": "n", "screen": "x" * 2001}]},
        {"rows": [{"id": "r1", "narration": "n", "screen": "s", "context": True}]},
        {"rows": [{"id": "r1", "narration": "n"}]},
        {
            "rows": [
                {"id": "r1", "narration": "n", "screen": "s"},
                {"id": "r1", "narration": "m", "screen": "s"},
            ]
        },
    ],
)
def test_a_request_out_of_bounds_is_refused_and_starts_no_job(
    h: Harness, tree: Path, head: str, body: dict[str, Any]
) -> None:
    alice, draft_id, first = ready(h, tree, head)
    refused(
        post(h, REVISE, alice, {"target_id": TARGET, "id": draft_id} | body), 400, "draft-invalid"
    )
    assert len(jobs(h)) == 1
    assert draft_of(h, alice, draft_id) == first


def test_restoring_a_version_the_draft_has_not_is_refused(
    h: Harness, tree: Path, head: str
) -> None:
    alice, draft_id, first = ready(h, tree, head)
    one = {"target_id": TARGET, "id": draft_id}
    refused(post(h, RESTORE, alice, one | {"version": 2}), 404, "version-unknown")
    refused(post(h, RESTORE, alice, one | {"version": 0}), 404, "version-unknown")
    for bad in ("1", 1.5, True, None):
        refused(post(h, RESTORE, alice, one | {"version": bad}), 400, "draft-invalid")
    assert draft_of(h, alice, draft_id) == first


def test_an_unknown_draft_is_404_on_every_write(h: Harness, tree: Path, head: str) -> None:
    alice, draft_id, _ = ready(h, tree, head)
    for target, wrong in ((TARGET, "d-01JABCDEFGHJKMNPQRSTVWXYZ0"), (TARGET, "not-an-id")):
        one = {"target_id": target, "id": wrong}
        refused(post(h, WORDS, alice, one | {"text": NEW_TEXT}), 404, "draft-unknown")
        refused(post(h, REVISE, alice, one | {"ask": "Slower."}), 404, "draft-unknown")
        refused(post(h, KEEP, alice, one | {"warning": 0, "why": "Fine."}), 404, "draft-unknown")
        refused(post(h, RESTORE, alice, one | {"version": 1}), 404, "draft-unknown")
        refused(post(h, DISCARD, alice, one), 404, "draft-unknown")
        refused(post(h, PUBLISH, alice, one), 404, "draft-unknown")
    refused(read(h, alice, draft_id, target="no-such-target"), 404, "target-unknown")


def test_fifty_versions_and_then_a_change_is_refused(
    h: Harness, tree: Path, head: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """§7: at most fifty versions (three here). The next change of any kind is refused with a
    reason and nothing is lost."""
    monkeypatch.setattr(studio, "MAX_VERSIONS", 3)
    alice, draft_id, _ = ready(h, tree, head)
    one = {"target_id": TARGET, "id": draft_id}
    changed(h, WORDS, alice, one | {"text": NEW_TEXT})
    full = changed(h, RESTORE, alice, one | {"version": 1})
    assert full["version"] == 3
    for path, body in (
        (WORDS, {"text": "More."}),
        (RESTORE, {"version": 2}),
        (REVISE, {"ask": "x"}),
    ):
        said = refused(post(h, path, alice, one | body), 400, "draft-invalid")
        assert "3 versions" in said["message"]
    assert len(jobs(h)) == 1
    assert draft_of(h, alice, draft_id) == full


def test_a_request_counts_against_the_day_s_cap(store: Store, tree: Path, head: str) -> None:
    """R1, §7: a revise is a job, and the day's cap counts jobs."""
    for h in over(store, tree, {"OPN_API_STUDIO_DRAFTS_PER_DAY": "2"}):
        alice, draft_id, _ = ready(h, tree, head)
        one = {"target_id": TARGET, "id": draft_id}
        changed(h, REVISE, alice, one | {"ask": "Slower."}, status=202)
        revised(h, tree, head, alice, draft_id)
        capped = refused(
            post(h, REVISE, alice, one | {"ask": "Slower still."}), 429, "drafts-capped"
        )
        assert "day" in capped["message"]
        assert board(h, alice).json()["drafts_today"] == 2
        assert draft_of(h, alice, draft_id)["pending"] is None


def test_a_request_the_host_refuses_starts_nothing(h: Harness, tree: Path, head: str) -> None:
    alice, draft_id, first = ready(h, tree, head)
    h.githost.app_failure = "push refused: 500"
    one = {"target_id": TARGET, "id": draft_id}
    refused(post(h, REVISE, alice, one | {"ask": "Slower."}), 502, "dispatch-failed")
    h.githost.app_failure = None
    assert draft_of(h, alice, draft_id) == first
    assert board(h, alice).json()["drafts_today"] == 1


# --- discarding ---------------------------------------------------------------------------------


def test_a_discarded_draft_takes_no_change_and_its_question_may_be_drafted_again(
    h: Harness, tree: Path, head: str
) -> None:
    """Discarding ends a draft and deletes nothing of it; discarding twice is once. Its
    question may then be given a new draft."""
    alice, draft_id, first = ready(h, tree, head)
    one = {"target_id": TARGET, "id": draft_id}
    gone = changed(h, DISCARD, alice, one)
    assert gone == first | {"state": "discarded"}
    assert changed(h, DISCARD, alice, one) == gone
    assert gone["answer"]["text"] == ANSWER_TEXT  # still readable
    for path, body in (
        (WORDS, {"text": NEW_TEXT}),
        (REVISE, {"ask": "Slower."}),
        (RESTORE, {"version": 1}),
        (KEEP, {"warning": 0, "why": "Fine."}),
        (PUBLISH, {}),
    ):
        refused(post(h, path, alice, one | body), 409, "draft-not-ready")
    listed = board(h, alice).json()["questions"]
    assert [(row["draft"], row["draft_state"]) for row in listed] == [(draft_id, "discarded")]
    again = post(h, DRAFTS, alice, {"target_id": TARGET, "question": first["question"]})
    assert again.status_code == 202, again.text


def test_a_draft_discarded_while_its_job_runs_never_becomes_ready(
    h: Harness, tree: Path, head: str
) -> None:
    _, job, draft_id = started(h)
    alice = sign_in(h, "code_alice")
    gone = changed(h, DISCARD, alice, {"target_id": TARGET, "id": draft_id})
    assert gone["state"] == "discarded" and gone["pending"] is None
    finish(h, job, result(job, tree, head))
    assert draft_of(h, alice, draft_id) == gone
