"""F35-T3 (F35-R1 to R3; AC1; D-38 v3.53): the gate's mode ``import``.

A fixture development of three small Lean modules, vendored under
``targets/<id>/imports/<name>/src/`` beside its record. A well-formed import by a listed curator
classifies in mode ``import`` and passes every check; each defect AC1 names is refused by its
code. Nothing here builds Lean: the pull-request gate reads an import as bytes (F35 §7).
"""

from __future__ import annotations

import hashlib
import json
import shutil
import struct
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml

from opn_gate import codes, imports, modes, paths
from opn_gate.diagnostic import Diagnostic
from opn_gate.paths import Change

CURATOR = "thisisanameforsure"
TARGET = "fixture-target"
NAME = "three-modules"
DIR = f"targets/{TARGET}/imports/{NAME}"
COMMIT = "8822f7ddef30fadbd92e1c6ab4ed897af356af5e"
GRANT = {
    "grantor": "A. Author",
    "date": "2026-11-29",
    "licence": "Apache-2.0",
    "scope": "every file of github.com/example/dev",
    "kept": "email to the curator, 2026-11-29",
}

#: The fixture development: a root module and the two it imports, with the source's licence text.
SRC: dict[str, str] = {
    "Dev.lean": "import Dev.Basic\nimport Dev.Main\n",
    "Dev/Basic.lean": "namespace Dev\ndef two : Nat := 2\nend Dev\n",
    "Dev/Main.lean": (
        "import Dev.Basic\nnamespace Dev\ntheorem two_eq : two = 2 := rfl\nend Dev\n"
    ),
    "LICENSE": "Apache License, Version 2.0\n",
}


def record(**overrides: Any) -> dict[str, Any]:
    doc: dict[str, Any] = {
        "schema": "import/v1",
        "target": TARGET,
        "name": NAME,
        "title": "A three-module fixture development",
        "sources": [
            {
                "id": "dev",
                "url": "https://github.com/example/dev",
                "commit": COMMIT,
                "path": "",
                "dest": ["Dev/", "Dev.lean", "LICENSE"],
                "licence": "Apache-2.0",
                "grant": None,
            }
        ],
        "patches": [],
        "module_roots": ["Dev"],
        "options": {},
        "entry_theorems": ["Dev.two_eq"],
        "formal_authors": [{"name": "A. Author", "kind": "person"}],
        "informal_authors": ["A. Author"],
        "tree_sha256": "0" * 64,
        "curator": CURATOR,
        "date": "2026-11-29",
    }
    doc.update(overrides)
    return doc


def curators(*logins: str) -> modes.Curators:
    return modes.Curators(tuple((f"{login}-pseudonym", login) for login in logins))


def write(root: Path, rel: str, content: str | bytes) -> None:
    dest = root / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(content.encode() if isinstance(content, str) else content)


def write_record(root: Path, doc: dict[str, Any], *, rehash: bool = True) -> None:
    """The record, with the tree's hash as the gate computes it unless the test pins another."""
    if rehash:
        doc = {**doc, "tree_sha256": imports.tree_hash(root / DIR / "src")}
    write(root, f"{DIR}/import.yaml", yaml.safe_dump(doc, sort_keys=False))


def build(root: Path, doc: dict[str, Any] | None = None) -> Path:
    """A graph holding the well-formed import and nothing else of the target."""
    root.mkdir(parents=True, exist_ok=True)
    write(
        root,
        modes.CURATORS_FILE,
        json.dumps({"identities": [{"pseudonym": "c", "github_login": CURATOR}]}),
    )
    for rel, text in SRC.items():
        write(root, f"{DIR}/src/{rel}", text)
    write_record(root, doc or record())
    return root


def empty_base(tmp_path: Path) -> Path:
    base = tmp_path / "base"
    base.mkdir()
    shutil.copy(tmp_path / "head" / modes.CURATORS_FILE, base / modes.CURATORS_FILE)
    return base


def reader(base: Path) -> Callable[[str], bytes | None]:
    def read(rel: str) -> bytes | None:
        path = base / rel
        return path.read_bytes() if path.is_file() else None

    return read


def gate(
    head: Path, base: Path, *, author: str | None = CURATOR
) -> tuple[modes.Classification, list[Diagnostic]]:
    """Classify the diff between the two trees and run the mode's checks, as the gate does."""
    changes = paths.changes_from_trees(base, head)
    classification = modes.classify(changes, author=author, curators=curators(CURATOR))
    problems = list(classification.problems)
    if classification.ok:
        problems.extend(modes.check(head, classification, base=reader(base)))
    return classification, problems


def codes_of(problems: list[Diagnostic]) -> list[str]:
    return sorted({d.code for d in problems})


# --- the tree hash (R1) -------------------------------------------------------------------------


def test_tree_hash_is_the_documented_recipe(tmp_path: Path) -> None:
    """sha256 over, per file in sorted relative POSIX path order: the path's UTF-8 bytes, one
    NUL, the length as 8 bytes big-endian, the bytes. The import build computes the same."""
    head = build(tmp_path / "head")
    digest = hashlib.sha256()
    for rel in sorted(SRC):
        data = SRC[rel].encode()
        digest.update(rel.encode("utf-8") + b"\0" + struct.pack(">Q", len(data)) + data)
    assert imports.tree_hash(head / DIR / "src") == digest.hexdigest()


def test_tree_hash_sees_content_names_and_boundaries(tmp_path: Path) -> None:
    def tree(name: str, files: dict[str, bytes]) -> str:
        for rel, data in files.items():
            write(tmp_path / name, rel, data)
        return imports.tree_hash(tmp_path / name)

    one = tree("one", {"A.lean": b"ab", "B.lean": b"c"})
    assert one == tree("same", {"B.lean": b"c", "A.lean": b"ab"})  # no order of writing
    assert one != tree("moved", {"A.lean": b"a", "B.lean": b"bc"})  # a byte across a boundary
    assert one != tree("renamed", {"A.lean": b"ab", "C.lean": b"c"})
    assert one != tree("nested", {"A.lean": b"ab", "B/B.lean": b"c"})


# --- AC1: the well-formed import ----------------------------------------------------------------


def test_a_well_formed_import_passes_in_mode_import(tmp_path: Path) -> None:
    head = build(tmp_path / "head")
    classification, problems = gate(head, empty_base(tmp_path))
    assert problems == []
    assert classification.mode == "import"
    assert classification.target_id == TARGET
    # the pull-request gate reads the development as bytes and builds nothing (R2)
    assert not classification.needs_gate
    assert not classification.needs_admission
    roles = {loc.role for loc in classification.located}
    assert roles == {"import-record", "import-source"}


def test_a_source_under_a_recorded_grant_passes(tmp_path: Path) -> None:
    """R3: no licence stated, and a grant naming who, when, under which licence, kept where."""
    doc = record()
    doc["sources"][0].update(licence=None, grant=GRANT)
    head = build(tmp_path / "head", doc)
    classification, problems = gate(head, empty_base(tmp_path))
    assert (classification.mode, problems) == ("import", [])


def test_two_sources_each_supply_their_own_part(tmp_path: Path) -> None:
    doc = record()
    doc["sources"][0]["dest"] = ["Dev/", "LICENSE"]
    doc["sources"].append(
        {**doc["sources"][0], "id": "root", "dest": ["Dev.lean"], "licence": "MIT"}
    )
    head = build(tmp_path / "head", doc)
    assert gate(head, empty_base(tmp_path))[1] == []


# --- AC1: each refusal by its code --------------------------------------------------------------


def test_a_changed_byte_is_a_tree_mismatch(tmp_path: Path) -> None:
    head = build(tmp_path / "head")
    write(head, f"{DIR}/src/Dev/Basic.lean", SRC["Dev/Basic.lean"].replace("2", "3"))
    classification, problems = gate(head, empty_base(tmp_path))
    assert classification.mode == "import"
    assert codes_of(problems) == ["import-tree-mismatch"]
    details = problems[0].details
    assert details["recorded"] != details["computed"]
    assert details["computed"] == imports.tree_hash(head / DIR / "src")


@pytest.mark.parametrize("stray", ["README.md", "Extra.lean", "lakefile.toml", "notes/Dev.lean"])
def test_a_file_outside_src_is_refused(tmp_path: Path, stray: str) -> None:
    head = build(tmp_path / "head")
    write(head, f"{DIR}/{stray}", "stray\n")
    classification, problems = gate(head, empty_base(tmp_path))
    assert classification.mode is None
    assert codes_of(problems) == ["import-path"]
    assert problems[0].details["path"] == f"{DIR}/{stray}"


def test_a_src_file_no_source_supplied_is_refused(tmp_path: Path) -> None:
    doc = record()
    doc["sources"][0]["dest"] = ["Dev/", "LICENSE"]  # nothing supplies Dev.lean
    head = build(tmp_path / "head", doc)
    problems = gate(head, empty_base(tmp_path))[1]
    assert codes_of(problems) == ["import-path"]
    assert problems[0].details["path"] == f"{DIR}/src/Dev.lean"


def test_a_src_file_two_sources_supplied_is_refused(tmp_path: Path) -> None:
    doc = record()
    doc["sources"].append({**doc["sources"][0], "id": "again", "dest": ["Dev/Main.lean"]})
    head = build(tmp_path / "head", doc)
    problems = gate(head, empty_base(tmp_path))[1]
    assert codes_of(problems) == ["import-path"]
    assert problems[0].details["sources"] == ["again", "dev"]


@pytest.mark.parametrize(
    "rel", ["Dev/data.json", "Dev/Main.olean", "lakefile.lean.bak", "Dev/LICENSE.md", "run.sh"]
)
def test_a_file_that_is_not_lean_or_a_licence_text_is_refused(tmp_path: Path, rel: str) -> None:
    doc = record()
    doc["sources"][0]["dest"] = ["Dev/", "Dev.lean", "LICENSE", "lakefile.lean.bak", "run.sh"]
    head = tmp_path / "head"
    write(head, f"{DIR}/src/{rel}", "{}\n")
    build(head, doc)
    classification, problems = gate(head, empty_base(tmp_path))
    assert classification.mode == "import"
    assert codes_of(problems) == ["import-file-kind"]
    assert problems[0].details["path"] == f"{DIR}/src/{rel}"


@pytest.mark.parametrize("name", ["LICENSE", "LICENSE.txt", "NOTICE", "NOTICE.txt"])
def test_licence_and_notice_texts_are_allowed_beside_the_lean(tmp_path: Path, name: str) -> None:
    doc = record()
    doc["sources"][0]["dest"] = ["Dev/", "Dev.lean", "LICENSE"]
    head = tmp_path / "head"
    write(head, f"{DIR}/src/Dev/{name}", "text\n")
    build(head, doc)
    assert gate(head, empty_base(tmp_path))[1] == []


def test_an_unlicensed_source_is_refused(tmp_path: Path) -> None:
    doc = record()
    doc["sources"][0].update(licence=None, grant=None)
    head = build(tmp_path / "head", doc)
    classification, problems = gate(head, empty_base(tmp_path))
    assert classification.mode == "import"
    assert codes_of(problems) == ["import-unlicensed"]
    assert problems[0].details["source"] == "dev"


def test_a_licence_off_the_allowlist_is_refused_by_the_schema(tmp_path: Path) -> None:
    """R1: "where the gate would refuse the record it shall say which field"."""
    doc = record()
    doc["sources"][0]["licence"] = "GPL-3.0"
    head = build(tmp_path / "head", doc)
    problems = gate(head, empty_base(tmp_path))[1]
    assert codes_of(problems) == ["record-invalid"]
    assert "sources" in str(problems[0].details["field"])


@pytest.mark.parametrize("author", ["stranger", None])
def test_a_non_curator_author_is_refused(tmp_path: Path, author: str | None) -> None:
    head = build(tmp_path / "head")
    changes = paths.changes_from_trees(empty_base(tmp_path), head)
    classification = modes.classify(changes, author=author, curators=curators(CURATOR))
    assert classification.mode is None
    assert [d.code for d in classification.problems] == ["curator-unlisted"]
    # and with no role file at all, nobody is a curator
    none_listed = modes.classify(changes, author=CURATOR, curators=modes.Curators())
    assert [d.code for d in none_listed.problems] == ["curator-unlisted"]


def attested_base(tmp_path: Path) -> Path:
    """The import merged, and the import build's attestation written beside it by the job."""
    base = build(tmp_path / "base")
    write(base, f"{DIR}/attestation.json", "{}\n")
    return base


def test_adding_to_an_attested_tree_is_refused(tmp_path: Path) -> None:
    base = attested_base(tmp_path)
    head = tmp_path / "head"
    shutil.copytree(base, head)
    write(head, f"{DIR}/src/Dev/Extra.lean", "-- a correction\n")
    classification, problems = gate(head, base)
    assert classification.mode == "import"
    assert codes_of(problems) == ["import-immutable"]
    assert NAME in problems[0].message


@pytest.mark.parametrize("rel", ["import.yaml", "src/Dev/Main.lean"])
@pytest.mark.parametrize("attested", [True, False])
def test_a_merged_import_is_never_modified_or_deleted(
    tmp_path: Path, rel: str, attested: bool
) -> None:
    """A correction is a new ``<name>``: nothing of a merged import changes, attested or not."""
    base = attested_base(tmp_path) if attested else build(tmp_path / "base")
    for status in ("M", "D"):
        head = tmp_path / f"head-{status}"
        shutil.copytree(base, head)
        if status == "M":
            write(head, f"{DIR}/{rel}", (base / DIR / rel).read_bytes() + b"\n")
        else:
            (head / DIR / rel).unlink()
        classification, problems = gate(head, base)
        assert classification.mode is None, status
        assert codes_of(problems) == ["import-immutable"], status


def test_adding_to_a_merged_unattested_import_is_refused(tmp_path: Path) -> None:
    """The record is already merged and names the tree it was merged with."""
    base = build(tmp_path / "base")
    head = tmp_path / "head"
    shutil.copytree(base, head)
    write(head, f"{DIR}/src/Dev/Extra.lean", "-- a correction\n")
    assert codes_of(gate(head, base)[1]) == ["import-immutable"]


def test_a_correction_is_a_new_name_beside_the_attested_one(tmp_path: Path) -> None:
    base = attested_base(tmp_path)
    head = tmp_path / "head"
    shutil.copytree(base, head)
    again = f"targets/{TARGET}/imports/{NAME}-2"
    shutil.copytree(base / DIR / "src", head / again / "src")
    doc = record(name=f"{NAME}-2", tree_sha256=imports.tree_hash(head / again / "src"))
    write(head, f"{again}/import.yaml", yaml.safe_dump(doc))
    classification, problems = gate(head, base)
    assert (classification.mode, problems) == ("import", [])


# --- the record, the job's files, mixtures, the budget ------------------------------------------


@pytest.mark.parametrize("job_file", ["attestation.json", "declarations.json"])
def test_the_jobs_files_are_no_submissions(tmp_path: Path, job_file: str) -> None:
    """R4, R5: the attestation and the declaration index are written by the import build."""
    assert paths.locate(f"{DIR}/{job_file}") is None
    head = build(tmp_path / "head")
    write(head, f"{DIR}/{job_file}", "{}\n")
    classification, problems = gate(head, empty_base(tmp_path))
    assert classification.mode is None
    assert codes_of(problems) == ["path-forbidden"]


def test_the_import_paths_have_roles() -> None:
    record_path = paths.locate(f"{DIR}/import.yaml")
    assert record_path is not None
    assert (record_path.role, record_path.target_id, record_path.node_id) == (
        "import-record",
        TARGET,
        None,
    )
    source = paths.locate(f"{DIR}/src/Dev/Deep/Er/Module.lean")
    assert source is not None and source.role == "import-source"
    for bad in (
        f"targets/{TARGET}/imports/Bad_Name/import.yaml",
        f"targets/{TARGET}/imports/import.yaml",
        f"{DIR}/src/../import.yaml",
        f"{DIR}/src/./Dev.lean",
        f"{DIR}/src//Dev.lean",
        f"{DIR}/src/",
    ):
        assert paths.locate(bad) is None, bad


def test_the_record_must_name_its_own_directory(tmp_path: Path) -> None:
    for field, value in (("target", "another-target"), ("name", "another-name")):
        head = build(tmp_path / f"head-{field}", record(**{field: value}))
        base = tmp_path / f"base-{field}"
        base.mkdir()
        shutil.copy(head / modes.CURATORS_FILE, base / modes.CURATORS_FILE)
        problems = gate(head, base)[1]
        assert codes_of(problems) == ["record-invalid"], field
        assert problems[0].details["field"] == field


def test_src_files_with_no_record_are_refused(tmp_path: Path) -> None:
    head = build(tmp_path / "head")
    (head / DIR / "import.yaml").unlink()
    problems = gate(head, empty_base(tmp_path))[1]
    assert codes_of(problems) == ["import-path"]
    assert "import.yaml" in problems[0].message


def test_an_import_rides_with_nothing_else(tmp_path: Path) -> None:
    head = build(tmp_path / "head")
    changes = paths.changes_from_trees(empty_base(tmp_path), head)
    node = f"targets/{TARGET}/nodes/root"
    for extra in (f"{node}/Proof.lean", f"{node}/annex/{'a' * 64}.md", f"{node}/status/x.yaml"):
        mixed = modes.classify(
            [*changes, Change("A", extra)], author=CURATOR, curators=curators(CURATOR)
        )
        assert mixed.mode is None, extra
        assert [d.code for d in mixed.problems] == ["mode-mixed"], extra


def test_each_import_of_a_pull_request_is_checked(tmp_path: Path) -> None:
    """Two imports in one pull request are two directories, each held to every rule."""
    head = build(tmp_path / "head")
    write(head, f"targets/{TARGET}/imports/another/src/Other.lean", "-- no record\n")
    classification, problems = gate(head, empty_base(tmp_path))
    assert classification.mode == "import"
    assert codes_of(problems) == ["import-path"]
    assert problems[0].details["import"] == "another"


def test_a_tree_over_the_budget_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """F35 §6: a vendored tree is at most 16 MiB and 2,000 files."""
    assert (imports.MAX_TREE_BYTES, imports.MAX_TREE_FILES) == (16 * 1024 * 1024, 2000)
    head = build(tmp_path / "head")
    base = empty_base(tmp_path)
    monkeypatch.setattr(imports, "MAX_TREE_FILES", 3)
    assert codes_of(gate(head, base)[1]) == ["import-too-large"]
    monkeypatch.setattr(imports, "MAX_TREE_FILES", 2000)
    monkeypatch.setattr(imports, "MAX_TREE_BYTES", 40)
    assert codes_of(gate(head, base)[1]) == ["import-too-large"]


def test_a_link_in_the_tree_is_not_a_file(tmp_path: Path) -> None:
    head = build(tmp_path / "head")
    (head / DIR / "src" / "Dev" / "Linked.lean").symlink_to(head / modes.CURATORS_FILE)
    problems = gate(head, empty_base(tmp_path))[1]
    assert "import-file-kind" in codes_of(problems)


def test_every_import_code_is_in_the_catalog() -> None:
    for code in (
        "import-tree-mismatch",
        "import-path",
        "import-file-kind",
        "import-immutable",
        "import-unlicensed",
        "import-too-large",
    ):
        assert code in codes.CATALOG, code
