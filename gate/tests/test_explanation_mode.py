"""F38-T2 (R1 to R4; AC1 to AC3): explanations and their signatures at the gate (D-3 v3.54).

An explanation is the script of a narrated video of a settled target's proof, filed as
``targets/<id>/explanation/<sha256>.yaml`` by anyone; a steward of the target or a curator signs
the head version as ``explanation/signed/<hash>-<n>.yaml``. Both are appends: they claim nothing a
verdict reads, and an explanation earns nothing on the ledger (F38-Q3).

The fixture is the shelving tree (``shelving_support.Tree``): the propositional target, curated,
Alice an active steward under her own key, the approval key published, ``base`` the merge's
parent tree. Its root is proved here with a passing attestation (``Tree.prove``).
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import pytest
import yaml
from harness import TARGET
from shelving_support import ALICE, ROOT, SERVICE, SIGNER, STRANGER, A, T, Tree, make_keys
from test_modes import CURATOR

from opn_gate import cli, explanations, modes, paths, signed
from opn_gate.paths import Change

COMMIT = "c" * 40


@pytest.fixture(scope="module")
def keys(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    return make_keys(tmp_path_factory.mktemp("explanation-keys"))


@pytest.fixture
def tree(tmp_path: Path, keys: dict[str, Path]) -> Tree:
    return Tree(tmp_path, keys)


@pytest.fixture
def proved(tree: Tree) -> Tree:
    tree.prove(ROOT, used=[A, T])
    assert tree.load().statuses[ROOT] == "proved"
    return tree


# --- the record -------------------------------------------------------------------------------


def statement(tree: Tree, node_id: str) -> dict[str, str]:
    return {"id": node_id, "hash": tree.load().nodes[node_id].statement_hash}


def document(tree: Tree, **overrides: Any) -> dict[str, Any]:
    doc: dict[str, Any] = {
        "schema": explanations.SCHEMA,
        "target": TARGET,
        "supersedes": None,
        "author": "opn-studio",
        "drafted_with": "claude-opus-5-5 through opn-studio",
        "date": "2026-12-02",
        "licence": "CC-BY-4.0",
        "read_at": COMMIT,
        "title": "Swapping and reassociating a conjunction",
        "voice": {"provider": "polly-neural", "voice_id": "Matthew", "rate": 86},
        "row_pause": 1.0,
        "media": {"video": "a" * 64, "manifest": "b" * 64, "captions": "d" * 64, "seconds": 90.0},
        "parts": [
            {"id": "p1", "title": "The claim", "says": "What is proved.", "kind": "part",
             "statements": [statement(tree, ROOT)],
             "rows": [{"id": "p1r1", "narration": "The root.", "screen": "A ∧ B",
                       "context": False, "speaks_formula": True}]},
            {"id": "p2", "title": "The steps", "says": "Two lemmas.", "kind": "part",
             "statements": [statement(tree, A), statement(tree, T)],
             "rows": [{"id": "p2r1", "narration": "Reassociate.", "screen": "(A ∧ B) ∧ C",
                       "context": False, "speaks_formula": False},
                      {"id": "p2r2", "narration": "Swap.", "screen": "B ∧ A",
                       "context": True, "speaks_formula": False}]},
            {"id": "p3", "title": "A steward's word", "says": "Why it matters.",
             "kind": "steward-words", "statements": [],
             "rows": [{"id": "p3r1", "narration": "A note.", "screen": "-",
                       "context": True, "speaks_formula": False}]},
        ],
    }  # fmt: skip
    doc.update(overrides)
    return doc


def file(tree: Tree, doc: dict[str, Any], *, on_base: bool = False) -> Change:
    """The record under its own hash; ``on_base`` puts it on the merge's parent tree too."""
    data = yaml.safe_dump(doc, sort_keys=False, allow_unicode=True).encode("utf-8")
    digest = hashlib.sha256(data).hexdigest()
    path = explanations.directory(tree.target) / f"{digest}.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    rel = path.relative_to(tree.root).as_posix()
    if on_base:
        tree.base_files[rel] = data
    return Change("A", rel)


def digest_of(change: Change) -> str:
    return Path(change.path).stem


def codes(tree: Tree, changes: list[Change], *, opened_by: str = SERVICE) -> list[str]:
    classification = modes.classify(changes, author=opened_by, graph_root=tree.root)
    assert classification.ok, classification.as_dict()
    assert classification.mode == "append", classification.as_dict()
    return [d.code for d in modes.check(tree.root, classification, base=tree.base)]


def signature(
    tree: Tree,
    who: str,
    digest: str,
    *,
    key: str | None = None,
    via: str = signed.VIA_SSH,
    **overrides: Any,
) -> Change:
    """A signature by ``who`` on version ``digest``, signed with ``key`` (their own by default;
    ``approval`` for the service's approval-key signature)."""
    version = next(v for v in explanations.load_versions(tree.target) if v.hash == digest)
    doc = explanations.signature_document(
        target_id=TARGET, version=version, signer_login=who, date="2026-12-02", via=via
    )
    doc.update(overrides)
    doc = signed.sign(doc, tree.keys[key or who], SIGNER)
    path = explanations.next_signature_path(tree.target, digest)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(doc, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return Change("A", path.relative_to(tree.root).as_posix())


def approved(tree: Tree, who: str, digest: str, **overrides: Any) -> Change:
    return signature(tree, who, digest, key="approval", via=signed.VIA_APPROVAL_KEY, **overrides)


# --- AC1 --------------------------------------------------------------------------------------


def test_an_explanation_of_a_proved_target_passes(proved: Tree) -> None:
    """F38-AC1: an explanation of a proved target, naming its statements with their hashes,
    classifies as an append and passes, as the merge and as the service's pre-flight; renamed to
    a hash that is not its bytes' it is refused, naming the name it should have."""
    change = file(proved, document(proved))
    located = paths.locate(change.path)
    assert located is not None and located.role == "explanation"
    assert located.target_id == TARGET and located.node_id is None
    assert codes(proved, [change]) == []
    data = (proved.root / change.path).read_bytes()
    found = modes.check_as_service(proved.root, change.path, data, service_login=SERVICE)
    assert [d.code for d in found] == []

    renamed = Path(change.path).with_name(f"{'e' * 64}.yaml").as_posix()
    (proved.root / change.path).rename(proved.root / renamed)
    classification = modes.classify([Change("A", renamed)], author=SERVICE, graph_root=proved.root)
    found = modes.check(proved.root, classification, base=proved.base)
    assert [d.code for d in found] == ["content-hash-name"]
    assert found[0].details["expected"] == f"{digest_of(change)}.yaml"


def test_a_second_version_supersedes_the_head(proved: Tree) -> None:
    first = file(proved, document(proved), on_base=True)
    second = file(proved, document(proved, supersedes=digest_of(first), date="2026-12-03"))
    assert codes(proved, [second]) == []


def test_a_version_with_bad_parts_is_refused_by_name(proved: Tree) -> None:
    """F38-R3: part ids and row ids are unique, a row is its part's, a part names a statement
    and a steward's words name none."""
    doc = document(proved)
    doc["parts"][1]["id"] = "p1"  # a part id repeats, and its rows are no longer its own
    assert set(codes(proved, [file(proved, doc)])) == {"explanation-structure"}
    bends: list[tuple[int, str | None, dict[str, Any]]] = [
        (1, "p2r1", {}),  # a row id repeats
        (0, "p1r9", {}),  # a row of another part (p2's first row)
        (0, None, {"statements": []}),  # a part about nothing (p1)
        (2, None, {"statements": [statement(proved, A)]}),  # a steward's words about one (p3)
    ]
    for index, row_id, part_fields in bends:
        doc = document(proved)
        if row_id is not None:
            doc["parts"][1]["rows"][index]["id"] = row_id
        else:
            doc["parts"][index].update(part_fields)
        assert codes(proved, [file(proved, doc)]) == ["explanation-structure"], doc


def test_a_record_for_another_target_is_refused(proved: Tree) -> None:
    change = file(proved, document(proved, target="another-target"))
    assert codes(proved, [change]) == ["explanation-target"]


def test_a_fork_or_a_second_chain_is_refused(proved: Tree) -> None:
    """F38-R3: ``supersedes`` is null exactly when the chain is empty, and otherwise the head:
    a second chain, a version superseding a superseded one, and one superseding a version that
    is not there are each refused."""
    first = file(proved, document(proved), on_base=True)
    file(proved, document(proved, supersedes=digest_of(first), date="2026-12-03"), on_base=True)
    second_chain = file(proved, document(proved, title="Another start"))
    assert codes(proved, [second_chain]) == ["explanation-fork"]
    fork = file(proved, document(proved, supersedes=digest_of(first), title="A fork"))
    assert codes(proved, [fork]) == ["explanation-fork"]
    dangling = file(proved, document(proved, supersedes="f" * 64, title="Dangling"))
    assert codes(proved, [dangling]) == ["explanation-fork"]


def test_a_rival_merged_after_the_base_does_not_refuse_a_replay(proved: Tree) -> None:
    """F22-T11's lesson: a replay runs on main's tip, where a version merged later sits beside
    this one. The head is judged on the base plus the pull request's own files."""
    first = file(proved, document(proved), on_base=True)
    file(proved, document(proved, supersedes=digest_of(first), title="Merged later"))
    replayed = file(proved, document(proved, supersedes=digest_of(first), date="2026-12-03"))
    assert codes(proved, [replayed]) == []


# --- AC2 --------------------------------------------------------------------------------------


def test_an_open_root_or_a_stale_hash_is_refused(tree: Tree) -> None:
    """F38-AC2: an explanation of a target whose root is not proved is refused, and so is one
    naming a statement the target lacks or a hash other than the statement's."""
    assert tree.load().statuses[ROOT] != "proved"
    found = codes(tree, [file(tree, document(tree))])
    assert found == ["explanation-root-open"]

    tree.prove(ROOT, used=[A, T])
    doc = document(tree)
    doc["parts"][1]["statements"][0]["hash"] = "0" * 64
    assert codes(tree, [file(tree, doc)]) == ["explanation-statement-hash"]
    doc = document(tree)
    doc["parts"][1]["statements"].append({"id": "no-such-node", "hash": "0" * 64})
    assert codes(tree, [file(tree, doc)]) == ["explanation-statement-unknown"]


def test_an_unloadable_target_is_refused_by_name(proved: Tree) -> None:
    change = file(proved, document(proved))
    meta = proved.node_dir(A) / "META.yaml"
    meta.write_text("schema: meta/v1\nid: [not, a, node]\n", encoding="utf-8")
    assert codes(proved, [change]) == ["graph-unreadable"]


# --- AC3 --------------------------------------------------------------------------------------


def test_only_a_steward_signs_the_head(proved: Tree) -> None:
    """F38-AC3: a signature by someone who is neither a steward of the target nor a curator, one
    on a superseded version, and one repeating a different video hash are each refused; a
    steward's own SSH signature and an approval-key signature on the head pass."""
    first = file(proved, document(proved), on_base=True)
    head = file(proved, document(proved, supersedes=digest_of(first), date="2026-12-03"))
    tree_base = proved.base_files
    tree_base[head.path] = (proved.root / head.path).read_bytes()
    old, new = digest_of(first), digest_of(head)

    assert codes(proved, [approved(proved, STRANGER, new)]) == ["signer-unlisted"]
    assert codes(proved, [approved(proved, ALICE, old)]) == ["explanation-not-head"]
    assert codes(proved, [approved(proved, ALICE, new, video="9" * 64)]) == [
        "explanation-media-differs"
    ]

    assert codes(proved, [signature(proved, ALICE, new)]) == []  # under her steward key
    assert codes(proved, [approved(proved, ALICE, new)]) == []  # through the site
    assert codes(proved, [approved(proved, CURATOR, new)]) == []
    assert codes(proved, [signature(proved, CURATOR, new)], opened_by=CURATOR) == []


def test_a_signature_is_held_to_its_key_and_its_opener(proved: Tree) -> None:
    head = digest_of(file(proved, document(proved), on_base=True))
    other = approved(proved, ALICE, head)
    path = proved.root / other.path
    doc = yaml.safe_load(path.read_text())
    doc["signer"] = CURATOR  # tampered: the signature no longer verifies
    path.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    assert codes(proved, [other]) == ["signature-invalid"]
    # approval-key claimed, another key carried
    forged = signature(proved, ALICE, head, key=STRANGER, via=signed.VIA_APPROVAL_KEY)
    assert codes(proved, [forged]) == ["signature-invalid"]
    # an SSH signature under a key that is not her steward key is hers only if she opened it
    borrowed = signature(proved, ALICE, head, key=STRANGER)
    assert codes(proved, [borrowed]) == ["signer-not-opener"]
    assert codes(proved, [borrowed], opened_by=ALICE) == []


def test_a_signature_for_another_target_or_absent_version_is_refused(proved: Tree) -> None:
    head = digest_of(file(proved, document(proved), on_base=True))
    assert codes(proved, [approved(proved, ALICE, head, target="another-target")]) == [
        "explanation-target"
    ]
    version = (proved.target / "explanation" / f"{head}.yaml").read_bytes()
    sig = approved(proved, ALICE, head)
    (proved.target / "explanation" / f"{head}.yaml").unlink()
    found = codes(proved, [sig])
    assert "explanation-absent" in found, found
    assert version  # the version was there when signed


def test_a_version_and_its_signature_in_one_pull_request_pass(proved: Tree) -> None:
    version = file(proved, document(proved))
    assert codes(proved, [version, approved(proved, ALICE, digest_of(version))]) == []


# --- the ledger (F38-Q3, D-3 v3.54) -----------------------------------------------------------


def test_a_signed_explanation_earns_nothing_on_the_ledger(proved: Tree) -> None:
    """The write-up credit reads gloss and explainer signatures by role; an explanation's
    signature is neither, so a merge adding one credits nobody."""
    head = digest_of(file(proved, document(proved), on_base=True))
    sig = approved(proved, ALICE, head)
    assert cli._added_signatures([sig]) == []
    assert "explanation-signature" not in cli._SIGNATURE_SCHEMAS
