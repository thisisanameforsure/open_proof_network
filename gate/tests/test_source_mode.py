"""F35-T7: a paper's source text held beside the target (R11; D-37 v3.53).

``targets/<id>/sources/<sha256>/`` holds a document's LaTeX as fetched or as supplied, with a
``source.yaml`` saying where it came from and under what licence or permission. It is added
whole, by a listed curator, in a pull request of its own (the ``source`` mode), checked for
what can be checked from the tree, and never changed afterwards.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from grouping_support import (
    PAPER,
    PAPER_NAME,
    PAPER_SHA,
    source_record,
    target_dir,
    write_grouping,
    write_source,
)
from harness import TARGET, copy_graph
from test_modes import CURATOR, write_curators

from opn_gate import modes, paths, schemas, sources
from opn_gate.paths import Change

SHA = "a" * 64


@pytest.fixture
def root(tmp_path: Path) -> Path:
    graph = copy_graph(tmp_path)
    write_curators(graph, CURATOR)
    return graph


def classify(root: Path, changes: list[Change], author: str | None = CURATOR) -> Any:
    return modes.classify(
        changes, author=author, curators=modes.load_curators(root), graph_root=root
    )


def codes(root: Path, changes: list[Change], author: str | None = CURATOR) -> list[str]:
    classification = classify(root, changes, author)
    if not classification.ok:
        return [d.code for d in classification.problems]
    assert classification.mode == "source", classification.as_dict()
    return [d.code for d in modes.check(root, classification)]


# --- the paths ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "role"),
    [
        (f"targets/{TARGET}/sources/{SHA}/source.yaml", "source-record"),
        (f"targets/{TARGET}/sources/{SHA}/choice.tex", "source-file"),
        (f"targets/{TARGET}/sources/{SHA}/sections/intro.tex", "source-file"),
        (f"targets/{TARGET}/groupings/{SHA}.yaml", "grouping"),
        (f"targets/{TARGET}/groupings/signed/{SHA}-1.yaml", "grouping-signature"),
    ],
)
def test_the_source_and_grouping_paths_have_roles(path: str, role: str) -> None:
    """Restates F35-T2's last contract test for the directories this task opens: each path is
    now somebody's, and ``imports/`` is still another task's."""
    located = paths.locate(path)
    assert located is not None and located.role == role
    assert located.target_id == TARGET and located.node_id is None


@pytest.mark.parametrize(
    "path",
    [
        f"targets/{TARGET}/sources/not-a-hash/source.yaml",
        f"targets/{TARGET}/sources/{SHA}",
        f"targets/{TARGET}/sources/{SHA}/../escape.tex",
        f"targets/{TARGET}/sources/{SHA}/.hidden/x.tex",
        f"targets/{TARGET}/sources/source.yaml",
    ],
)
def test_nothing_else_under_sources_is_anyones(path: str) -> None:
    assert paths.locate(path) is None


# --- the mode -----------------------------------------------------------------------------------


def test_a_curator_adds_a_source_whole_and_it_passes(root: Path) -> None:
    changes = write_source(root)
    classification = classify(root, changes)
    assert classification.mode == "source" and classification.target_id == TARGET
    assert not classification.needs_gate and not classification.needs_admission
    assert modes.check(root, classification) == []
    assert sources.load(target_dir(root), PAPER_SHA) is not None


def test_only_a_listed_curator_adds_a_source(root: Path) -> None:
    changes = write_source(root)
    assert codes(root, changes, author="mallory") == ["curator-unlisted"]
    assert codes(root, changes, author=None) == ["curator-unlisted"]
    # the record names the curator who opened it
    by_another = write_source(root, source_record(curator="second-curator"))
    assert codes(root, by_another) == ["source-invalid"]


def test_a_source_arrives_whole_and_is_never_changed(root: Path) -> None:
    changes = write_source(root)
    record, paper = changes
    assert codes(root, [paper]) == ["source-not-whole"]  # a file added beside a merged record
    assert codes(root, [Change("M", paper.path)]) == ["path-forbidden"]
    assert codes(root, [Change("D", record.path)]) == ["path-forbidden"]
    assert codes(root, [Change("M", record.path), paper]) == ["path-forbidden"]


def test_a_source_rides_with_nothing_else(root: Path) -> None:
    _, grouping = write_grouping(root)
    assert codes(root, [*write_source(root), grouping]) == ["mode-mixed"]
    proof = Change("M", f"targets/{TARGET}/nodes/and-reassoc/Proof.lean")
    assert codes(root, [*write_source(root), proof]) == ["mode-mixed"]


# --- the record's checks --------------------------------------------------------------------------


def test_the_directory_is_named_for_the_records_hash(root: Path) -> None:
    assert codes(root, write_source(root, directory=SHA)) == ["source-hash"]


def test_a_single_supplied_file_is_held_to_its_hash(root: Path) -> None:
    """An author-supplied source of one file is that file, so the gate recomputes its hash; an
    archive's hash is of the archive as received, which the unpacked files cannot give back."""
    altered = {PAPER_NAME: PAPER.replace("at most", "at least").encode("utf-8")}
    assert codes(root, write_source(root, files=altered)) == ["source-hash"]
    several = {PAPER_NAME: PAPER.encode("utf-8"), "refs.bib": b"@article{alon92}\n"}
    record = source_record(sha256="b" * 64)
    assert codes(root, write_source(root, record, files=several)) == []


def test_an_arxiv_source_names_its_version_and_listing(root: Path) -> None:
    arxiv = source_record(
        origin="arxiv",
        url="https://arxiv.org/abs/2505.00727v2",
        version="v2",
        licence="CC-BY-4.0",
        permission=None,
        sha256="c" * 64,
    )
    assert codes(root, write_source(root, arxiv)) == []
    unversioned = {**arxiv, "version": None, "sha256": "d" * 64}
    assert codes(root, write_source(root, unversioned)) == ["source-invalid"]
    elsewhere = {**arxiv, "url": "https://example.org/paper", "sha256": "e" * 64}
    assert codes(root, write_source(root, elsewhere)) == ["source-invalid"]
    supplied = source_record(version="v1")
    assert codes(root, write_source(root, supplied)) == ["source-invalid"]


def test_a_source_is_held_only_under_a_licence_or_a_permission(root: Path) -> None:
    """R11: intake's rule for statements (F11-Q24) applied to prose."""
    bare = source_record(licence=None, permission=None)
    assert codes(root, write_source(root, bare)) == ["source-unlicensed"]


def test_a_listed_licence_alone_holds_a_source(tmp_path: Path) -> None:
    graph = copy_graph(tmp_path)
    write_curators(graph, CURATOR)
    licensed = source_record(licence="CC-BY-4.0", permission=None)
    assert codes(graph, write_source(graph, licensed)) == []
    assert schemas.violations(source_record(licence="GPL-3.0"), "source/v1")  # not a listed one


def test_the_files_are_text_and_small(root: Path) -> None:
    figure = {PAPER_NAME: PAPER.encode("utf-8"), "figure.pdf": b"%PDF-1.5"}
    record = source_record(sha256="b" * 64)
    assert codes(root, write_source(root, record, files=figure)) == ["source-file-kind"]


def test_a_source_over_the_size_limit_is_refused(root: Path) -> None:
    big = {PAPER_NAME: PAPER.encode("utf-8"), "appendix.tex": b"x" * (sources.MAX_BYTES + 1)}
    record = source_record(sha256="b" * 64)
    assert codes(root, write_source(root, record, files=big)) == ["source-too-large"]


def test_the_record_validates_and_names_a_main_file_that_is_there(root: Path) -> None:
    assert codes(root, write_source(root, source_record(main="missing.tex"))) == ["source-invalid"]
    other = source_record(target="another-target")
    assert codes(root, write_source(root, other)) == ["source-invalid"]
    broken = source_record()
    del broken["title"]
    assert codes(root, write_source(root, broken)) == ["source-invalid"]
    not_tex = source_record(main="notes.txt", sha256="b" * 64)
    files = {"notes.txt": b"plain notes\n", PAPER_NAME: PAPER.encode("utf-8")}
    assert codes(root, write_source(root, not_tex, files=files)) == ["source-invalid"]
