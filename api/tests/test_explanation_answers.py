"""F39-T2 / AC3 (R4; D-3, D-35 v3.56): ``POST /explanations/answers`` and its MCP operation.

An answer is a short clip that answers one question about one line of a target's explanation
video: one ``explanation-answer/v1`` file at ``targets/<id>/explanation/answers/<sha256>.yaml``,
named for its bytes, appended by pull request for the bearer's identity as an explanation is.
Everything a merge would refuse that the service can see is refused first, with no branch pushed
and no pull request opened: the schema, the record's own structure, its target, an author that
is not the bearer, a root that is not proved, a statement the target lacks or at another hash
(read from the published ``graph.json``), a pin to a version of the explanation that is not on
the record or to a row that version lacks, and a ``supersedes`` that is not an answer nothing
else supersedes (the shared reader's own rules, ``opn_gate.answers``).
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml
from api_fakes import Harness
from mcp_client import McpClient
from test_approvals_route import harness_over
from test_explanations import (
    EXPLANATION_DIR,
    LEMMA,
    ROOT_NODE,
    publish,
    put_explanation,
    record,
    statement_hash,
    text_of,
)
from test_glosses_route import TARGET, make_keys, make_tree, nothing_opened
from test_mcp_surface import decisions_text
from test_routes import d35_rows

from opn_api import appends, pending, routes
from opn_api.mcp import bijection
from opn_api.mcp.server import TOOLS
from opn_gate import answers, codes, schemas

ANSWERS_DIR = f"{EXPLANATION_DIR}/answers"
ROUTE = "/explanations/answers"
LABEL = f"POST {ROUTE}"
TOOL = "submit_explanation_answer"


@pytest.fixture(scope="module")
def keys(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    return make_keys(tmp_path_factory)


@pytest.fixture
def tree(tmp_path: Path, keys: dict[str, Path]) -> Path:
    return make_tree(tmp_path, keys)


@pytest.fixture
def head(tree: Path) -> str:
    """The target's explanation, merged: two parts, rows ``p1r1`` and ``p2r1``."""
    return put_explanation(tree, record(tree))


@pytest.fixture
def h(tree: Path, head: str) -> Iterator[Harness]:
    for harness in harness_over(tree, {}):
        publish(harness, tree)
        yield harness


def answer(tree: Path, version: str, **over: Any) -> dict[str, Any]:
    """A valid ``explanation-answer/v1`` record of the fixture target, by ``bob``, pinned to the
    theorem's row of ``version``. Synthetic words only."""
    doc: dict[str, Any] = {
        "schema": "explanation-answer/v1",
        "target": TARGET,
        "supersedes": None,
        "author": "bob",
        "drafted_with": "a model through opn-studio",
        "date": "2026-12-04",
        "licence": "CC-BY-4.0",
        "read_at": "a" * 40,
        "at": {"explanation": version, "part": "p2", "row": "p2r1"},
        "question": "Why swap before regrouping, and not after?",
        "asked_by": "drafter",
        "text": "Either order works; swapping first leaves one regrouping, $a \\land b$.",
        "statements": [{"id": ROOT_NODE, "hash": statement_hash(tree, ROOT_NODE)}],
        "voice": {"provider": "example", "voice_id": "v1", "rate": 100},
        "row_pause": 0.5,
        "media": {"video": "4" * 64, "manifest": "5" * 64, "captions": "6" * 64, "seconds": 31.5},
        "rows": [
            {
                "id": "r1",
                "narration": "Regroup first and you swap twice.",
                "screen": "two swaps",
                "context": True,
                "speaks_formula": False,
            },
            {
                "id": "r2",
                "narration": "Swap first and you regroup once.",
                "screen": "one regrouping",
                "context": False,
                "speaks_formula": False,
            },
        ],
    }
    doc.update(over)
    assert schemas.violations(doc, "explanation-answer/v1") == []
    return doc


def put_answer(tree: Path, doc: dict[str, Any]) -> str:
    """An answer written straight into the tree, as a merged one would be; answers its hash."""
    text = text_of(doc).encode()
    digest = hashlib.sha256(text).hexdigest()
    d = tree / ANSWERS_DIR
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{digest}.yaml").write_bytes(text)
    return digest


def post(h: Harness, token: str, body: dict[str, Any]) -> Any:
    return h.client.post(ROUTE, json=body, headers=h.auth(token))


def refused(h: Harness, r: Any, status: int, code: str) -> dict[str, Any]:
    assert r.status_code == status, r.text
    body: dict[str, Any] = r.json()
    assert body["error"] == code, body
    nothing_opened(h)
    return body


# --- AC3: a valid record opens one pull request appending exactly that file ----------------------


def test_a_valid_record_opens_one_pr_appending_exactly_its_hashed_file(
    h: Harness, tree: Path, head: str
) -> None:
    """AC3: one pull request, one file, at explanation/answers/<sha256>.yaml, the bytes sent."""
    token = h.token_for("code_bob", "bob")
    text = text_of(answer(tree, head))
    r = post(h, token, {"target_id": TARGET, "record": text})
    assert r.status_code == 201, r.text
    [push] = h.githost.pushes
    assert push.branch.startswith("append/")
    [path] = list(push.files)
    digest = hashlib.sha256(push.files[path].encode()).hexdigest()
    assert path == f"{ANSWERS_DIR}/{digest}.yaml"
    assert push.files[path] == text  # the record as the studio wrote it, byte for byte
    assert len(h.githost.pulls) == 1
    out = r.json()
    assert (out["path"], out["hash"], out["pr_number"]) == (path, digest, 1)
    assert answers.document(push.files[path].encode())["author"] == "bob"


def test_what_lands_is_an_answer_the_shared_reader_shows_at_its_row(
    h: Harness, tree: Path, head: str
) -> None:
    """The shape that lands (2026-09-10): the pushed file laid over the tree is read by the
    reader the gate and the site share, and shown at the row it was pinned to."""
    token = h.token_for("code_bob", "bob")
    r = post(h, token, {"target_id": TARGET, "record": text_of(answer(tree, head))})
    assert r.status_code == 201, r.text
    [(path, content)] = h.githost.pushes[-1].files.items()
    (tree / path).parent.mkdir(parents=True, exist_ok=True)
    (tree / path).write_text(content, encoding="utf-8")
    target_dir = tree / "targets" / TARGET
    shown = answers.shown(target_dir)
    assert [(s.answer.hash, s.part, s.row) for s in shown.at] == [(r.json()["hash"], "p2", "p2r1")]
    assert shown.held == []


def test_a_record_sent_as_an_object_lands_as_yaml_named_for_its_bytes(
    h: Harness, tree: Path, head: str
) -> None:
    token = h.token_for("code_bob", "bob")
    r = post(h, token, {"target_id": TARGET, "record": answer(tree, head)})
    assert r.status_code == 201, r.text
    [(path, content)] = h.githost.pushes[-1].files.items()
    assert path == f"{ANSWERS_DIR}/{hashlib.sha256(content.encode()).hexdigest()}.yaml"
    assert yaml.safe_load(content) == answer(tree, head)


def test_an_answer_superseding_a_merged_one_opens(h: Harness, tree: Path, head: str) -> None:
    first = put_answer(tree, answer(tree, head))
    publish(h, tree)
    token = h.token_for("code_bob", "bob")
    doc = answer(tree, head, supersedes=first, text="Either order works.")
    r = post(h, token, {"target_id": TARGET, "record": doc})
    assert r.status_code == 201, r.text


def test_an_answer_pinned_to_an_earlier_version_on_the_record_opens(
    h: Harness, tree: Path, head: str
) -> None:
    """R2 asks for a version of the explanation in the tree, not for the current one: whether
    the page shows it at its row is the reader's to say (R3)."""
    put_explanation(tree, record(tree, supersedes=head, title="v2"))
    publish(h, tree)
    token = h.token_for("code_bob", "bob")
    r = post(h, token, {"target_id": TARGET, "record": answer(tree, head)})
    assert r.status_code == 201, r.text


def test_the_submission_is_recorded_as_an_explanation_answer(
    h: Harness, tree: Path, head: str
) -> None:
    token = h.token_for("code_bob", "bob")
    r = post(h, token, {"target_id": TARGET, "record": answer(tree, head)})
    assert r.status_code == 201, r.text
    found = h.store.get_submission(r.json()["id"])
    assert found is not None
    assert (found.kind, found.target_id, found.node_id) == ("explanation-answer", TARGET, None)
    assert found.kind in pending.SUBMISSION_KINDS
    # the pull request says what the gate checks for this kind, not the default line
    assert "explanation answer" in appends.APPEND_CHECKS
    assert appends.APPEND_CHECKS["explanation answer"] in h.githost.pulls[0].body


# --- AC3: a refused record opens nothing -----------------------------------------------------


def test_a_record_that_fails_the_schema_is_refused(h: Harness, tree: Path, head: str) -> None:
    token = h.token_for("code_bob", "bob")
    bad = answer(tree, head)
    bad["rows"] = []
    refused(h, post(h, token, {"target_id": TARGET, "record": bad}), 400, "record-invalid")
    refused(
        h, post(h, token, {"target_id": TARGET, "record": "a: [unclosed"}), 400, "record-invalid"
    )
    # an explanation is not an answer: the record declares the schema it is checked against
    body = refused(
        h, post(h, token, {"target_id": TARGET, "record": record(tree)}), 400, "record-invalid"
    )
    assert "explanation-answer/v1" in body["message"]


def test_an_author_other_than_the_bearer_is_refused(h: Harness, tree: Path, head: str) -> None:
    token = h.token_for("code_bob", "bob")
    body = refused(
        h,
        post(h, token, {"target_id": TARGET, "record": answer(tree, head, author="carol")}),
        403,
        "author-not-bearer",
    )
    assert "bob" in body["message"] and "answer" in body["message"]


def test_a_pseudonym_spelled_like_a_steward_s_login_is_refused(
    h: Harness, tree: Path, head: str
) -> None:
    token = h.token_for("code_carol", "Alice")  # carol, under the steward's login in other case
    refused(
        h,
        post(h, token, {"target_id": TARGET, "record": answer(tree, head, author="Alice")}),
        403,
        "author-names-another",
    )


def test_a_record_of_another_target_is_refused(h: Harness, tree: Path, head: str) -> None:
    token = h.token_for("code_bob", "bob")
    body = refused(
        h,
        post(h, token, {"target_id": TARGET, "record": answer(tree, head, target="erdos-1")}),
        400,
        "explanation-target-differs",
    )
    assert "answer" in body["message"]


def test_a_record_breaking_its_own_structure_rules_is_refused(
    h: Harness, tree: Path, head: str
) -> None:
    """R2 before any pull request, by the gate's own rule (``answers.structure_problems``): a
    repeated row id, and a row that is not a row of the part named."""
    token = h.token_for("code_bob", "bob")
    doc = answer(tree, head)
    doc["rows"].append(dict(doc["rows"][0]))
    body = refused(h, post(h, token, {"target_id": TARGET, "record": doc}), 400, "answer-structure")
    assert "r1 repeats" in body["message"]
    doc = answer(tree, head, at={"explanation": head, "part": "p1", "row": "p2r1"})
    refused(h, post(h, token, {"target_id": TARGET, "record": doc}), 400, "answer-structure")


def test_an_open_root_is_refused(h: Harness, tree: Path, head: str) -> None:
    publish(h, tree, root_status="ready")
    token = h.token_for("code_bob", "bob")
    body = refused(
        h,
        post(h, token, {"target_id": TARGET, "record": answer(tree, head)}),
        409,
        "explanation-root-unproved",
    )
    assert ROOT_NODE in body["message"] and "answer" in body["message"]


def test_a_statement_the_target_lacks_is_refused(h: Harness, tree: Path, head: str) -> None:
    doc = answer(tree, head, statements=[{"id": "no-such-node", "hash": "4" * 64}])
    token = h.token_for("code_bob", "bob")
    body = refused(
        h,
        post(h, token, {"target_id": TARGET, "record": doc}),
        400,
        "explanation-statement-unknown",
    )
    assert body["details"]["statement"] == "no-such-node"


def test_a_statement_with_another_hash_is_refused(h: Harness, tree: Path, head: str) -> None:
    doc = answer(tree, head, statements=[{"id": LEMMA, "hash": "5" * 64}])
    token = h.token_for("code_bob", "bob")
    body = refused(
        h,
        post(h, token, {"target_id": TARGET, "record": doc}),
        409,
        "explanation-hash-differs",
    )
    assert body["details"]["published"] == statement_hash(tree, LEMMA)


def test_an_answer_with_no_statements_is_about_context_alone(
    h: Harness, tree: Path, head: str
) -> None:
    """The schema lets ``statements`` be empty (every row is context); nothing is checked."""
    token = h.token_for("code_bob", "bob")
    r = post(h, token, {"target_id": TARGET, "record": answer(tree, head, statements=[])})
    assert r.status_code == 201, r.text


def test_a_pin_to_a_version_that_is_not_on_the_record_is_refused(
    h: Harness, tree: Path, head: str
) -> None:
    token = h.token_for("code_bob", "bob")
    doc = answer(tree, "7" * 64)
    body = refused(
        h, post(h, token, {"target_id": TARGET, "record": doc}), 409, "answer-explanation-absent"
    )
    assert body["details"]["explanation"] == "7" * 64


def test_a_target_with_no_explanation_takes_no_answer(tree: Path) -> None:
    for harness in harness_over(tree, {}):
        publish(harness, tree)
        token = harness.token_for("code_bob", "bob")
        doc = answer(tree, "7" * 64)
        refused(
            harness,
            post(harness, token, {"target_id": TARGET, "record": doc}),
            409,
            "answer-explanation-absent",
        )


def test_a_pin_to_a_row_the_version_lacks_is_refused(h: Harness, tree: Path, head: str) -> None:
    token = h.token_for("code_bob", "bob")
    doc = answer(tree, head, at={"explanation": head, "part": "p2", "row": "p2r9"})
    body = refused(
        h, post(h, token, {"target_id": TARGET, "record": doc}), 400, "answer-row-unknown"
    )
    assert (body["details"]["part"], body["details"]["row"]) == ("p2", "p2r9")
    doc = answer(tree, head, at={"explanation": head, "part": "p9", "row": "p9r1"})
    refused(h, post(h, token, {"target_id": TARGET, "record": doc}), 400, "answer-row-unknown")


def test_supersedes_must_be_a_merged_answer_nothing_else_supersedes(
    h: Harness, tree: Path, head: str
) -> None:
    token = h.token_for("code_bob", "bob")
    # an answer that is not merged at all
    body = refused(
        h,
        post(h, token, {"target_id": TARGET, "record": answer(tree, head, supersedes="8" * 64)}),
        409,
        "answer-supersedes-unknown",
    )
    assert body["details"]["supersedes"] == "8" * 64
    # an answer another answer already supersedes
    first = put_answer(tree, answer(tree, head))
    second = put_answer(tree, answer(tree, head, supersedes=first, text="Second."))
    publish(h, tree)
    body = refused(
        h,
        post(
            h,
            token,
            {"target_id": TARGET, "record": answer(tree, head, supersedes=first, text="Third.")},
        ),
        409,
        "answer-fork",
    )
    assert body["details"]["rival"] == second


def test_an_unknown_target_and_malformed_requests_are_refused(
    h: Harness, tree: Path, head: str
) -> None:
    token = h.token_for("code_bob", "bob")
    doc = answer(tree, head)
    refused(h, post(h, token, {"target_id": "nope", "record": doc}), 404, "target-unknown")
    refused(h, post(h, token, {"record": doc}), 400, "target-id-missing")
    body = refused(h, post(h, token, {"target_id": TARGET}), 400, "record-invalid")
    assert "explanation-answer/v1" in body["message"]
    refused(
        h, post(h, token, {"target_id": TARGET, "record": doc, "extra": 1}), 400, "unknown-field"
    )


def test_no_bearer_is_401(h: Harness, tree: Path, head: str) -> None:
    r = h.client.post(ROUTE, json={"target_id": TARGET, "record": answer(tree, head)})
    assert r.status_code == 401
    nothing_opened(h)


# --- the route table, D-35's row, the catalog ----------------------------------------------------


def test_the_route_is_an_authenticated_write_naming_d35_s_row() -> None:
    (spec,) = [r for r in routes.ROUTES if r.label == LABEL]
    assert spec.write and spec.authenticated and not spec.web and spec.feature == "F39"
    assert spec.d35 == LABEL and LABEL in d35_rows()  # D-35 v3.56 names the endpoint
    assert LABEL in routes.PURPOSES
    # matched before nothing: the path is its own, not a parameter of POST /explanations
    assert [r.label for r in routes.ROUTES if r.path == ROUTE] == [LABEL]


@pytest.mark.parametrize(
    "code",
    [
        "answer-structure",
        "answer-explanation-absent",
        "answer-row-unknown",
        "answer-supersedes-unknown",
        "answer-fork",
    ],
)
def test_the_gate_s_answer_codes_the_service_also_emits_say_both(code: str) -> None:
    """The service refuses by the gate's own rule before anything opens, so the catalog says an
    agent meets the code from either (``opn_gate.codes``: ``both``)."""
    assert codes.CATALOG[code].source == "both"
    assert codes.CATALOG[code].remedy


# --- the MCP operation ---------------------------------------------------------------------------


def test_the_tool_maps_to_its_route_and_quotes_d35() -> None:
    declared = {t.name: t for t in TOOLS}
    assert TOOL in declared and declared[TOOL].write
    row = bijection.BY_TOOL[TOOL]
    assert row.kind == "write" and row.plain == (LABEL,) and row.routes == (LABEL,)
    d35 = decisions_text('id="d-35"', 'id="d-36"')
    assert re.sub(r"\s+", "", row.d28) in d35
    assert bijection.problems({t.name for t in TOOLS}, {r.label for r in routes.ROUTES}) == []


def test_the_tool_is_the_route_body_for_body(h: Harness, tree: Path, head: str) -> None:
    token = h.token_for("code_bob", "bob")
    text = text_of(answer(tree, head))
    client = McpClient(h)
    out = client.ok(TOOL, {"target_id": TARGET, "record": text}, token=token)
    assert out["status"] == 201, out
    [(path, content)] = h.githost.pushes[-1].files.items()
    assert content == text
    assert out["body"]["path"] == path == f"{ANSWERS_DIR}/{out['body']['hash']}.yaml"
    again = client.failed(
        TOOL,
        {"target_id": TARGET, "record": answer(tree, head, supersedes="8" * 64)},
        token=token,
    )
    assert again["status"] == 409 and again["body"]["error"] == "answer-supersedes-unknown"
    assert len(h.githost.pushes) == 1
    assert client.call(TOOL, {"target_id": TARGET, "record": text}).isError  # no bearer
