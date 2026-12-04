"""F40-T4 / AC5: a steward publishes a draft (R18).

One press files two files in one pull request: the answer, whose author is the steward's
pseudonym and whose question and written answer are the draft's current words, and the steward's
signature on it, made with the network's approval key. What the service would refuse of an
answer sent to ``POST /explanations/answers`` it refuses here, with the same code. Afterwards
the draft is published, the question's answer is the record's hash, and a second publish is
refused.

What lands is what is tested (2026-09-10): the two pushed files laid over the graph, classified
and checked by the gate's own code as the merge will, and read back by the reader the page uses.
The fixtures and the job helpers are ``test_studio_drafts``'s.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import samples
import yaml
from api_fakes import Harness
from test_explanation_questions import ANSWERED, ROW, ask, asked, listing, post, refused
from test_explanations import ROOT_NODE, publish, put_explanation, record, statement_hash
from test_glosses_route import CURATOR, SERVICE, SIGNER, TARGET, make_keys, make_tree
from test_store_seam import dynamo
from test_studio_drafts import (
    ANSWER_TEXT,
    DISCARD,
    KEEP,
    PUBLISH,
    REVISE,
    ROWS,
    STUDIO_REPO,
    WORDS,
    approval_key,
    board,
    draft_of,
    finish,
    jobs,
    ready,
    result,
    started,
    studio_harness,
)
from test_web_session import sign_in, web_headers

from opn_api import appends, frontier, studio
from opn_api.store import MemoryStore, Store
from opn_gate import answers, modes, schemas, signed
from opn_gate.paths import Change

ANSWERS_DIR = f"targets/{TARGET}/explanation/answers"
DRAFTED_QUESTION = "Why swap before regrouping here?"  # the drafter's wording (``result``)
TODAY = "2026-09-09"  # the fake clock's day
NOW = "2026-09-09T12:00:00Z"
MERGED_AT = "d" * 40  # where ``main`` is once the pull request has merged
OVERRUN = {"row": "r2", "kind": "overrun", "text": "The narration runs past the picture."}


@pytest.fixture(scope="module")
def keys(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    return make_keys(tmp_path_factory)


@pytest.fixture(scope="module")
def approval(tmp_path_factory: pytest.TempPathFactory) -> tuple[str, str]:
    return approval_key(tmp_path_factory)


@pytest.fixture
def tree(tmp_path: Path, keys: dict[str, Path], approval: tuple[str, str]) -> Path:
    """The fixture graph, with the approval key's public half where the gate reads it, and
    its root proved on the record as its published ``graph.json`` says it is: the service reads
    the product and the gate derives the status from the tree, so both must hold."""
    root = make_tree(tmp_path, keys)
    published_key = root / signed.APPROVAL_KEY_PATH
    published_key.parent.mkdir(parents=True, exist_ok=True)
    published_key.write_text(approval[1] + "\n", encoding="utf-8")
    node = root / "targets" / TARGET / "nodes" / ROOT_NODE
    attested = samples.attestation(
        node_id=ROOT_NODE,
        statement_hash=schemas.content_hash((node / "Statement.lean").read_bytes()),
        merge_commit="4" * 40,
        artifact_hash=schemas.content_hash((node / "Proof.lean").read_bytes()),
    )
    (root / "attestations").mkdir(exist_ok=True)
    (root / "attestations" / "000001.json").write_bytes(schemas.canonical_json(attested))
    return root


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


def graph_pushes(h: Harness) -> list[Any]:
    """What was pushed to the graph: everything but the drafting jobs' branches."""
    return [p for p in h.githost.pushes if p.repo != STUDIO_REPO]


def nothing_filed(h: Harness, cookie: str, draft_id: str) -> None:
    """A refused publish leaves no pull request, the draft ready and its question unanswered."""
    assert graph_pushes(h) == [] and h.githost.pulls == []
    doc = draft_of(h, cookie, draft_id)
    assert doc["state"] == "ready" and doc["published"] is None
    assert h.store.get_question(TARGET, doc["question"]).answer is None  # type: ignore[union-attr]


def published(h: Harness, cookie: str, draft_id: str, **more: Any) -> dict[str, Any]:
    r = post(h, PUBLISH, cookie, {"target_id": TARGET, "id": draft_id} | more)
    assert r.status_code == 201, r.text
    assert r.headers["cache-control"] == "no-store"
    out: dict[str, Any] = r.json()
    return out


def pushed_files(h: Harness) -> tuple[str, str, str, str]:
    """(answer path, answer text, signature path, signature text) of the one graph push."""
    [push] = graph_pushes(h)
    assert push.branch.startswith("append/")
    assert len(push.files) == 2, sorted(push.files)
    [(answer_path, answer_text)] = [
        (p, c) for p, c in push.files.items() if p.rsplit("/", 2)[-2] == "answers"
    ]
    [(signature_path, signature_text)] = [
        (p, c) for p, c in push.files.items() if p.rsplit("/", 2)[-2] == "signed"
    ]
    return answer_path, answer_text, signature_path, signature_text


def merge(h: Harness, tree: Path) -> None:
    """The newest pull request merges: its files are on the graph, ``main`` has moved, and
    the service's next look finds it there."""
    for path, content in graph_pushes(h)[-1].files.items():
        dest = tree / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(content, encoding="utf-8")
    publish(h, tree)
    h.githost.head = MERGED_AT
    frontier.expire(h.context)


# --- AC5: one pull request, the answer and its signature ----------------------------------------


def test_publishing_files_the_answer_and_its_signature_in_one_pull_request(
    h: Harness, tree: Path, head: str, approval: tuple[str, str]
) -> None:
    """AC5 (R18): one pull request carries exactly the answer and its signature; the answer
    validates and is the steward's; the question's answer is the record's hash; a second publish
    is refused."""
    alice, draft_id, doc = ready(h, tree, head)
    out = published(h, alice, draft_id)
    assert set(out) == {"draft", "pr_number", "pr_url", "hash"}
    answer_path, answer_text, signature_path, signature_text = pushed_files(h)
    assert len(h.githost.pulls) == 1
    [pull] = h.githost.pulls
    assert pull.head == graph_pushes(h)[0].branch

    digest = hashlib.sha256(answer_text.encode("utf-8")).hexdigest()
    assert out["hash"] == digest and out["pr_number"] == 1
    assert answer_path == f"{ANSWERS_DIR}/{digest}.yaml"
    assert signature_path == f"{ANSWERS_DIR}/signed/{digest}-1.yaml"

    filed = answers.document(answer_text.encode("utf-8"))  # validates against its schema
    assert filed == {
        "schema": "explanation-answer/v1",
        "target": TARGET,
        "supersedes": None,
        "author": "alice",  # the steward's pseudonym
        "drafted_with": "a model through opn-studio",
        "date": TODAY,
        "licence": "CC-BY-4.0",
        "read_at": "c" * 40,
        "at": {"explanation": head, "part": "p2", "row": ROW},
        "question": DRAFTED_QUESTION,
        "asked_by": "viewers",
        "text": ANSWER_TEXT,
        "statements": [{"id": ROOT_NODE, "hash": statement_hash(tree, ROOT_NODE)}],
        "voice": {"provider": "example", "voice_id": "v1", "rate": 100},
        "row_pause": 0.5,
        "media": {"video": "4" * 64, "manifest": "5" * 64, "captions": "6" * 64, "seconds": 31.5},
        "rows": ROWS,
    }
    assert list(filed) == list(studio.RECORD_ORDER)  # written in the schema's order

    signature = yaml.safe_load(signature_text)
    assert {k: v for k, v in signature.items() if k != "signature"} == {
        "schema": "explanation-answer-signature/v1",
        "target": TARGET,
        "answer": digest,
        "video": "4" * 64,
        "manifest": "5" * 64,
        "affirmation": answers.AFFIRMATION,
        "signer": "alice",
        "date": TODAY,
        "via": "approval-key",
        "key": " ".join(approval[1].split()[:2]),  # the key itself, without its comment
    }
    assert signed.same_key(signature["key"], approval[1])  # as the gate compares the two
    assert signed.verifies(signature, SIGNER)  # ssh-keygen -Y verify, the gate's verifier

    after = out["draft"]
    assert after["state"] == "published"
    assert after["published"] == {
        "hash": digest,
        "pr_number": 1,
        "pr_url": out["pr_url"],
        "by": "alice",
        "at": NOW,
    }
    assert after == draft_of(h, alice, draft_id)
    assert after["versions"] == doc["versions"]  # publishing is not a version
    stored = h.store.get_question(TARGET, doc["question"])
    assert stored is not None and stored.answer == digest and stored.answered_at == NOW
    [row] = board(h, alice).json()["questions"]
    assert (row["answer"], row["draft_state"]) == (digest, "published")

    again = refused(
        post(h, PUBLISH, alice, {"target_id": TARGET, "id": draft_id}), 409, "draft-not-ready"
    )
    assert "published" in again["message"]
    assert len(graph_pushes(h)) == 1 and len(h.githost.pulls) == 1


def test_it_publishes_the_words_the_steward_left_not_the_drafter_s(
    h: Harness, tree: Path, head: str
) -> None:
    """R18: the record's question and written answer are the draft's current ones; its rows are
    the clip's."""
    alice, draft_id, _ = ready(h, tree, head)
    words = {"question": "Why is the swap done first?", "text": "Because one regrouping is left."}
    assert post(h, WORDS, alice, {"target_id": TARGET, "id": draft_id} | words).status_code == 200
    published(h, alice, draft_id)
    _, answer_text, _, _ = pushed_files(h)
    filed = answers.document(answer_text.encode("utf-8"))
    assert (filed["question"], filed["text"]) == (words["question"], words["text"])
    assert filed["rows"] == ROWS and filed["author"] == "alice"


@pytest.mark.parametrize(("code", "login"), [("code_alice", "alice"), ("code_owner", CURATOR)])
def test_what_lands_passes_the_gate_as_one_append_and_reads_as_signed(  # noqa: PLR0917 — the case and fixtures
    store: Store, tree: Path, head: str, approval: tuple[str, str], code: str, login: str
) -> None:
    """The shape that lands (F40-Q5): the two pushed files, laid over the graph, are one append
    the gate admits whichever is judged first, by a steward or by a curator; the page's reader
    then shows the answer at its row and names who signed it; and once merged the Studio lists
    it the same way, its signature verified without ssh-keygen."""
    harness = studio_harness(store, tree, {"OPN_API_APPROVAL_SIGNING_KEY": approval[0]})
    with harness.client:
        _, draft_id, _ = ready(harness, tree, head)
        who = sign_in(harness, code)
        out = published(harness, who, draft_id)
        answer_path, answer_text, signature_path, signature_text = pushed_files(harness)

        changes = [Change("A", answer_path), Change("A", signature_path)]
        for path, text in ((answer_path, answer_text), (signature_path, signature_text)):
            (tree / path).parent.mkdir(parents=True, exist_ok=True)
            (tree / path).write_text(text, encoding="utf-8")
        for order in (changes, changes[::-1]):
            classification = modes.classify(
                order, author=SERVICE, curators=modes.load_curators(tree), graph_root=tree
            )
            assert classification.ok and classification.mode == "append", classification.as_dict()
            assert sorted(loc.role for loc in classification.located) == [
                "explanation-answer",
                "explanation-answer-signature",
            ]
            assert [d.code for d in modes.check(tree, classification, signer=SIGNER)] == []

        target_dir = tree / "targets" / TARGET
        shown = answers.shown(target_dir)
        assert [(s.answer.hash, s.part, s.row) for s in shown.at] == [(out["hash"], "p2", ROW)]
        assert answers.signatures(target_dir, SIGNER) == {out["hash"]: [login]}

        merge(harness, tree)
        session = harness.client.get("/session", headers=web_headers(who)).json()
        assert board(harness, who).json()["answers"] == [
            {
                "hash": out["hash"],
                "part": "p2",
                "row": ROW,
                "question": DRAFTED_QUESTION,
                "asked_by": "viewers",
                "author": session["pseudonym"],
                "signed_by": [login],
            }
        ]


def test_the_pull_request_is_one_submission_holding_both_paths(
    h: Harness, tree: Path, head: str
) -> None:
    """The service records one submission for the pull request, of the kind an answer has, and
    it holds both files' paths while it is open."""
    alice, draft_id, _ = ready(h, tree, head)
    out = published(h, alice, draft_id)
    answer_path, _, signature_path, _ = pushed_files(h)
    [submission] = h.store.list_open_submissions()
    assert (submission.kind, submission.target_id, submission.node_id) == (
        "explanation-answer",
        TARGET,
        None,
    )
    assert submission.pr_number == out["pr_number"] and submission.pseudonym == "alice"
    assert appends.path_print(answer_path) in submission.fingerprints
    assert appends.path_print(signature_path) in submission.fingerprints
    [pull] = h.githost.pulls
    assert answer_path in pull.body and signature_path in pull.body


# --- the question, and the others it answers ----------------------------------------------------


def test_also_answers_the_other_questions_named(h: Harness, tree: Path, head: str) -> None:
    """R18: the answer answers the draft's question and each question the steward names."""
    alice, draft_id, doc = ready(h, tree, head)
    bob = sign_in(h, "code_bob")
    second = asked(h, bob, text="Is the swap needed before the regrouping?")
    third = asked(h, bob, text="A third question, which this does not answer?")
    out = published(h, alice, draft_id, also=[second["id"], second["id"], doc["question"]])
    said = {q.id: q.answer for q in h.store.list_questions(TARGET, 200)}
    assert said == {doc["question"]: out["hash"], second["id"]: out["hash"], third["id"]: None}


def test_an_also_that_is_no_open_question_of_the_target_files_nothing(
    h: Harness, tree: Path, head: str
) -> None:
    """A malformed list and a question already answered are 400 ``draft-invalid``; an id that is
    no question here, or a hidden one, is 404 ``question-unknown``. Nothing is filed."""
    merged = "7" * 64
    alice, draft_id, _ = ready(h, tree, head)
    bob = sign_in(h, "code_bob")
    answered = asked(h, bob, text="A question that already has its answer?")
    h.store.answer_question(TARGET, answered["id"], merged)
    hidden = asked(h, bob, text="A question its asker took back again?")
    h.store.hide_question(TARGET, hidden["id"])
    one = {"target_id": TARGET, "id": draft_id}
    for also in ("q-1", [], [7], [answered["id"]]):
        body = refused(post(h, PUBLISH, alice, one | {"also": also}), 400, "draft-invalid")
        assert body["details"] == {"field": "also"}
    for also in (["q-0-NOSUCHQUESTION"], [hidden["id"]]):
        refused(post(h, PUBLISH, alice, one | {"also": also}), 404, "question-unknown")
    nothing_filed(h, alice, draft_id)


# --- 409 draft-not-ready ------------------------------------------------------------------------


def test_a_warning_must_be_gone_or_kept_before_publishing(
    h: Harness, tree: Path, head: str
) -> None:
    """R18: a warning of the clip that is neither gone nor kept with a reason stops publishing;
    kept with a reason, it does not."""
    report = {"warnings": [OVERRUN], "seconds": 200.0, "dollars": {"model": 0.2, "voice": 0.01}}
    alice, draft_id, _ = ready(h, tree, head, report=report)
    one = {"target_id": TARGET, "id": draft_id}
    said = refused(post(h, PUBLISH, alice, one), 409, "draft-not-ready")
    assert "warning" in said["message"]
    nothing_filed(h, alice, draft_id)
    keep = one | {"warning": 0, "why": "The overrun is half a second and reads fine."}
    assert post(h, KEEP, alice, keep).status_code == 200
    assert published(h, alice, draft_id)["draft"]["state"] == "published"


def test_a_draft_with_a_change_pending_or_discarded_is_not_published(
    h: Harness, tree: Path, head: str
) -> None:
    alice, draft_id, _ = ready(h, tree, head)
    one = {"target_id": TARGET, "id": draft_id}
    assert post(h, REVISE, alice, one | {"ask": "Slower, please."}).status_code == 202
    refused(post(h, PUBLISH, alice, one), 409, "draft-not-ready")
    assert graph_pushes(h) == [] and h.githost.pulls == []
    assert post(h, DISCARD, alice, one).status_code == 200
    refused(post(h, PUBLISH, alice, one), 409, "draft-not-ready")
    assert graph_pushes(h) == [] and h.githost.pulls == []


def test_a_published_draft_no_longer_says_a_change_was_not_made(
    h: Harness, tree: Path, head: str
) -> None:
    """A change that failed leaves the draft ready with the reason (R6). Publishing the version
    it had settles that: the published draft carries no leftover note about a change."""
    alice, draft_id, _ = ready(h, tree, head)
    one = {"target_id": TARGET, "id": draft_id}
    assert post(h, REVISE, alice, one | {"ask": "Draw it as a tree."}).status_code == 202
    finish(h, jobs(h)[-1], None, conclusion="failure")
    assert "change was not made" in draft_of(h, alice, draft_id)["reason"]
    assert published(h, alice, draft_id)["draft"]["reason"] is None
    assert draft_of(h, alice, draft_id)["reason"] is None


# --- 503, and what POST /explanations/answers refuses -------------------------------------------


def test_without_the_approval_key_nothing_is_filed(store: Store, tree: Path, head: str) -> None:
    """503 ``approval-key-missing``: an answer is never filed without its signature."""
    harness = studio_harness(store, tree)
    with harness.client:
        alice, draft_id, _ = ready(harness, tree, head)
        refused(
            post(harness, PUBLISH, alice, {"target_id": TARGET, "id": draft_id}),
            503,
            "approval-key-missing",
        )
        nothing_filed(harness, alice, draft_id)


def test_a_root_that_is_no_longer_proved_is_refused_as_an_answer_is(
    h: Harness, tree: Path, head: str
) -> None:
    """R18: what ``POST /explanations/answers`` refuses, with its own code (here its 409 for a
    root that is not proved)."""
    alice, draft_id, _ = ready(h, tree, head)
    publish(h, tree, root_status="ready")
    body = refused(
        post(h, PUBLISH, alice, {"target_id": TARGET, "id": draft_id}),
        409,
        "explanation-root-unproved",
    )
    assert ROOT_NODE in body["message"]
    nothing_filed(h, alice, draft_id)


def test_a_clip_pinned_to_a_version_that_is_not_on_the_record_is_refused(
    h: Harness, tree: Path, head: str
) -> None:
    """A job's result may name a version of the explanation the record does not hold; the draft
    is read, and publishing it is refused as the answer would be (409
    ``answer-explanation-absent``)."""
    _, job, draft_id = started(h)
    doc = result(job, tree, head)
    doc["record"]["at"] = doc["record"]["at"] | {"explanation": "7" * 64}
    finish(h, job, doc)
    alice = sign_in(h, "code_alice")
    assert draft_of(h, alice, draft_id)["state"] == "ready"
    body = refused(
        post(h, PUBLISH, alice, {"target_id": TARGET, "id": draft_id}),
        409,
        "answer-explanation-absent",
    )
    assert body["details"]["explanation"] == "7" * 64
    nothing_filed(h, alice, draft_id)


# --- before the merge ---------------------------------------------------------------------------


def test_the_public_list_names_the_answer_only_once_it_is_merged(
    h: Harness, tree: Path, head: str
) -> None:
    """A published answer is in an open pull request, and the page cannot show it yet: the
    public list of questions says nothing of it until it is merged, as F39 defined ``answer``
    (a merged answer). The steward's board says it at once."""
    alice, draft_id, doc = ready(h, tree, head)
    out = published(h, alice, draft_id)
    [row] = listing(h)["questions"]
    assert row["id"] == doc["question"] and row["answer"] is None
    [mine] = board(h, alice).json()["questions"]
    assert mine["answer"] == out["hash"]
    merge(h, tree)
    [row] = listing(h)["questions"]
    assert row["answer"] == out["hash"]


def test_an_answer_recorded_by_hand_says_when(h: Harness, tree: Path, head: str) -> None:
    """R21 needs the day an answer was recorded: ``POST /explanations/questions/answered``
    records it too, as publishing does."""
    alice, draft_id, _ = ready(h, tree, head)
    out = published(h, alice, draft_id)
    merge(h, tree)
    bob = sign_in(h, "code_bob")
    other = ask(h, bob, text="Does this clip answer my question as well?").json()["question"]
    h.clock.advance(hours=1)
    alice = sign_in(h, "code_alice")
    body = {"target_id": TARGET, "ids": [other["id"]], "answer": out["hash"]}
    assert post(h, ANSWERED, alice, body).status_code == 200
    stored = h.store.get_question(TARGET, other["id"])
    assert stored is not None and stored.answered_at == "2026-09-09T13:00:00Z"
