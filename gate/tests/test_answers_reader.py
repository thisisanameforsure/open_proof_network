"""F39-T0: the shared reader of answers to questions on an explanation (D-3 v3.56) — records named
for their bytes, the unsuperseded ones, the record's own structure, and which of them the page
may show at a row of the explanation that is current now."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import pytest
import yaml

from opn_gate import answers, explanations, schemas

COMMIT = "c" * 40


def explanation(
    supersedes: str | None = None, narration: str = "Deal each colour to one class."
) -> dict[str, Any]:
    return {
        "schema": "explanation/v1",
        "target": "t",
        "supersedes": supersedes,
        "author": "studio",
        "drafted_with": "a model through opn-studio",
        "date": "2026-12-02",
        "licence": "CC-BY-4.0",
        "read_at": COMMIT,
        "title": "A theorem",
        "voice": {"provider": "polly-neural", "voice_id": "Matthew", "rate": 86},
        "row_pause": 1.0,
        "media": {"video": "a" * 64, "manifest": "b" * 64, "captions": "d" * 64, "seconds": 9.0},
        "parts": [
            {"id": "p1", "title": "Lists", "says": "What lists are.", "kind": "part",
             "statements": [{"id": "t", "hash": "1" * 64}],
             "rows": [{"id": "p1r1", "narration": "A small graph.", "screen": "K33",
                       "context": True, "speaks_formula": False},
                      {"id": "p1r2", "narration": narration, "screen": "three classes",
                       "context": False, "speaks_formula": False}]},
        ],
    }  # fmt: skip


def answer(
    version: str,
    *,
    row: str = "p1r2",
    supersedes: str | None = None,
    question: str = "Why deal the colours at random and not in order?",
    video: str = "7" * 64,
) -> dict[str, Any]:
    return {
        "schema": "explanation-answer/v1",
        "target": "t",
        "supersedes": supersedes,
        "author": "studio",
        "drafted_with": "a model through opn-studio",
        "date": "2026-12-04",
        "licence": "CC-BY-4.0",
        "read_at": COMMIT,
        "at": {"explanation": version, "part": row.split("r", maxsplit=1)[0], "row": row},
        "question": question,
        "asked_by": "drafter",
        "text": "A fixed rule is beaten by lists chosen against it; $r$ classes.",
        "statements": [{"id": "t", "hash": "1" * 64}],
        "voice": {"provider": "polly-neural", "voice_id": "Matthew", "rate": 86},
        "row_pause": 1.0,
        "media": {"video": video, "manifest": "8" * 64, "captions": "9" * 64, "seconds": 31.5},
        "rows": [
            {"id": "r1", "narration": "Suppose colour c always went to class c mod r.",
             "screen": "a fixed dealing", "context": True, "speaks_formula": False},
            {"id": "r2", "narration": "Then lists inside one residue class defeat it.",
             "screen": "the bad lists", "context": True, "speaks_formula": False},
        ],
    }  # fmt: skip


def put(directory: Path, d: dict[str, Any]) -> str:
    data = yaml.safe_dump(d, sort_keys=False).encode()
    digest = hashlib.sha256(data).hexdigest()
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"{digest}.yaml").write_bytes(data)
    return digest


@pytest.fixture
def tree(tmp_path: Path) -> tuple[Path, str]:
    return tmp_path, put(explanations.directory(tmp_path), explanation())


def test_the_schema_accepts_the_record_the_studio_writes() -> None:
    schemas.validate(answer("e" * 64), answers.SCHEMA)


@pytest.mark.parametrize(
    "change",
    [
        {"asked_by": "six people"},
        {"question": "Why?"},
        {"rows": []},
        {"text": ""},
        {"at": {"explanation": "e" * 64, "part": "p1"}},
    ],
)
def test_the_schema_refuses_what_the_page_could_not_say_honestly(change: dict[str, Any]) -> None:
    with pytest.raises(schemas.SchemaError):
        schemas.validate({**answer("e" * 64), **change}, answers.SCHEMA)


def test_an_answer_lives_beside_the_explanation_and_is_named_for_its_bytes(
    tree: tuple[Path, str],
) -> None:
    root, version = tree
    digest = put(answers.directory(root), answer(version))
    assert answers.directory(root) == explanations.directory(root) / "answers"
    assert [a.hash for a in answers.load(root)] == [digest]
    (answers.directory(root) / f"{digest}.yaml").rename(
        answers.directory(root) / f"{'e' * 64}.yaml"
    )
    assert answers.load(root) == []
    # the explanation's own reader never takes an answer for a version of the chain
    assert [v.hash for v in explanations.load_versions(root)] == [version]


def test_a_superseded_answer_is_not_current(tree: tuple[Path, str]) -> None:
    root, version = tree
    first = put(answers.directory(root), answer(version))
    second = put(answers.directory(root), answer(version, supersedes=first, video="6" * 64))
    assert [a.hash for a in answers.current(answers.load(root))] == [second]


def test_the_record_s_own_rules_are_named() -> None:
    doc = answer("e" * 64)
    assert answers.structure_problems("x.yaml", doc) == []
    doc["rows"].append(dict(doc["rows"][0]))
    doc["at"]["part"] = "p2"
    found = answers.structure_problems("x.yaml", doc)
    assert [p.code for p in found] == ["answer-structure"]
    assert "r1 repeats" in found[0].message and "p1r2 is not a row of part p2" in found[0].message


def test_an_answer_is_shown_at_its_row_while_that_row_says_the_same(
    tree: tuple[Path, str],
) -> None:
    root, version = tree
    digest = put(answers.directory(root), answer(version))
    shown = answers.shown(root)
    assert [(s.answer.hash, s.part, s.row) for s in shown.at] == [(digest, "p1", "p1r2")]
    assert shown.held == []

    # a new version of the explanation that leaves the row's words alone keeps the answer there
    third = put(
        explanations.directory(root),
        {**explanation(supersedes=version), "title": "A theorem, retitled"},
    )
    assert explanations.head_of(root).hash == third  # type: ignore[union-attr]
    assert [s.answer.hash for s in answers.shown(root).at] == [digest]


def test_an_answer_is_held_back_when_its_row_changed_or_went(tree: tuple[Path, str]) -> None:
    root, version = tree
    digest = put(answers.directory(root), answer(version))
    put(
        explanations.directory(root),
        explanation(supersedes=version, narration="Deal the colours out, one class each."),
    )
    shown = answers.shown(root)
    assert shown.at == []
    assert [(h.answer.hash, h.why) for h in shown.held] == [
        (digest, "the line it answers was changed in a later version of the explanation")
    ]


def test_an_answer_pinned_to_no_version_of_the_chain_is_held_back(tree: tuple[Path, str]) -> None:
    root, _ = tree
    digest = put(answers.directory(root), answer("0" * 64))
    shown = answers.shown(root)
    assert shown.at == []
    assert [(h.answer.hash, h.why) for h in shown.held] == [
        (digest, "it names a version of the explanation that is not on the record")
    ]


def test_pin_problems_name_the_version_the_part_and_the_row(tree: tuple[Path, str]) -> None:
    root, version = tree
    assert answers.pin_problems("x.yaml", answer(version), root) == []
    assert [p.code for p in answers.pin_problems("x.yaml", answer("0" * 64), root)] == [
        "answer-explanation-absent"
    ]
    assert [p.code for p in answers.pin_problems("x.yaml", answer(version, row="p1r9"), root)] == [
        "answer-row-unknown"
    ]


def test_chain_problems_refuse_a_fork_and_a_stranger(tree: tuple[Path, str]) -> None:
    root, version = tree
    first = put(answers.directory(root), answer(version))
    assert answers.chain_problems("x.yaml", answer(version, supersedes=first), root) == []
    assert [
        p.code for p in answers.chain_problems("x.yaml", answer(version, supersedes="0" * 64), root)
    ] == ["answer-supersedes-unknown"]
    put(answers.directory(root), answer(version, supersedes=first, video="6" * 64))
    assert [
        p.code for p in answers.chain_problems("x.yaml", answer(version, supersedes=first), root)
    ] == ["answer-fork"]
