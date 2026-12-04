"""F40-T2 (R19; AC8): a steward's or curator's signature on an answer clip, at the gate (D-3 v3.57).

An answer to a question on an explanation (F39) may be signed as
``targets/<id>/explanation/answers/signed/<hash>-<n>.yaml`` (``explanation-answer-signature/v1``):
the signer watched that clip and read its script, and it answers the question. The record repeats
the answer's video and manifest hashes, carries the one fixed sentence, and is signed by SSH or
through the service with the approval key, for an active steward of the target or a listed
curator. It is an append: it claims nothing a verdict reads and earns nothing. The Studio files an
answer and its signature in one pull request (F40-Q5), so the answer a signature names is read on
the merge's parent tree plus the pull request's own files.

The fixture is the shelving tree (``shelving_support.Tree``), as ``test_answer_mode`` uses it:
the propositional target with its root proved and one explanation merged, Alice an active steward
under her own key, the owner the listed curator, the approval key published, ``base`` the merge's
parent tree. Every record is synthetic.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml
from harness import TARGET
from shelving_support import ALICE, ROOT, SERVICE, SIGNER, STRANGER, A, T, Tree, make_keys
from test_answer_mode import codes, document
from test_answer_mode import file as file_answer
from test_explanation_mode import digest_of
from test_explanation_mode import document as explanation_document
from test_explanation_mode import file as file_explanation
from test_explanation_mode import signature as explanation_signature
from test_modes import CURATOR

from opn_gate import answers, cli, explanations, modes, paths, signed
from opn_gate.paths import Change

ROLE: paths.Role = "explanation-answer-signature"
#: The clip and manifest hashes ``test_answer_mode.document`` gives every answer.
VIDEO, MANIFEST = "7" * 64, "8" * 64


@pytest.fixture(scope="module")
def keys(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    return make_keys(tmp_path_factory.mktemp("answer-signature-keys"))


@pytest.fixture
def tree(tmp_path: Path, keys: dict[str, Path]) -> Tree:
    return Tree(tmp_path, keys)


@pytest.fixture
def explained(tree: Tree) -> tuple[Tree, str]:
    """The proved target with one explanation merged: the tree and that version's hash."""
    tree.prove(ROOT, used=[A, T])
    assert tree.load().statuses[ROOT] == "proved"
    version = file_explanation(tree, explanation_document(tree), on_base=True)
    return tree, digest_of(version)


@pytest.fixture
def answered(explained: tuple[Tree, str]) -> tuple[Tree, str]:
    """That tree with one answer merged: the tree and the answer's hash."""
    tree, version = explained
    return tree, digest_of(file_answer(tree, document(tree, version), on_base=True))


# --- the record -------------------------------------------------------------------------------


def signature(
    tree: Tree,
    who: str,
    digest: str,
    *,
    key: str | None = None,
    via: str = signed.VIA_SSH,
    named: str | None = None,
    on_base: bool = False,
    **overrides: Any,
) -> Change:
    """A signature by ``who`` on answer ``digest``, signed with ``key`` (their own by default;
    ``approval`` for the service's approval-key signature), under the next free number.
    ``named`` is the file's name when a test bends it; ``on_base`` merges it first."""
    doc: dict[str, Any] = {
        "schema": answers.SIGNATURE_SCHEMA,
        "target": TARGET,
        "answer": digest,
        "video": VIDEO,
        "manifest": MANIFEST,
        "affirmation": answers.AFFIRMATION,
        "signer": who,
        "date": "2026-12-04",
        signed.VIA_FIELD: via,
    }
    doc.update(overrides)
    doc = signed.sign(doc, tree.keys[key or who], SIGNER)
    directory = answers.directory(tree.target) / answers.SIGNED_DIR
    directory.mkdir(parents=True, exist_ok=True)
    taken = len(list(directory.glob(f"{doc['answer']}-*.yaml")))
    path = directory / (named or f"{doc['answer']}-{taken + 1}.yaml")
    data = yaml.safe_dump(doc, sort_keys=False, allow_unicode=True).encode("utf-8")
    path.write_bytes(data)
    rel = path.relative_to(tree.root).as_posix()
    if on_base:
        tree.base_files[rel] = data
    return Change("A", rel)


def approved(tree: Tree, who: str, digest: str, **overrides: Any) -> Change:
    """The live shape: signed through the service with the approval key for the login ``who``."""
    return signature(tree, who, digest, key="approval", via=signed.VIA_APPROVAL_KEY, **overrides)


# --- R19: the role ----------------------------------------------------------------------------


def test_the_path_has_a_role_of_its_own() -> None:
    """R19: ``explanation/answers/signed/<hash>-<n>.yaml`` is a signature on an answer and
    nothing else's path; the answer's, the explanation's and its signature's are what they were;
    nothing nested or misplaced is one."""
    digest = "a" * 64
    located = paths.locate(f"targets/{TARGET}/explanation/answers/signed/{digest}-1.yaml")
    assert located is not None and located.role == ROLE
    assert located.target_id == TARGET and located.node_id is None
    yml = paths.locate(f"targets/{TARGET}/explanation/answers/signed/{digest}-12.yml")
    assert yml is not None and yml.role == ROLE

    answer = paths.locate(f"targets/{TARGET}/explanation/answers/{digest}.yaml")
    assert answer is not None and answer.role == "explanation-answer"
    version = paths.locate(f"targets/{TARGET}/explanation/{digest}.yaml")
    assert version is not None and version.role == "explanation"
    on_video = paths.locate(f"targets/{TARGET}/explanation/signed/{digest}-1.yaml")
    assert on_video is not None and on_video.role == "explanation-signature"

    for stray in (
        f"targets/{TARGET}/explanation/answers/signed/{digest}-1.md",
        f"targets/{TARGET}/explanation/answers/signed/{digest}-1.json",
        f"targets/{TARGET}/explanation/answers/signed/sub/{digest}-1.yaml",
        f"targets/{TARGET}/explanation/answers/signed/.yaml",
        f"targets/{TARGET}/explanation/answers/signed/signed/{digest}-1.yaml",
        f"targets/{TARGET}/explanation/signed/answers/{digest}-1.yaml",
        f"targets/{TARGET}/answers/signed/{digest}-1.yaml",
        f"targets/{TARGET}/nodes/{ROOT}/explanation/answers/signed/{digest}-1.yaml",
    ):
        assert paths.locate(stray) is None, stray


def test_the_role_is_in_every_table_a_new_role_must_be_in() -> None:
    """R19: appendable, never modified, nobody's alone to add, validated against the reader's own
    schema, and not named for its bytes. Alone, with the answer it signs and with the other
    appends it is the append mode; it joins no other family, so none is left to a fallthrough."""
    assert ROLE in paths.APPEND_ROLES
    assert ROLE not in paths.CONTENT_HASHED_ROLES
    assert ROLE not in paths.MODIFIABLE_ROLES
    assert ROLE not in paths.CURATOR_ROLES
    assert ROLE not in modes.EXPLAINER_FAMILY and ROLE not in modes.PANEL_ROLES
    assert ROLE not in modes.RECORD_MODES
    assert paths.SCHEMAS_FOR_ROLE[ROLE] == (answers.SIGNATURE_SCHEMA,)
    assert modes._mode_for({ROLE}) == "append"
    assert modes._mode_for({ROLE, "explanation-answer"}) == "append"
    assert modes._mode_for({ROLE, "explanation", "explanation-signature"}) == "append"
    assert modes._mode_for({ROLE, "gloss"}) is None
    assert modes._mode_for({ROLE, "steward"}) is None


# --- AC8: who signs -----------------------------------------------------------------------------


def test_a_steward_or_a_curator_signs_an_answer(answered: tuple[Tree, str]) -> None:
    """AC8: a steward of the target and a listed curator each sign a merged answer, through the
    site with the approval key or with their own SSH key; each classifies as an append."""
    tree, answer = answered
    change = approved(tree, ALICE, answer)
    located = paths.locate(change.path)
    assert located is not None and located.role == ROLE
    assert codes(tree, [change]) == []  # a steward, through the site
    assert codes(tree, [signature(tree, ALICE, answer)]) == []  # under her steward key
    assert codes(tree, [approved(tree, CURATOR, answer)]) == []
    assert codes(tree, [signature(tree, CURATOR, answer)], opened_by=CURATOR) == []


def test_someone_who_is_neither_is_refused(answered: tuple[Tree, str]) -> None:
    """AC8: a signature naming a login that is not an active steward of the target and not a
    listed curator is refused by name, however it was made."""
    tree, answer = answered
    assert codes(tree, [approved(tree, STRANGER, answer)]) == ["signer-unlisted"]
    own = signature(tree, STRANGER, answer)
    assert codes(tree, [own], opened_by=STRANGER) == ["signer-unlisted"]


def test_a_signature_is_held_to_its_key_and_its_opener(answered: tuple[Tree, str]) -> None:
    """The explanation signature's own rules, by the same verifier: a tampered record does not
    verify, an approval-key signature carries the published approval key, and an SSH signature
    under a key that is not the signer's steward key is theirs only if they opened it."""
    tree, answer = answered
    other = approved(tree, ALICE, answer)
    path = tree.root / other.path
    doc = yaml.safe_load(path.read_text())
    doc["signer"] = CURATOR  # tampered: the signature no longer verifies
    path.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    assert codes(tree, [other]) == ["signature-invalid"]
    forged = signature(tree, ALICE, answer, key=STRANGER, via=signed.VIA_APPROVAL_KEY)
    assert codes(tree, [forged]) == ["signature-invalid"]
    borrowed = signature(tree, ALICE, answer, key=STRANGER)
    assert codes(tree, [borrowed]) == ["signer-not-opener"]
    assert codes(tree, [borrowed], opened_by=ALICE) == []


# --- AC8: the answer it names -----------------------------------------------------------------


def test_an_answer_that_is_nowhere_is_refused(answered: tuple[Tree, str]) -> None:
    """AC8: naming an answer that is neither in the tree nor in the pull request is refused by
    name; so is naming something under ``explanation/`` that is not an answer (the video's own
    hash)."""
    tree, _ = answered
    assert codes(tree, [approved(tree, ALICE, "f" * 64)]) == ["answer-absent"]
    version = explanations.head_of(tree.target)
    assert version is not None
    assert codes(tree, [approved(tree, ALICE, version.hash)]) == ["answer-absent"]


def test_an_answer_and_its_signature_in_one_pull_request_pass(
    explained: tuple[Tree, str],
) -> None:
    """AC8, F40-Q5: publishing files the answer and the steward's signature on it in one pull
    request. The answer is not on the merge's parent tree; it arrives with its signature, both
    are one append, and each passes its own check."""
    tree, version = explained
    answer = file_answer(tree, document(tree, version, asked_by="viewers"))
    assert tree.base(answer.path) is None
    signed_with_it = approved(tree, ALICE, digest_of(answer))
    classification = modes.classify([answer, signed_with_it], author=SERVICE, graph_root=tree.root)
    assert classification.ok and classification.mode == "append", classification.as_dict()
    assert [loc.role for loc in classification.located] == ["explanation-answer", ROLE]
    assert classification.node_id is None and classification.target_id == TARGET
    assert codes(tree, [answer, signed_with_it]) == []
    assert codes(tree, [signed_with_it, answer]) == []  # in either order
    # with a new version of the explanation in the same pull request too
    again = explanation_document(tree, supersedes=version, date="2026-12-05", title="Again")
    assert codes(tree, [file_explanation(tree, again), answer, signed_with_it]) == []


def test_the_answer_is_on_the_parent_tree_or_in_the_same_pull_request(
    explained: tuple[Tree, str],
) -> None:
    """F38-Q6, for the answer a signature names: read on the merge's parent tree plus the pull
    request's own files. One that sits in the checkout only because it merged later (a replay
    on a newer main) is not there; the service's pre-flight reads its own checkout."""
    tree, version = explained
    answer = file_answer(tree, document(tree, version))
    alone = approved(tree, ALICE, digest_of(answer))
    assert codes(tree, [alone]) == ["answer-absent"]  # it was not there at the merge
    assert codes(tree, [alone], replay=False) == []  # the pre-flight reads its own checkout
    tree.base_files[answer.path] = (tree.root / answer.path).read_bytes()
    assert codes(tree, [alone]) == []  # merged first


def test_a_signature_for_another_target_is_refused(answered: tuple[Tree, str]) -> None:
    tree, answer = answered
    assert codes(tree, [approved(tree, ALICE, answer, target="another-target")]) == [
        "explanation-target"
    ]


# --- AC8: what it repeats ----------------------------------------------------------------------


def test_another_video_or_manifest_is_refused(answered: tuple[Tree, str]) -> None:
    """AC8: a signature names the bytes its signer watched. Repeating a video hash, or a
    manifest hash, other than the answer's is refused by name."""
    tree, answer = answered
    found = modes.check(
        tree.root,
        modes.classify(
            [approved(tree, ALICE, answer, video="9" * 64)], author=SERVICE, graph_root=tree.root
        ),
        base=tree.base,
    )
    assert [d.code for d in found] == ["answer-media-differs"]
    assert found[0].details["kind"] == "video" and found[0].details["expected"] == VIDEO
    assert codes(tree, [approved(tree, ALICE, answer, manifest="9" * 64)]) == [
        "answer-media-differs"
    ]
    # the captions are not repeated, so the schema has no word for them
    assert codes(tree, [approved(tree, ALICE, answer, captions="9" * 64)]) == ["record-invalid"]


def test_another_sentence_is_refused(answered: tuple[Tree, str]) -> None:
    """R19: the affirmation is the one fixed sentence. The video's own sentence, which says
    something else, is not it."""
    tree, answer = answered
    assert explanations.AFFIRMATION != answers.AFFIRMATION
    for sentence in (explanations.AFFIRMATION, answers.AFFIRMATION.rstrip("."), "I agree."):
        change = approved(tree, ALICE, answer, affirmation=sentence)
        assert codes(tree, [change]) == ["affirmation-differs"], sentence


def test_a_file_named_for_another_answer_is_refused(answered: tuple[Tree, str]) -> None:
    """R19: the file is ``<hash>-<n>.yaml``, ``<hash>`` the answer it names and ``<n>`` a
    positive integer."""
    tree, answer = answered
    for name in (f"{'e' * 64}-1.yaml", f"{answer}.yaml", f"{answer}-0.yaml", f"{answer}-x.yaml"):
        change = approved(tree, ALICE, answer, named=name)
        assert codes(tree, [change]) == ["signature-name"], name


def test_a_record_that_is_not_the_schema_is_refused(answered: tuple[Tree, str]) -> None:
    """A signature on the video misfiled under ``answers/signed/`` is not this record."""
    tree, answer = answered
    version = explanations.head_of(tree.target)
    assert version is not None
    on_video = explanation_signature(tree, ALICE, version.hash)
    misfiled = answers.directory(tree.target) / answers.SIGNED_DIR / f"{answer}-1.yaml"
    misfiled.parent.mkdir(parents=True, exist_ok=True)
    (tree.root / on_video.path).rename(misfiled)
    change = Change("A", misfiled.relative_to(tree.root).as_posix())
    assert set(codes(tree, [change])) == {"record-invalid"}


# --- a superseded answer ----------------------------------------------------------------------


def test_a_superseded_answer_is_not_signed(answered: tuple[Tree, str]) -> None:
    """R19: a signature is on an answer the page can show. One that a later answer in the tree
    supersedes is refused, as a signature on a superseded version of the video is; the answer
    that replaced it is signed."""
    tree, first = answered
    version = explanations.head_of(tree.target)
    assert version is not None
    newer = document(tree, version.hash, supersedes=first, date="2026-12-05")
    second = digest_of(file_answer(tree, newer, on_base=True))
    assert codes(tree, [approved(tree, ALICE, first)]) == ["answer-superseded"]
    assert codes(tree, [approved(tree, ALICE, second)]) == []


def test_a_superseding_answer_counts_from_the_parent_tree_or_the_pull_request(
    answered: tuple[Tree, str],
) -> None:
    """F38-Q6, for the chain: an answer that supersedes the signed one in the same pull request
    counts; one that merged after the base (a replay on a newer main) does not, so a signature
    merged while its answer was current is not refused on a replay."""
    tree, first = answered
    version = explanations.head_of(tree.target)
    assert version is not None
    newer = file_answer(tree, document(tree, version.hash, supersedes=first, date="2026-12-05"))
    on_first = approved(tree, ALICE, first)
    assert codes(tree, [on_first]) == []  # the newer answer merged later
    assert codes(tree, [on_first], replay=False) == ["answer-superseded"]  # read on the tip
    assert codes(tree, [newer, on_first]) == ["answer-superseded"]  # one pull request
    assert codes(tree, [newer, approved(tree, ALICE, digest_of(newer))]) == []


# --- append-only, and the service's pre-flight --------------------------------------------------


def test_a_merged_signature_is_never_modified_or_deleted(answered: tuple[Tree, str]) -> None:
    tree, answer = answered
    change = approved(tree, ALICE, answer, on_base=True)
    for status in ("M", "D"):
        classification = modes.classify(
            [Change(status, change.path)], author=SERVICE, graph_root=tree.root
        )
        assert [d.code for d in classification.problems] == ["path-forbidden"], status


def test_the_service_judges_a_signature_before_any_pull_request(
    explained: tuple[Tree, str],
) -> None:
    """The service's pre-flight (``check_as_service``) over a scratch tree: the answer written
    first, then its signature, each judged as the merge would; a stranger's is refused there."""
    tree, version = explained
    answer = file_answer(tree, document(tree, version, asked_by="viewers"))
    data = (tree.root / answer.path).read_bytes()
    found = modes.check_as_service(tree.root, answer.path, data, service_login=SERVICE)
    assert [d.code for d in found] == []
    for who, expected in ((ALICE, []), (CURATOR, []), (STRANGER, ["signer-unlisted"])):
        change = approved(tree, who, digest_of(answer))
        data = (tree.root / change.path).read_bytes()
        found = modes.check_as_service(tree.root, change.path, data, service_login=SERVICE)
        assert [d.code for d in found] == expected, who


# --- the reader (R20) -------------------------------------------------------------------------


def test_the_reader_names_who_signed_each_answer(explained: tuple[Tree, str]) -> None:
    """R20: ``answers.signatures`` gives, for a target's tree, each signed answer's hash with the
    logins whose signature on it re-verified, in file order and once each; an unsigned answer is
    not in it."""
    tree, version = explained
    signed_one = digest_of(file_answer(tree, document(tree, version)))
    unsigned = digest_of(file_answer(tree, document(tree, version, question="And why here?")))
    assert answers.signatures(tree.target, SIGNER) == {}
    approved(tree, ALICE, signed_one)
    assert answers.signatures(tree.target, SIGNER) == {signed_one: [ALICE]}
    signature(tree, CURATOR, signed_one)
    approved(tree, ALICE, signed_one)  # a second signature by one person is one signer
    found = answers.signatures(tree.target, SIGNER)
    assert found == {signed_one: [ALICE, CURATOR]}
    assert found.get(unsigned, []) == []
    assert answers.signatures(tree.target / "nowhere", SIGNER) == {}


def test_a_bad_signature_is_not_returned_by_the_reader(explained: tuple[Tree, str]) -> None:
    """Only a valid signature is a claim: one that does not verify, repeats another video, says
    another sentence, is named for another answer, names an answer that is not there, or does
    not validate counts for nothing, and the good one beside it still counts."""
    tree, version = explained
    answer = digest_of(file_answer(tree, document(tree, version)))
    tampered = approved(tree, ALICE, answer)
    path = tree.root / tampered.path
    doc = yaml.safe_load(path.read_text())
    doc["signer"] = CURATOR
    path.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    approved(tree, ALICE, answer, video="9" * 64)
    approved(tree, ALICE, answer, affirmation=explanations.AFFIRMATION)
    approved(tree, ALICE, answer, named=f"{'e' * 64}-1.yaml")
    approved(tree, ALICE, "f" * 64)
    approved(tree, ALICE, answer, named=f"{answer}-9.yaml", date="today")  # not the schema
    assert answers.signatures(tree.target, SIGNER) == {}
    signature(tree, CURATOR, answer)
    assert answers.signatures(tree.target, SIGNER) == {answer: [CURATOR]}


def test_the_readers_beside_it_do_not_take_a_signature_for_their_own(
    answered: tuple[Tree, str],
) -> None:
    """``answers/signed/`` is a directory beside the answers: the answers' reader, the chain of
    the explanation and the video's own signatures are what they were, and a signature on the
    video is not a signature on an answer."""
    tree, answer = answered
    version = explanations.head_of(tree.target)
    assert version is not None
    approved(tree, ALICE, answer)
    explanation_signature(tree, ALICE, version.hash)
    assert [a.hash for a in answers.load(tree.target)] == [answer]
    assert [v.hash for v in explanations.load_versions(tree.target)] == [version.hash]
    assert [s.explanation for s in explanations.load_signatures(tree.target)] == [version.hash]
    assert answers.signatures(tree.target, SIGNER) == {answer: [ALICE]}
    assert [a.answer.hash for a in answers.shown(tree.target).at] == [answer]


# --- the ledger -------------------------------------------------------------------------------


def test_a_signed_answer_earns_nothing_on_the_ledger(answered: tuple[Tree, str]) -> None:
    """D-3 v3.57: commentary. The write-up credit reads gloss and explainer signatures by role,
    and a signature on an answer is neither, with the answer beside it or alone."""
    tree, answer = answered
    change = approved(tree, ALICE, answer)
    beside = Change("A", f"targets/{TARGET}/explanation/answers/{answer}.yaml")
    assert cli._added_signatures([change]) == []
    assert cli._added_signatures([beside, change]) == []
    assert ROLE not in cli._SIGNATURE_SCHEMAS
