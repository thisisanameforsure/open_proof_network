"""F41-T1 (R9; AC6): a signature beside the version it names (D-3 v3.58).

A steward who changes a part of a target's video in the Studio publishes the new version and
their signature on it in one pull request. The gate admits a signature whose explanation arrives
in the same pull request when that explanation supersedes the head of the target's chain in the
tree, the merge's parent tree; it then reads the arriving version as the latest. A signature on
any other version is refused as before (``explanation-not-head``): on an arriving version that
does not supersede the head, and on the old head beside a version that supersedes it, since the
old head is no longer the version the page plays once the pull request merges. The signer is
still an active steward of the target or a listed curator.

The fixture and the record builders are F38-T2's (``test_explanation_mode``): the shelving tree,
its root proved, Alice an active steward under her own key, the approval key published, ``base``
the merge's parent tree.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from shelving_support import ALICE, ROOT, SERVICE, STRANGER, A, T, Tree, make_keys
from test_explanation_mode import approved, digest_of, document, file, signature
from test_modes import CURATOR

from opn_gate import modes
from opn_gate.paths import Change


@pytest.fixture(scope="module")
def keys(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    return make_keys(tmp_path_factory.mktemp("f41-keys"))


@pytest.fixture
def proved(tmp_path: Path, keys: dict[str, Path]) -> Tree:
    tree = Tree(tmp_path, keys)
    tree.prove(ROOT, used=[A, T])
    assert tree.load().statuses[ROOT] == "proved"
    return tree


@pytest.fixture
def chain(proved: Tree) -> tuple[Tree, str]:
    """A target whose chain is one merged version, the head, on the base."""
    head = file(proved, document(proved), on_base=True)
    return proved, digest_of(head)


def run(tree: Tree, changes: list[Change], *, opened_by: str = SERVICE) -> list[str]:
    """Classify the pull request (it must be a clean append) and check it on the base."""
    classification = modes.classify(changes, author=opened_by, graph_root=tree.root)
    assert classification.ok, classification.as_dict()
    assert classification.mode == "append", classification.as_dict()
    return [d.code for d in modes.check(tree.root, classification, base=tree.base)]


def successor(tree: Tree, head: str, **overrides: object) -> Change:
    """A new version superseding ``head``, as the Studio publishes it; not on the base."""
    return file(tree, document(tree, supersedes=head, date="2026-12-07", **overrides))


# --- the new head and its signature together --------------------------------------------------


@pytest.mark.parametrize("order", ["version-first", "signature-first"])
def test_a_new_head_and_its_signature_in_one_pull_request_pass(
    chain: tuple[Tree, str], order: str
) -> None:
    """F41-AC6: the version supersedes the head on the base, and a steward's approval-key
    signature (the Studio's, through the service) on it passes, whichever file comes first."""
    tree, head = chain
    version = successor(tree, head)
    sig = approved(tree, ALICE, digest_of(version))
    changes = [version, sig] if order == "version-first" else [sig, version]
    assert run(tree, changes) == []


def test_an_ssh_signature_and_a_curators_pass_beside_the_new_head(
    chain: tuple[Tree, str],
) -> None:
    """The steward's own SSH key, and a curator's signature by either route, are each admitted
    beside the version they name."""
    tree, head = chain
    version = successor(tree, head)
    new = digest_of(version)
    assert run(tree, [version, signature(tree, ALICE, new)]) == []
    assert run(tree, [version, approved(tree, CURATOR, new)]) == []
    assert run(tree, [signature(tree, CURATOR, new), version], opened_by=CURATOR) == []


def test_the_first_version_and_its_signature_still_pass(proved: Tree) -> None:
    """An empty chain: the arriving version supersedes nothing, which is the head (none)."""
    version = file(proved, document(proved))
    assert run(proved, [version, approved(proved, ALICE, digest_of(version))]) == []


def test_a_signature_in_its_own_pull_request_still_passes(chain: tuple[Tree, str]) -> None:
    """Today's route is untouched: the head merged before, its signature alone."""
    tree, head = chain
    assert run(tree, [approved(tree, ALICE, head)]) == []
    assert run(tree, [signature(tree, ALICE, head)]) == []


# --- refused as before --------------------------------------------------------------------------


def test_a_signature_on_the_old_head_beside_its_successor_is_refused(
    chain: tuple[Tree, str],
) -> None:
    """Once the pull request merges the old head is superseded; a signature on it is not on the
    version the page plays, so it is refused even though it was the head on the base."""
    tree, head = chain
    version = successor(tree, head)
    assert run(tree, [version, approved(tree, ALICE, head)]) == ["explanation-not-head"]
    assert run(tree, [signature(tree, ALICE, head), version]) == ["explanation-not-head"]


@pytest.mark.parametrize("shape", ["fork", "second-chain", "dangling"])
def test_a_signature_on_an_arriving_version_that_does_not_supersede_the_head_is_refused(
    proved: Tree, shape: str
) -> None:
    """The base's chain is two versions; the arriving one supersedes the superseded first
    (a fork), nothing (a second chain) or a version that is not there. Each is refused as a
    version (``explanation-fork``), and the signature on it is refused too, though the arriving
    version is the newest by date and so a tip of the tree the pull request leaves."""
    first = digest_of(file(proved, document(proved), on_base=True))
    file(proved, document(proved, supersedes=first, date="2026-12-03"), on_base=True)
    supersedes = {"fork": first, "second-chain": None, "dangling": "f" * 64}[shape]
    stray = file(proved, document(proved, supersedes=supersedes, date="2026-12-07", title=shape))
    found = run(proved, [stray, approved(proved, ALICE, digest_of(stray))])
    assert sorted(found) == ["explanation-fork", "explanation-not-head"], found


def test_a_signature_on_one_of_two_arriving_successors_is_refused(chain: tuple[Tree, str]) -> None:
    """Two versions arriving together that each supersede the head leave no one new head (F38-Q6:
    a pull request files one version), so neither may be signed beside them, and nor may the
    head they both supersede."""
    tree, head = chain
    one = successor(tree, head, title="One")
    two = successor(tree, head, title="Two")
    for digest in (digest_of(one), digest_of(two), head):
        found = run(tree, [one, two, approved(tree, ALICE, digest)])
        assert "explanation-not-head" in found, (digest, found)


def test_two_versions_in_one_pull_request_are_refused_unsigned(chain: tuple[Tree, str]) -> None:
    """F38-Q6 made a rule: a pull request files one version. Two arriving versions that each
    supersede the head would otherwise both pass the chain check, which leaves the pull request's
    own files out, and an unsigned pull request would merge a fork."""
    tree, head = chain
    one = successor(tree, head, title="One")
    two = successor(tree, head, title="Two")
    assert "explanation-one-per-pull-request" in run(tree, [one, two])
    assert "explanation-one-per-pull-request" not in run(tree, [one])


def test_a_stranger_beside_the_new_head_is_refused(chain: tuple[Tree, str]) -> None:
    """The signer of an arriving version is still a steward of the target or a curator."""
    tree, head = chain
    version = successor(tree, head)
    assert run(tree, [version, approved(tree, STRANGER, digest_of(version))]) == ["signer-unlisted"]


def test_a_signature_naming_other_media_than_the_arriving_version_is_refused(
    chain: tuple[Tree, str],
) -> None:
    """The signature repeats the arriving version's video and manifest, as it repeats a merged
    one's (F38-R4)."""
    tree, head = chain
    version = successor(tree, head)
    sig = approved(tree, ALICE, digest_of(version), video="9" * 64)
    assert run(tree, [version, sig]) == ["explanation-media-differs"]


def test_a_replay_on_a_later_tip_is_judged_as_the_merge_was(chain: tuple[Tree, str]) -> None:
    """F22-T11: on a replay, a version merged after this pull request sits in the checkout and
    not on the base. It does not make this pull request's version, or its signature, a fork."""
    tree, head = chain
    version = successor(tree, head)
    file(tree, document(tree, supersedes=digest_of(version), date="2026-12-08", title="Later"))
    assert run(tree, [version, approved(tree, ALICE, digest_of(version))]) == []
