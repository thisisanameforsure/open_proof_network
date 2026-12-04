"""F39-T1 (R1, R2; AC1): answers to questions on an explanation, at the gate (D-3 v3.56).

An answer is a short clip that answers one question about one line of a settled target's
explanation, filed as ``targets/<id>/explanation/answers/<sha256>.yaml`` by anyone. It is an
append: it claims nothing a verdict reads, earns nothing, and carries no signature. The gate
admits it as it admits the explanation it sits beside: named for its bytes, valid against
``explanation-answer/v1``, under the target it names, for a proved root, with every statement at
the hash named, pinned to a row of a version of the explanation in the tree, and superseding at
most an answer that nothing else supersedes.

The fixture is the shelving tree (``shelving_support.Tree``), as ``test_explanation_mode`` uses
it: the propositional target with its root proved, ``base`` the merge's parent tree. Every record
is synthetic.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import pytest
import yaml
from harness import TARGET
from shelving_support import ROOT, SERVICE, STRANGER, A, T, Tree, make_keys
from test_explanation_mode import digest_of, statement
from test_explanation_mode import document as explanation_document
from test_explanation_mode import file as file_explanation

from opn_gate import answers, cli, explanations, modes, paths
from opn_gate.paths import Change

COMMIT = "c" * 40
ROLE: paths.Role = "explanation-answer"


@pytest.fixture(scope="module")
def keys(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    return make_keys(tmp_path_factory.mktemp("answer-keys"))


@pytest.fixture
def tree(tmp_path: Path, keys: dict[str, Path]) -> Tree:
    return Tree(tmp_path, keys)


@pytest.fixture
def proved(tree: Tree) -> Tree:
    tree.prove(ROOT, used=[A, T])
    assert tree.load().statuses[ROOT] == "proved"
    return tree


@pytest.fixture
def explained(proved: Tree) -> tuple[Tree, str]:
    """The proved target with one explanation merged: the tree and that version's hash."""
    version = file_explanation(proved, explanation_document(proved), on_base=True)
    return proved, digest_of(version)


# --- the record -------------------------------------------------------------------------------


def document(tree: Tree, version: str, **overrides: Any) -> dict[str, Any]:
    """An answer pinned to row ``p2r1`` of ``version`` ("Reassociate."), about statement ``T``."""
    doc: dict[str, Any] = {
        "schema": answers.SCHEMA,
        "target": TARGET,
        "supersedes": None,
        "author": "opn-studio",
        "drafted_with": "a model through opn-studio",
        "date": "2026-12-04",
        "licence": "CC-BY-4.0",
        "read_at": COMMIT,
        "at": {"explanation": version, "part": "p2", "row": "p2r1"},
        "question": "Why may the brackets be moved at all?",
        "asked_by": "drafter",
        "text": "Because a conjunction holds exactly when each of its parts does.",
        "statements": [statement(tree, T)],
        "voice": {"provider": "polly-neural", "voice_id": "Matthew", "rate": 86},
        "row_pause": 1.0,
        "media": {"video": "7" * 64, "manifest": "8" * 64, "captions": "9" * 64, "seconds": 31.5},
        "rows": [
            {"id": "r1", "narration": "Take the three parts one at a time.",
             "screen": "A, B, C", "context": True, "speaks_formula": False},
            {"id": "r2", "narration": "Each holds, however they are grouped.",
             "screen": "(A ∧ B) ∧ C", "context": False, "speaks_formula": False},
        ],
    }  # fmt: skip
    doc.update(overrides)
    return doc


def file(tree: Tree, doc: dict[str, Any], *, on_base: bool = False) -> Change:
    """The record under its own hash; ``on_base`` puts it on the merge's parent tree too."""
    data = yaml.safe_dump(doc, sort_keys=False, allow_unicode=True).encode("utf-8")
    digest = hashlib.sha256(data).hexdigest()
    path = answers.directory(tree.target) / f"{digest}.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    rel = path.relative_to(tree.root).as_posix()
    if on_base:
        tree.base_files[rel] = data
    return Change("A", rel)


def codes(
    tree: Tree, changes: list[Change], *, opened_by: str = SERVICE, replay: bool = True
) -> list[str]:
    """What the merge refuses, by code. ``replay`` False reads the checkout alone, as the
    service's pre-flight does (no parent tree to compare against)."""
    classification = modes.classify(changes, author=opened_by, graph_root=tree.root)
    assert classification.ok, classification.as_dict()
    assert classification.mode == "append", classification.as_dict()
    base = tree.base if replay else None
    return [d.code for d in modes.check(tree.root, classification, base=base)]


# --- R1: the role ------------------------------------------------------------------------------


def test_the_path_has_a_role_of_its_own() -> None:
    """R1: ``explanation/answers/<hash>.yaml`` is an answer and nothing else's path. The
    explanation's own pattern does not claim it, and nothing nested or misplaced is an answer."""
    digest = "a" * 64
    located = paths.locate(f"targets/{TARGET}/explanation/answers/{digest}.yaml")
    assert located is not None and located.role == ROLE
    assert located.target_id == TARGET and located.node_id is None
    yml = paths.locate(f"targets/{TARGET}/explanation/answers/{digest}.yml")
    assert yml is not None and yml.role == ROLE

    version = paths.locate(f"targets/{TARGET}/explanation/{digest}.yaml")
    assert version is not None and version.role == "explanation"
    signature = paths.locate(f"targets/{TARGET}/explanation/signed/{digest}-1.yaml")
    assert signature is not None and signature.role == "explanation-signature"
    # F40-R19: answers/signed/ was nobody's path while an answer had no signature (F39-Q7); it
    # is the signature's now, and still not an answer's (``test_answer_signature_mode``)
    on_answer = paths.locate(f"targets/{TARGET}/explanation/answers/signed/{digest}-1.yaml")
    assert on_answer is not None and on_answer.role == "explanation-answer-signature"

    for stray in (
        f"targets/{TARGET}/explanation/answers/{digest}.md",
        f"targets/{TARGET}/explanation/answers/{digest}.json",
        f"targets/{TARGET}/explanation/answers/sub/{digest}.yaml",
        f"targets/{TARGET}/explanation/answers/.yaml",
        f"targets/{TARGET}/explanation/signed/answers/{digest}.yaml",
        f"targets/{TARGET}/answers/{digest}.yaml",
        f"targets/{TARGET}/nodes/{ROOT}/explanation/answers/{digest}.yaml",
    ):
        assert paths.locate(stray) is None, stray


def test_the_role_is_an_append_with_its_schema_and_a_content_hashed_name() -> None:
    """R1: appendable, never modified, validated against the reader's own schema set, and named
    for its bytes. Every table a new role must be in, so none is left to a fallthrough."""
    assert ROLE in paths.APPEND_ROLES
    assert ROLE in paths.CONTENT_HASHED_ROLES
    assert ROLE not in paths.MODIFIABLE_ROLES
    assert ROLE not in paths.CURATOR_ROLES
    assert paths.SCHEMAS_FOR_ROLE[ROLE] == tuple(sorted(answers.SCHEMAS))


def test_a_valid_answer_passes(explained: tuple[Tree, str]) -> None:
    """AC1: an answer pinned to a row of the target's explanation classifies as an append and
    passes: as the merge, as the service's pre-flight, and opened by hand by anyone."""
    tree, version = explained
    change = file(tree, document(tree, version))
    located = paths.locate(change.path)
    assert located is not None and located.role == ROLE
    assert codes(tree, [change]) == []
    assert codes(tree, [change], opened_by=STRANGER) == []
    data = (tree.root / change.path).read_bytes()
    found = modes.check_as_service(tree.root, change.path, data, service_login=SERVICE)
    assert [d.code for d in found] == []


def test_an_answer_about_no_statement_passes(explained: tuple[Tree, str]) -> None:
    """The schema lets ``statements`` be empty, when every row is context."""
    tree, version = explained
    assert codes(tree, [file(tree, document(tree, version, statements=[]))]) == []


def test_an_answer_not_named_for_its_bytes_is_refused(explained: tuple[Tree, str]) -> None:
    tree, version = explained
    change = file(tree, document(tree, version))
    renamed = Path(change.path).with_name(f"{'e' * 64}.yaml").as_posix()
    (tree.root / change.path).rename(tree.root / renamed)
    classification = modes.classify([Change("A", renamed)], author=SERVICE, graph_root=tree.root)
    found = modes.check(tree.root, classification, base=tree.base)
    assert [d.code for d in found] == ["content-hash-name"]
    assert found[0].details["expected"] == f"{digest_of(change)}.yaml"


def test_a_record_that_is_not_the_schema_is_refused(explained: tuple[Tree, str]) -> None:
    """An explanation's record under ``answers/``, and an answer that says people asked what the
    schema has no word for, are each refused as invalid records."""
    tree, version = explained
    wrong_kind = file(tree, explanation_document(tree, title="Misfiled"))
    assert set(codes(tree, [wrong_kind])) == {"record-invalid"}
    dishonest = file(tree, document(tree, version, asked_by="six people"))
    assert set(codes(tree, [dishonest])) == {"record-invalid"}


def test_a_merged_answer_is_never_modified_or_deleted(explained: tuple[Tree, str]) -> None:
    """F39-Q9: an answer cannot be withdrawn or edited, only superseded."""
    tree, version = explained
    change = file(tree, document(tree, version), on_base=True)
    for status in ("M", "D"):
        classification = modes.classify(
            [Change(status, change.path)], author=SERVICE, graph_root=tree.root
        )
        assert [d.code for d in classification.problems] == ["path-forbidden"], status


# --- R2: the record alone ----------------------------------------------------------------------


def test_a_record_for_another_target_is_refused(explained: tuple[Tree, str]) -> None:
    tree, version = explained
    change = file(tree, document(tree, version, target="another-target"))
    assert codes(tree, [change]) == ["explanation-target"]


def test_repeated_row_ids_are_refused(explained: tuple[Tree, str]) -> None:
    """R2: an answer's row ids are unique, and the row it is pinned to is its part's."""
    tree, version = explained
    doc = document(tree, version)
    doc["rows"][1]["id"] = "r1"
    assert codes(tree, [file(tree, doc)]) == ["answer-structure"]
    astray = document(tree, version, at={"explanation": version, "part": "p1", "row": "p2r1"})
    assert codes(tree, [file(tree, astray)]) == ["answer-structure"]


# --- R2: the tree it merges into ---------------------------------------------------------------


def test_an_open_root_is_refused(tree: Tree) -> None:
    """R2: an answer is to a question on a settled proof's explanation; while the root is not
    proved it is refused, whatever else is in the tree."""
    assert tree.load().statuses[ROOT] != "proved"
    version = digest_of(file_explanation(tree, explanation_document(tree), on_base=True))
    assert codes(tree, [file(tree, document(tree, version))]) == ["explanation-root-open"]


def test_a_stale_or_unknown_statement_is_refused(explained: tuple[Tree, str]) -> None:
    """AC1: naming a statement at a hash other than its ``statement_hash``, or a statement the
    target lacks, is refused by name."""
    tree, version = explained
    stale = document(tree, version, statements=[{"id": T, "hash": "0" * 64}])
    assert codes(tree, [file(tree, stale)]) == ["explanation-statement-hash"]
    unknown = document(
        tree, version, statements=[statement(tree, T), {"id": "no-such-node", "hash": "0" * 64}]
    )
    assert codes(tree, [file(tree, unknown)]) == ["explanation-statement-unknown"]


def test_an_unloadable_target_is_refused_by_name(explained: tuple[Tree, str]) -> None:
    tree, version = explained
    change = file(tree, document(tree, version))
    meta = tree.node_dir(A) / "META.yaml"
    meta.write_text("schema: meta/v1\nid: [not, a, node]\n", encoding="utf-8")
    assert codes(tree, [change]) == ["graph-unreadable"]


def test_a_row_the_version_lacks_is_refused(explained: tuple[Tree, str]) -> None:
    """AC1: pinned to a row the named version does not have."""
    tree, version = explained
    for part, row in (("p2", "p2r9"), ("p9", "p9r1")):
        doc = document(tree, version, at={"explanation": version, "part": part, "row": row})
        assert codes(tree, [file(tree, doc)]) == ["answer-row-unknown"], (part, row)


def test_a_version_not_in_the_tree_is_refused(explained: tuple[Tree, str]) -> None:
    """R2: pinned to a version of the explanation that is not on the record, or to something
    under ``explanation/`` that is not a version (an answer's own hash)."""
    tree, version = explained
    absent = document(tree, version, at={"explanation": "f" * 64, "part": "p2", "row": "p2r1"})
    assert codes(tree, [file(tree, absent)]) == ["answer-explanation-absent"]
    other = digest_of(file(tree, document(tree, version), on_base=True))
    on_answer = document(tree, version, at={"explanation": other, "part": "p2", "row": "p2r1"})
    assert codes(tree, [file(tree, on_answer)]) == ["answer-explanation-absent"]


# --- R2: the chain -----------------------------------------------------------------------------


def test_an_answer_supersedes_an_answer_once(explained: tuple[Tree, str]) -> None:
    """AC1: an answer may supersede one earlier answer that nothing else has superseded;
    superseding one already superseded is refused as a fork."""
    tree, version = explained
    first = digest_of(file(tree, document(tree, version), on_base=True))
    second = file(tree, document(tree, version, supersedes=first, date="2026-12-05"))
    assert codes(tree, [second]) == []
    tree.base_files[second.path] = (tree.root / second.path).read_bytes()
    fork = file(tree, document(tree, version, supersedes=first, date="2026-12-06"))
    assert codes(tree, [fork]) == ["answer-fork"]
    third = file(tree, document(tree, version, supersedes=digest_of(second), date="2026-12-06"))
    assert codes(tree, [third]) == []


def test_a_stranger_supersedes_is_refused(explained: tuple[Tree, str]) -> None:
    """R2: ``supersedes`` names an answer in the tree: not a hash nothing has, and not the
    explanation's own."""
    tree, version = explained
    dangling = file(tree, document(tree, version, supersedes="f" * 64))
    assert codes(tree, [dangling]) == ["answer-supersedes-unknown"]
    on_version = file(tree, document(tree, version, supersedes=version, date="2026-12-05"))
    assert codes(tree, [on_version]) == ["answer-supersedes-unknown"]


# --- F38-Q6: the merge's parent tree plus the pull request's own files -------------------------


def test_the_pinned_version_is_on_the_parent_tree_or_in_the_same_pull_request(
    explained: tuple[Tree, str],
) -> None:
    """F38-Q6, for the pin: the version an answer names is read on the merge's parent tree plus
    the pull request's own files. One that arrives in the same pull request is found; one that
    sits in the checkout only because it merged later (a replay on a newer main) is not."""
    tree, first = explained
    later = file_explanation(
        tree, explanation_document(tree, supersedes=first, date="2026-12-03", title="Redrawn")
    )
    pinned = {"explanation": digest_of(later), "part": "p2", "row": "p2r1"}
    answer = file(tree, document(tree, first, at=pinned))
    assert codes(tree, [later, answer]) == []  # one pull request files both
    assert codes(tree, [answer]) == ["answer-explanation-absent"]  # it was not there at the merge
    assert codes(tree, [answer], replay=False) == []  # the pre-flight reads its own checkout
    tree.base_files[later.path] = (tree.root / later.path).read_bytes()
    assert codes(tree, [answer]) == []  # merged first


def test_a_rival_merged_after_the_base_does_not_refuse_a_replay(
    explained: tuple[Tree, str],
) -> None:
    """F38-Q6, for the chain (F22-T11's lesson): a replay runs on main's tip, where an answer
    merged later may supersede the same one. The chain is judged as it stood at the merge."""
    tree, version = explained
    first = digest_of(file(tree, document(tree, version), on_base=True))
    file(tree, document(tree, version, supersedes=first, question="Why is that allowed here?"))
    replayed = file(tree, document(tree, version, supersedes=first, date="2026-12-05"))
    assert codes(tree, [replayed]) == []
    assert codes(tree, [replayed], replay=False) == ["answer-fork"]  # read on the tip, it is one


def test_two_answers_in_one_pull_request_cannot_fork(explained: tuple[Tree, str]) -> None:
    """The pull request's own files count too: two answers in one diff superseding the same
    answer are each the other's rival, and one that supersedes its companion is in order."""
    tree, version = explained
    first = digest_of(file(tree, document(tree, version), on_base=True))
    one = file(tree, document(tree, version, supersedes=first, date="2026-12-05"))
    two = file(tree, document(tree, version, supersedes=first, date="2026-12-06"))
    assert codes(tree, [one, two]) == ["answer-fork", "answer-fork"]
    (tree.root / two.path).unlink()
    follows = file(tree, document(tree, version, supersedes=digest_of(one), date="2026-12-06"))
    assert codes(tree, [one, follows]) == []


# --- beside the explanation, never mistaken for it ---------------------------------------------


def test_an_answer_is_never_read_as_a_version_or_a_signature(explained: tuple[Tree, str]) -> None:
    """R1: a file under ``explanation/answers/`` is not a version of the explanation and not a
    signature on one, so the chain, its head and its signatures are what they were."""
    tree, version = explained
    file(tree, document(tree, version), on_base=True)
    assert [v.hash for v in explanations.load_versions(tree.target)] == [version]
    head = explanations.head_of(tree.target)
    assert head is not None and head.hash == version
    assert explanations.load_signatures(tree.target) == []
    # and a new version of the explanation still supersedes its head, the answer beside it
    again = file_explanation(
        tree, explanation_document(tree, supersedes=version, date="2026-12-05", title="Again")
    )
    classification = modes.classify([again], author=SERVICE, graph_root=tree.root)
    assert [d.code for d in modes.check(tree.root, classification, base=tree.base)] == []


def test_an_answer_earns_nothing_on_the_ledger(explained: tuple[Tree, str]) -> None:
    """D-3 v3.56: commentary. The write-up credit reads gloss and explainer signatures by role,
    and an answer is neither."""
    tree, version = explained
    change = file(tree, document(tree, version))
    assert cli._added_signatures([change]) == []
    assert ROLE not in cli._SIGNATURE_SCHEMAS
