"""F40-T3 / AC1, AC2, AC3, AC6: draft answers to viewers' questions, in the service.

A viewer's question starts one drafting job: a branch ``draft/<job id>`` holding
``job/input.json`` pushed to the studio repository, and its workflow dispatched there (R1, R2).
A steward's page reading the draft collects the job's result (R2, R6). Only a signed-in steward
of the target or a curator reads a draft (R4). The question's text goes nowhere but that job's
input, never with the asker's name, and the service itself calls no model (R3).

The fixture graph is ``test_explanation_questions``'s: ``alice`` an active steward, the owner a
listed curator, ``carol`` and ``bob`` neither; the explanation has rows ``p1r1`` and ``p2r1``.
Every route test runs on both stores.
"""

from __future__ import annotations

import ast
import io
import json
import subprocess
import zipfile
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import yaml
from api_fakes import Dispatch, Harness
from test_explanation_answers import answer, put_answer
from test_explanation_questions import ROW, TEXT, ask, asked, harness_on, post, refused
from test_explanations import ROOT_NODE, publish, put_explanation, record, statement_hash
from test_glosses_route import TARGET, make_keys, make_tree
from test_store_seam import both, dynamo  # noqa: F401 — both: the both-stores fixture, by name
from test_web_session import sign_in, web_headers

import opn_api
from opn_api import questions, studio, studio_drafts
from opn_api.mcp import bijection
from opn_api.mcp.server import TOOLS
from opn_api.store import MemoryStore, Question, Store
from opn_gate import codes, models

STUDIO_REPO = "example/opn-studio"
STUDIO_ENV = {"OPN_API_STUDIO_REPO": STUDIO_REPO}
HEAD_COMMIT = "c" * 40  # where the fake host says ``main`` is
STUDIO = "/studio"
DRAFT = "/studio/draft"
DRAFTS = "/studio/drafts"
WORDS = f"{DRAFTS}/words"
REVISE = f"{DRAFTS}/revise"
KEEP = f"{DRAFTS}/keep"
RESTORE = f"{DRAFTS}/restore"
DISCARD = f"{DRAFTS}/discard"
PUBLISH = f"{DRAFTS}/publish"
STUDIO_WRITES = (DRAFTS, WORDS, REVISE, KEEP, RESTORE, DISCARD, PUBLISH)
INPUT = "job/input.json"
SCENE = "class Answer(Scene):\n    def construct(self):\n        self.wait(1)\n"
ANSWER_TEXT = "Swapping first leaves a single regrouping to do."
ROWS = [
    {
        "id": "r1",
        "narration": "Swap first and you regroup once.",
        "screen": "one regrouping",
        "context": False,
        "speaks_formula": False,
    },
    {
        "id": "r2",
        "narration": "Regroup first and you swap twice.",
        "screen": "two swaps",
        "context": True,
        "speaks_formula": False,
    },
]


# --- the service, with the studio configured ----------------------------------------------------


@pytest.fixture(scope="module")
def keys(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    return make_keys(tmp_path_factory)


def approval_key(tmp_path_factory: pytest.TempPathFactory) -> tuple[str, str]:
    """A fresh approval key for the service to sign with: (private key text, public key
    line). Publishing a draft needs one (T4)."""
    key = tmp_path_factory.mktemp("approval") / "approval"
    subprocess.run(
        ["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key), "-C", "approval"],
        check=True,
    )
    return key.read_text(), key.with_suffix(".pub").read_text().strip()


@pytest.fixture(scope="module")
def approval(tmp_path_factory: pytest.TempPathFactory) -> tuple[str, str]:
    return approval_key(tmp_path_factory)


@pytest.fixture
def tree(tmp_path: Path, keys: dict[str, Path]) -> Path:
    return make_tree(tmp_path, keys)


@pytest.fixture
def head(tree: Path) -> str:
    """The target's explanation, merged: rows ``p1r1`` and ``p2r1``, 42 seconds."""
    return put_explanation(tree, record(tree))


@pytest.fixture(params=["memory", "dynamodb"])
def store(request: pytest.FixtureRequest) -> Store:
    return MemoryStore() if request.param == "memory" else dynamo()


@pytest.fixture(autouse=True)
def no_poll_window(monkeypatch: pytest.MonkeyPatch) -> None:
    """A test reads a draft many times in one second; the ten-second window has its own test."""
    monkeypatch.setattr(studio, "POLL_MIN_S", 0)


def studio_harness(store: Store, tree: Path, env: dict[str, str] | None = None) -> Harness:
    """The service over ``tree`` with the studio repository configured and ``main`` at a known
    commit, so a job's input can name the commit the record was read at."""
    harness = harness_on(store, {**STUDIO_ENV, **(env or {})})
    harness.githost.head = HEAD_COMMIT
    publish(harness, tree)
    return harness


@pytest.fixture
def h(store: Store, tree: Path, head: str) -> Iterator[Harness]:
    harness = studio_harness(store, tree)
    with harness.client:
        yield harness


def over(store: Store, tree: Path, env: dict[str, str]) -> Iterator[Harness]:
    harness = studio_harness(store, tree, env)
    with harness.client:
        yield harness


@pytest.fixture
def keyed(store: Store, tree: Path, head: str, approval: tuple[str, str]) -> Iterator[Harness]:
    """The service with its approval key set, so a draft can be published."""
    yield from over(store, tree, {"OPN_API_APPROVAL_SIGNING_KEY": approval[0]})


# --- the job, as the studio's workflow would see and answer it ----------------------------------


def jobs(h: Harness) -> list[dict[str, Any]]:
    """Every job input pushed to the studio repository, in order."""
    return [json.loads(p.files[INPUT]) for p in h.githost.pushes if p.repo == STUDIO_REPO]


def result(job: dict[str, Any], tree: Path, head: str, **changes: Any) -> dict[str, Any]:
    """A ``studio-result/v1`` a finished job would upload: ready, two rows, one clip."""
    at = {"part": job["question"]["part"], "row": job["question"]["row"]}
    doc: dict[str, Any] = {
        "schema": "studio-result/v1",
        "id": job["id"],
        "status": "ready",
        "reason": None,
        "same_as": None,
        "what": "Drafted an answer in two rows.",
        "answer": {
            "at": at,
            "question": "Why swap before regrouping here?",
            "text": ANSWER_TEXT,
            "statements": [ROOT_NODE],
            "rows": ROWS,
        },
        "scene": SCENE,
        "record": {
            "read_at": job["graph_commit"],
            "at": {"explanation": head, **at},
            "statements": [{"id": ROOT_NODE, "hash": statement_hash(tree, ROOT_NODE)}],
            "voice": {"provider": "example", "voice_id": "v1", "rate": 100},
            "row_pause": 0.5,
            "media": {
                "video": "4" * 64,
                "manifest": "5" * 64,
                "captions": "6" * 64,
                "seconds": 31.5,
            },
            "rows": ROWS,
            "licence": "CC-BY-4.0",
            "drafted_with": "a model through opn-studio",
            "asked_by": "viewers",
        },
        "report": {"warnings": [], "seconds": 311.0, "dollars": {"model": 0.31, "voice": 0.01}},
    }
    doc.update(changes)
    return doc


def unready(job: dict[str, Any], status: str, reason: str, **changes: Any) -> dict[str, Any]:
    """A declined or failed result: no answer, no scene, no record."""
    doc = {
        "schema": "studio-result/v1",
        "id": job["id"],
        "status": status,
        "reason": reason,
        "same_as": None,
        "what": "",
        "answer": None,
        "scene": None,
        "record": None,
        "report": {"warnings": [], "seconds": 12.0, "dollars": {"model": 0.02, "voice": 0.0}},
    }
    doc.update(changes)
    return doc


def zipped(body: bytes, name: str = "result.json") -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(name, body)
    return buffer.getvalue()


def finish(
    h: Harness,
    job: dict[str, Any],
    doc: dict[str, Any] | None,
    *,
    conclusion: str = "success",
    raw: bytes | None = None,
) -> None:
    """The job's run finished on the host; with ``doc`` (or ``raw`` bytes) its artifact exists."""
    body = raw if raw is not None else (json.dumps(doc).encode() if doc is not None else None)
    artifact = (f"result-{job['id']}", zipped(body)) if body is not None else None
    h.githost.finish_run(f"draft/{job['id']}", conclusion=conclusion, artifact=artifact)


def board(h: Harness, cookie: str | None, target: str = TARGET) -> Any:
    headers = web_headers(cookie) if cookie else {}
    return h.client.get(STUDIO, params={"target_id": target}, headers=headers)


def read(h: Harness, cookie: str | None, draft_id: str, target: str = TARGET) -> Any:
    headers = web_headers(cookie) if cookie else {}
    return h.client.get(DRAFT, params={"target_id": target, "id": draft_id}, headers=headers)


def draft_of(h: Harness, cookie: str, draft_id: str) -> dict[str, Any]:
    r = read(h, cookie, draft_id)
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "no-store"
    doc: dict[str, Any] = r.json()["draft"]
    return doc


def started(h: Harness, **question: Any) -> tuple[dict[str, Any], dict[str, Any], str]:
    """``carol`` asks, a draft starts; answers the question, the job's input and the draft id
    (read from the steward's board)."""
    carol = sign_in(h, "code_carol")
    before = len(jobs(h))
    r = ask(h, carol, **question)
    assert r.status_code == 201, r.text
    assert r.json()["drafting"] is True, r.text
    q = r.json()["question"]
    job = jobs(h)[before]
    listed = board(h, sign_in(h, "code_alice")).json()["questions"]
    draft_id = next(row["draft"] for row in listed if row["id"] == q["id"])
    assert draft_id.startswith("d-")
    return q, job, draft_id


def ready(h: Harness, tree: Path, head: str, **changes: Any) -> tuple[str, str, dict[str, Any]]:
    """A draft whose job finished with a good result and was collected by ``alice``'s read;
    answers alice's cookie, the draft id and the draft as she read it."""
    _, job, draft_id = started(h)
    finish(h, job, result(job, tree, head, **changes))
    alice = sign_in(h, "code_alice")
    doc = draft_of(h, alice, draft_id)
    assert doc["state"] == "ready", doc
    return alice, draft_id, doc


# --- AC1: asking starts one job -----------------------------------------------------------------


def test_asking_starts_one_job_whose_input_carries_the_question_and_not_the_asker(
    h: Harness,
) -> None:
    """AC1 (R1, R2, R3): one branch holding the input on the studio repository, its workflow
    dispatched on it with the job's id, and nothing of the asker in what the host received."""
    carol = sign_in(h, "code_carol")
    r = ask(h, carol)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["drafting"] is True
    assert body["question"]["text"] == TEXT and body["question"]["by"] == "carol"
    [push] = h.githost.pushes
    assert push.repo == STUDIO_REPO
    assert push.branch.startswith("draft/")
    assert set(push.files) == {INPUT}
    job = json.loads(push.files[INPUT])
    assert job == {
        "schema": "studio-job/v1",
        "id": push.branch.removeprefix("draft/"),
        "kind": "draft",
        "target": TARGET,
        "graph_commit": HEAD_COMMIT,
        "budget": {"model": 4.0, "voice": 0.5},
        "question": {"text": TEXT, "part": "p2", "row": ROW, "t": 12.5},
        "answered_here": [],
        "draft": None,
        "request": None,
    }
    assert h.githost.dispatches == [
        Dispatch(STUDIO_REPO, "draft.yml", push.branch, {"job_id": job["id"]})
    ]
    assert h.githost.pulls == []
    sent = json.dumps([push.files, push.message, push.branch, str(push.author)]).casefold()
    assert "carol" not in sent  # R3: the asker's name goes nowhere


def test_the_input_lists_the_merged_answers_at_the_question_s_part(
    store: Store, tree: Path, head: str
) -> None:
    """R7's input: the answers already merged at that part, each with its question and words; a
    question at another part is told of none."""
    doc = answer(tree, head)
    merged = put_answer(tree, doc)
    for h in over(store, tree, {}):
        carol = sign_in(h, "code_carol")
        assert ask(h, carol).json()["drafting"] is True  # at p2r1, where the answer is
        assert ask(h, carol, row="p1r1", text="Why group the first two?").json()["drafting"]
        at_p2, at_p1 = jobs(h)
        assert at_p2["answered_here"] == [
            {"hash": merged, "question": doc["question"], "text": doc["text"]}
        ]
        assert at_p1["answered_here"] == []
        assert at_p1["question"] == {
            "text": "Why group the first two?",
            "part": "p1",
            "row": "p1r1",
            "t": 12.5,
        }


def test_at_the_day_s_cap_the_question_is_still_accepted_and_no_job_starts(
    store: Store, tree: Path, head: str
) -> None:
    """AC1 (R1): two drafts a day here. The third ask answers 201 with ``drafting: false`` and
    pushes nothing; a steward's own start is 429 ``drafts-capped`` naming the day's cap; and 24
    hours after the first start one more may begin (the count is of the last 24 hours, not a
    counter that never lapses)."""
    for h in over(store, tree, {"OPN_API_STUDIO_DRAFTS_PER_DAY": "2"}):
        carol, alice = sign_in(h, "code_carol"), sign_in(h, "code_alice")
        assert ask(h, carol).json()["drafting"] is True
        h.clock.advance(hours=1)
        assert ask(h, carol, text="Does the order of the swap matter?").json()["drafting"] is True
        third = ask(h, carol, text="A third question for the same line?")
        assert third.status_code == 201, third.text
        assert third.json()["drafting"] is False
        assert len(h.githost.pushes) == 2 and len(h.githost.dispatches) == 2
        waiting = third.json()["question"]["id"]
        capped = refused(
            post(h, DRAFTS, alice, {"target_id": TARGET, "question": waiting}), 429, "drafts-capped"
        )
        assert "day" in capped["message"]
        assert board(h, alice).json()["drafts_today"] == 2
        h.clock.advance(hours=23, minutes=1)  # the first start is now more than 24 hours old
        alice = sign_in(h, "code_alice")  # a session lasts eight hours
        assert board(h, alice).json()["drafts_today"] == 1
        r = post(h, DRAFTS, alice, {"target_id": TARGET, "question": waiting})
        assert r.status_code == 202, r.text
        assert len(h.githost.pushes) == 3


def test_with_the_host_failing_the_question_is_still_accepted(h: Harness) -> None:
    """AC1 (R1): the host refuses the push, the ask answers 201 with ``drafting: false``, the
    failed start does not count against the day, and a steward starts the draft by hand."""
    carol, alice = sign_in(h, "code_carol"), sign_in(h, "code_alice")
    h.githost.app_failure = "push refused: 500"
    r = ask(h, carol)
    assert r.status_code == 201, r.text
    assert r.json()["drafting"] is False
    q = r.json()["question"]
    assert h.githost.pushes == [] and h.githost.dispatches == []
    listed = board(h, alice).json()
    assert listed["drafts_today"] == 0
    assert [(row["id"], row["draft"], row["draft_state"]) for row in listed["questions"]] == [
        (q["id"], None, None)
    ]
    body = {"target_id": TARGET, "question": q["id"]}
    refused(post(h, DRAFTS, alice, body), 502, "dispatch-failed")
    h.githost.app_failure = None
    r = post(h, DRAFTS, alice, body)
    assert r.status_code == 202, r.text
    assert r.json()["draft"]["state"] == "queued"
    assert r.json()["draft"]["question"] == q["id"]
    assert len(jobs(h)) == 1


@pytest.mark.parametrize(
    ("env", "status", "code"),
    [
        ({"OPN_API_STUDIO_DRAFTS_PER_DAY": "0"}, 429, "drafts-capped"),  # drafting is off
        ({"OPN_API_STUDIO_REPO": ""}, 502, "dispatch-failed"),  # no studio repository
    ],
)
def test_with_drafting_off_or_unconfigured_nothing_starts(  # noqa: PLR0917 — the case and fixtures
    store: Store, tree: Path, head: str, env: dict[str, str], status: int, code: str
) -> None:
    for h in over(store, tree, env):
        carol, alice = sign_in(h, "code_carol"), sign_in(h, "code_alice")
        r = ask(h, carol)
        assert (r.status_code, r.json()["drafting"]) == (201, False), r.text
        body = {"target_id": TARGET, "question": r.json()["question"]["id"]}
        refused(post(h, DRAFTS, alice, body), status, code)
        assert h.githost.pushes == [] and h.githost.dispatches == []


def test_with_the_graph_s_commit_unknown_nothing_starts(
    store: Store, tree: Path, head: str
) -> None:
    """The input names the commit the record was read at; with the host unable to say where
    ``main`` is there is no such commit, so no job starts and the question is still accepted."""
    harness = harness_on(store, STUDIO_ENV)  # no head configured on the fake host
    publish(harness, tree)
    with harness.client:
        r = ask(harness, sign_in(harness, "code_carol"))
        assert (r.status_code, r.json()["drafting"]) == (201, False), r.text
        assert harness.githost.pushes == []


def test_at_the_month_s_ceiling_no_job_starts_until_the_next_month(
    store: Store, tree: Path, head: str
) -> None:
    """R1: the month's recorded spend is what collected jobs reported. At the ceiling an ask
    starts nothing and a steward's start is 429 naming the month; the next month starts again.
    Reading the same draft twice records its dollars once."""
    for h in over(store, tree, {"OPN_API_STUDIO_MONTH_CEILING_USD": "1"}):
        alice, draft_id, _ = ready(
            h,
            tree,
            head,
            report={"warnings": [], "seconds": 300.0, "dollars": {"model": 0.9, "voice": 0.25}},
        )
        draft_of(h, alice, draft_id)
        listed = board(h, alice).json()
        assert listed["spend"] == {"month": 1.15, "ceiling": 1.0}
        carol = sign_in(h, "code_carol")
        r = ask(h, carol, text="Does the order of the swap matter?")
        assert (r.status_code, r.json()["drafting"]) == (201, False), r.text
        body = {"target_id": TARGET, "question": r.json()["question"]["id"]}
        capped = refused(post(h, DRAFTS, alice, body), 429, "drafts-capped")
        assert "month" in capped["message"]
        h.clock.advance(days=31)
        alice, carol = sign_in(h, "code_alice"), sign_in(h, "code_carol")  # sessions end in 8 h
        assert board(h, alice).json()["spend"] == {"month": 0.0, "ceiling": 1.0}
        assert post(h, DRAFTS, alice, body).status_code == 202


def test_a_started_job_counts_against_the_month_before_anyone_reads_it(
    store: Store, tree: Path, head: str
) -> None:
    """R1: a job's dollars are recorded only when a steward's page collects its result, so on a
    problem nobody is looking after the ceiling would never be reached. Each start therefore
    counts as one dollar from the moment it starts, replaced by what the job reports when it is
    collected. With a ceiling of two dollars and nothing collected, the third ask starts nothing."""
    for h in over(store, tree, {"OPN_API_STUDIO_MONTH_CEILING_USD": "2"}):
        carol = sign_in(h, "code_carol")
        first = ask(h, carol, text="Why can the two colours be swapped here?")
        second = ask(h, carol, text="Does the order of the swap matter?")
        assert (first.json()["drafting"], second.json()["drafting"]) == (True, True)
        third = ask(h, carol, text="What if the path closes into a cycle?")
        assert (third.status_code, third.json()["drafting"]) == (201, False), third.text
        assert len(h.githost.dispatches) == 2
        alice = sign_in(h, "code_alice")
        assert board(h, alice).json()["spend"] == {"month": 2.0, "ceiling": 2.0}


# --- AC2: collecting the result -----------------------------------------------------------------


def test_a_steward_s_read_collects_a_finished_job_as_version_one_by_the_drafter(
    h: Harness, tree: Path, head: str
) -> None:
    """AC2 (R2, R5): queued while the run is not visible, drafting while it runs, and ready with
    version 1 by the drafter once its artifact is read; the whole DRAFT document, exactly."""
    q, job, draft_id = started(h)
    alice = sign_in(h, "code_alice")
    since = "2026-09-09T12:00:00Z"  # the fake clock, when the question was asked
    queued = draft_of(h, alice, draft_id)
    assert queued == {
        "id": draft_id,
        "target_id": TARGET,
        "question": q["id"],
        "state": "queued",
        "reason": None,
        "same_as": None,
        "version": 0,
        "versions": [],
        "answer": None,
        "at_explanation": head,
        "media": None,
        "warnings": [],
        "pending": {"kind": "draft", "since": since, "ask": None, "run": None},
        "published": None,
    }
    run = h.githost.start_run(f"draft/{job['id']}")
    drafting = draft_of(h, alice, draft_id)
    assert drafting["state"] == "drafting"
    assert drafting["pending"] == {"kind": "draft", "since": since, "ask": None, "run": run.url}
    h.clock.advance(minutes=6)
    warnings: list[dict[str, Any]] = [
        {"row": "r2", "kind": "overrun", "text": "The narration runs past the picture."},
        {"row": None, "kind": "other", "text": "The clip is longer than most."},
    ]
    report = {"warnings": warnings, "seconds": 311.0, "dollars": {"model": 0.31, "voice": 0.01}}
    done = result(job, tree, head, report=report)
    finish(h, job, done)
    doc = draft_of(h, alice, draft_id)
    assert doc == {
        "id": draft_id,
        "target_id": TARGET,
        "question": q["id"],
        "state": "ready",
        "reason": None,
        "same_as": None,
        "version": 1,
        "versions": [
            {
                "n": 1,
                "by": "drafter",
                "at": "2026-09-09T12:06:00Z",
                "kind": "draft",
                "ask": None,
                "what": "Drafted an answer in two rows.",
                "rendered": True,
            }
        ],
        "answer": done["answer"],
        "at_explanation": head,
        "media": done["record"]["media"],
        "warnings": [w | {"kept": None} for w in warnings],
        "pending": None,
        "published": None,
    }
    listed = board(h, alice).json()["questions"]
    assert [(row["draft"], row["draft_state"]) for row in listed] == [(draft_id, "ready")]
    assert draft_of(h, alice, draft_id) == doc  # a ready draft never changes on a read


def bad_result_cases() -> list[tuple[str, str, str]]:
    """(case, the state the draft ends in, a word its reason carries)."""
    return [
        ("declined", "declined", "not about this proof"),
        ("failed", "failed", "render"),
        ("oversized", "failed", "1 MiB"),
        ("mismatched", "failed", "another job"),
        ("unknown-key", "failed", "could not be read"),
        ("not-json", "failed", "could not be read"),
        ("ready-without-record", "failed", "could not be read"),
        ("rows-differ", "failed", "could not be read"),
        ("no-artifact", "failed", "no result"),
        ("run-failed", "failed", "run failed"),
        ("timed-out", "failed", "30 minutes"),
    ]


@pytest.mark.parametrize(("case", "state", "word"), bad_result_cases())
def test_a_declined_failed_oversized_or_mismatched_result_says_which_and_cannot_be_published(  # noqa: PLR0917 — the case and fixtures
    h: Harness, tree: Path, head: str, case: str, state: str, word: str
) -> None:
    """AC2 (R6): the draft says which, with the reason; it has no version, it cannot be
    published, and a steward may start the question's draft again."""
    q, job, draft_id = started(h)
    good = result(job, tree, head)
    if case == "declined":
        finish(h, job, unready(job, "declined", "This is not about this proof.", same_as="9" * 64))
    elif case == "failed":
        finish(h, job, unready(job, "failed", "The render stopped: scene error."))
    elif case == "oversized":
        finish(h, job, None, raw=json.dumps(good | {"scene": "#" * (1024 * 1024)}).encode())
    elif case == "mismatched":
        finish(h, job, good | {"id": "01JABCDEFGHJKMNPQRSTVWXYZ0"})
    elif case == "unknown-key":
        finish(h, job, good | {"note": "an extra key"})
    elif case == "not-json":
        finish(h, job, None, raw=b"{not json")
    elif case == "ready-without-record":
        finish(h, job, good | {"record": None})
    elif case == "rows-differ":
        other = [ROWS[0] | {"narration": "Not what the steward will read."}, ROWS[1]]
        finish(h, job, good | {"record": good["record"] | {"rows": other}})
    elif case == "no-artifact":
        finish(h, job, None)
    elif case == "run-failed":
        finish(h, job, None, conclusion="failure")
    else:
        h.githost.start_run(f"draft/{job['id']}")
        h.clock.advance(minutes=31)
    alice = sign_in(h, "code_alice")
    doc = draft_of(h, alice, draft_id)
    assert doc["state"] == state, doc
    assert word.casefold() in doc["reason"].casefold(), doc["reason"]
    assert doc["same_as"] == ("9" * 64 if case == "declined" else None)
    assert (doc["version"], doc["versions"], doc["answer"], doc["media"]) == (0, [], None, None)
    assert doc["pending"] is None
    one = {"target_id": TARGET, "id": draft_id}
    refused(post(h, PUBLISH, alice, one), 409, "draft-not-ready")
    assert h.githost.pulls == []
    again = post(h, DRAFTS, alice, {"target_id": TARGET, "question": q["id"]})
    assert again.status_code == 202, again.text
    assert again.json()["draft"]["id"] != draft_id
    assert draft_of(h, alice, draft_id)["state"] == state  # the old draft stays as it ended


def test_a_question_with_a_live_draft_takes_no_second_one(
    h: Harness, tree: Path, head: str
) -> None:
    """R1: one draft for a question. While it is queued, drafting or ready a second start is 409
    ``draft-exists``; an unknown question is 404."""
    q, job, draft_id = started(h)
    alice = sign_in(h, "code_alice")
    body = {"target_id": TARGET, "question": q["id"]}
    refused(post(h, DRAFTS, alice, body), 409, "draft-exists")
    finish(h, job, result(job, tree, head))
    assert draft_of(h, alice, draft_id)["state"] == "ready"
    refused(post(h, DRAFTS, alice, body), 409, "draft-exists")
    unknown = {"target_id": TARGET, "question": "q-0-01JABCDEFGHJKMNPQRSTVWXYZ0"}
    refused(post(h, DRAFTS, alice, unknown), 404, "question-unknown")
    refused(read(h, alice, "d-01JABCDEFGHJKMNPQRSTVWXYZ0"), 404, "draft-unknown")
    assert len(jobs(h)) == 1


def test_one_draft_is_read_from_the_host_at_most_once_in_ten_seconds(
    h: Harness, tree: Path, head: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """§7: a page polling a pending draft asks the host about its run once in the window; the
    reads between answer the draft as it stands."""
    monkeypatch.setattr(studio, "POLL_MIN_S", 10)
    _, job, draft_id = started(h)
    alice = sign_in(h, "code_alice")
    asked_host: list[str] = []
    find_run = h.githost.find_run

    def counting(repo: str, workflow: str, *, branch: str) -> Any:
        asked_host.append(branch)
        return find_run(repo, workflow, branch=branch)

    monkeypatch.setattr(h.githost, "find_run", counting)
    assert draft_of(h, alice, draft_id)["state"] == "queued"
    finish(h, job, result(job, tree, head))
    assert draft_of(h, alice, draft_id)["state"] == "queued"  # inside the window: not asked
    assert asked_host == [f"draft/{job['id']}"]
    h.context.studio_polls.clear()  # the window has passed
    assert draft_of(h, alice, draft_id)["state"] == "ready"
    assert len(asked_host) == 2


def test_a_host_that_cannot_be_read_leaves_the_draft_as_it_is(
    h: Harness, tree: Path, head: str
) -> None:
    """C7: a transient outage while reading the run is not the job's failure."""
    _, job, draft_id = started(h)
    alice = sign_in(h, "code_alice")
    finish(h, job, result(job, tree, head))
    h.githost.lookup_failure = "GET runs failed: 502"
    assert draft_of(h, alice, draft_id)["state"] == "queued"
    h.githost.lookup_failure = None
    assert draft_of(h, alice, draft_id)["state"] == "ready"


# --- the board ----------------------------------------------------------------------------------


def test_the_board_lists_the_questions_with_their_drafts_and_the_merged_answers(
    store: Store, tree: Path, head: str
) -> None:
    """``GET /studio``: the document of §5, exactly; hidden questions left out."""
    doc = answer(tree, head)
    merged = put_answer(tree, doc)
    for h in over(store, tree, {}):
        q, _, draft_id = started(h)
        carol, alice = sign_in(h, "code_carol"), sign_in(h, "code_alice")
        gone = asked(h, carol, text="A question its asker takes back?")
        hide = {"target_id": TARGET, "id": gone["id"]}
        assert post(h, "/explanations/questions/hide", carol, hide).status_code == 200
        r = board(h, alice)
        assert r.status_code == 200, r.text
        assert r.headers["cache-control"] == "no-store"
        assert r.json() == {
            "target_id": TARGET,
            "explanation": head,
            # two jobs started and none collected: a dollar each until they report (R1)
            "spend": {"month": 2.0, "ceiling": 100.0},
            "drafts_today": 2,
            "drafts_per_day": 10,
            "questions": [
                q | {"mine": False, "draft": draft_id, "draft_state": "queued"},
            ],
            "answers": [
                {
                    "hash": merged,
                    "part": "p2",
                    "row": "p2r1",
                    "question": doc["question"],
                    "asked_by": "drafter",
                    "author": "bob",
                    "signed_by": [],
                }
            ],
            "video": {"draft": None, "state": None},  # F41 §5: no video draft opened
        }
        refused(board(h, alice, target="no-such-target"), 404, "target-unknown")


# --- AC3: who may read a draft ------------------------------------------------------------------


def studio_calls(draft_id: str, question_id: str) -> list[tuple[str, str, dict[str, Any]]]:
    one = {"target_id": TARGET, "id": draft_id}
    return [
        ("GET", STUDIO, {"target_id": TARGET}),
        ("GET", DRAFT, one),
        ("POST", DRAFTS, {"target_id": TARGET, "question": question_id}),
        ("POST", WORDS, one | {"text": "Other words."}),
        ("POST", REVISE, one | {"ask": "Slower, please."}),
        ("POST", KEEP, one | {"warning": 0, "why": "It reads well."}),
        ("POST", RESTORE, one | {"version": 1}),
        ("POST", DISCARD, one),
        ("POST", PUBLISH, one),
    ]


def call(h: Harness, method: str, path: str, body: dict[str, Any], headers: dict[str, str]) -> Any:
    if method == "GET":
        return h.client.get(path, params=body, headers=headers)
    return h.client.post(path, json=body, headers=headers)


def test_a_stranger_a_signed_out_caller_and_a_bearer_token_are_refused_everywhere(
    h: Harness, tree: Path, head: str
) -> None:
    """AC3 (R4): every Studio route refuses a signed-in person who is neither a steward of the
    target nor a curator (403), a signed-out caller (401) and a write token, even the steward's
    own (401); nothing of the draft is in any of those answers, and nothing changed."""
    token = h.token_for("code_alice", "alice")
    alice, draft_id, before = ready(h, tree, head)
    q = before["question"]
    carol = sign_in(h, "code_carol")
    callers = [
        (web_headers(carol), 403, "not-a-steward"),
        ({}, 401, "not-signed-in"),
        (h.auth(token), 401, "not-signed-in"),
        (web_headers(alice, marked=False), 401, "not-signed-in"),  # not the site's own request
    ]
    pushes = len(h.githost.pushes)
    for headers, status, code in callers:
        for method, path, body in studio_calls(draft_id, q):
            r = call(h, method, path, body, headers)
            refused(r, status, code)
            assert "draft" not in r.json() and "questions" not in r.json(), (path, r.text)
            assert ANSWER_TEXT not in r.text and draft_id not in r.text, (path, r.text)
    assert len(h.githost.pushes) == pushes and h.githost.pulls == []
    assert draft_of(h, alice, draft_id) == before


def test_a_curator_reads_and_acts_on_any_target_s_drafts(h: Harness, tree: Path, head: str) -> None:
    _, draft_id, before = ready(h, tree, head)
    owner = sign_in(h, "code_owner")
    assert draft_of(h, owner, draft_id) == before
    assert board(h, owner).status_code == 200


def test_every_studio_write_refuses_an_unknown_field_before_the_session(h: Harness) -> None:
    for _, path, body in studio_calls("d-01JABCDEFGHJKMNPQRSTVWXYZ0", "q-0-x")[2:]:
        refused(h.client.post(path, json=body | {"extra": 1}), 400, "unknown-field")


def test_the_new_codes_are_in_the_catalog_as_the_service_s() -> None:
    for code in (
        "draft-unknown",
        "draft-exists",
        "drafts-capped",
        "draft-invalid",
        "draft-busy",
        "draft-not-ready",
    ):
        assert codes.CATALOG[code].source == "api", code


# --- the store, on both implementations ---------------------------------------------------------


def test_a_draft_and_its_versions_round_trip_in_both_stores(both: Store) -> None:  # noqa: F811
    """What goes in comes out, floats included; a version is written once (a second write of
    the same number is refused and changes nothing); a draft is its target's."""
    head_record = {"id": "d-1", "state": "ready", "version": 1, "kept": {"1": {"0": "fine"}}}
    both.put_draft(TARGET, "d-1", head_record)
    assert both.get_draft(TARGET, "d-1") == head_record
    assert both.get_draft("another-target", "d-1") is None
    assert both.get_draft(TARGET, "d-2") is None
    body = {"answer": {"rows": ROWS}, "scene": SCENE, "render": {"media": {"seconds": 31.5}}}
    assert both.add_draft_version(TARGET, "d-1", 1, body) is True
    assert both.add_draft_version(TARGET, "d-1", 1, {"answer": None}) is False
    assert both.get_draft_version(TARGET, "d-1", 1) == body
    assert both.get_draft_version(TARGET, "d-1", 2) is None
    both.put_draft(TARGET, "d-1", head_record | {"state": "discarded"})
    assert both.get_draft(TARGET, "d-1") == head_record | {"state": "discarded"}


def test_entries_are_kept_by_name_and_dropped_by_name_in_both_stores(both: Store) -> None:  # noqa: F811
    """The day's starts and the month's spend: named entries under a key that names its own
    window. Writing a name twice keeps one; dropping one leaves the rest; keys do not mix."""
    expires = datetime(2026, 9, 12, tzinfo=UTC)
    assert both.entries("studiospend#2026-09") == {}
    both.set_entry("studiospend#2026-09", "job-a", 0.32, expires)
    both.set_entry("studiospend#2026-09", "job-a", 0.32, expires)
    both.set_entry("studiospend#2026-09", "job-b", 1.0, expires)
    both.set_entry("studiostarts#t#2026-09-09", "job-a", "2026-09-09T12:00:00Z", expires)
    assert both.entries("studiospend#2026-09") == {"job-a": 0.32, "job-b": 1.0}
    assert both.entries("studiostarts#t#2026-09-09") == {"job-a": "2026-09-09T12:00:00Z"}
    both.drop_entry("studiospend#2026-09", "job-a")
    both.drop_entry("studiospend#2026-09", "never-there")
    assert both.entries("studiospend#2026-09") == {"job-b": 1.0}


def test_a_question_carries_its_draft_and_when_it_was_answered_in_both_stores(
    both: Store,  # noqa: F811
) -> None:
    """The board and the session lists read a target's questions in one call: each question
    carries its draft's id and state and when its answer was recorded; and the store knows which
    targets have questions at all."""
    assert both.question_targets() == []
    q = both.add_question(
        Question(
            id="01JABCDEFGHJKMNPQRSTVWXYZ0",
            target_id=TARGET,
            explanation="e" * 64,
            part="p2",
            row=ROW,
            t=12.5,
            text=TEXT,
            by="carol",
            asked_at="2026-09-09T12:00:00Z",
        )
    )
    assert (q.draft, q.draft_state, q.answered_at) == (None, None, None)
    assert both.question_targets() == [TARGET]
    both.set_question_draft(TARGET, q.id, "d-1", "queued")
    both.set_question_draft(TARGET, q.id, "d-1", "ready")
    both.answer_question(TARGET, q.id, "a" * 64, at="2026-09-10T08:00:00Z")
    want = (q.id, "d-1", "ready", "a" * 64, "2026-09-10T08:00:00Z")
    for found in (both.get_question(TARGET, q.id), both.list_questions(TARGET, 10)[0]):
        assert found is not None
        assert (found.id, found.draft, found.draft_state, found.answer, found.answered_at) == want
    both.answer_question(TARGET, q.id, "b" * 64)  # as the F39 route records it: no time given
    again = both.get_question(TARGET, q.id)
    assert again is not None and (again.answer, again.answered_at) == ("b" * 64, None)


# --- AC6: a question reaches only the drafting job ----------------------------------------------

#: Where a model client would come from. The gate's ``models`` is the only one in the repository.
MODEL_ORIGINS = ("opn_gate.models", "anthropic", "openai")
#: What the Studio's two modules may not import either: the hosted checker, an HTTP client of
#: their own, the MCP adapter. They reach the host through the application's one seam.
STUDIO_FORBIDDEN = (*MODEL_ORIGINS, "opn_api.axle", "opn_api.mcp", "httpx", "urllib", "requests")


def imported(path: Path) -> set[str]:
    """Every module a source file imports, at any depth, ``from a import b`` as ``a.b`` too."""
    out: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            out |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, "a relative import hides what it reaches"
            out.add(str(node.module))
            out |= {f"{node.module}.{alias.name}" for alias in node.names}
    return out


def host_received(h: Harness) -> list[tuple[str, str]]:
    """Everything the fake host was sent, as (where, text): each pushed file, each commit
    message and branch name, each dispatch's inputs, each pull request's title and body."""
    out: list[tuple[str, str]] = []
    for push in h.githost.pushes:
        out += [(f"{push.repo}:{push.branch}:{path}", body) for path, body in push.files.items()]
        out.append((f"{push.repo}:{push.branch}:message", push.message))
        out.append((f"{push.repo}:branch", push.branch))
    for sent in h.githost.dispatches:
        out.append((f"{sent.repo}:dispatch", json.dumps([sent.workflow, sent.ref, sent.inputs])))
    for pull in h.githost.pulls:
        out.append((f"{pull.repo}:pull", json.dumps([pull.head, pull.title, pull.body])))
    return out


def test_a_question_reaches_only_the_drafting_job(  # noqa: PLR0915 — two lives, whole
    keyed: Harness, tree: Path, head: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC6 (R3). Three facts. No module of the service imports a model client, and the Studio's
    own modules import no HTTP client, hosted checker or MCP adapter. No MCP operation names a
    question or a draft. And across a question's whole life here (asked, drafted, collected,
    reworded, revised, restored, a warning kept, discarded, and for a second question
    published) the gate's model client was never built or called, the hosted checker was never
    called, and the viewer's own words reached the host only inside ``job/input.json`` on a
    ``draft/`` branch of the studio repository, never with the asker's name. What reaches the
    graph at publish is the wording the steward chose for the answer record, and nothing else
    of the question."""
    h = keyed
    package = Path(opn_api.__file__).parent
    for source in sorted(package.rglob("*.py")):
        found = imported(source)
        assert not [m for m in found if m.startswith(MODEL_ORIGINS)], source.name
    for module in (studio, studio_drafts):
        found = imported(Path(str(module.__file__)))
        assert not [m for m in found if m.startswith(STUDIO_FORBIDDEN)], module.__name__
        text = Path(str(module.__file__)).read_text(encoding="utf-8")
        assert "import_module" not in text and "__import__" not in text
        for name, value in vars(module).items():
            origin = str(getattr(value, "__module__", None) or getattr(value, "__name__", ""))
            assert not origin.startswith(STUDIO_FORBIDDEN), (name, origin)
    assert "opn_api.studio" in imported(Path(str(questions.__file__)))  # the automatic start

    labels = {f"{method} {path}" for method, path, _ in studio_calls("d", "q")}
    for row in bijection.TABLE:
        assert not set(row.routes) & labels, row
        assert not any(
            "/studio" in entry or "explanations/questions" in entry for entry in row.routes
        )
    # ``list_review_questions`` is the formalization review's (F26), not a viewer's question.
    named = ("draft", "studio", "explanation_question", "ask_question", "viewer")
    assert not [t.name for t in TOOLS if any(word in t.name for word in named)]
    for module_path in sorted(Path(bijection.__file__).parent.glob("*.py")):
        text = module_path.read_text(encoding="utf-8")
        assert "/studio" not in text and "explanations/questions" not in text, module_path.name

    modelled: list[str] = []
    for method in ("__init__", "complete"):
        monkeypatch.setattr(
            models.HttpxModelClient, method, lambda *a, _m=method, **k: modelled.append(_m)
        )

    viewer_words = "Why must the swap come before the regrouping?"
    q, job, draft_id = started(h, text=viewer_words)
    alice = sign_in(h, "code_alice")
    done = result(
        job,
        tree,
        head,
        report={
            "warnings": [{"row": "r1", "kind": "formula", "text": "A formula is read aloud."}],
            "seconds": 200.0,
            "dollars": {"model": 0.2, "voice": 0.01},
        },
    )
    finish(h, job, done)
    one = {"target_id": TARGET, "id": draft_id}
    assert draft_of(h, alice, draft_id)["state"] == "ready"
    assert post(h, WORDS, alice, one | {"text": "The steward's own words."}).status_code == 200
    assert post(h, REVISE, alice, one | {"ask": "Say it more slowly."}).status_code == 202
    revise = jobs(h)[-1]
    finish(h, revise, result(revise, tree, head, what="Slowed the narration."))
    assert draft_of(h, alice, draft_id)["version"] == 3
    assert post(h, RESTORE, alice, one | {"version": 1}).status_code == 200
    assert post(h, KEEP, alice, one | {"warning": 0, "why": "It is read well."}).status_code == 200
    assert board(h, alice).status_code == 200
    assert post(h, DISCARD, alice, one).status_code == 200

    assert modelled == []
    assert h.axle.calls == []
    assert h.githost.pulls == []
    carried = [where for where, text in host_received(h) if viewer_words in text]
    assert carried == [
        f"{STUDIO_REPO}:draft/{job['id']}:{INPUT}",
        f"{STUDIO_REPO}:draft/{revise['id']}:{INPUT}",
    ]
    for push in h.githost.pushes:
        assert push.repo == STUDIO_REPO and push.branch.startswith("draft/")
        assert set(push.files) == {INPUT}
    assert not [where for where, text in host_received(h) if "carol" in text.casefold()]
    assert q["by"] == "carol"

    # T4: a second question is drafted and published. The steward words the question the
    # record carries; the viewer's own words still went nowhere but the job's input.
    second_words = "Is the regrouping forced once the swap has been made?"
    chosen = "Does the swap leave only one regrouping to do?"
    _, second, second_id = started(h, text=second_words)
    finish(h, second, result(second, tree, head))
    alice = sign_in(h, "code_alice")
    two = {"target_id": TARGET, "id": second_id}
    assert draft_of(h, alice, second_id)["state"] == "ready"
    assert post(h, WORDS, alice, two | {"question": chosen}).status_code == 200
    out = post(h, PUBLISH, alice, two)
    assert out.status_code == 201, out.text

    assert modelled == [] and h.axle.calls == []
    assert len(h.githost.pulls) == 1
    [filed] = [p for p in h.githost.pushes if p.repo != STUDIO_REPO]
    answer_path = f"targets/{TARGET}/explanation/answers/{out.json()['hash']}.yaml"
    assert yaml.safe_load(filed.files[answer_path])["question"] == chosen
    carried = [where for where, text in host_received(h) if second_words in text]
    assert carried == [f"{STUDIO_REPO}:draft/{second['id']}:{INPUT}"]
    assert [where for where, text in host_received(h) if viewer_words in text] == [
        f"{STUDIO_REPO}:draft/{job['id']}:{INPUT}",
        f"{STUDIO_REPO}:draft/{revise['id']}:{INPUT}",
    ]
    assert not [where for where, text in host_received(h) if "carol" in text.casefold()]


def test_no_studio_route_is_a_bearer_route_or_an_mcp_row() -> None:
    """R3, R4: the nine routes, and F41's ``POST /studio/video``, are the site's own (``web``),
    none authenticated by token."""
    from opn_api import routes  # noqa: PLC0415

    found = [r for r in routes.ROUTES if r.path.startswith("/studio")]
    assert len(found) == 10
    assert all(r.web and not r.authenticated for r in found)
