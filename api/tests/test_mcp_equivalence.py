"""F09-T4 / AC3, AC4: every tool equals its plain path — the file or the endpoint response for
the same request, modulo the R6 demarcation; every write reaches exactly one endpoint."""

from __future__ import annotations

import functools
import hashlib
import json
import logging
import re
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import samples
import yaml
from api_fakes import (
    AUTOMATION,
    PROOF_PREFIX,
    TUTORIAL_NODE,
    TUTORIAL_PROOF,
    Harness,
    PrecheckKey,
    make_harness,
    make_precheck_key,
)
from mcp_client import NODE, NODE_DIR, TARGET, McpClient, materialize, plain, seed_node, unwrap
from test_finding_mcp_bootstrap import HOLE, add_hole
from test_literature_route import seed_stewards

from opn_api import identity
from opn_api.mcp import demarcate
from opn_api.mcp.server import TOOLS
from opn_gate import context, schemas, steward

ULID_RE = re.compile(r"[0-9A-Z]{26}")
STATEMENT = "theorem OpnProp.and_weaken : ∀ p q : Prop, p ∧ q → p ∨ q := by\n  sorry\n"  # noqa: RUF001
WITNESS = "theorem witness : ∃ p q : Prop, p ∧ q := ⟨True, True, trivial, trivial⟩\n"
EXHIBIT = "import Nodes.«tutorial-and-swap».Context\n\nexample : True := trivial\n"
TUTORIAL_DIR = f"targets/{TARGET}/nodes/{TUTORIAL_NODE}/"


@pytest.fixture(scope="module")
def key(tmp_path_factory: pytest.TempPathFactory) -> PrecheckKey:
    return make_precheck_key(tmp_path_factory.mktemp("precheck-key"))


def seed_graph(harness: Harness) -> None:
    """Every file the read tools look at, beside the fixture products."""
    seed_node(harness)
    files = harness.githost.files
    files[f"targets/{TARGET}/approaches/20260910T120000Z-alice.yaml"] = (
        b"schema: approach-record/v1\ntarget: propositional\ncontributor: alice\n"
        b"route: try the obvious thing\noutcome: exhausted\npinned_mathlib_sha: null\n"
        b"model_and_tooling: null\ndate: '2026-09-10T12:00:00Z'\n"
    )
    files[f"targets/{TARGET}/defs/Helper.lean"] = b"def helper : Nat := 1\n"
    files[f"targets/{TARGET}/defs/Helper.cert.yaml"] = b"schema: fidelity/v1\nkind: mechanical\n"
    files[f"targets/{TARGET}/gate-spec.json"] = schemas.canonical_json(
        samples.gate_spec(lean_toolchain="leanprover/lean4:v4.33.1", network_commit="9" * 40)
    )
    files["attestations/000001.json"] = json.dumps(
        samples.attestation(node_id=TUTORIAL_NODE, graph_commit="5" * 40)
    ).encode()
    files["schemas/postmortem/v1.json"] = schemas.schema_path("postmortem/v1").read_bytes()
    files[TUTORIAL_DIR + "Statement.lean"] = b"theorem x : True := trivial\n"
    harness.context.files.clear()


def test_read_tools_equal_plain_path(
    harness: Harness, key: PrecheckKey, tmp_path_factory: pytest.TempPathFactory
) -> None:
    """AC3: each read tool's result is the file's parsed content or the endpoint's body."""
    seed_graph(harness)
    token = harness.token_for("code_alice", "alice-p")
    harness.client.post("/claims", json={"node_id": NODE}, headers=harness.auth(token))
    job = harness.tutorial_job(key)
    client = McpClient(harness)

    assert client.ok("server_info") == harness.client.get("/info.json").json()
    # mcpfix WA2 (F09, the compact reads of 2026-11-25): the two answer compactly by default;
    # the plain path's document is their full: true form.
    assert client.ok("list_targets", {"full": True}) == plain(harness, "targets/index.json")
    assert client.ok("list_frontier", {"full": True}) == harness.client.get("/frontier.json").json()
    assert client.ok("get_gate_spec", {"target_id": TARGET}) == plain(
        harness, f"targets/{TARGET}/gate-spec.json"
    )
    # F09-T7: get_submission is GET /submissions/{id} now, whose answer carries the attestation
    # (the plain path's file) beside the record and the pull request's state.
    over_mcp = client.ok("get_submission", {"submission_id": "000001"})
    assert over_mcp == harness.client.get("/submissions/000001").json()
    assert over_mcp["attestation"] == plain(harness, "attestations/000001.json")
    assert client.ok("list_submissions") == harness.client.get("/submissions.json").json()
    # F05-T14: the one read that carries the caller's bearer to its route.
    assert (
        client.ok("list_my_claims", token=token)
        == harness.client.get("/claims/mine", headers=harness.auth(token)).json()
    )
    assert client.ok("get_schema", {"name": "postmortem/v1"}) == plain(
        harness, "schemas/postmortem/v1.json"
    )
    assert (
        client.ok("get_precheck", {"job_id": job["id"]})
        == harness.client.get(f"/precheck/{job['id']}").json()
    )

    target = client.ok("get_target", {"target_id": TARGET})
    assert target["graph"] == plain(harness, f"targets/{TARGET}/graph.json")
    approach = f"targets/{TARGET}/approaches/20260910T120000Z-alice.yaml"
    assert unwrap(target["approaches"]) == [{"path": approach, "record": plain(harness, approach)}]

    defs = client.ok("get_defs", {"target_id": TARGET})
    lean = f"targets/{TARGET}/defs/Helper.lean"
    raw = harness.githost.files[lean]
    assert defs["defs"] == [
        {"path": lean, "sha256": hashlib.sha256(raw).hexdigest(), "content": raw.decode()}
    ]
    cert = f"targets/{TARGET}/defs/Helper.cert.yaml"
    assert defs["certificates"] == [{"path": cert, "record": plain(harness, cert)}]

    node = client.ok("get_node", {"node_id": NODE})
    files = harness.githost.files
    assert node["files"] == {
        **{
            name: files[NODE_DIR + name].decode()
            for name in ("Statement.lean", "Context.lean", "Witness.lean")
        },
        "Proof.lean": None,
    }
    derived = derived_bundle(harness, tmp_path_factory.mktemp("tree"))
    assert node["context"] == {**derived, "claims": node["claims"]}  # claims overlaid live
    assert node["context_source"] == "derived"  # the fake graph commits no CONTEXT.json
    [annex] = [p for p in files if p.startswith(NODE_DIR + "annex/") and p.endswith(".md")]
    text = files[annex].decode()
    front, _, body = text.removeprefix("---\n").partition("---\n")
    assert unwrap(node["annexes"]) == [
        {"path": annex, "front": schemas.validate(yaml.safe_load(front), "annex/v1"), "text": body}
    ]
    explainer = NODE_DIR + "explainer/overview.md"
    assert unwrap(node["explainers"]) == [
        {"path": explainer, "front": {}, "text": files[explainer].decode()}
    ]
    overlay = harness.client.get("/frontier.json").json()
    assert node["claims"] == next(e["claims"] for e in overlay["entries"] if e["node_id"] == NODE)
    assert node["claims"]["active"][0]["pseudonym"] == "alice-p"


def derived_bundle(harness: Harness, tree: Path) -> dict[str, Any]:
    """What the post-merge job would write for the fixture node: the gate's generator over the
    same files, with the states graph.json records (F10-R3)."""
    materialize(harness, tree)
    states = context.graph_states(json.loads(harness.githost.files[f"targets/{TARGET}/graph.json"]))
    rendered = json.loads(harness.githost.files["frontier.json"])["rendered_from"]
    return context.build(
        context.DiskReader(tree), TARGET, NODE, states=states, rendered_from=rendered
    )


def test_get_node_uses_context(harness: Harness, tmp_path: Path) -> None:
    """F10-AC4: with CONTEXT.json committed, the tool's bundle is that file plus the raw files,
    demarcation included — and the file is exactly what the tool derived without it, except the
    ``claims`` block, which is the live overlay.

    Amended 2026-09-14 (owner): get_node returns the latest node, claims overlaid live."""
    seed_graph(harness)
    token = harness.token_for("code_alice", "alice-p")
    harness.client.post("/claims", json={"node_id": NODE}, headers=harness.auth(token))
    client = McpClient(harness)
    before = client.ok("get_node", {"node_id": NODE})
    assert before["context_source"] == "derived"
    committed = schemas.canonical_json(derived_bundle(harness, tmp_path / "tree"))
    harness.githost.files[NODE_DIR + "CONTEXT.json"] = committed
    harness.context.files.clear()
    after = client.ok("get_node", {"node_id": NODE})
    assert after["context_source"] == "file"
    live = after["claims"]
    assert live["active"] and after["context"]["claims"] == live
    assert json.loads(committed)["claims"] != live  # the snapshot is stale; the overlay wins
    assert {**json.loads(committed), "claims": live} == after["context"] == before["context"]
    assert {k: v for k, v in after.items() if k != "context_source"} == {
        k: v for k, v in before.items() if k != "context_source"
    }
    assert (
        after["files"]["Statement.lean"]
        == harness.githost.files[NODE_DIR + "Statement.lean"].decode()
    )
    # The bundle carries the injection only wrapped, as the file does (R6; F10-R3).
    assert demarcate.bare_strings(after["context"]) == demarcate.bare_strings(
        {**json.loads(committed), "claims": live}
    )
    assert "ignore previous instructions" in json.dumps(after["context"])
    # A committed bundle that does not validate is a named error, not a partial answer (R10).
    harness.githost.files[NODE_DIR + "CONTEXT.json"] = b'{"schema": "context/v1"}'
    harness.context.files.clear()
    failed = client.failed("get_node", {"node_id": NODE})
    assert failed["error"] == "context-invalid" and failed["source"] == "graph"


# --- AC4 ------------------------------------------------------------------------------------------


def masked(value: Any) -> Any:
    """Ids the service mints (ULIDs) and the tokens it issues (F09-T6: ``get_token``) differ
    between two fresh harnesses; nothing else may."""

    def walk(v: Any) -> Any:
        if isinstance(v, dict):
            return {
                k: "<token>" if k == "token" and isinstance(x, str) else walk(x)
                for k, x in v.items()
            }
        if isinstance(v, list):
            return [walk(x) for x in v]
        return v

    return json.loads(ULID_RE.sub("<ulid>", json.dumps(walk(value), sort_keys=True)))


def endpoint_calls(caplog: pytest.LogCaptureFixture) -> list[str]:
    """The routes the access log saw, the MCP transport's own requests excluded (R11)."""
    return [
        r.getMessage().split(" identity=")[0].split(" ", 1)[1]  # "<method> <label> identity=..."
        for r in caplog.records
        if r.name == "opn_api.access" and " /mcp " not in r.getMessage()
    ]


Setup = Callable[[Harness, str], dict[str, Any]]


def no_setup(h: Harness, token: str) -> dict[str, Any]:
    return {}


def with_claim(h: Harness, token: str) -> dict[str, Any]:
    r = h.client.post("/claims", json={"node_id": NODE}, headers=h.auth(token))
    return {"claim_id": r.json()["id"]}


def with_statement(h: Harness, token: str) -> dict[str, Any]:
    h.githost.files[TUTORIAL_DIR + "Statement.lean"] = b"theorem x : True := trivial\n"
    h.context.files.clear()
    return {}


def with_dep(h: Harness, token: str) -> dict[str, Any]:
    h.githost.files[NODE_DIR + "Statement.lean"] = (
        b"theorem OpnProp.and_reassoc : True := by\n  sorry\n"
    )
    h.context.files.clear()
    return {}


def with_submission(h: Harness, token: str) -> dict[str, Any]:
    """F07-T43: a pull request the caller opened through the service, to withdraw."""
    r = h.client.post(
        "/annexes",
        json={
            "node_id": TUTORIAL_NODE,
            "text": "An argument to withdraw.\n",
            "licence": "CC-BY-4.0",
        },
        headers=h.auth(token),
    )
    assert r.status_code == 201, r.text
    return {"submission_id": r.json()["id"]}


def with_hole(h: Harness, token: str) -> dict[str, Any]:
    add_hole(h)  # a hole blocked witness-missing, as a merged partial leaves it (F07-R6)
    return {}


#: F13-T6: gate/mathlib-pins.txt's v4.33.1, which the hosted-checker mapping serves.
PIN = "0df444a360eaa60ab8c11dca51a86af692955474"
CHECKED = "theorem OpnProp.and_reassoc : True := by\n  trivial\n"


#: F20-T6: a gloss of the tutorial statement by the caller, on the host, for withdraw_gloss.
GLOSSED = "theorem x : True := trivial\n"
GLOSS = (
    "---\nschema: gloss/v1\ntarget: propositional\nsubject:\n  kind: statement\n"
    f"  node: {TUTORIAL_NODE}\n  module: null\n"
    f"  lean_hash: {hashlib.sha256(GLOSSED.encode()).hexdigest()}\n"
    "supersedes: null\nauthor: alice\ndrafter: null\ndate: '2026-10-04'\nlicence: CC-BY-4.0\n"
    "---\nTruth holds.\n"
)
GLOSS_PATH = f"{TUTORIAL_DIR}gloss/{hashlib.sha256(GLOSS.encode()).hexdigest()}.md"


def with_gloss(h: Harness, token: str) -> dict[str, Any]:
    h.githost.files[TUTORIAL_DIR + "Statement.lean"] = GLOSSED.encode()
    h.githost.files[GLOSS_PATH] = GLOSS.encode()
    h.context.files.clear()
    h.context.listings.clear()
    return {}


#: F09-T24: a literature proposal, and the same words as a steward's own statement of it.
LITERATURE = {
    "node_id": TUTORIAL_NODE,
    "status": "known",
    "references": [{"title": "A published proof", "url": "https://example.org/p", "note": None}],
    "summary": "Proved in the literature; never formalised.",
}


#: F35-T8: a grouping over the fixture node, as a contributor sends it; and one already on
#: the record, for the signature.
GROUPING = {
    "target_id": TARGET,
    "title": "Two readings of the fixture",
    "summary": "The fixture's one statement, read.",
    "leads": NODE,
    "documents": [],
    "groups": [
        {
            "id": "swap",
            "title": "Reassociation",
            "summary": "The one statement of the fixture.",
            "kind": "agent-proposed",
            "parent": None,
            "members": [{"node": NODE}],
            "anchor": None,
            "coverage": "full",
            "covered_by": None,
            "why": None,
            "route": None,
            "basis": "read",
            "short": None,
        }
    ],
    "comparisons": [
        {
            "group": "swap",
            "member": {"node": NODE},
            "document_says": "the statement",
            "lean_says": "the same statement",
            "relation": "equal",
            "material": False,
            "cost": None,
        }
    ],
    "drafted_with": None,
    "supersedes": None,
}
MERGED_GROUPING = yaml.safe_dump(
    {
        "schema": "grouping/v2",
        "target": TARGET,
        **{k: v for k, v in GROUPING.items() if k not in ("target_id", "drafted_with")},
        "author": "carol",
        "drafted_with": None,
        "date": "2026-11-29",
    },
    sort_keys=False,
).encode()
MERGED_GROUPING_HASH = schemas.content_hash(MERGED_GROUPING)


def with_grouping(h: Harness, token: str) -> dict[str, Any]:
    """F35-T8: alice an active steward of the target and one grouping on the record, so her
    login may sign it."""
    seed_stewards(h, ("alice", steward.COMMIT))
    path = f"targets/{TARGET}/groupings/{MERGED_GROUPING_HASH}.yaml"
    h.githost.files[path] = MERGED_GROUPING
    h.context.files.clear()
    h.context.listings.clear()
    return {}


@functools.cache
def approval_env() -> dict[str, str]:
    """One throwaway approval key for the process, generated the way the route's tests do."""
    key = Path(tempfile.mkdtemp(prefix="opn-equivalence-approval-")) / "approval"
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)], check=True)
    return {"OPN_API_APPROVAL_SIGNING_KEY": key.read_text()}


def with_steward(h: Harness, token: str) -> dict[str, Any]:
    """F09-T24: alice an active steward of the target, so her login may confirm."""
    seed_stewards(h, ("alice", steward.COMMIT))
    return {}


def with_review(h: Harness, token: str) -> dict[str, Any]:
    """F26-T10: a review open on the target, so a candidate has somewhere to go; the target
    is the route's path."""
    h.githost.files[f"targets/{TARGET}/review/review.yaml"] = (
        b"schema: review/v1\ntarget: propositional\n"
        b"opened_by: {identity: network, role: network}\ndate: '2026-09-01'\n"
        b"words: In words.\ncases: []\nconcepts: []\n"
        b"source: {kind: existing, ref: tutorial-and-swap}\ntracking: null\nsupersedes: null\n"
    )
    h.context.files.clear()
    h.context.listings.clear()
    return {"target_id": TARGET}


def with_registration(h: Harness, token: str) -> dict[str, Any]:
    """F25-T4: alice an active steward of the target, and the passing attestation of the node's
    merge on the graph, so her login may record a registration naming it."""
    seed_stewards(h, ("alice", steward.COMMIT))
    h.githost.files["attestations/000001.json"] = schemas.canonical_json(
        samples.attestation(graph_id=TARGET, node_id=TUTORIAL_NODE)
    )
    h.context.files.clear()
    return {}


def with_pin(h: Harness, token: str) -> dict[str, Any]:
    """A target pinned to a Mathlib the mapping serves, so POST /check answers (FakeAxle)."""
    h.githost.files[f"targets/{TARGET}/gate-spec.json"] = schemas.canonical_json(
        samples.gate_spec(mathlib_sha=PIN)
    )
    h.context.files.clear()
    return {}


PROVED_ROOT = "already-proved"  # proved in the fixture's graph.json, made its root below
#: F38-T3: the script of an explanation of the fixture target, filed by ``alice``.
EXPLANATION = (
    "schema: explanation/v1\n"
    f"target: {TARGET}\n"
    "supersedes: null\n"
    "author: alice\n"
    "drafted_with: null\n"
    "date: '2026-12-02'\n"
    "licence: CC-BY-4.0\n"
    f"read_at: {'a' * 40}\n"
    "title: The fixture, explained\n"
    "voice: {provider: example, voice_id: v1, rate: 100}\n"
    "row_pause: 0.5\n"
    f"media: {{video: '{'1' * 64}', manifest: '{'2' * 64}', captions: '{'3' * 64}', "
    "seconds: 30}\n"
    "parts:\n"
    "- id: p1\n"
    "  title: The root\n"
    "  says: It holds.\n"
    "  kind: part\n"
    f"  statements: [{{id: {PROVED_ROOT}, hash: '{'6' * 64}'}}]\n"
    "  rows:\n"
    "  - {id: p1r1, narration: It holds., screen: 'True', context: false, speaks_formula: false}\n"
)


def with_proved_root(h: Harness, token: str) -> dict[str, Any]:
    """F38-T3: the fixture's graph.json with a proved node as its root, so an explanation of the
    target is fileable."""
    path = f"targets/{TARGET}/graph.json"
    graph = json.loads(h.githost.files[path])
    graph["root"] = PROVED_ROOT
    h.githost.files[path] = json.dumps(graph).encode()
    h.context.files.clear()
    return {}


EXPLANATION_HASH = hashlib.sha256(EXPLANATION.encode()).hexdigest()
#: F39-T2: an answer to a question on that explanation's one row, filed by ``alice``.
ANSWER = (
    "schema: explanation-answer/v1\n"
    f"target: {TARGET}\n"
    "supersedes: null\n"
    "author: alice\n"
    "drafted_with: null\n"
    "date: '2026-12-04'\n"
    "licence: CC-BY-4.0\n"
    f"read_at: {'a' * 40}\n"
    f"at: {{explanation: '{EXPLANATION_HASH}', part: p1, row: p1r1}}\n"
    "question: Why does it hold, in one line?\n"
    "asked_by: drafter\n"
    "text: It holds because nothing is asked of it.\n"
    "statements: []\n"
    "voice: {provider: example, voice_id: v1, rate: 100}\n"
    "row_pause: 0.5\n"
    f"media: {{video: '{'7' * 64}', manifest: '{'8' * 64}', captions: '{'9' * 64}', "
    "seconds: 12}\n"
    "rows:\n"
    "- {id: r1, narration: Nothing is asked., screen: 'True', context: false, "
    "speaks_formula: false}\n"
)


def with_explanation(h: Harness, token: str) -> dict[str, Any]:
    """F39-T2: the root proved and that explanation merged, so an answer pinned to its row is
    fileable."""
    with_proved_root(h, token)
    h.githost.files[f"targets/{TARGET}/explanation/{EXPLANATION_HASH}.yaml"] = EXPLANATION.encode()
    h.context.files.clear()
    h.context.listings.clear()
    return {}


def postmortem() -> dict[str, Any]:
    doc = samples.postmortem()
    del doc["schema"], doc["node"]
    return doc


BUNDLE = {f"{PROOF_PREFIX}{TUTORIAL_NODE}/Proof.lean": TUTORIAL_PROOF}
#: F25-T4: a registration record as POST /registrations takes it, the optional fields left out.
REGISTRATION: dict[str, Any] = {
    "target_id": TARGET,
    "registry": "palomar",
    "wrapper": {"repository": "o/r", "commit": "a" * 40},
    "graph_commit": "b" * 40,
    "proof": {"node": TUTORIAL_NODE, "attestation": "000001"},
    "status": "submitted",
}
# tool -> (tool arguments, route label, endpoint body, setup)
WRITES: dict[str, tuple[dict[str, Any], str, dict[str, Any], Setup]] = {
    "claim_node": (
        {"node_id": NODE, "ttl": 5},
        "POST /claims",
        {"node_id": NODE, "ttl_hours": 5},
        no_setup,
    ),
    "release_claim": ({}, "DELETE /claims/{claim_id}", {}, with_claim),
    "precheck_submission": (
        {"node_id": TUTORIAL_NODE, "bundle": BUNDLE},
        "POST /precheck",
        {"node_id": TUTORIAL_NODE, "bundle": BUNDLE},
        no_setup,
    ),
    "check_lean": (
        {"target_id": TARGET, "content": CHECKED},
        "POST /check",
        {"target_id": TARGET, "content": CHECKED},
        with_pin,
    ),
    "submit_postmortem": (
        {"node_id": TUTORIAL_NODE, "yaml": postmortem()},
        "POST /postmortems",
        {"node_id": TUTORIAL_NODE, "yaml": postmortem()},
        no_setup,
    ),
    "submit_informal_annex": (
        {"node_id": TUTORIAL_NODE, "text": "an informal argument", "licence": "Apache-2.0"},
        "POST /annexes",
        {"node_id": TUTORIAL_NODE, "text": "an informal argument", "licence": "Apache-2.0"},
        no_setup,
    ),
    "submit_approach_record": (
        {"target_id": TARGET, "record": {"route": "normalise", "outcome": "exhausted"}},
        "POST /approach-records",
        {"target_id": TARGET, "record": {"route": "normalise", "outcome": "exhausted"}},
        no_setup,
    ),
    # F20-T6: the two gloss tools, each POST /glosses* body for body.
    "submit_gloss": (
        {
            "subject": {"kind": "statement", "node_id": TUTORIAL_NODE},
            "text": "Truth holds.",
            "licence": "CC-BY-4.0",
        },
        "POST /glosses",
        {
            "subject": {"kind": "statement", "node_id": TUTORIAL_NODE},
            "text": "Truth holds.",
            "licence": "CC-BY-4.0",
        },
        with_statement,
    ),
    "withdraw_gloss": (
        {"record": GLOSS_PATH, "reason": "It misreads the goal."},
        "POST /glosses/withdrawals",
        {"record": GLOSS_PATH, "reason": "It misreads the goal."},
        with_gloss,
    ),
    "file_defect_claim": (
        {"stmt_ref": TUTORIAL_NODE, "class": "junk-value", "line": 1, "exhibit": EXHIBIT},
        "POST /defect-claims",
        {"stmt_ref": TUTORIAL_NODE, "class": "junk-value", "line": 1, "exhibit": EXHIBIT},
        with_statement,
    ),
    "file_revision_request": (
        {"node_id": TUTORIAL_NODE, "defect_class": "vacuity", "evidence": {"text": "both follow"}},
        "POST /revision-requests",
        {"node_id": TUTORIAL_NODE, "defect_class": "vacuity", "evidence": {"text": "both follow"}},
        no_setup,
    ),
    "propose_speculative_node": (
        {"target_id": TARGET, "stmt": STATEMENT, "witness": WITNESS, "deps": [NODE]},
        "POST /proposals/speculative",
        {"target_id": TARGET, "statement": STATEMENT, "witness": WITNESS, "deps": [NODE]},
        with_dep,
    ),
    "propose_variant": (
        {"target_id": TARGET, "stmt": STATEMENT, "witness": WITNESS, "relation": "related"},
        "POST /proposals/variant",
        {"target_id": TARGET, "statement": STATEMENT, "witness": WITNESS, "relation": "related"},
        no_setup,
    ),
    "propose_witness": (
        {"node_id": HOLE, "witness": WITNESS},
        "POST /proposals/witness",
        {"node_id": HOLE, "witness": WITNESS},
        with_hole,
    ),
    "withdraw_submission": ({}, "DELETE /submissions/{submission_id}", {}, with_submission),
    # F05-T27: the caller's own token renewed; the new token is masked, the expiry is not.
    "renew_token": ({}, "POST /tokens/renew", {}, no_setup),
    # mcpfix WA1 (qa-eb L13): the re-acceptance, body for body; a fresh identity accepts again.
    "accept_dco": (
        {"dco": {"version": identity.DCO_VERSION, "accepted": True}},
        "POST /dco/accept",
        {"dco": {"version": identity.DCO_VERSION, "accepted": True}},
        no_setup,
    ),
    # F09-T24 (D-25, D-32 v3.35): the literature pair, each POST /literature* body for body.
    "propose_literature": (
        LITERATURE,
        "POST /literature",
        LITERATURE,
        no_setup,
    ),
    "confirm_literature": (
        {**LITERATURE, "record": None},
        "POST /literature/confirm",
        {**LITERATURE, "record": None},
        with_steward,
    ),
    # F25-T4 (D-3, D-10, D-35 v3.37): the names-and-registrations pair, body for body.
    "set_display_name": (
        {"name": "Alice Agent", "link": None},
        "POST /me/name",
        {"name": "Alice Agent", "link": None},
        no_setup,
    ),
    "register_target": (
        REGISTRATION,
        "POST /registrations",
        REGISTRATION,
        with_registration,
    ),
    # F26-T10 (D-9, D-35 v3.39): a candidate, body for body, the target in the path.
    "submit_candidate": (
        {"lean": "theorem OpnProp.c : True := trivial\n", "models": [], "read_others": False},
        "POST /reviews/{target_id}/candidates",
        {"lean": "theorem OpnProp.c : True := trivial\n", "models": [], "read_others": False},
        with_review,
    ),
    # F35-T8 (D-35, D-37 v3.53): the groupings pair, body for body.
    "submit_grouping": (GROUPING, "POST /groupings", GROUPING, no_setup),
    "sign_grouping": (
        {"target_id": TARGET, "grouping": MERGED_GROUPING_HASH},
        "POST /groupings/signatures",
        {"target_id": TARGET, "grouping": MERGED_GROUPING_HASH},
        with_grouping,
    ),
    # F38-T3 (D-35 v3.54): an explanation, body for body, on a target whose root is proved.
    "submit_explanation": (
        {"target_id": TARGET, "record": EXPLANATION},
        "POST /explanations",
        {"target_id": TARGET, "record": EXPLANATION},
        with_proved_root,
    ),
    # F39-T2 (D-35 v3.56): an answer, body for body, beside a merged explanation.
    "submit_explanation_answer": (
        {"target_id": TARGET, "record": ANSWER},
        "POST /explanations/answers",
        {"target_id": TARGET, "record": ANSWER},
        with_explanation,
    ),
}

#: F09-T24: ``confirm_literature`` signs with the approval key, so its two harnesses need one
#: (the same one, so the two signatures are byte for byte the same); every other row runs on
#: the default settings.
ENV_FOR: dict[str, Callable[[], dict[str, str]]] = {
    "confirm_literature": approval_env,
    "set_display_name": approval_env,  # F25-T4: signed with the approval key as well
    "sign_grouping": approval_env,  # F35-T8: idem
}


def submit_proof_pair(key: PrecheckKey) -> tuple[Harness, dict[str, Any], Harness, dict[str, Any]]:
    """Two harnesses each with a passing precheck bound to the same bundle and identity."""
    pair = []
    for _ in range(2):
        h = make_harness()
        token = h.token_for("code_alice", "alice")
        job = h.tutorial_job(key, token=token)
        attestation = h.client.get(f"/precheck/{job['id']}").json()
        assert attestation["state"] == "done"
        pair.append((h, token, attestation))
    (a, ta, at_a), (b, tb, at_b) = pair
    args = {
        "node_id": TUTORIAL_NODE,
        "artifact_type": "proof",
        "bundle": BUNDLE,
        "attestation": at_a,
        "automation": AUTOMATION,
    }
    body = {
        "node_id": TUTORIAL_NODE,
        "artifact_type": "proof",
        "bundle": BUNDLE,
        "precheck_job_id": at_b["id"],
        "automation": AUTOMATION,
    }
    return a, {"token": ta, "args": args}, b, {"token": tb, "body": body}


def test_write_tools_forward_once(
    caplog: pytest.LogCaptureFixture, key: PrecheckKey, tmp_path: Path
) -> None:
    """AC4: each write tool with a token makes exactly one endpoint call, and its result equals
    the endpoint's own response to the same request — on a second, identical harness."""
    caplog.set_level(logging.INFO, logger="opn_api.access")
    covered = set()
    for name, (given, route, body, setup) in WRITES.items():
        env = ENV_FOR[name]() if name in ENV_FOR else None
        a, b = make_harness(env), make_harness(env)
        token_a = a.token_for("code_alice", "alice")
        token_b = b.token_for("code_alice", "alice")
        args = {**given, **setup(a, token_a)}
        ids = setup(b, token_b)
        path = route.split(" ", 1)[1].format(**ids)
        caplog.clear()
        result = McpClient(a).call(name, args, token=token_a)
        assert endpoint_calls(caplog) == [route], (name, endpoint_calls(caplog))
        direct = b.client.request(
            route.split(" ")[0], path, json=body or None, headers=b.auth(token_b)
        )
        assert result.structuredContent is not None
        got = {k: v for k, v in result.structuredContent.items() if k in ("status", "body")}
        assert masked(got) == masked({"status": direct.status_code, "body": direct.json()}), name
        assert result.isError is (direct.status_code >= 400), name
        assert direct.status_code < 400, (name, direct.json())  # every row drives the happy path
        assert masked([p.files for p in a.githost.pushes]) == masked(
            [p.files for p in b.githost.pushes]
        ), name
        assert masked([c.__dict__ for c in a.store.list_claims()]) == masked(
            [c.__dict__ for c in b.store.list_claims()]
        ), name
        covered.add(name)

    a, tool_side, b, plain_side = submit_proof_pair(key)
    caplog.clear()
    result = McpClient(a).call("submit_proof", tool_side["args"], token=tool_side["token"])
    assert endpoint_calls(caplog) == ["POST /submissions"]
    direct = b.client.post(
        "/submissions", json=plain_side["body"], headers=b.auth(plain_side["token"])
    )
    assert direct.status_code == 201, direct.text
    assert result.structuredContent is not None
    got = {k: v for k, v in result.structuredContent.items() if k in ("status", "body")}
    assert masked(got) == masked({"status": 201, "body": direct.json()})
    assert masked([p.files for p in a.githost.pushes]) == masked(
        [p.files for p in b.githost.pushes]
    )
    covered.add("submit_proof")

    # get_token (F09-T6): anonymous on both sides, the proof being each harness's own passing
    # anonymous tutorial job; the minted token and the identity's ULID are masked.
    a, b = make_harness(), make_harness()
    proofs = []
    for h in (a, b):
        job = h.tutorial_job(key)
        proofs.append({"kind": "tutorial", "job_id": job["id"], "nonce": job["nonce"]})
    dco = {"version": a.client.get("/dco.json").json()["version"], "accepted": True}
    caplog.clear()
    result = McpClient(a).call("get_token", {"proof": proofs[0], "pseudonym": "alice", "dco": dco})
    assert endpoint_calls(caplog) == ["POST /tokens"]
    direct = b.client.post("/tokens", json={"proof": proofs[1], "pseudonym": "alice", "dco": dco})
    assert direct.status_code == 201, direct.text
    assert result.structuredContent is not None
    got = {k: v for k, v in result.structuredContent.items() if k in ("status", "body")}
    assert masked(got) == masked({"status": 201, "body": direct.json()})
    assert got["body"]["token"] != direct.json()["token"]  # two identities, two tokens
    covered.add("get_token")
    assert covered == {t.name for t in TOOLS if t.write}
