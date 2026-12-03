"""F35-T7 / AC6 (the gate's half): ``targets/<id>/groupings.json`` (R10; D-37 v3.53).

The products publish, for a target with at least one grouping, every grouping with whether it is
superseded and who signed it, which one is shown, and — where the target has imports — the
coverage of the shown one: the declarations of each import in no group, and the groups the
document states and the Lean does not prove. A target with no grouping gains no file.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
import yaml
from grouping_support import (
    IMPORT,
    NODE,
    SIGNER,
    STEWARD,
    grouping_doc,
    leads_comparison,
    make_keys,
    prepared,
    target_dir,
    write_grouping,
)
from harness import TARGET
from test_modes import CURATOR
from test_products import generate, loads

from opn_gate import groupings, schemas

FILE = f"targets/{TARGET}/groupings.json"


@pytest.fixture(scope="module")
def keys(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    return make_keys(tmp_path_factory.mktemp("groupings-product-keys"))


@pytest.fixture
def root(tmp_path: Path, keys: dict[str, Path]) -> Path:
    return prepared(tmp_path, keys)


def sign(root: Path, digest: str, by: str, key: Path) -> None:
    groupings.sign(
        target_dir(root), digest, target_id=TARGET, signer_login=by, date="2026-11-29",
        key_path=key, signer=SIGNER,
    )  # fmt: skip


def test_a_target_with_no_grouping_gains_no_file(root: Path) -> None:
    """So no existing target's products change: the file exists only where a grouping does."""
    prod = generate(root)
    assert Path(FILE) not in prod.files
    assert loads(prod, "info.json")["schemas"]["groupings"] == [1]


def test_a_signed_grouping_is_shown_with_its_signer_and_coverage(
    root: Path, keys: dict[str, Path]
) -> None:
    """AC6: the signed grouping is named as shown, its signer listed, and the declarations of
    the import that sit in no group reported, with the groups not formalized."""
    digest, _ = write_grouping(root)
    sign(root, digest, STEWARD, keys[STEWARD])
    doc = loads(generate(root), FILE)
    assert doc["schema"] == "groupings/v1" and schemas.violations(doc) == []
    assert doc["target"] == TARGET and doc["shown"] == digest
    [entry] = doc["groupings"]
    assert entry == {
        "hash": digest,
        "path": f"groupings/{digest}.yaml",
        "title": "Alon's paper against the Lean",
        "author": "fable-1129-map",
        "drafted_with": "claude-fable-5-2",
        "date": "2026-11-29",
        "supersedes": None,
        "superseded": False,
        "signers": [{"signer": STEWARD, "date": "2026-11-29"}],
    }
    assert doc["coverage"] == {
        "grouping": digest,
        "imports": [
            {
                "import": IMPORT,
                "declarations": 5,
                "unassigned": ["Erdos753.choiceNumber", "Erdos753.unused_helper"],
            }
        ],
        "not_formalized": [{"id": "lower-bound", "title": "Proposition 3.1"}],
    }


def test_the_product_is_rendered_the_same_twice(root: Path, keys: dict[str, Path]) -> None:
    digest, _ = write_grouping(root)
    write_grouping(root, grouping_doc(title="Another reading"))
    sign(root, digest, CURATOR, keys[CURATOR])
    assert generate(root).files[Path(FILE)] == generate(root).files[Path(FILE)]


def test_a_target_without_imports_publishes_no_coverage(root: Path) -> None:
    for path in (target_dir(root) / "imports" / IMPORT).iterdir():
        path.unlink()
    (target_dir(root) / "imports" / IMPORT).rmdir()
    (target_dir(root) / "imports").rmdir()
    doc = grouping_doc(documents=[], comparisons=[leads_comparison("upper-bound")])
    doc["groups"] = [{**doc["groups"][0], "members": [{"node": NODE}], "anchor": None}]
    digest, _ = write_grouping(root, doc)
    out = loads(generate(root), FILE)
    assert out["shown"] == digest and out["coverage"] is None


def test_superseded_and_unsigned_groupings_are_all_listed(
    root: Path, keys: dict[str, Path]
) -> None:
    first, _ = write_grouping(root)
    second, _ = write_grouping(root, grouping_doc(title="Corrected", supersedes=first))
    rival, _ = write_grouping(root, grouping_doc(title="A rival reading", date="2026-11-01"))
    sign(root, rival, CURATOR, keys[CURATOR])
    doc = loads(generate(root), FILE)
    by_hash = {g["hash"]: g for g in doc["groupings"]}
    assert set(by_hash) == {first, second, rival}
    assert by_hash[first]["superseded"] and by_hash[second]["supersedes"] == first
    assert doc["shown"] == rival  # signed and unsuperseded outranks the newer unsigned
    assert doc["coverage"]["grouping"] == rival


def git(root: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.org", *args],
        check=True,
        capture_output=True,
    )


def test_newest_is_the_order_of_merge_not_the_typed_date(root: Path) -> None:
    """R10's "newest" is read from the history where there is one: a grouping's date is whatever
    its author typed (the log's 2026-09-19 rule), so the one merged later is the newer even when
    it claims an earlier day."""
    git(root, "init", "-q")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "base")
    typed_late, _ = write_grouping(root, grouping_doc(title="Merged first", date="2026-12-31"))
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "first grouping")
    typed_early, _ = write_grouping(root, grouping_doc(title="Merged second", date="2026-01-01"))
    assert loads(generate(root), FILE)["shown"] == typed_early  # uncommitted: newer than history
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "second grouping")
    doc = loads(generate(root), FILE)
    assert [g["hash"] for g in doc["groupings"]] == [typed_late, typed_early]
    assert doc["shown"] == typed_early


def test_a_grouping_that_does_not_validate_is_passed_over(root: Path) -> None:
    """One bad file never decides what the products say (2026-09-17): the gate refused it at
    merge, and a reader logs it and moves on."""
    digest, _ = write_grouping(root)
    bad = target_dir(root) / "groupings" / f"{'9' * 64}.yaml"
    bad.write_text(yaml.safe_dump({"schema": "grouping/v2", "title": "half a record"}))
    doc = loads(generate(root), FILE)
    assert [g["hash"] for g in doc["groupings"]] == [digest]
