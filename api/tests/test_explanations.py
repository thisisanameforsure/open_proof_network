"""F38-T3 / AC4 (R5; D-3, D-35 v3.54): ``POST /explanations`` and explanation approvals.

The studio files the script of a narrated video of a settled proof as any contributor files a
record: one ``explanation/v1`` file at ``targets/<id>/explanation/<sha256>.yaml``, its name the
hash of its bytes, appended by pull request for the bearer's identity. Everything a merge would
refuse that the service can see is refused first, with no branch pushed and no pull request
opened: the schema, an author that is not the bearer, a target whose root is not proved, a part
naming a statement the target lacks or one with another hash (both read from the published
``graph.json``, since the service never loads a whole target), and a ``supersedes`` that is not
the head of the target's chain.

A steward of the target or a curator then signs the head version through ``POST /approvals``
(``kind: explanation``), which writes ``explanation-signature/v1`` repeating the version's video
and manifest hashes, signed with the approval key as a gloss approval is.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml
from api_fakes import Harness
from test_approvals_route import harness_over, landed, verifies
from test_glosses_route import CURATOR, TARGET, make_keys, make_tree, nothing_opened
from test_glosses_route import serve as serve_tree
from test_web_session import sign_in, web_headers

from opn_gate import explanations, schemas

ROOT_NODE = "and-swap-reassoc"
LEMMA = "and-reassoc"
EXPLANATION_DIR = f"targets/{TARGET}/explanation"


@pytest.fixture(scope="module")
def keys(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    return make_keys(tmp_path_factory)


@pytest.fixture(scope="module")
def approval(tmp_path_factory: pytest.TempPathFactory) -> tuple[str, str]:
    key = tmp_path_factory.mktemp("approval") / "approval"
    subprocess.run(
        ["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key), "-C", "approval"],
        check=True,
    )
    return key.read_text(), key.with_suffix(".pub").read_text().strip()


def statement_hash(tree: Path, node: str) -> str:
    return schemas.content_hash(
        (tree / f"targets/{TARGET}/nodes/{node}/Statement.lean").read_bytes()
    )


def graph_doc(tree: Path, *, root_status: str = "proved") -> dict[str, Any]:
    """The published products' ``graph.json`` (graph/v16), as far as the route reads it."""
    return {
        "schema": "graph/v16",
        "target_id": TARGET,
        "root": ROOT_NODE,
        "nodes": [
            {
                "node_id": ROOT_NODE,
                "status": root_status,
                "statement_hash": statement_hash(tree, ROOT_NODE),
            },
            {"node_id": LEMMA, "status": "proved", "statement_hash": statement_hash(tree, LEMMA)},
        ],
    }


def publish(h: Harness, tree: Path, **over: Any) -> None:
    """The tree on the host, with the products' graph.json for it."""
    serve_tree(h, tree)
    h.githost.files[f"targets/{TARGET}/graph.json"] = json.dumps(graph_doc(tree, **over)).encode()
    h.context.files.clear()
    h.context.listings.clear()


def record(tree: Path, **over: Any) -> dict[str, Any]:
    """A valid ``explanation/v1`` record of the fixture target, by ``bob``."""
    doc: dict[str, Any] = {
        "schema": "explanation/v1",
        "target": TARGET,
        "supersedes": None,
        "author": "bob",
        "drafted_with": "anthropic/claude-opus-5.5 via opn-studio",
        "date": "2026-12-02",
        "licence": "CC-BY-4.0",
        "read_at": "a" * 40,
        "title": "Why conjunction regroups",
        "voice": {"provider": "example", "voice_id": "v1", "rate": 100},
        "row_pause": 0.5,
        "media": {"video": "1" * 64, "manifest": "2" * 64, "captions": "3" * 64, "seconds": 42},
        "parts": [
            {
                "id": "p1",
                "title": "The lemma",
                "says": "Conjunction is associative.",
                "kind": "part",
                "statements": [{"id": LEMMA, "hash": statement_hash(tree, LEMMA)}],
                "rows": [
                    {
                        "id": "p1r1",
                        "narration": "Group the first two.",
                        "screen": "(a ∧ b) ∧ c",
                        "context": False,
                        "speaks_formula": False,
                    }
                ],
            },
            {
                "id": "p2",
                "title": "The theorem",
                "says": "Swap, then regroup.",
                "kind": "part",
                "statements": [{"id": ROOT_NODE, "hash": statement_hash(tree, ROOT_NODE)}],
                "rows": [
                    {
                        "id": "p2r1",
                        "narration": "Swap and regroup.",
                        "screen": "b ∧ a",
                        "context": False,
                        "speaks_formula": True,
                    }
                ],
            },
        ],
    }
    doc.update(over)
    assert schemas.violations(doc, "explanation/v1") == []
    return doc


def text_of(doc: dict[str, Any]) -> str:
    return str(yaml.safe_dump(doc, sort_keys=False, allow_unicode=True))


def put_explanation(tree: Path, doc: dict[str, Any]) -> str:
    """A version written straight into the tree, as a merged one would be; answers its hash."""
    text = text_of(doc).encode()
    digest = hashlib.sha256(text).hexdigest()
    d = tree / EXPLANATION_DIR
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{digest}.yaml").write_bytes(text)
    return digest


@pytest.fixture
def tree(tmp_path: Path, keys: dict[str, Path]) -> Path:
    return make_tree(tmp_path, keys)


@pytest.fixture
def h(tree: Path, approval: tuple[str, str]) -> Iterator[Harness]:
    for harness in harness_over(tree, {"OPN_API_APPROVAL_SIGNING_KEY": approval[0]}):
        publish(harness, tree)
        yield harness


def post(h: Harness, token: str, body: dict[str, Any]) -> Any:
    return h.client.post("/explanations", json=body, headers=h.auth(token))


def refused(h: Harness, r: Any, status: int, code: str) -> dict[str, Any]:
    assert r.status_code == status, r.text
    body: dict[str, Any] = r.json()
    assert body["error"] == code, body
    nothing_opened(h)
    return body


# --- POST /explanations: a valid record opens one pull request ------------------------------------


def test_a_valid_record_opens_one_pr_appending_exactly_its_hashed_file(
    h: Harness, tree: Path
) -> None:
    """AC4: one pull request, one file, at explanation/<sha256>.yaml, the bytes sent."""
    token = h.token_for("code_bob", "bob")
    text = text_of(record(tree))
    r = post(h, token, {"target_id": TARGET, "record": text})
    assert r.status_code == 201, r.text
    [push] = h.githost.pushes
    assert push.branch.startswith("append/")
    [path] = list(push.files)
    digest = hashlib.sha256(push.files[path].encode()).hexdigest()
    assert path == f"{EXPLANATION_DIR}/{digest}.yaml"
    assert push.files[path] == text  # the record as the studio wrote it, byte for byte
    assert len(h.githost.pulls) == 1
    out = r.json()
    assert (out["path"], out["hash"]) == (path, digest)
    assert out["pr_number"] == 1
    assert explanations.document(push.files[path].encode())["author"] == "bob"


def test_a_record_sent_as_an_object_lands_as_yaml_named_for_its_bytes(
    h: Harness, tree: Path
) -> None:
    token = h.token_for("code_bob", "bob")
    r = post(h, token, {"target_id": TARGET, "record": record(tree)})
    assert r.status_code == 201, r.text
    [(path, content)] = h.githost.pushes[-1].files.items()
    assert path.endswith(f"/{hashlib.sha256(content.encode()).hexdigest()}.yaml")
    assert yaml.safe_load(content) == record(tree)


def test_a_version_superseding_the_head_opens(h: Harness, tree: Path) -> None:
    head = put_explanation(tree, record(tree))
    publish(h, tree)
    token = h.token_for("code_bob", "bob")
    r = post(h, token, {"target_id": TARGET, "record": record(tree, supersedes=head, title="v2")})
    assert r.status_code == 201, r.text


# --- refusals: nothing opens -------------------------------------------------------------------


def test_a_record_that_fails_the_schema_is_refused(h: Harness, tree: Path) -> None:
    token = h.token_for("code_bob", "bob")
    bad = record(tree)
    bad["parts"][0]["rows"] = []
    refused(h, post(h, token, {"target_id": TARGET, "record": bad}), 400, "record-invalid")
    refused(
        h, post(h, token, {"target_id": TARGET, "record": "a: [unclosed"}), 400, "record-invalid"
    )


def test_an_author_other_than_the_bearer_is_refused(h: Harness, tree: Path) -> None:
    token = h.token_for("code_bob", "bob")
    body = refused(
        h,
        post(h, token, {"target_id": TARGET, "record": record(tree, author="carol")}),
        403,
        "author-not-bearer",
    )
    assert "bob" in body["message"]


def test_a_pseudonym_spelled_like_a_steward_s_login_is_refused(h: Harness, tree: Path) -> None:
    token = h.token_for("code_carol", "Alice")  # carol, under the steward's login in other case
    refused(
        h,
        post(h, token, {"target_id": TARGET, "record": record(tree, author="Alice")}),
        403,
        "author-names-another",
    )


def test_a_record_of_another_target_is_refused(h: Harness, tree: Path) -> None:
    token = h.token_for("code_bob", "bob")
    refused(
        h,
        post(h, token, {"target_id": TARGET, "record": record(tree, target="erdos-1")}),
        400,
        "explanation-target-differs",
    )


def test_a_record_breaking_the_structure_rules_is_refused(h: Harness, tree: Path) -> None:
    """F38-R3 before any pull request: a repeated row id is the gate's ``explanation-structure``,
    and the service refuses it with the gate's own rule (``explanations.structure_problems``)."""
    token = h.token_for("code_bob", "bob")
    doc = record(tree)
    doc["parts"][0]["rows"].append(dict(doc["parts"][0]["rows"][0]))
    refused(h, post(h, token, {"target_id": TARGET, "record": doc}), 400, "explanation-structure")


def test_an_open_root_is_refused(h: Harness, tree: Path) -> None:
    publish(h, tree, root_status="ready")
    token = h.token_for("code_bob", "bob")
    body = refused(
        h,
        post(h, token, {"target_id": TARGET, "record": record(tree)}),
        409,
        "explanation-root-unproved",
    )
    assert ROOT_NODE in body["message"]


def test_a_statement_the_target_lacks_is_refused(h: Harness, tree: Path) -> None:
    doc = record(tree)
    doc["parts"][0]["statements"] = [{"id": "no-such-node", "hash": "4" * 64}]
    token = h.token_for("code_bob", "bob")
    body = refused(
        h,
        post(h, token, {"target_id": TARGET, "record": doc}),
        400,
        "explanation-statement-unknown",
    )
    assert body["details"]["statement"] == "no-such-node"


def test_a_statement_with_another_hash_is_refused(h: Harness, tree: Path) -> None:
    doc = record(tree)
    doc["parts"][1]["statements"] = [{"id": ROOT_NODE, "hash": "5" * 64}]
    token = h.token_for("code_bob", "bob")
    body = refused(
        h,
        post(h, token, {"target_id": TARGET, "record": doc}),
        409,
        "explanation-hash-differs",
    )
    assert body["details"]["published"] == statement_hash(tree, ROOT_NODE)


def test_supersedes_must_be_the_head_of_the_chain(h: Harness, tree: Path) -> None:
    first = put_explanation(tree, record(tree))
    second = put_explanation(tree, record(tree, supersedes=first, title="v2"))
    publish(h, tree)
    token = h.token_for("code_bob", "bob")
    # superseding a version that is not the head
    body = refused(
        h,
        post(h, token, {"target_id": TARGET, "record": record(tree, supersedes=first, title="x")}),
        409,
        "record-not-head",
    )
    assert body["details"]["head"] == second
    # starting a new chain while one exists
    refused(
        h,
        post(h, token, {"target_id": TARGET, "record": record(tree, title="fresh")}),
        409,
        "record-not-head",
    )
    # superseding a version that is not merged at all, with no chain
    refused(
        h,
        post(h, token, {"target_id": TARGET, "record": record(tree, supersedes="6" * 64)}),
        409,
        "record-not-head",
    )


def test_an_unknown_target_and_malformed_requests_are_refused(h: Harness, tree: Path) -> None:
    token = h.token_for("code_bob", "bob")
    refused(h, post(h, token, {"target_id": "nope", "record": record(tree)}), 404, "target-unknown")
    refused(h, post(h, token, {"record": record(tree)}), 400, "target-id-missing")
    refused(h, post(h, token, {"target_id": TARGET}), 400, "record-invalid")
    refused(
        h,
        post(h, token, {"target_id": TARGET, "record": record(tree), "extra": 1}),
        400,
        "unknown-field",
    )


def test_no_bearer_is_401(h: Harness, tree: Path) -> None:
    r = h.client.post("/explanations", json={"target_id": TARGET, "record": record(tree)})
    assert r.status_code == 401
    nothing_opened(h)


# --- POST /approvals, kind explanation ------------------------------------------------------------


def approve(h: Harness, code: str, version: str, **over: Any) -> Any:
    body = {"target": TARGET, "node": None, "kind": "explanation", "version": version}
    return h.client.post("/approvals", json=body | over, headers=web_headers(sign_in(h, code)))


def test_a_steward_signs_the_head_with_the_approval_key(
    h: Harness, tree: Path, approval: tuple[str, str]
) -> None:
    """R5: the head version, signed for the session's login with the approval key, repeating its
    video and manifest hashes, at the gate's own next path."""
    doc = record(tree)
    head = put_explanation(tree, doc)
    publish(h, tree)
    r = approve(h, "code_alice", head)
    assert r.json()["path"] == f"{EXPLANATION_DIR}/signed/{head}-1.yaml", r.text
    assert r.json()["branch"].startswith("append/")
    sig = landed(h, tree, r, "explanation-signature/v1")
    assert (sig["explanation"], sig["target"], sig["signer"]) == (head, TARGET, "alice")
    assert (sig["video"], sig["manifest"]) == (doc["media"]["video"], doc["media"]["manifest"])
    assert sig["affirmation"] == explanations.AFFIRMATION
    assert (sig["via"], sig["date"]) == ("approval-key", "2026-09-09")
    verifies(sig, approval[1])


def test_a_curator_signs_and_the_next_signature_is_numbered(h: Harness, tree: Path) -> None:
    head = put_explanation(tree, record(tree))
    publish(h, tree)
    first = approve(h, "code_alice", head)
    path = first.json()["path"]
    (tree / path).parent.mkdir(parents=True, exist_ok=True)
    (tree / path).write_text(h.githost.pushes[-1].files[path], encoding="utf-8")
    publish(h, tree)
    r = approve(h, "code_owner", head)
    assert r.json()["path"].endswith(f"{head}-2.yaml"), r.text
    assert landed(h, tree, r, "explanation-signature/v1")["signer"] == CURATOR


def test_a_superseded_version_is_refused_by_name(h: Harness, tree: Path) -> None:
    first = put_explanation(tree, record(tree))
    second = put_explanation(tree, record(tree, supersedes=first, title="v2"))
    publish(h, tree)
    r = approve(h, "code_alice", first)
    assert r.status_code == 409, r.text
    assert r.json()["error"] == "version-superseded"
    assert r.json()["details"]["head"] == second
    nothing_opened(h)


def test_an_unmerged_version_is_404(h: Harness, tree: Path) -> None:
    put_explanation(tree, record(tree))
    publish(h, tree)
    r = approve(h, "code_alice", "7" * 64)
    assert r.status_code == 404 and r.json()["error"] == "version-unknown", r.text
    nothing_opened(h)


def test_a_non_steward_is_refused(h: Harness, tree: Path) -> None:
    head = put_explanation(tree, record(tree))
    publish(h, tree)
    r = approve(h, "code_carol", head)
    assert r.status_code == 403 and r.json()["error"] == "not-steward-or-curator", r.text
    nothing_opened(h)


@pytest.mark.parametrize("over", [{"node": LEMMA}, {"sections": ["whole"]}])
def test_an_explanation_approval_names_no_node_and_no_sections(
    h: Harness, tree: Path, over: dict[str, Any]
) -> None:
    head = put_explanation(tree, record(tree))
    publish(h, tree)
    r = approve(h, "code_alice", head, **over)
    assert r.status_code == 400 and r.json()["error"] == "arguments-invalid", r.text
    assert r.json()["details"]["field"] == next(iter(over)), r.text  # not the kind
    nothing_opened(h)
