"""Finding 5 (2026-09-13, the live MCP contribution): a write route accepts and ignores a key it
does not define.

The tester sent ``artifact_type: partial`` to ``POST /precheck``; the job ran to the same digest
and the same verdict, 2.5 minutes for nothing (job ``01M2DR4M70JSXZT8FJTAEA4HRH``). Every write
handler reads its fields with ``fields.get`` (``identity.body_fields``) and never looks at what
else the body carries, so a misspelled or misplaced key is silent. The MCP adapter's input
schemas say ``additionalProperties: false``; the plain path should say the same.

Asserted here (plan Phase 0, F05-T8): a top-level key outside the route's allowlist is a 400
``unknown-field`` whose message names the key — on ``POST /precheck`` with the tester's exact
key, and on every POST route that takes a JSON body. A known-field body is unchanged, which the
one un-marked test proves today. Held as strict xfails until F05-T8 landed (2026-09-14), when
the marks came off.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import pytest
import samples
from api_fakes import (
    AUTOMATION,
    PROOF_PREFIX,
    TUTORIAL_NODE,
    TUTORIAL_PROOF,
    Harness,
    PrecheckKey,
    make_precheck_key,
)
from mcp_client import NODE, NODE_DIR, TARGET

from opn_api import identity
from opn_api.routes import ROUTES

BUNDLE = {f"{PROOF_PREFIX}{TUTORIAL_NODE}/Proof.lean": TUTORIAL_PROOF}
TUTORIAL_DIR = f"targets/{TARGET}/nodes/{TUTORIAL_NODE}/"
STATEMENT = "theorem OpnProp.and_weaken : ∀ p q : Prop, p ∧ q → p ∨ q := by\n  sorry\n"  # noqa: RUF001
WITNESS = "theorem witness : ∃ p q : Prop, p ∧ q := ⟨True, True, trivial, trivial⟩\n"
EXHIBIT = "import Nodes.«tutorial-and-swap».Context\n\nexample : True := trivial\n"
HOLE = "and-reassoc--h1"
#: A key no write route defines. (The tester's own, ``artifact_type``, became an optional field
#: of ``POST /precheck`` too on 2026-09-14, so it is no longer stray anywhere.)
STRAY = "stray_key"
FINDING_5 = "finding 5 (F05-R1, F06-R1, F09-R2): {}; fix: F05-T8 (Mike, 2026-09-13)"

#: (body, headers) for a request the route accepts today: the refusal under test is then about
#: the stray key and nothing else.
Prepared = tuple[dict[str, Any], dict[str, str]]
Prepare = Callable[[Harness, PrecheckKey], Prepared]


@pytest.fixture(scope="module")
def key(tmp_path_factory: pytest.TempPathFactory) -> PrecheckKey:
    return make_precheck_key(tmp_path_factory.mktemp("precheck-key"))


def postmortem() -> dict[str, Any]:
    doc = samples.postmortem()
    del doc["schema"], doc["node"]
    return doc


def add_hole(h: Harness) -> None:
    """A hole blocked ``witness-missing`` in graph.json, as ``test_proposals.py`` seeds one."""
    path = f"targets/{TARGET}/graph.json"
    doc = json.loads(h.githost.files[path])
    doc["nodes"].append(
        {
            "node_id": HOLE,
            "status": "blocked",
            "cause": "witness-missing",
            "deps": [],
            "origin": "compiler-derived",
            "statement_hash": "1" * 64,
            "relation": None,
            "tutorial": False,
            "trust_base": None,
            "proof_commit": None,
        }
    )
    h.githost.files[path] = json.dumps(doc).encode()
    h.context.files.pop(path, None)


def claims(h: Harness, key: PrecheckKey) -> Prepared:
    return {"node_id": NODE}, h.auth(h.token_for("code_alice", "alice"))


def precheck(h: Harness, key: PrecheckKey) -> Prepared:
    return {"node_id": TUTORIAL_NODE, "bundle": BUNDLE}, {}  # F06-R2: anonymous on the tutorial


def submissions(h: Harness, key: PrecheckKey) -> Prepared:
    token = h.token_for("code_alice", "alice")
    job = h.tutorial_job(key, token=token)
    body = {
        "node_id": TUTORIAL_NODE,
        "artifact_type": "proof",
        "bundle": BUNDLE,
        "precheck_job_id": job["id"],
        "automation": AUTOMATION,
    }
    return body, h.auth(token)


def postmortems(h: Harness, key: PrecheckKey) -> Prepared:
    body = {"node_id": TUTORIAL_NODE, "yaml": postmortem()}
    return body, h.auth(h.token_for("code_alice", "alice"))


def annexes(h: Harness, key: PrecheckKey) -> Prepared:
    body = {"node_id": TUTORIAL_NODE, "text": "an informal argument", "licence": "Apache-2.0"}
    return body, h.auth(h.token_for("code_alice", "alice"))


def approach_records(h: Harness, key: PrecheckKey) -> Prepared:
    body = {"target_id": TARGET, "record": {"route": "normalise", "outcome": "exhausted"}}
    return body, h.auth(h.token_for("code_alice", "alice"))


def defect_claims(h: Harness, key: PrecheckKey) -> Prepared:
    h.githost.files[TUTORIAL_DIR + "Statement.lean"] = b"theorem x : True := trivial\n"
    h.context.files.clear()
    body = {"stmt_ref": TUTORIAL_NODE, "class": "junk-value", "line": 1, "exhibit": EXHIBIT}
    return body, h.auth(h.token_for("code_alice", "alice"))


def revision_requests(h: Harness, key: PrecheckKey) -> Prepared:
    body = {"node_id": TUTORIAL_NODE, "defect_class": "vacuity", "evidence": {"text": "both"}}
    return body, h.auth(h.token_for("code_alice", "alice"))


def glosses_(h: Harness, key: PrecheckKey) -> Prepared:
    """F20-T6: a gloss of the tutorial node's statement, the file on the host."""
    h.githost.files[TUTORIAL_DIR + "Statement.lean"] = b"theorem x : True := trivial\n"
    h.context.files.clear()
    body = {
        "subject": {"kind": "statement", "node_id": TUTORIAL_NODE},
        "text": "Truth holds.",
        "licence": "CC-BY-4.0",
    }
    return body, h.auth(h.token_for("code_alice", "alice"))


def gloss_withdrawals(h: Harness, key: PrecheckKey) -> Prepared:
    """F20-T6: a withdrawal of one gloss version; the stray key is refused before any read."""
    body = {"record": f"{TUTORIAL_DIR}gloss/{'a' * 64}.md", "reason": "It misreads the goal."}
    return body, h.auth(h.token_for("code_alice", "alice"))


def speculative(h: Harness, key: PrecheckKey) -> Prepared:
    h.githost.files[NODE_DIR + "Statement.lean"] = (
        b"theorem OpnProp.and_reassoc : True := by\n  sorry\n"
    )
    h.context.files.clear()
    body = {"target_id": TARGET, "statement": STATEMENT, "witness": WITNESS, "deps": [NODE]}
    return body, h.auth(h.token_for("code_alice", "alice"))


def variant(h: Harness, key: PrecheckKey) -> Prepared:
    body = {"target_id": TARGET, "statement": STATEMENT, "witness": WITNESS, "relation": "related"}
    return body, h.auth(h.token_for("code_alice", "alice"))


def witness(h: Harness, key: PrecheckKey) -> Prepared:
    add_hole(h)
    return {"node_id": HOLE, "witness": WITNESS}, h.auth(h.token_for("code_alice", "alice"))


def tokens(h: Harness, key: PrecheckKey) -> Prepared:
    """The GitHub proof, two steps in (``Harness.token_for``'s first half)."""
    start = h.client.get("/auth/github/start", follow_redirects=False)
    state = start.headers["location"].split("state=")[1].split("&")[0]
    cb = h.client.get(
        "/auth/github/callback",
        params={"code": "code_alice", "state": state},
        headers={"Accept": "application/json"},
    )
    assert cb.status_code == 200, cb.text
    body = {
        "proof": cb.json()["proof"],
        "pseudonym": "alice",
        "dco": {"version": identity.DCO_VERSION, "accepted": True},
    }
    return body, {}


def renew(h: Harness, key: PrecheckKey) -> Prepared:
    """F05-T27: ``POST /tokens/renew`` reads no field at all, so any key is a stray one."""
    return {}, h.auth(h.token_for("code_alice", "alice"))


def dco_accept(h: Harness, key: PrecheckKey) -> Prepared:
    """F25-R16 (Q24): ``POST /dco/accept`` reads the ``dco`` object and nothing else."""
    body = {"dco": {"version": identity.DCO_VERSION, "accepted": True}}
    return body, h.auth(h.token_for("code_alice", "alice"))


def check(h: Harness, key: PrecheckKey) -> Prepared:
    """F13-T3: anonymous; body_fields refuses before any graph read, so no pin need be seeded."""
    return {"target_id": TARGET, "content": "theorem x : True := trivial\n"}, {}


def web_accept(h: Harness, key: PrecheckKey) -> Prepared:
    """F23-T3: the first web sign-in's DCO tick; refused before the proof is read."""
    body = {
        "proof": "x",
        "return": "/",
        "dco": {"version": identity.DCO_VERSION, "accepted": True},
    }
    return body, {}


def session_end(h: Harness, key: PrecheckKey) -> Prepared:
    """F23-T4: signing out reads no field at all, so any key is a stray one."""
    return {}, {}


def stewards(h: Harness, key: PrecheckKey) -> Prepared:
    """F23-T5: the steward form, refused before the approval key or the graph is read."""
    body = {"target": TARGET, "action": "commit", "name": "A", "link": None, "accept": True}
    return body, h.auth(h.token_for("code_alice", "alice"))


def approvals(h: Harness, key: PrecheckKey) -> Prepared:
    """F23-T6: an approval, refused before the approval key or the graph is read."""
    body = {"target": TARGET, "node": NODE, "kind": "gloss", "version": "0" * 64, "sections": None}
    return body, h.auth(h.token_for("code_alice", "alice"))


def literature(h: Harness, key: PrecheckKey) -> Prepared:
    """F05-T29: a literature proposal, refused before the graph is read."""
    body = {
        "node_id": TUTORIAL_NODE,
        "status": "known",
        "references": [{"title": "A paper", "url": None, "note": None}],
        "summary": "Proved in 1996.",
    }
    return body, h.auth(h.token_for("code_alice", "alice"))


def literature_confirm(h: Harness, key: PrecheckKey) -> Prepared:
    """F23-T12: a confirmation, refused before the approval key or the graph is read."""
    body = {
        "node_id": TUTORIAL_NODE,
        "record": None,
        "status": "known",
        "references": [{"title": "A paper", "url": None, "note": None}],
        "summary": "Proved in 1996.",
    }
    return body, h.auth(h.token_for("code_alice", "alice"))


def shelvings_(h: Harness, key: PrecheckKey) -> Prepared:
    """F31-T7: a shelving, refused before the approval key or the graph is read."""
    body = {
        "node_id": TUTORIAL_NODE,
        "action": "shelved",
        "scope": "node",
        "route": None,
        "cause": "Does not serve the root.",
    }
    return body, h.auth(h.token_for("code_alice", "alice"))


def motions(h: Harness, key: PrecheckKey) -> Prepared:
    """F24-T5: a motion, refused before the approval key or the graph is read."""
    body = {"target": TARGET, "kind": "invite", "subject": {"login": "carol"}}
    return body, h.auth(h.token_for("code_alice", "alice"))


def votes(h: Harness, key: PrecheckKey) -> Prepared:
    """F24-T5: a vote, refused before the approval key or the graph is read."""
    body = {"target": TARGET, "motion": 1, "vote": "yes"}
    return body, h.auth(h.token_for("code_alice", "alice"))


def writeups(h: Harness, key: PrecheckKey) -> Prepared:
    """F24-T5: a write-up act, refused before the approval key or the graph is read."""
    body = {"target": TARGET, "action": "author-sign", "writeup": 1}
    return body, h.auth(h.token_for("code_alice", "alice"))


def me_name(h: Harness, key: PrecheckKey) -> Prepared:
    """F25-T4: a display name, refused before the approval key is read."""
    return {"name": "A", "link": None}, h.auth(h.token_for("code_alice", "alice"))


def registrations(h: Harness, key: PrecheckKey) -> Prepared:
    """F25-T4: a registration record, refused before the graph is read."""
    body = {
        "target_id": TARGET,
        "registry": "palomar",
        "wrapper": {"repository": "o/r", "commit": "a" * 40},
        "graph_commit": "b" * 40,
        "proof": {"node": TUTORIAL_NODE, "attestation": "000001"},
        "status": "submitted",
    }
    return body, h.auth(h.token_for("code_alice", "alice"))


def reviews_open(h: Harness, key: PrecheckKey) -> Prepared:
    """F26-T10: a review's opening, refused before any role or the graph is read."""
    body = {"target_id": TARGET, "words": "In words.", "cases": [], "concepts": []}
    return body, h.auth(h.token_for("code_alice", "alice"))


def review_candidates(h: Harness, key: PrecheckKey) -> Prepared:
    """F26-T10: a candidate, refused before the review is read."""
    return {"lean": "l", "read_others": False}, h.auth(h.token_for("code_alice", "alice"))


def review_answers(h: Harness, key: PrecheckKey) -> Prepared:
    """F26-T10: an answer, refused before the approval key or the review is read."""
    body = {"question": "q-1", "answer": "No.", "cites": None}
    return body, h.auth(h.token_for("code_alice", "alice"))


def review_signatures(h: Harness, key: PrecheckKey) -> Prepared:
    """F26-T10: a signature, refused before the approval key or the review is read."""
    body = {"role": "intent", "decision": "accept", "cluster": "c-00000000"}
    return body, h.auth(h.token_for("code_alice", "alice"))


def groupings_(h: Harness, key: PrecheckKey) -> Prepared:
    """F35-T8: a grouping, refused before the graph is read."""
    body = {"target_id": TARGET, "title": "A reading", "groups": [], "comparisons": []}
    return body, h.auth(h.token_for("code_alice", "alice"))


def grouping_signatures(h: Harness, key: PrecheckKey) -> Prepared:
    """F35-T8: a grouping signature, refused before the approval key or the graph is read."""
    body = {"target_id": TARGET, "grouping": "a" * 64}
    return body, h.auth(h.token_for("code_alice", "alice"))


def explanations_(h: Harness, key: PrecheckKey) -> Prepared:
    """F38-T3: an explanation, refused before the record or the graph is read."""
    return {"target_id": TARGET, "record": {}}, h.auth(h.token_for("code_alice", "alice"))


def explanation_answers(h: Harness, key: PrecheckKey) -> Prepared:
    """F39-T2: an answer, refused before the record or the graph is read."""
    return {"target_id": TARGET, "record": {}}, h.auth(h.token_for("code_alice", "alice"))


def question_write(body: dict[str, Any]) -> Prepare:
    """F39-T3: a write on a viewer's question. The body is read before the web session, as
    signing out reads its own, so a stray key is refused whoever sends it."""

    def prepare(h: Harness, key: PrecheckKey) -> Prepared:
        return body, {}

    return prepare


#: Every POST route of ``routes.ROUTES`` that reads a JSON body (``DELETE /claims/<id>`` has none);
#: ``/tokens/renew`` reads an empty one, refusing any key (F05-T27).
WRITE_ROUTES: dict[str, Prepare] = {
    "/tokens": tokens,
    "/tokens/renew": renew,
    "/dco/accept": dco_accept,
    "/claims": claims,
    "/precheck": precheck,
    "/submissions": submissions,
    "/postmortems": postmortems,
    "/annexes": annexes,
    "/approach-records": approach_records,
    "/defect-claims": defect_claims,
    "/revision-requests": revision_requests,
    "/proposals/speculative": speculative,
    "/proposals/variant": variant,
    "/proposals/witness": witness,
    "/check": check,
    "/glosses": glosses_,
    "/glosses/withdrawals": gloss_withdrawals,
    "/auth/web/accept": web_accept,  # F23-T3
    "/session/end": session_end,  # F23-T4
    "/stewards": stewards,  # F23-T5
    "/approvals": approvals,  # F23-T6
    "/literature": literature,  # F05-T29
    "/literature/confirm": literature_confirm,  # F23-T12
    "/shelvings": shelvings_,  # F31-T7
    "/groupings": groupings_,  # F35-T8
    "/groupings/signatures": grouping_signatures,  # F35-T8
    "/motions": motions,  # F24-T5
    "/votes": votes,  # F24-T5
    "/writeups": writeups,  # F24-T5
    "/me/name": me_name,  # F25-T4
    "/registrations": registrations,  # F25-T4
    "/reviews": reviews_open,  # F26-T10
    "/reviews/{target_id}/candidates": review_candidates,  # F26-T10
    "/reviews/{target_id}/answers": review_answers,  # F26-T10
    "/reviews/{target_id}/signatures": review_signatures,  # F26-T10
    "/explanations": explanations_,  # F38-T3
    "/explanations/answers": explanation_answers,  # F39-T2
    # F39-T3: the five writes on viewers' questions
    "/explanations/questions": question_write(
        {"target_id": TARGET, "row": "p1r1", "t": 1.5, "text": "Why does this step hold?"}
    ),
    "/explanations/questions/same": question_write({"target_id": TARGET, "id": "q-0-x"}),
    "/explanations/questions/hide": question_write({"target_id": TARGET, "id": "q-0-x"}),
    "/explanations/questions/answered": question_write(
        {"target_id": TARGET, "ids": ["q-0-x"], "answer": "a" * 64}
    ),
    "/explanations/questions/verdict": question_write(
        {"target_id": TARGET, "answer": "a" * 64, "helped": True}
    ),
    # F40: the Studio's seven writes, each read before the web session as the question writes are
    "/studio/drafts": question_write({"target_id": TARGET, "question": "q-0-x"}),
    "/studio/drafts/words": question_write({"target_id": TARGET, "id": "d-0-x", "text": "Words."}),
    "/studio/drafts/revise": question_write({"target_id": TARGET, "id": "d-0-x", "ask": "Slower."}),
    "/studio/drafts/keep": question_write(
        {"target_id": TARGET, "id": "d-0-x", "warning": 0, "why": "It reads well."}
    ),
    "/studio/drafts/restore": question_write({"target_id": TARGET, "id": "d-0-x", "version": 1}),
    "/studio/drafts/discard": question_write({"target_id": TARGET, "id": "d-0-x"}),
    "/studio/drafts/publish": question_write({"target_id": TARGET, "id": "d-0-x"}),
    # F41: opening the main video as a draft, read before the web session as F40's writes
    "/studio/video": question_write({"target_id": TARGET}),
}


def test_the_table_covers_every_body_taking_write_route() -> None:
    """Setup guard: a route added to ``routes.ROUTES`` without a row here is a test failure,
    not a silently untested route."""
    with_body = {r.path for r in ROUTES if r.method in ("POST", "PUT")}
    assert with_body == set(WRITE_ROUTES)


def test_precheck_refuses_the_testers_stray_key(harness: Harness) -> None:
    """The tutorial precheck plus a key it does not define. A 400 naming the key, and no job is
    created or dispatched. (The tester's key, ``artifact_type``, is a precheck field since
    2026-09-14: ``test_finding_bench_partial_path``.)"""
    r = harness.client.post(
        "/precheck", json={"node_id": TUTORIAL_NODE, "bundle": BUNDLE, STRAY: "partial"}
    )
    assert r.status_code == 400, f"the stray key was accepted: {r.status_code} {r.text}"
    assert r.json()["error"] == "unknown-field", r.text
    assert STRAY in r.json()["message"], r.text
    assert harness.githost.dispatches == []


@pytest.mark.parametrize("route", sorted(WRITE_ROUTES))
def test_every_write_route_refuses_one_unknown_key(
    harness: Harness, key: PrecheckKey, route: str
) -> None:
    """One stray top-level key on an otherwise acceptable body: 400 ``unknown-field`` naming
    it, and nothing pushed, claimed or minted."""
    body, headers = WRITE_ROUTES[route](harness, key)
    pushes, claims_before = len(harness.githost.pushes), len(harness.store.list_claims())
    path = route.format(target_id=TARGET)  # F26-T10: the review routes carry the target
    r = harness.client.post(path, json={**body, STRAY: "stray"}, headers=headers)
    assert r.status_code == 400, f"{route} accepted the stray key: {r.status_code} {r.text}"
    assert r.json()["error"] == "unknown-field", r.text
    assert STRAY in r.json()["message"], r.text
    assert len(harness.githost.pushes) == pushes
    assert len(harness.store.list_claims()) == claims_before


def test_a_known_field_body_still_works(harness: Harness, key: PrecheckKey) -> None:
    """The allowlist must not break the happy path: the same body without the stray key is
    accepted today, and the refusal above is about the key alone."""
    body, headers = claims(harness, key)
    r = harness.client.post("/claims", json=body, headers=headers)
    assert r.status_code == 201, r.text
    assert r.json()["node_id"] == NODE


# --- edges (F05-T8, 2026-09-14) -------------------------------------------------------------------


def test_the_refusal_names_every_stray_key_and_lists_the_accepted_ones(
    harness: Harness, key: PrecheckKey
) -> None:
    """Two stray keys are both named, sorted, and the message lists what the route accepts, so
    a caller fixes the request in one round; ``details`` carries the same two lists as data."""
    body, headers = claims(harness, key)
    r = harness.client.post("/claims", json={**body, "zeta": 1, STRAY: "stray"}, headers=headers)
    assert r.status_code == 400, r.text
    doc = r.json()
    assert doc["error"] == "unknown-field", doc
    assert f"{STRAY}, zeta" in doc["message"], doc["message"]
    assert "node_id, target_id, ttl_hours" in doc["message"], doc["message"]
    assert doc["details"] == {
        "unknown": [STRAY, "zeta"],
        "accepted": ["node_id", "target_id", "ttl_hours"],
    }


def test_only_top_level_keys_are_refused(harness: Harness, key: PrecheckKey) -> None:
    """The allowlist is the route's own field names. A key *inside* a field's object is that
    field's business (``tooling`` keeps three names and ignores the rest, a record is validated
    by its schema), so a stray key nested in ``tooling`` still opens the pull request."""
    body, headers = submissions(harness, key)
    nested = {**body, "tooling": {"model": "m", STRAY: "stray"}}
    r = harness.client.post("/submissions", json=nested, headers=headers)
    assert r.status_code == 201, r.text


def test_an_empty_body_is_not_an_unknown_field(harness: Harness) -> None:
    """No keys, no stray key: an empty body is refused for the field it lacks, as before."""
    token = harness.token_for("code_alice", "alice")
    for raw in (b"", b"{}"):
        r = harness.client.post(
            "/claims",
            content=raw,
            headers={**harness.auth(token), "Content-Type": "application/json"},
        )
        assert r.status_code == 400, r.text
        assert r.json()["error"] == "node-id-invalid", r.text


def test_a_form_body_with_an_unknown_field_is_refused(harness: Harness, key: PrecheckKey) -> None:
    """The browser path (``POST /tokens`` as a urlencoded form) gets the same rule, applied to
    the top-level names after ``proof.id`` and ``dco.accepted`` are nested: the form's own
    fields pass, and one more field is refused by name."""
    body, _ = tokens(harness, key)
    form = {
        "proof.kind": body["proof"]["kind"],
        "proof.id": body["proof"]["id"],
        "dco.version": body["dco"]["version"],
        "dco.accepted": "true",
        "pseudonym": "alice",
    }
    r = harness.client.post("/tokens", data={**form, STRAY: "stray"})
    assert r.status_code == 400, r.text
    assert r.json()["error"] == "unknown-field", r.text
    assert STRAY in r.json()["message"], r.text
    ok = harness.client.post("/tokens", data=form, headers={"Accept": "application/json"})
    assert ok.status_code == 201, ok.text  # the proof survived the refusal: nothing was spent
