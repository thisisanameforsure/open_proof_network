"""F35-T8 (R12; D-28, D-35, D-37 v3.53): ``POST /groupings`` and ``POST /groupings/signatures``.

A grouping is submitted like an explainer: the service writes ``author`` from the token, names
the file for its own bytes and opens one ``append/`` pull request, after the gate's own grouping
check (F35-R9) has passed over a scratch tree of the files it reads. Every refusal of that check
is the service's structured error and nothing opens (F13-T21's rule). A signed-in active steward
of the target or a listed curator signs a grouping with the network's approval key (``via:
approval-key``), as an explainer is approved; anyone else is 403. The two MCP operations are the
two routes, body for body.
"""

from __future__ import annotations

import copy
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml
from api_fakes import Harness
from grouping_support import (
    IMPORT,
    edited,
    grouping_doc,
    write_declarations,
    write_grouping,
    write_source,
)
from mcp_client import McpClient
from test_glosses_route import CURATOR, NODE, SERVICE, TARGET, make_keys, make_tree, nothing_opened
from test_glosses_route import serve as serve_tree
from test_literature_confirm_route import harness_over, verifies
from test_mcp_surface import decisions_text
from test_routes import d35_rows
from test_web_session import sign_in, web_headers

from opn_api import auth, identity, routes
from opn_api.mcp import bijection, results
from opn_api.mcp.server import TOOLS
from opn_api.store import Identity
from opn_gate import groupings, modes, schemas
from opn_gate.paths import Change
from opn_gate.signer import SshKeygenSigner

ROUTE = "/groupings"
SIGN_ROUTE = "/groupings/signatures"
SUBMIT, SIGN = "submit_grouping", "sign_grouping"
STEWARD = "alice"
DIR = f"targets/{TARGET}/groupings"
SERVICE_FIELDS = ("schema", "target", "author", "date")
BY_NAME = {t.name: t for t in TOOLS}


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


@pytest.fixture
def tree(tmp_path: Path, keys: dict[str, Path]) -> Path:
    """The propositional fixture, alice a steward and the owner a curator, with the declaration
    index of one import and the paper held as a source."""
    root = make_tree(tmp_path, keys)
    write_declarations(root)
    write_source(root)
    return root


@pytest.fixture
def h(tree: Path, approval: tuple[str, str]) -> Iterator[Harness]:
    yield from harness_over(tree, {"OPN_API_APPROVAL_SIGNING_KEY": approval[0]})


def request_of(doc: dict[str, Any] | None = None) -> dict[str, Any]:
    """What a contributor sends: the record without the four fields the service writes."""
    doc = grouping_doc() if doc is None else doc
    body = {k: copy.deepcopy(v) for k, v in doc.items() if k not in SERVICE_FIELDS}
    return {"target_id": TARGET, **body}


def post(h: Harness, token: str, body: dict[str, Any]) -> Any:
    return h.client.post(ROUTE, json=body, headers=h.auth(token))


def landed(h: Harness, root: Path, tmp_path: Path) -> list[str]:
    """The shape that lands: the pushed file laid over the graph, classified and checked by the
    gate as the merge will, opened by the service's login."""
    out = tmp_path / "landed"
    shutil.rmtree(out, ignore_errors=True)
    shutil.copytree(root, out)
    changes = []
    for path, content in h.githost.pushes[-1].files.items():
        dest = out / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(content, encoding="utf-8")
        changes.append(Change("A", path))
    classification = modes.classify(
        changes, author=SERVICE, curators=modes.load_curators(out), graph_root=out
    )
    assert classification.mode == "explainer", classification.as_dict()
    return [d.code for d in modes.check(out, classification)]


# --- the write ------------------------------------------------------------------------------------


def test_a_grouping_opens_an_append_pr_with_its_hashed_file(
    h: Harness, tree: Path, tmp_path: Path
) -> None:
    token = h.token_for("code_bob", "bob")
    r = post(h, token, request_of())
    assert r.status_code == 201, r.text
    [push] = h.githost.pushes
    assert push.branch.startswith("append/")
    [(path, content)] = push.files.items()
    digest = schemas.content_hash(content.encode())
    assert path == f"{DIR}/{digest}.yaml"
    out = r.json()
    assert out["hash"] == digest and out["path"] == path
    assert out["pr_url"].endswith("/pull/1") and out["pr_number"] == 1
    doc = yaml.safe_load(content)
    assert schemas.violations(doc, "grouping/v2") == []
    assert (doc["schema"], doc["target"]) == ("grouping/v2", TARGET)
    assert doc["author"] == "bob" and doc["date"] == "2026-09-09"
    sent = grouping_doc()
    assert {k: doc[k] for k in doc if k not in SERVICE_FIELDS} == {
        k: sent[k] for k in sent if k not in SERVICE_FIELDS
    }
    assert landed(h, tree, tmp_path) == []


def test_the_author_is_the_tokens_and_no_field_can_say_otherwise(h: Harness) -> None:
    token = h.token_for("code_bob", "bob")
    for field, value in (("author", "alice"), ("date", "2020-01-01"), ("schema", "grouping/v2")):
        r = post(h, token, request_of() | {field: value})
        assert r.status_code == 400, (field, r.text)
    nothing_opened(h)


def test_the_submission_is_watchable_under_its_own_kind(h: Harness) -> None:
    out = post(h, h.token_for("code_bob", "bob"), request_of()).json()
    r = h.client.get(f"/submissions/{out['pr_number']}")
    assert r.status_code == 200, r.text
    assert r.json()["submission"]["kind"] == "grouping"


def test_a_superseding_grouping_opens_too(h: Harness, tree: Path, tmp_path: Path) -> None:
    first, _ = write_grouping(tree)
    serve_tree(h, tree)
    r = post(h, h.token_for("code_bob", "bob"), request_of() | {"supersedes": first})
    assert r.status_code == 201, r.text
    assert landed(h, tree, tmp_path) == []


def test_no_token_is_401_and_an_unknown_target_404(h: Harness) -> None:
    assert h.client.post(ROUTE, json=request_of()).status_code == 401
    r = post(h, h.token_for("code_bob", "bob"), request_of() | {"target_id": "no-such-target"})
    assert r.status_code == 404 and r.json()["error"] == "target-unknown"
    nothing_opened(h)


# --- every refusal of the gate's check, before any pull request (F13-T21) -------------------------

BASE = grouping_doc()
CITED_ONLY = edited(
    edited(
        edited(BASE, None, "documents", 0, "source"),
        {"document": "alon", "section": "2", "quote": "the choice number"},
        "groups", 0, "anchor",
    ),
    {"document": "alon", "page": 3},
    "groups", 1, "anchor",
)  # fmt: skip
HUGE = edited(
    BASE,
    [
        {**BASE["groups"][1], "id": f"g{i}", "title": "T" * 200, "summary": "s" * 600,
         "anchor": None}
        for i in range(500)
    ],
    "groups",
)  # fmt: skip
REFUSED: list[tuple[str, dict[str, Any]]] = [
    ("grouping-invalid", edited(BASE, "nonsense", "groups", 0, "kind")),
    ("grouping-invalid", edited(BASE, "", "title")),
    ("grouping-member-unknown", edited(BASE, [{"node": "no-such-node"}], "groups", 0, "members")),
    (
        "grouping-member-unknown",
        edited(BASE, [{"import": IMPORT, "declaration": "No.such"}], "groups", 0, "members"),
    ),
    ("grouping-member-twice", edited(BASE, [{"node": NODE}], "groups", 1, "members")),
    ("grouping-parent-unknown", edited(BASE, "nope", "groups", 2, "parent")),
    ("grouping-parent-cycle", edited(BASE, "counting", "groups", 0, "parent")),
    ("grouping-group-empty", edited(BASE, "part", "groups", 1, "coverage")),
    ("grouping-reference-unknown", edited(BASE, "other", "groups", 0, "anchor", "document")),
    ("grouping-source-unknown", edited(BASE, "e" * 64, "documents", 0, "source")),
    ("grouping-anchor-unresolved", edited(BASE, "no-such-label", "groups", 0, "anchor", "label")),
    ("grouping-quote-unresolved", edited(BASE, "not in the paper", "groups", 0, "anchor", "quote")),
    ("grouping-quote-forbidden", CITED_ONLY),
    ("grouping-leads-uncompared", edited(BASE, BASE["comparisons"][:1], "comparisons")),
    ("grouping-supersedes-unknown", edited(BASE, "f" * 64, "supersedes")),
    ("grouping-too-large", HUGE),
]


IDS = [f"{i}-{code}" for i, (code, _) in enumerate(REFUSED)]


@pytest.mark.parametrize(("code", "doc"), REFUSED, ids=IDS)
def test_each_refusal_of_the_gates_check_is_an_error_and_nothing_opens(
    h: Harness, code: str, doc: dict[str, Any]
) -> None:
    r = post(h, h.token_for("code_bob", "bob"), request_of(doc))
    assert r.status_code == 400, r.text
    out = r.json()
    assert out["error"] == code, out
    assert code in {p["code"] for p in out["details"]["problems"]}
    nothing_opened(h)


def test_the_refusals_tested_are_the_gates_whole_list() -> None:
    """Every code ``groupings.check_record`` can give is driven above (or just below): a code
    added to the check without a case here fails this."""
    source = Path(groupings.__file__).read_text(encoding="utf-8")
    start, end = source.index("def refuse("), source.index("# --- signatures (R10)")
    import re  # noqa: PLC0415

    emitted = set(re.findall(r'"(grouping-[a-z-]+)"', source[start:end]))
    assert emitted == {c for c, _ in REFUSED} | {"grouping-superseded"}


def test_superseding_what_another_already_supersedes_is_409(h: Harness, tree: Path) -> None:
    """A race the second loses, as ``record-not-head`` is for a gloss."""
    first, _ = write_grouping(tree)
    write_grouping(tree, grouping_doc(title="The correction", supersedes=first))
    serve_tree(h, tree)
    r = post(h, h.token_for("code_bob", "bob"), request_of() | {"supersedes": first})
    assert r.status_code == 409 and r.json()["error"] == "grouping-superseded", r.text
    nothing_opened(h)


def test_a_pseudonym_spelled_like_a_stewards_login_must_have_proved_it(h: Harness) -> None:
    """The explainer route's rule (F20-T6): a record whose author reads as the steward's is
    written only for the identity that proved that login."""
    r = post(h, h.token_for("code_bob", STEWARD), request_of())
    assert r.status_code == 403 and r.json()["error"] == "author-names-another", r.text
    nothing_opened(h)


# --- the signature route --------------------------------------------------------------------------


@pytest.fixture
def merged(h: Harness, tree: Path) -> str:
    """One grouping on the record."""
    digest, _ = write_grouping(tree)
    serve_tree(h, tree)
    return digest


def sign_body(digest: str, **over: Any) -> dict[str, Any]:
    return {"target_id": TARGET, "grouping": digest} | over


def post_sign(h: Harness, cookie: str, doc: dict[str, Any]) -> Any:
    return h.client.post(SIGN_ROUTE, json=doc, headers=web_headers(cookie))


def signature_landed(h: Harness, tree: Path, response: Any) -> tuple[Path, dict[str, Any]]:
    assert response.status_code == 201, response.text
    push = h.githost.pushes[-1]
    path = response.json()["path"]
    assert list(push.files) == [path]
    over = tree.parent / "landed-signature"
    shutil.rmtree(over, ignore_errors=True)
    shutil.copytree(tree, over)
    (over / path).parent.mkdir(parents=True, exist_ok=True)
    (over / path).write_text(push.files[path], encoding="utf-8")
    return over, dict(schemas.load_yaml(over / path, "grouping-signature/v1"))


def test_a_steward_signs_a_grouping_with_the_approval_key(
    h: Harness, tree: Path, merged: str, approval: tuple[str, str]
) -> None:
    r = post_sign(h, sign_in(h, "code_alice"), sign_body(merged))
    out = r.json()
    assert set(out) == {"pr_number", "pr_url", "branch", "path"}, out
    assert out["branch"].startswith("append/")
    assert out["path"] == f"{DIR}/signed/{merged}-1.yaml"
    over, doc = signature_landed(h, tree, r)
    assert (doc["signer"], doc["via"], doc["date"]) == (STEWARD, "approval-key", "2026-09-09")
    assert (doc["target"], doc["grouping"]) == (TARGET, merged)
    assert doc["affirmation"] == groupings.AFFIRMATION
    verifies(doc, approval[1])
    # the gate's own reading of the landed file: valid, and it counts for the grouping it names
    target_dir = over / "targets" / TARGET
    assert groupings.signature_problems(out["path"], doc, target_dir, SshKeygenSigner()) == []
    counted = groupings.valid_signatures(target_dir, SshKeygenSigner())[merged]
    assert [s.signer for s in counted] == [STEWARD]
    assert h.githost.pushes[-1].author is not None
    assert h.githost.pushes[-1].author.name == STEWARD


def test_a_curator_signs_and_the_next_signature_takes_the_next_number(
    h: Harness, tree: Path, merged: str, keys: dict[str, Path], approval: tuple[str, str]
) -> None:
    groupings.sign(
        tree / "targets" / TARGET, merged, target_id=TARGET, signer_login=STEWARD,
        date="2026-11-29", key_path=keys[STEWARD], signer=SshKeygenSigner(),
    )  # fmt: skip
    serve_tree(h, tree)
    r = post_sign(h, sign_in(h, "code_owner"), sign_body(merged))
    assert r.json()["path"] == f"{DIR}/signed/{merged}-2.yaml", r.text
    _, doc = signature_landed(h, tree, r)
    assert doc["signer"] == CURATOR
    verifies(doc, approval[1])


def test_a_bearer_with_a_github_login_signs_too(h: Harness, tree: Path, merged: str) -> None:
    token = h.token_for("code_alice", "alice-p")
    r = h.client.post(SIGN_ROUTE, json=sign_body(merged), headers=h.auth(token))
    _, doc = signature_landed(h, tree, r)
    assert doc["signer"] == STEWARD


def test_the_signature_is_watchable_under_its_own_kind(h: Harness, merged: str) -> None:
    out = post_sign(h, sign_in(h, "code_alice"), sign_body(merged)).json()
    r = h.client.get(f"/submissions/{out['pr_number']}")
    assert r.status_code == 200, r.text
    assert r.json()["submission"]["kind"] == "grouping-signature"


def test_a_login_that_is_neither_steward_nor_curator_is_403(h: Harness, merged: str) -> None:
    r = post_sign(h, sign_in(h, "code_carol"), sign_body(merged))
    assert r.status_code == 403 and r.json()["error"] == "not-steward-or-curator", r.text
    nothing_opened(h)


def test_a_tutorial_identity_has_no_login_to_sign_with(h: Harness, merged: str) -> None:
    held = Identity(
        "01TUTORIAL", "tutor", "tutorial", "job-1", "2026-09-09T12:00:00Z", identity.DCO_VERSION
    )
    h.store.put_identity(held)
    raw, _ = auth.new_session(h.context, held.id)
    r = post_sign(h, raw, sign_body(merged))
    assert r.status_code == 403 and r.json()["error"] == "github-login-required", r.text
    nothing_opened(h)


def test_no_session_and_no_bearer_is_401(h: Harness, merged: str) -> None:
    assert h.client.post(SIGN_ROUTE, json=sign_body(merged)).status_code == 401
    nothing_opened(h)


def test_a_grouping_that_is_not_on_the_record_is_404(h: Harness, merged: str) -> None:
    r = post_sign(h, sign_in(h, "code_alice"), sign_body("f" * 64))
    assert r.status_code == 404 and r.json()["error"] == "grouping-absent", r.text
    nothing_opened(h)


@pytest.mark.parametrize(
    "over",
    [{"grouping": "not-a-hash"}, {"grouping": None}, {"target_id": "Not An Id"}],
)
def test_bad_arguments_are_400(h: Harness, merged: str, over: dict[str, Any]) -> None:
    r = post_sign(h, sign_in(h, "code_alice"), sign_body(merged, **over))
    assert r.status_code == 400, r.text
    nothing_opened(h)


def test_without_the_approval_key_the_signature_route_is_503(tree: Path) -> None:
    digest, _ = write_grouping(tree)
    for h in harness_over(tree, {}):
        r = post_sign(h, sign_in(h, "code_alice"), sign_body(digest))
        assert r.status_code == 503 and r.json()["error"] == "approval-key-missing", r.text
        nothing_opened(h)


# --- the routes table, D-35 and the MCP operations ------------------------------------------------

ROWS = {SUBMIT: f"POST {ROUTE}", SIGN: f"POST {SIGN_ROUTE}"}


def test_each_route_names_its_d35_row_and_each_operation_its_route() -> None:
    by_label = {r.label: r for r in routes.ROUTES}
    for tool, label in ROWS.items():
        assert label in by_label, label
        spec = by_label[label]
        assert spec.write and spec.authenticated and spec.feature == "F35"
        assert spec.d35 == label and label in d35_rows()  # D-35 v3.53 names the endpoint
        assert label in routes.PURPOSES
        assert tool in BY_NAME and BY_NAME[tool].write
        row = bijection.BY_TOOL[tool]
        assert row.kind == "write" and row.plain == (label,) and row.routes == (label,)
        assert tool in results.known()
    # the signature takes the site's session as an approval does; the write is a bearer's alone
    assert by_label[ROWS[SIGN]].web and not by_label[ROWS[SUBMIT]].web


def test_the_rows_quote_d35_verbatim() -> None:
    import re  # noqa: PLC0415

    d35 = decisions_text('id="d-35"', 'id="d-36"')
    for tool in ROWS:
        assert tool in bijection.BY_TOOL, tool
        assert re.sub(r"\s+", "", bijection.BY_TOOL[tool].d28) in d35, tool


def test_submit_grouping_is_the_route_body_for_body(h: Harness, tree: Path, tmp_path: Path) -> None:
    token = h.token_for("code_bob", "bob")
    args = {k: v for k, v in request_of().items() if v is not None}
    out = McpClient(h).ok(SUBMIT, args, token=token)
    assert out["status"] == 201, out
    [(path, content)] = h.githost.pushes[-1].files.items()
    assert out["body"]["path"] == path == f"{DIR}/{schemas.content_hash(content.encode())}.yaml"
    assert yaml.safe_load(content)["author"] == "bob"
    assert landed(h, tree, tmp_path) == []
    refused = McpClient(h).failed(
        SUBMIT, args | {"title": "Another", "supersedes": "f" * 64}, token=token
    )
    assert refused["status"] == 400 and refused["body"]["error"] == "grouping-supersedes-unknown"
    assert len(h.githost.pushes) == 1


def test_sign_grouping_is_the_route_and_asks_for_a_bearer(
    h: Harness, tree: Path, merged: str
) -> None:
    client = McpClient(h)
    unauthenticated = client.call(SIGN, sign_body(merged))
    assert unauthenticated.isError
    out = client.ok(SIGN, sign_body(merged), token=h.token_for("code_alice", "alice-p"))
    assert out["status"] == 201 and out["body"]["path"] == f"{DIR}/signed/{merged}-1.yaml"
    stranger = client.failed(SIGN, sign_body(merged), token=h.token_for("code_bob", "bob"))
    assert stranger["status"] == 403 and stranger["body"]["error"] == "not-steward-or-curator"
    assert len(h.githost.pushes) == 1
