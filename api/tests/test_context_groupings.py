"""F35-T8 / AC6 (the bundle's half): a node's context bundle carries the shown grouping, the
documents it anchors to and the target's imports, and the gate's builder and the service's give
the same bytes (R12; D-28, D-37 v3.53; F10-Q7).

The gate renders ``CONTEXT.json`` beside ``groupings.json`` in one pass; the service derives the
bundle over the host when a graph carries none. Both read the product and the records through
one ``context.Reader``, so the test is the equality of the two. A target with no grouping and no
import gains no key: its bundle is today's but for the schema string.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml
from api_fakes import Harness, make_harness
from grouping_support import (
    DATE,
    IMPORT,
    NODE,
    PAPER_SHA,
    SIGNER,
    STEWARD,
    grouping_doc,
    leads_comparison,
    make_keys,
    prepared,
    target_dir,
    write_grouping,
)
from harness import TARGET, copy_graph
from mcp_client import McpClient
from test_glosses_route import serve
from test_import_mode import record as import_record
from test_products import RENDERED, generate

from opn_gate import context, demarcate, groupings, products, schemas

CONTEXT_PATH = f"targets/{TARGET}/nodes/{NODE}/CONTEXT.json"
IMPORT_DIR = f"targets/{TARGET}/imports/{IMPORT}"
TREE = "c" * 64
NEW_KEYS = {"grouping", "imports"}


@pytest.fixture(scope="module")
def keys(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    return make_keys(tmp_path_factory.mktemp("context-groupings-keys"))


def write_import(root: Path, *, attested: bool = True) -> None:
    """The import's record beside the fixture's declaration index, and the job's attestation."""
    doc = import_record(target=TARGET, name=IMPORT, tree_sha256=TREE)
    assert schemas.violations(doc, "import/v1") == []
    where = root / IMPORT_DIR
    where.mkdir(parents=True, exist_ok=True)
    (where / "import.yaml").write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    if not attested:
        return
    attestation = {
        "schema": "import-attestation/v1",
        "target": TARGET,
        "import": IMPORT,
        "tree_sha256": TREE,
        "lean_toolchain": "leanprover/lean4:v4.33.1",
        "mathlib_sha": None,
        "image_digest": None,
        "network_commit": "9" * 40,
        "graph_commit": "5" * 40,
        "modules": [{"module": "Dev", "olean_sha256": "d" * 64}],
        "entry_theorems": [{"name": "Dev.two_eq", "axioms": ["propext"]}],
        "wall_s": 5,
        "peak_memory_mib": 3000,
        "runner": "hosted",
        "signature": {
            "kind": "none",
            "key_id": None,
            "value": None,
            "timestamp": f"{DATE}T00:00:00Z",
        },
    }
    assert schemas.violations(attestation, "import-attestation/v1") == []
    (where / "attestation.json").write_bytes(schemas.canonical_json(attestation))


def sign(root: Path, digest: str, keys: dict[str, Path]) -> None:
    groupings.sign(
        target_dir(root), digest, target_id=TARGET, signer_login=STEWARD, date=DATE,
        key_path=keys[STEWARD], signer=SIGNER,
    )  # fmt: skip


def rendered(root: Path) -> products.Products:
    """The products, written into the tree as the post-merge job commits them."""
    prod = generate(root)
    for rel, data in prod.files.items():
        dest = root / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
    return prod


def bundle(prod: products.Products) -> dict[str, Any]:
    doc: dict[str, Any] = json.loads(prod.files[Path(CONTEXT_PATH)])
    return doc


@pytest.fixture
def root(tmp_path: Path, keys: dict[str, Path]) -> Path:
    tree = prepared(tmp_path, keys)
    write_import(tree)
    return tree


# --- the gate's builder ---------------------------------------------------------------------------


def test_the_bundle_carries_the_shown_grouping_its_documents_and_the_imports(
    root: Path, keys: dict[str, Path]
) -> None:
    digest, _ = write_grouping(root)
    sign(root, digest, keys)
    doc = bundle(rendered(root))
    assert doc["schema"] == "context/v13" == context.SCHEMA
    assert schemas.violations(doc, "context/v13") == []
    path = f"targets/{TARGET}/groupings/{digest}.yaml"
    grouping = doc["grouping"]
    assert grouping["hash"] == digest and grouping["path"] == path
    assert grouping["title"] == demarcate.wrap("Alon's paper against the Lean", path)
    assert grouping["author"] == "fable-1129-map"
    assert grouping["signed"] is True
    assert grouping["signers"] == [{"signer": STEWARD, "date": DATE}]
    assert grouping["documents"] == [
        {
            "id": "alon",
            "title": demarcate.wrap("Choice numbers of graphs; a probabilistic approach", path),
            "authors": ["Noga Alon"],
            "url": "https://web.math.princeton.edu/~nalon/PDFS/choice.pdf",
            "source": PAPER_SHA,
        }
    ]
    assert grouping["groups_total"] == 3
    assert grouping["groups"] == [
        {
            "id": "upper-bound",
            "title": demarcate.wrap("Proposition 2.1", path),
            "kind": "statement",
            "parent": None,
            "coverage": "full",
            "anchor": {"document": "alon", "label": "p21"},
            "members": 2,
        },
        {
            "id": "lower-bound",
            "title": demarcate.wrap("Proposition 3.1", path),
            "kind": "statement",
            "parent": None,
            "coverage": "none",
            "anchor": {"document": "alon", "lines": [11, 13]},
            "members": 0,
        },
        {
            "id": "counting",
            "title": demarcate.wrap("Counting lemmas", path),
            "kind": "plumbing",
            "parent": "upper-bound",
            "coverage": "full",
            "anchor": None,
            "members": 1,
        },
    ]
    assert doc["imports"] == [
        {
            "name": IMPORT,
            "title": "A three-module fixture development",
            "entry_theorems": ["Dev.two_eq"],
            "formal_authors": [{"name": "A. Author", "kind": "person"}],
            "informal_authors": ["A. Author"],
            "attested": True,
            "record": f"{IMPORT_DIR}/import.yaml",
            "declarations": f"{IMPORT_DIR}/declarations.json",
        }
    ]


def test_an_unsigned_grouping_is_shown_as_unsigned(root: Path) -> None:
    digest, _ = write_grouping(root)
    grouping = bundle(rendered(root))["grouping"]
    assert grouping["hash"] == digest
    assert grouping["signed"] is False and grouping["signers"] == []


def test_a_signed_grouping_outranks_a_newer_unsigned_one_in_the_bundle(
    root: Path, keys: dict[str, Path]
) -> None:
    """The bundle repeats the product's choice (R10) and never makes one of its own."""
    signed_one, _ = write_grouping(root)
    write_grouping(root, grouping_doc(title="A later reading", date="2026-12-01"))
    sign(root, signed_one, keys)
    prod = rendered(root)
    shown = json.loads(prod.files[Path(f"targets/{TARGET}/groupings.json")])["shown"]
    assert shown == signed_one == bundle(prod)["grouping"]["hash"]


def test_an_import_with_no_attestation_is_not_attested(
    tmp_path: Path, keys: dict[str, Path]
) -> None:
    tree = prepared(tmp_path, keys)
    write_import(tree, attested=False)
    write_grouping(tree)
    [entry] = bundle(rendered(tree))["imports"]
    assert entry["name"] == IMPORT and entry["attested"] is False


def test_a_node_that_declares_an_import_carries_it_without_any_grouping(root: Path) -> None:
    """A target with an import and no grouping: the node's own ``imports`` (meta/v8) names it."""
    meta_path = target_dir(root) / "nodes" / NODE / "META.yaml"
    meta = yaml.safe_load(meta_path.read_text(encoding="utf-8"))
    meta |= {"schema": "meta/v8", "imports": [IMPORT]}
    assert schemas.violations(meta, "meta/v8") == []
    meta_path.write_text(yaml.safe_dump(meta, sort_keys=False), encoding="utf-8")
    doc = bundle(rendered(root))
    assert "grouping" not in doc
    assert [entry["name"] for entry in doc["imports"]] == [IMPORT]


def test_a_target_with_no_grouping_and_no_import_gains_no_key(tmp_path: Path) -> None:
    """Today's bundle but for the schema string: the new keys are absent, never null."""
    prod = generate(copy_graph(tmp_path, publish=True))
    doc = bundle(prod)
    assert doc["schema"] == "context/v13"
    assert NEW_KEYS.isdisjoint(doc)
    v11 = {**doc, "schema": "context/v11"}
    assert schemas.violations(v11, "context/v11") == []


def test_a_large_grouping_stays_inside_the_bundle(root: Path) -> None:
    """Five hundred groups (the record's cap) reach the bundle as a bounded list with the count
    and the record's path, and the bundle still validates under its byte cap."""
    base = grouping_doc(documents=[], comparisons=[leads_comparison("upper-bound")])
    group = {**base["groups"][0], "anchor": None, "members": []}
    group |= {"coverage": "none", "why": "Not in the Lean."}
    base["groups"] = [
        {**group, "id": f"g{i}", "title": "T" * 200, "summary": "s"} for i in range(500)
    ]
    digest, _ = write_grouping(root, base)
    prod = rendered(root)
    assert len(prod.files[Path(CONTEXT_PATH)]) <= context.MAX_BYTES
    grouping = bundle(prod)["grouping"]
    assert grouping["hash"] == digest and grouping["groups_total"] == 500
    assert len(grouping["groups"]) == context.GROUPS_MAX < 500
    assert [g["id"] for g in grouping["groups"]][:2] == ["g0", "g1"]


# --- the service's builder (F10-Q7) ---------------------------------------------------------------


@pytest.fixture
def h() -> Iterator[Harness]:
    harness = make_harness()
    with harness.client:
        yield harness


def test_the_service_derives_the_same_bytes_as_the_gate(
    h: Harness, root: Path, keys: dict[str, Path]
) -> None:
    """AC6: over a host that holds the tree and its products but no ``CONTEXT.json`` for the
    node, ``get_node`` derives the bundle, and it is the gate's file byte for byte (the claims
    block aside, which the tool overlays live)."""
    digest, _ = write_grouping(root)
    sign(root, digest, keys)
    prod = rendered(root)
    gate_bytes = prod.files[Path(CONTEXT_PATH)]
    assert json.loads(prod.files[Path("frontier.json")])["rendered_from"] == RENDERED
    (root / CONTEXT_PATH).unlink()
    serve(h, root)
    served = McpClient(h).ok("get_node", {"node_id": NODE})
    assert served["context_source"] == "derived"
    derived = {**served["context"], "claims": json.loads(gate_bytes)["claims"]}
    assert derived["grouping"]["hash"] == digest and derived["imports"][0]["attested"] is True
    assert schemas.canonical_json(derived) == gate_bytes


def test_the_service_serves_a_committed_bundle_with_the_new_keys(
    h: Harness, root: Path, keys: dict[str, Path]
) -> None:
    """The file as committed is accepted at ``context/v12`` and answered whole."""
    digest, _ = write_grouping(root)
    sign(root, digest, keys)
    prod = rendered(root)
    serve(h, root)
    served = McpClient(h).ok("get_node", {"node_id": NODE})
    assert served["context_source"] == "file"
    committed = json.loads(prod.files[Path(CONTEXT_PATH)])
    assert served["context"]["grouping"] == committed["grouping"]
    assert served["context"]["imports"] == committed["imports"]
