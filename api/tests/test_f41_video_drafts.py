"""F41-T3 / AC1, AC2, AC3 (the service's half), AC7: the main video in the Studio.

A steward of the target, or a curator, opens the target's explanation as a *video draft*
(``POST /studio/video``): version 1 is the head as merged, and no job starts (R1). A change names
one part and is one ``video`` job in the studio repository (R2), whose input carries the script,
the part and the request and no viewer's question; its result must keep every other part as it
was (R3). Video jobs count against the same day and month as answer drafts (R4). Versions are
restored, warnings kept, a draft discarded as an answer's (R5). Publishing files the new
``explanation/v1`` record and the steward's ``explanation-signature/v1`` on it in one pull
request, or refuses (R8).

The fixture graph is ``test_studio_publish``'s (an approval key published, the root proved on
the record); the head explanation here has four parts, ``p1`` to ``p4``, one row each. Every
route test runs on both stores.
"""

from __future__ import annotations

import copy
import hashlib
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import samples
import test_studio_drafts as sd
import test_studio_publish as sp
import yaml
from api_fakes import Harness
from test_explanation_questions import ask, post, refused
from test_explanations import LEMMA, ROOT_NODE, publish, put_explanation, record, statement_hash
from test_glosses_route import SERVICE, SIGNER, TARGET, make_tree
from test_web_session import sign_in, web_headers

from opn_api import frontier, studio
from opn_api.store import Store
from opn_gate import explanations, modes, schemas, signed
from opn_gate.paths import Change

# the fixtures shared with F40's tests, by name, for pytest
keys = sd.keys
approval = sd.approval
store = sd.store
no_poll_window = sd.no_poll_window

VIDEO = "/studio/video"
DRAFT_ID = re.compile(r"^v-[0-9A-HJKMNP-TV-Z]{26}$")
NOW = "2026-09-09T12:00:00Z"
TODAY = "2026-09-09"
CHAIN = f"targets/{TARGET}/explanation"
NEW_MEDIA = {"video": "7" * 64, "manifest": "8" * 64, "captions": "9" * 64, "seconds": 44.5}
ASK = "Slow this part down."
WARNING = {"row": "p4r1", "kind": "overrun", "text": "The narration runs past the picture."}


def parts(tree: Path) -> list[dict[str, Any]]:
    """Four parts: the lemma, then three about the theorem, one row each."""
    lemma = {"id": LEMMA, "hash": statement_hash(tree, LEMMA)}
    root = {"id": ROOT_NODE, "hash": statement_hash(tree, ROOT_NODE)}
    out = []
    for n, (title, named) in enumerate(
        [("The lemma", lemma), ("The swap", root), ("The regrouping", root), ("The end", root)],
        start=1,
    ):
        out.append(
            {
                "id": f"p{n}",
                "title": title,
                "says": f"Part {n} says this.",
                "kind": "part",
                "statements": [named],
                "rows": [
                    {
                        "id": f"p{n}r1",
                        "narration": f"Row one of part {n}.",
                        "screen": f"screen {n}",
                        "context": False,
                        "speaks_formula": False,
                    }
                ],
            }
        )
    return out


def head_record(tree: Path) -> dict[str, Any]:
    return record(tree, parts=parts(tree))


def script_of(doc: dict[str, Any]) -> dict[str, Any]:
    """SCRIPT (§5): an explanation's script without its media."""
    return {key: doc[key] for key in ("title", "voice", "row_pause", "parts")}


@pytest.fixture
def tree(tmp_path: Path, keys: dict[str, Path], approval: tuple[str, str]) -> Path:
    """``test_studio_publish``'s graph: the approval key published, the root proved."""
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
    return put_explanation(tree, head_record(tree))


def harness(store: Store, tree: Path, approval: tuple[str, str], **env: str) -> Harness:
    return sd.studio_harness(store, tree, {"OPN_API_APPROVAL_SIGNING_KEY": approval[0], **env})


@pytest.fixture
def h(store: Store, tree: Path, head: str, approval: tuple[str, str]) -> Iterator[Harness]:
    with (found := harness(store, tree, approval)).client:
        yield found


def opened(h: Harness, cookie: str, status: int = 201) -> dict[str, Any]:
    r = post(h, VIDEO, cookie, {"target_id": TARGET})
    assert r.status_code == status, r.text
    assert r.headers["cache-control"] == "no-store"
    doc: dict[str, Any] = r.json()["draft"]
    return doc


def revise(h: Harness, cookie: str, draft_id: str, **body: Any) -> Any:
    return post(h, sd.REVISE, cookie, {"target_id": TARGET, "id": draft_id} | body)


def video_result(job: dict[str, Any], **changes: Any) -> dict[str, Any]:
    """A ``studio-result/v1`` a finished video job would upload: the asked part's narration
    slowed, the other parts as they came, a new video."""
    script = copy.deepcopy(job["video"]["script"])
    asked = job["video"]["part"]
    for part in script["parts"]:
        if part["id"] == asked:
            for row in part["rows"]:
                row["narration"] += " Slowly now."
    rec = {
        "drafted_with": "a model through opn-studio",
        "licence": "CC-BY-4.0",
        "read_at": job["graph_commit"],
        **copy.deepcopy(script),  # its own objects, so a case may change one and not the other
        "media": dict(NEW_MEDIA),
    }
    doc: dict[str, Any] = {
        "schema": "studio-result/v1",
        "id": job["id"],
        "status": "ready",
        "reason": None,
        "same_as": None,
        "what": f"Slowed the narration of {asked}.",
        "answer": None,
        "scene": None,
        "script": script,
        "record": rec,
        "report": {"warnings": [], "seconds": 70.0, "dollars": {"model": 0.2, "voice": 0.02}},
    }
    doc.update(changes)
    return doc


def changed_at(h: Harness, cookie: str, draft_id: str, part: str, **result: Any) -> dict[str, Any]:
    """One video job on ``part``, finished and collected; the draft after it."""
    r = revise(h, cookie, draft_id, part=part, ask=ASK)
    assert r.status_code == 202, r.text
    job = sd.jobs(h)[-1]
    sd.finish(h, job, video_result(job, **result))
    return sd.draft_of(h, cookie, draft_id)


# --- AC1: opening the video ---------------------------------------------------------------------


def test_opening_the_video_makes_a_draft_whose_version_one_is_the_head(
    h: Harness, tree: Path, head: str
) -> None:
    """AC1 (R1): 201 with the draft of §5, exactly; no job; opening again, by the same steward
    or a curator, returns the same draft with 200; the board names it."""
    alice = sign_in(h, "code_alice")
    assert sd.board(h, alice).json()["video"] == {"draft": None, "state": None}
    doc = opened(h, alice)
    assert DRAFT_ID.match(doc["id"]), doc["id"]
    merged = head_record(tree)
    assert doc == {
        "id": doc["id"],
        "target_id": TARGET,
        "kind": "video",
        "question": None,
        "state": "ready",
        "reason": None,
        "head": head,
        "version": 1,
        "versions": [
            {
                "n": 1,
                "by": "alice",
                "at": NOW,
                "kind": "open",
                "part": None,
                "ask": None,
                "what": "The video as merged.",
                "rendered": True,
            }
        ],
        "script": script_of(merged),
        "media": merged["media"],
        "changed": [],
        "warnings": [],
        "pending": None,
        "published": None,
    }
    assert sd.jobs(h) == [] and h.githost.dispatches == [] and h.githost.pulls == []
    assert opened(h, alice, 200) == doc
    assert opened(h, sign_in(h, "code_owner"), 200) == doc
    assert sd.draft_of(h, alice, doc["id"]) == doc
    assert sd.board(h, alice).json()["video"] == {"draft": doc["id"], "state": "ready"}
    assert sd.jobs(h) == []


def test_a_target_without_an_explanation_has_no_video_to_open(
    store: Store, tree: Path, approval: tuple[str, str]
) -> None:
    with (found := harness(store, tree, approval)).client:
        alice = sign_in(found, "code_alice")
        refused(post(found, VIDEO, alice, {"target_id": TARGET}), 404, "no-explanation")
        assert found.store.entries(f"studiovideo#{TARGET}") == {}


def test_only_a_steward_or_a_curator_opens_the_video(h: Harness) -> None:
    """R1 (F40-R4): a stranger 403, a signed-out caller 401, an unknown field 400."""
    carol = sign_in(h, "code_carol")
    refused(post(h, VIDEO, carol, {"target_id": TARGET}), 403, "not-a-steward")
    refused(h.client.post(VIDEO, json={"target_id": TARGET}), 401, "not-signed-in")
    refused(h.client.post(VIDEO, json={"target_id": TARGET, "x": 1}), 400, "unknown-field")
    alice = sign_in(h, "code_alice")
    assert sd.board(h, alice).json()["video"] == {"draft": None, "state": None}


def test_a_discarded_video_draft_frees_the_target_for_another(h: Harness) -> None:
    """R1, R5: at most one open video draft; once discarded, opening makes a new one."""
    alice = sign_in(h, "code_alice")
    first = opened(h, alice)
    gone = post(h, sd.DISCARD, alice, {"target_id": TARGET, "id": first["id"]})
    assert gone.status_code == 200 and gone.json()["draft"]["state"] == "discarded"
    second = opened(h, alice)
    assert second["id"] != first["id"] and second["version"] == 1
    assert sd.board(h, alice).json()["video"] == {"draft": second["id"], "state": "ready"}


def test_two_opens_at_once_leave_one_open_draft(h: Harness) -> None:
    """R1: two drafts written in the same moment; the open one is the earlier, and the later
    reads it."""
    alice = sign_in(h, "code_alice")
    ctx = h.context
    first, made = studio.open_video(ctx, TARGET, "alice")
    assert made
    h.clock.advance(seconds=1)
    # a rival written beside it as if the two had raced past the check
    found = studio.head_explanation(ctx, TARGET)
    assert found is not None
    rival = studio.new_video_draft(ctx, TARGET, "bob", found)
    winner = studio.settle_open(ctx, TARGET, rival)
    assert winner["id"] == first["id"]
    lost = ctx.store.get_draft(TARGET, rival["id"])
    assert lost is not None and lost["state"] == "discarded"
    assert opened(h, alice, 200)["id"] == first["id"]


# --- AC2: a change to one part is one job ------------------------------------------------------


def test_a_change_to_a_part_is_one_video_job_carrying_no_question(
    h: Harness, tree: Path, head: str
) -> None:
    """AC2 (R2): the job's input names the head, the current manifest, the script and the part,
    and carries no question; while it runs the draft is rendering; its result is version 2,
    which differs from version 1 only in that part and the media."""
    alice = sign_in(h, "code_alice")
    v1 = opened(h, alice)
    r = revise(h, alice, v1["id"], part="p4", ask=ASK)
    assert r.status_code == 202, r.text
    pending = r.json()["draft"]
    assert pending["state"] == "rendering"
    assert pending["pending"] == {
        "kind": "video",
        "part": "p4",
        "since": NOW,
        "ask": ASK,
        "run": None,
    }
    [push] = h.githost.pushes
    assert push.repo == sd.STUDIO_REPO and push.branch.startswith("draft/")
    [job] = sd.jobs(h)
    assert job == {
        "schema": "studio-job/v1",
        "id": push.branch.removeprefix("draft/"),
        "kind": "video",
        "target": TARGET,
        "graph_commit": sd.HEAD_COMMIT,
        "budget": {"model": 4.0, "voice": 0.5},
        "question": None,
        "answered_here": [],
        "draft": None,
        "request": {"ask": ASK, "rows": None},
        "written": None,
        "video": {
            "explanation": head,
            "manifest": head_record(tree)["media"]["manifest"],
            "script": v1["script"],
            "part": "p4",
        },
    }
    refused(revise(h, alice, v1["id"], part="p2", ask=ASK), 409, "draft-busy")  # one at a time
    h.clock.advance(minutes=2)
    sd.finish(h, job, video_result(job))
    v2 = sd.draft_of(h, alice, v1["id"])
    assert (v2["state"], v2["version"], v2["pending"], v2["reason"]) == ("ready", 2, None, None)
    assert v2["versions"][1] == {
        "n": 2,
        "by": "drafter",
        "at": "2026-09-09T12:02:00Z",
        "kind": "video",
        "part": "p4",
        "ask": ASK,
        "what": "Slowed the narration of p4.",
        "rendered": True,
    }
    assert v2["media"] == NEW_MEDIA
    assert v2["changed"] == ["p4"]
    before, after = v1["script"], v2["script"]
    assert {k: v for k, v in before.items() if k != "parts"} == {
        k: v for k, v in after.items() if k != "parts"
    }
    assert before["parts"][:3] == after["parts"][:3]
    assert before["parts"][3] != after["parts"][3]
    assert sd.board(h, alice).json()["drafts_today"] == 1  # R4: a video job counts as a draft


def test_rows_changed_by_hand_go_to_the_job_for_their_part_only(h: Harness) -> None:
    alice = sign_in(h, "code_alice")
    draft_id = opened(h, alice)["id"]
    rows = [{"id": "p3r1", "narration": "Regroup, slowly.", "screen": "(a ∧ b) ∧ c"}]
    assert revise(h, alice, draft_id, part="p3", rows=rows).status_code == 202
    assert sd.jobs(h)[-1]["request"] == {"ask": None, "rows": rows}
    assert sd.jobs(h)[-1]["video"]["part"] == "p3"


@pytest.mark.parametrize(
    "body",
    [
        {"ask": ASK},  # no part
        {"part": "p9", "ask": ASK},  # no such part
        {"part": 4, "ask": ASK},
        {"part": "p4"},  # nothing asked
        {"part": "p4", "rows": [{"id": "p2r1", "narration": "Not this part.", "screen": "s"}]},
        {"part": "p4", "ask": "x" * 501},
    ],
)
def test_a_video_change_without_one_known_part_is_refused(h: Harness, body: dict[str, Any]) -> None:
    alice = sign_in(h, "code_alice")
    draft_id = opened(h, alice)["id"]
    refused(revise(h, alice, draft_id, **body), 400, "draft-invalid")
    assert sd.jobs(h) == []


def test_an_answer_draft_refuses_a_part_and_takes_no_video_words(
    h: Harness, tree: Path, head: str
) -> None:
    """``part`` is refused for an answer draft (400), and the answer's words route refuses a
    video draft (a video changes only by a job on one part, R2)."""
    alice, answer_id, _ = sd.ready(h, tree, head)
    before = len(sd.jobs(h))
    body = refused(revise(h, alice, answer_id, part="p2", ask=ASK), 400, "draft-invalid")
    assert body["details"] == {"field": "part"}
    assert len(sd.jobs(h)) == before
    video_id = opened(h, alice)["id"]
    words = {"target_id": TARGET, "id": video_id, "text": "Other words."}
    refused(post(h, sd.WORDS, alice, words), 400, "draft-invalid")


# --- AC3, the service's half: a result that touches another part is refused ---------------------


def other_part_changed(job: dict[str, Any]) -> dict[str, Any]:
    doc = video_result(job)
    doc["script"]["parts"][1]["says"] = "Something else."
    doc["record"]["parts"][1]["says"] = "Something else."
    return doc


def title_changed(job: dict[str, Any]) -> dict[str, Any]:
    doc = video_result(job)
    doc["script"]["title"] = doc["record"]["title"] = "Another title"
    return doc


def part_dropped(job: dict[str, Any]) -> dict[str, Any]:
    doc = video_result(job)
    doc["script"]["parts"].pop(0)
    doc["record"]["parts"].pop(0)
    return doc


def script_not_record(job: dict[str, Any]) -> dict[str, Any]:
    doc = video_result(job)
    doc["script"]["parts"][3]["rows"][0]["narration"] = "Not what was rendered."
    return doc


def with_answer(job: dict[str, Any]) -> dict[str, Any]:
    return video_result(job, scene="class S(Scene): pass\n")


def warning_elsewhere(job: dict[str, Any]) -> dict[str, Any]:
    report = {
        "warnings": [WARNING | {"row": "p2r1"}],
        "seconds": 70.0,
        "dollars": {"model": 0.2, "voice": 0.02},
    }
    return video_result(job, report=report)


def invalid_record(job: dict[str, Any]) -> dict[str, Any]:
    doc = video_result(job)
    doc["record"]["media"] = {"video": "nope"}
    return doc


@pytest.mark.parametrize(
    "make",
    [
        other_part_changed,
        title_changed,
        part_dropped,
        script_not_record,
        with_answer,
        warning_elsewhere,
        invalid_record,
    ],
)
def test_a_result_that_is_not_the_asked_part_alone_is_refused(h: Harness, make: Any) -> None:
    """AC3 (R3): the draft stays at version 1, ready, saying the change was not made."""
    alice = sign_in(h, "code_alice")
    v1 = opened(h, alice)
    assert revise(h, alice, v1["id"], part="p4", ask=ASK).status_code == 202
    job = sd.jobs(h)[-1]
    sd.finish(h, job, make(job))
    after = sd.draft_of(h, alice, v1["id"])
    assert (after["state"], after["version"], after["pending"]) == ("ready", 1, None)
    assert "not made" in after["reason"], after["reason"]
    assert after["script"] == v1["script"] and after["changed"] == []


def test_a_failed_video_job_leaves_the_version_it_had(h: Harness) -> None:
    alice = sign_in(h, "code_alice")
    v1 = opened(h, alice)
    assert revise(h, alice, v1["id"], part="p4", ask=ASK).status_code == 202
    job = sd.jobs(h)[-1]
    why = "The head's sources are not in the store."
    sd.finish(h, job, sd.unready(job, "failed", why, script=None))  # §5: a video result's keys
    after = sd.draft_of(h, alice, v1["id"])
    assert (after["state"], after["version"]) == ("ready", 1)
    assert "sources are not in the store" in after["reason"]


# --- R4: one day and one month for answers and the video ----------------------------------------


def test_video_jobs_share_the_day_s_cap_with_answer_drafts(
    store: Store, tree: Path, head: str, approval: tuple[str, str]
) -> None:
    with (found := harness(store, tree, approval, OPN_API_STUDIO_DRAFTS_PER_DAY="2")).client:
        h = found
        carol = sign_in(h, "code_carol")
        assert ask(h, carol).json()["drafting"] is True  # one answer job
        alice = sign_in(h, "code_alice")
        draft_id = opened(h, alice)["id"]
        assert revise(h, alice, draft_id, part="p4", ask=ASK).status_code == 202  # the second
        job = sd.jobs(h)[-1]
        sd.finish(h, job, video_result(job))
        assert sd.draft_of(h, alice, draft_id)["version"] == 2
        capped = refused(revise(h, alice, draft_id, part="p2", ask=ASK), 429, "drafts-capped")
        assert capped["details"] == {"cap": "day"}
        assert len(sd.jobs(h)) == 2


def test_video_jobs_share_the_month_s_ceiling(
    store: Store, tree: Path, head: str, approval: tuple[str, str]
) -> None:
    with (found := harness(store, tree, approval, OPN_API_STUDIO_MONTH_CEILING_USD="1")).client:
        h = found
        carol = sign_in(h, "code_carol")
        assert ask(h, carol).json()["drafting"] is True  # counts a dollar until collected
        alice = sign_in(h, "code_alice")
        draft_id = opened(h, alice)["id"]  # opening spends nothing
        capped = refused(revise(h, alice, draft_id, part="p4", ask=ASK), 429, "drafts-capped")
        assert capped["details"] == {"cap": "month"}
        assert len(sd.jobs(h)) == 1


# --- R5: restore, keep, carried warnings ---------------------------------------------------------


def test_a_version_is_restored_and_a_kept_warning_carries_its_reason(h: Harness) -> None:
    """R5: version 2 changes p4 with a warning; keeping it says why; version 3 changes p2 and
    keeps p4's warning and its reason (that part's render is reused); restoring version 1 makes
    version 4, the head again, with nothing changed and no warning."""
    alice = sign_in(h, "code_alice")
    v1 = opened(h, alice)
    draft_id = v1["id"]
    report = {"warnings": [WARNING], "seconds": 70.0, "dollars": {"model": 0.2, "voice": 0.0}}
    v2 = changed_at(h, alice, draft_id, "p4", report=report)
    assert v2["warnings"] == [{"part": "p4", **WARNING, "kept": None}]
    why = "Half a second over, and it reads well."
    keep = {"target_id": TARGET, "id": draft_id, "warning": 0, "why": why}
    kept = post(h, sd.KEEP, alice, keep)
    assert kept.status_code == 200, kept.text
    assert kept.json()["draft"]["warnings"] == [{"part": "p4", **WARNING, "kept": why}]
    h.context.studio_polls.clear()
    v3 = changed_at(h, alice, draft_id, "p2")
    assert v3["version"] == 3
    assert v3["warnings"] == [{"part": "p4", **WARNING, "kept": why}]
    assert v3["changed"] == ["p2", "p4"]
    restore = post(h, sd.RESTORE, alice, {"target_id": TARGET, "id": draft_id, "version": 1})
    assert restore.status_code == 200, restore.text
    v4 = restore.json()["draft"]
    assert v4["version"] == 4
    assert v4["versions"][-1] | {"at": None} == {
        "n": 4,
        "by": "alice",
        "at": None,
        "kind": "restore",
        "part": None,
        "ask": None,
        "what": "Restored version 1.",
        "rendered": True,
    }
    assert (v4["script"], v4["media"], v4["changed"], v4["warnings"]) == (
        v1["script"],
        v1["media"],
        [],
        [],
    )


# --- AC7: publishing a version with its signature ------------------------------------------------


def ready_v2(h: Harness, **result: Any) -> tuple[str, str, dict[str, Any]]:
    alice = sign_in(h, "code_alice")
    draft_id = opened(h, alice)["id"]
    return alice, draft_id, changed_at(h, alice, draft_id, "p4", **result)


def publish_video(h: Harness, cookie: str, draft_id: str, **more: Any) -> Any:
    return post(h, sd.PUBLISH, cookie, {"target_id": TARGET, "id": draft_id} | more)


def pushed_pair(h: Harness) -> tuple[str, str, str, str]:
    """(record path, record text, signature path, signature text) of the one graph push."""
    [push] = sp.graph_pushes(h)
    assert push.branch.startswith("append/")
    assert len(push.files) == 2, sorted(push.files)
    [(rec_path, rec_text)] = [(p, c) for p, c in push.files.items() if "/signed/" not in p]
    [(sig_path, sig_text)] = [(p, c) for p, c in push.files.items() if "/signed/" in p]
    return rec_path, rec_text, sig_path, sig_text


def test_publishing_files_the_new_version_and_its_signature_in_one_pull_request(
    h: Harness, tree: Path, head: str, approval: tuple[str, str]
) -> None:
    """AC7 (R8): one pull request: the record (superseding the head, authored by the steward,
    dated today, the version's script and media) and the steward's signature on it, made with
    the approval key. The draft is published; a second publish is refused."""
    alice, draft_id, v2 = ready_v2(h)
    r = publish_video(h, alice, draft_id)
    assert r.status_code == 201, r.text
    assert r.headers["cache-control"] == "no-store"
    out = r.json()
    assert set(out) == {"draft", "pr_number", "pr_url", "hash"}
    rec_path, rec_text, sig_path, sig_text = pushed_pair(h)
    digest = hashlib.sha256(rec_text.encode("utf-8")).hexdigest()
    assert out["hash"] == digest and out["pr_number"] == 1 and len(h.githost.pulls) == 1
    assert rec_path == f"{CHAIN}/{digest}.yaml"
    assert sig_path == f"{CHAIN}/signed/{digest}-1.yaml"
    filed = explanations.document(rec_text.encode("utf-8"))  # validates against its schema
    merged = head_record(tree)
    assert filed == {
        "schema": "explanation/v1",
        "target": TARGET,
        "supersedes": head,
        "author": "alice",
        "drafted_with": "a model through opn-studio",
        "date": TODAY,
        "licence": "CC-BY-4.0",
        "read_at": sd.HEAD_COMMIT,
        **v2["script"],
        "media": NEW_MEDIA,
    }
    assert list(filed) == list(merged)  # in the schema's order
    signature = yaml.safe_load(sig_text)
    assert {k: v for k, v in signature.items() if k != "signature"} == {
        "schema": "explanation-signature/v1",
        "target": TARGET,
        "explanation": digest,
        "video": NEW_MEDIA["video"],
        "manifest": NEW_MEDIA["manifest"],
        "affirmation": explanations.AFFIRMATION,
        "signer": "alice",
        "date": TODAY,
        "via": "approval-key",
        "key": " ".join(approval[1].split()[:2]),
    }
    assert signed.verifies(signature, SIGNER)
    after = out["draft"]
    assert after["state"] == "published"
    assert after["published"] == {
        "hash": digest,
        "pr_number": 1,
        "pr_url": out["pr_url"],
        "by": "alice",
        "at": NOW,
    }
    assert after == sd.draft_of(h, alice, draft_id)
    assert sd.board(h, alice).json()["video"] == {"draft": draft_id, "state": "published"}
    again = refused(publish_video(h, alice, draft_id), 409, "draft-not-ready")
    assert "published" in again["message"]
    assert len(sp.graph_pushes(h)) == 1
    assert h.store.list_questions(TARGET, 10) == []  # R13: nothing of it touches a question


def lay(tree: Path, files: list[tuple[str, str]]) -> list[Change]:
    for path, text in files:
        (tree / path).parent.mkdir(parents=True, exist_ok=True)
        (tree / path).write_text(text, encoding="utf-8")
    return [Change("A", path) for path, _ in files]


@pytest.mark.parametrize("code", ["code_alice", "code_owner"])
def test_what_lands_is_one_append_the_gate_classifies(
    store: Store, tree: Path, head: str, approval: tuple[str, str], code: str
) -> None:
    """AC7: the two pushed files, laid over the graph, classify as one append whichever comes
    first, by a steward or by a curator."""
    with (found := harness(store, tree, approval)).client:
        who = sign_in(found, code)
        draft_id = opened(found, who)["id"]
        changed_at(found, who, draft_id, "p4")
        assert publish_video(found, who, draft_id).status_code == 201
        rec_path, rec_text, sig_path, sig_text = pushed_pair(found)
        changes = lay(tree, [(rec_path, rec_text), (sig_path, sig_text)])
        for order in (changes, changes[::-1]):
            classification = modes.classify(
                order, author=SERVICE, curators=modes.load_curators(tree), graph_root=tree
            )
            assert classification.ok and classification.mode == "append", classification.as_dict()
            assert sorted(loc.role for loc in classification.located) == [
                "explanation",
                "explanation-signature",
            ]


@pytest.mark.parametrize("code", ["code_alice", "code_owner"])
def test_what_lands_passes_the_gate_s_check(
    store: Store, tree: Path, head: str, approval: tuple[str, str], code: str
) -> None:
    """AC7: and the gate's own check admits the pair, whichever comes first (D-3 v3.58, R9)."""
    with (found := harness(store, tree, approval)).client:
        who = sign_in(found, code)
        draft_id = opened(found, who)["id"]
        changed_at(found, who, draft_id, "p4")
        assert publish_video(found, who, draft_id).status_code == 201
        rec_path, rec_text, sig_path, sig_text = pushed_pair(found)
        changes = lay(tree, [(rec_path, rec_text), (sig_path, sig_text)])
        for order in (changes, changes[::-1]):
            classification = modes.classify(
                order, author=SERVICE, curators=modes.load_curators(tree), graph_root=tree
            )
            assert [d.code for d in modes.check(tree, classification, signer=SIGNER)] == []


def test_a_moved_head_is_refused_and_nothing_is_filed(h: Harness, tree: Path, head: str) -> None:
    """AC7 (R8): another version merged since the draft was opened: 409 ``head-moved``."""
    alice, draft_id, _ = ready_v2(h)
    put_explanation(tree, head_record(tree) | {"supersedes": head, "title": "A newer video"})
    publish(h, tree)
    frontier.expire(h.context)
    body = refused(publish_video(h, alice, draft_id), 409, "head-moved")
    assert body["details"]["opened_from"] == head and body["details"]["head"] != head
    assert sp.graph_pushes(h) == [] and h.githost.pulls == []
    assert sd.draft_of(h, alice, draft_id)["state"] == "ready"


def test_a_pending_job_or_an_unresolved_warning_stops_publishing(h: Harness) -> None:
    """R8 (F40-R18): 409 ``draft-not-ready`` while a job runs, and while a warning is neither
    gone nor kept; once kept, it publishes."""
    report = {"warnings": [WARNING], "seconds": 70.0, "dollars": {"model": 0.2, "voice": 0.0}}
    alice, draft_id, _ = ready_v2(h, report=report)
    said = refused(publish_video(h, alice, draft_id), 409, "draft-not-ready")
    assert "warning" in said["message"]
    keep = {"target_id": TARGET, "id": draft_id, "warning": 0, "why": "It reads well."}
    assert post(h, sd.KEEP, alice, keep).status_code == 200
    assert revise(h, alice, draft_id, part="p2", ask=ASK).status_code == 202
    refused(publish_video(h, alice, draft_id), 409, "draft-not-ready")
    assert sp.graph_pushes(h) == [] and h.githost.pulls == []
    job = sd.jobs(h)[-1]
    sd.finish(h, job, video_result(job))
    assert sd.draft_of(h, alice, draft_id)["version"] == 3
    assert publish_video(h, alice, draft_id).status_code == 201


def test_an_unchanged_video_is_not_published(h: Harness) -> None:
    """Version 1 is the head itself: there is nothing to publish (409 ``draft-not-ready``)."""
    alice = sign_in(h, "code_alice")
    draft_id = opened(h, alice)["id"]
    refused(publish_video(h, alice, draft_id), 409, "draft-not-ready")
    assert sp.graph_pushes(h) == []


def test_a_refusal_of_post_explanations_is_its_own_code(h: Harness, tree: Path) -> None:
    """R8: what ``POST /explanations`` refuses, with its code (here a root no longer proved)."""
    alice, draft_id, _ = ready_v2(h)
    publish(h, tree, root_status="ready")
    refused(publish_video(h, alice, draft_id), 409, "explanation-root-unproved")
    assert sp.graph_pushes(h) == [] and h.githost.pulls == []


def test_also_is_not_for_a_video_draft(h: Harness) -> None:
    alice, draft_id, _ = ready_v2(h)
    refused(publish_video(h, alice, draft_id, also=["q-1"]), 400, "draft-invalid")
    assert sp.graph_pushes(h) == []


def test_without_the_approval_key_nothing_is_filed(store: Store, tree: Path, head: str) -> None:
    with (found := sd.studio_harness(store, tree)).client:
        alice, draft_id, _ = ready_v2(found)
        refused(publish_video(found, alice, draft_id), 503, "approval-key-missing")
        assert sp.graph_pushes(found) == []


def test_a_stranger_reads_nothing_of_a_video_draft(h: Harness) -> None:
    alice = sign_in(h, "code_alice")
    draft_id = opened(h, alice)["id"]
    carol = sign_in(h, "code_carol")
    r = h.client.get(
        sd.DRAFT, params={"target_id": TARGET, "id": draft_id}, headers=web_headers(carol)
    )
    refused(r, 403, "not-a-steward")
    assert draft_id not in r.text


def test_the_new_codes_are_in_the_catalog_as_the_service_s() -> None:
    from opn_gate import codes  # noqa: PLC0415

    for code in ("head-moved", "no-explanation"):
        assert codes.CATALOG[code].source == "api", code
