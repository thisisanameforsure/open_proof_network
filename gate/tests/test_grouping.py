"""F35-T7 / AC5, AC7: the grouping record (R8 to R10; D-37 v3.53).

A grouping is one reading of a target's Lean against a paper: groups of nodes and of an import's
declarations, each anchored to a place in a document. It merges in the explainer mode's way —
path, schema, content hash, no build — from any contributor, and is checked for form only: every
member resolves, nothing sits in two unrelated groups, every anchor and quoted phrase is in the
held source. A steward of the target or a curator may sign one, as an explainer is signed. Any
number coexist; the products show the newest signed and unsuperseded one, else the newest
unsuperseded. Every signature here is a real ``ssh-keygen`` one.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml
from grouping_support import (
    IMPORT,
    NODE,
    OTHER_NODE,
    PAPER_SHA,
    SIGNER,
    STEWARD,
    STRANGER,
    edited,
    grouping_doc,
    leads_comparison,
    make_keys,
    prepared,
    source_record,
    target_dir,
    write_grouping,
    write_source,
)
from harness import TARGET
from test_modes import CURATOR

from opn_gate import groupings, modes, paths, schemas
from opn_gate.paths import Change

SHA = "a" * 64


@pytest.fixture(scope="module")
def keys(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    return make_keys(tmp_path_factory.mktemp("grouping-keys"))


@pytest.fixture
def root(tmp_path: Path, keys: dict[str, Path]) -> Path:
    return prepared(tmp_path, keys)


def codes(root: Path, *changes: Change, opened_by: str = "anyone") -> list[str]:
    classification = modes.classify(list(changes), author=opened_by, graph_root=root)
    assert classification.mode == "explainer", classification.as_dict()
    return [d.code for d in modes.check(root, classification)]


def refused(root: Path, doc: dict[str, Any]) -> list[str]:
    _, change = write_grouping(root, doc)
    return codes(root, change)


# --- the paths (R8, R10) -----------------------------------------------------------------------


def test_the_grouping_paths_have_roles_and_the_explainer_mode() -> None:
    record = f"targets/{TARGET}/groupings/{SHA}.yaml"
    signature = f"targets/{TARGET}/groupings/signed/{SHA}-1.yaml"
    assert paths.locate(record) == paths.Located("grouping", record, TARGET, None)
    assert paths.locate(signature) == paths.Located("grouping-signature", signature, TARGET, None)
    assert paths.locate(f"targets/{TARGET}/groupings/deeper/{SHA}.yaml") is None
    assert paths.locate(f"targets/{TARGET}/groupings/{SHA}.md") is None
    assert modes.classify([Change("A", record)]).mode == "explainer"
    assert modes.classify([Change("A", record), Change("A", signature)]).mode == "explainer"
    # immutable: corrected by a record that supersedes it, never by an edit
    assert modes.classify([Change("M", record)]).problems[0].code == "path-forbidden"
    assert modes.classify([Change("D", signature)]).problems[0].code == "path-forbidden"
    # and never with a proof
    proof = f"targets/{TARGET}/nodes/{NODE}/Proof.lean"
    assert modes.classify([Change("A", record), Change("M", proof)]).mode is None


# --- AC5: a well-formed grouping passes, from anyone ---------------------------------------------


def test_a_well_formed_grouping_passes_and_builds_nothing(root: Path) -> None:
    digest, change = write_grouping(root)
    assert change.path == f"targets/{TARGET}/groupings/{digest}.yaml"
    classification = modes.classify([change], author="anyone", graph_root=root)
    assert classification.mode == "explainer"
    assert not classification.needs_gate and not classification.needs_admission
    assert not classification.needs_review
    assert modes.check(root, classification) == []


def test_a_grouping_over_nodes_alone_needs_no_import_and_no_document(root: Path) -> None:
    doc = grouping_doc(documents=[], comparisons=[leads_comparison("upper-bound")])
    doc["groups"] = [
        {**doc["groups"][0], "members": [{"node": NODE}], "anchor": None},
        {**doc["groups"][2], "members": [{"node": OTHER_NODE}]},
    ]
    assert refused(root, doc) == []


def test_a_cited_document_takes_section_and_page_anchors(root: Path) -> None:
    doc = edited(grouping_doc(), None, "documents", 0, "source")
    doc = edited(doc, {"document": "alon", "section": "2", "page": 3}, "groups", 0, "anchor")
    doc = edited(doc, {"document": "alon", "page": 9}, "groups", 1, "anchor")
    assert refused(root, doc) == []


# --- AC5: each refusal of R9, by its code --------------------------------------------------------


def test_the_file_is_named_for_its_own_bytes(root: Path) -> None:
    _, change = write_grouping(root, name=SHA)
    assert codes(root, change) == ["content-hash-name"]


def test_a_record_that_is_not_a_grouping_is_refused(root: Path) -> None:
    assert refused(root, edited(grouping_doc(), "lemma", "groups", 0, "kind")) == [
        "grouping-invalid"
    ]
    assert refused(root, grouping_doc(target="another-target")) == ["grouping-invalid"]
    twice = grouping_doc()
    twice["groups"].append(dict(twice["groups"][1]))  # two groups with one id
    assert refused(root, twice) == ["grouping-invalid"]
    not_a_record = b"- not\n- a record\n"
    path = target_dir(root) / "groupings" / f"{schemas.content_hash(not_a_record)}.yaml"
    path.write_bytes(not_a_record)
    assert codes(root, Change("A", path.relative_to(root).as_posix())) == ["grouping-invalid"]


def test_a_grouping_over_the_size_limit_is_refused(root: Path) -> None:
    doc = grouping_doc()
    filler = dict(doc["groups"][1])
    doc["groups"] = doc["groups"] + [
        {**filler, "id": f"filler-{i}", "summary": "x" * 600} for i in range(450)
    ]
    assert refused(root, doc) == ["grouping-too-large"]


@pytest.mark.parametrize(
    ("member", "why"),
    [
        ({"node": "no-such-node"}, "a node the target does not have"),
        ({"import": IMPORT, "declaration": "Erdos753.no_such_theorem"}, "not in the index"),
        ({"import": IMPORT, "modules": ["ErdosProblems.Nowhere"]}, "a prefix matching no module"),
        (
            {"import": IMPORT, "modules": ["ErdosProblems.Erdos75"]},
            "a prefix of a name, not a path",
        ),
        ({"import": "no-such-import", "declaration": "Erdos753.alon_prop_2_1"}, "no such import"),
    ],
)
def test_a_member_that_does_not_resolve_is_refused(
    root: Path, member: dict[str, str], why: str
) -> None:
    doc = grouping_doc()
    doc["groups"][0]["members"].append(member)
    assert refused(root, doc) == ["grouping-member-unknown"], why


def test_a_difference_names_a_member_that_resolves(root: Path) -> None:
    doc = edited(grouping_doc(), {"node": "no-such-node"}, "comparisons", 0, "member")
    assert refused(root, doc) == ["grouping-member-unknown"]


def test_a_member_in_two_unrelated_groups_is_refused(root: Path) -> None:
    """R9: a node or declaration sits in one group, or in a group and its ancestors. A module
    prefix counts as every declaration under it."""
    doc = grouping_doc()
    unrelated = {
        **doc["groups"][2],
        "id": "elsewhere",
        "parent": None,
        "members": [{"node": NODE}],
    }
    doc["groups"].append(unrelated)
    assert refused(root, doc) == ["grouping-member-twice"]

    by_prefix = grouping_doc()
    by_prefix["groups"].append(
        {
            **by_prefix["groups"][2],
            "id": "elsewhere",
            "parent": None,
            "members": [{"import": IMPORT, "declaration": "Erdos753.Counting.sum_le"}],
        }
    )
    assert refused(root, by_prefix) == ["grouping-member-twice"]


def test_a_member_in_a_group_and_its_ancestor_is_accepted(root: Path) -> None:
    doc = grouping_doc()
    # the parent holds the whole module tree, its child a part of it, a grandchild one theorem
    doc["groups"][0]["members"] = [{"import": IMPORT, "modules": ["ErdosProblems.Erdos753"]}]
    doc["comparisons"] = [leads_comparison("upper-bound")]
    doc["groups"].append(
        {
            **doc["groups"][2],
            "id": "one-sum",
            "parent": "counting",
            "members": [{"import": IMPORT, "declaration": "Erdos753.Counting.sum_le"}],
        }
    )
    assert refused(root, doc) == []


def test_a_parent_is_a_group_of_the_record_and_never_a_cycle(root: Path) -> None:
    assert refused(root, edited(grouping_doc(), "no-such-group", "groups", 2, "parent")) == [
        "grouping-parent-unknown"
    ]
    cycle = edited(grouping_doc(), "counting", "groups", 0, "parent")
    assert refused(root, cycle) == ["grouping-parent-cycle"]
    own = edited(grouping_doc(), "lower-bound", "groups", 1, "parent")
    assert refused(root, own) == ["grouping-parent-cycle"]


def test_a_group_with_no_members_says_the_lean_does_not_prove_it(root: Path) -> None:
    assert refused(root, edited(grouping_doc(), "part", "groups", 1, "coverage")) == [
        "grouping-group-empty"
    ]


def test_an_anchor_or_difference_names_what_the_record_lists(root: Path) -> None:
    anchor = edited(grouping_doc(), "eberhard", "groups", 0, "anchor", "document")
    assert refused(root, anchor) == ["grouping-reference-unknown"]
    difference = edited(grouping_doc(), "no-such-group", "comparisons", 0, "group")
    assert refused(root, difference) == ["grouping-reference-unknown"]


def test_a_label_or_line_range_the_source_does_not_hold_is_refused(root: Path) -> None:
    label = edited(grouping_doc(), {"document": "alon", "label": "p99"}, "groups", 0, "anchor")
    assert refused(root, label) == ["grouping-anchor-unresolved"]
    beyond = edited(grouping_doc(), {"document": "alon", "lines": [11, 400]}, "groups", 1, "anchor")
    assert refused(root, beyond) == ["grouping-anchor-unresolved"]
    backwards = edited(grouping_doc(), {"document": "alon", "lines": [9, 6]}, "groups", 1, "anchor")
    assert refused(root, backwards) == ["grouping-anchor-unresolved"]
    # a label is a \label of the source, not a word that occurs in it
    word = edited(
        grouping_doc(), {"document": "alon", "label": "proposition"}, "groups", 0, "anchor"
    )
    assert refused(root, word) == ["grouping-anchor-unresolved"]


def test_a_quoted_phrase_is_in_the_source_at_its_anchor(root: Path) -> None:
    absent = edited(grouping_doc(), "a phrase the paper never says", "groups", 0, "anchor", "quote")
    assert refused(root, absent) == ["grouping-quote-unresolved"]
    # in the paper, but not within the anchor's lines
    elsewhere = edited(grouping_doc(), "The upper bound holds", "groups", 1, "anchor", "quote")
    assert refused(root, elsewhere) == ["grouping-quote-unresolved"]
    # line breaks and runs of spaces in the source are not part of a phrase
    spaced = edited(grouping_doc(), "complete   $r$-partite\ngraph", "groups", 0, "anchor", "quote")
    assert refused(root, spaced) == []


def test_a_source_the_record_names_is_held_on_the_target(root: Path) -> None:
    doc = edited(grouping_doc(), "b" * 64, "documents", 0, "source")
    assert refused(root, doc) == ["grouping-source-unknown"]


def test_supersedes_names_a_grouping_on_the_record_not_yet_superseded(root: Path) -> None:
    first, added = write_grouping(root)
    assert codes(root, added) == []
    assert refused(root, grouping_doc(supersedes="c" * 64)) == ["grouping-supersedes-unknown"]
    second, change = write_grouping(root, grouping_doc(title="A second reading", supersedes=first))
    assert codes(root, change) == []
    rival = grouping_doc(title="A rival correction", supersedes=first)
    assert refused(root, rival) == ["grouping-superseded"]
    third = grouping_doc(title="A third reading", supersedes=second)
    assert refused(root, third) == []


def test_what_was_superseded_is_a_fact_about_the_base(root: Path) -> None:
    """A replay runs on main's tip, where a correction merged later sits beside the record
    (F22-T11): one that was not on the pull request's base does not make it a rival."""
    first, _ = write_grouping(root)
    _, change = write_grouping(root, grouping_doc(title="A second reading", supersedes=first))
    _, later = write_grouping(root, grouping_doc(title="Merged afterwards", supersedes=first))
    classification = modes.classify([change], author="anyone", graph_root=root)

    def base(rel: str) -> bytes | None:
        return None if rel == later.path else (root / rel).read_bytes()

    assert [d.code for d in modes.check(root, classification, base=base)] == []
    assert [d.code for d in modes.check(root, classification)] == ["grouping-superseded"]


# --- AC7: a document whose text may not be quoted ------------------------------------------------


def test_a_cited_document_is_never_quoted_and_a_held_one_is(root: Path) -> None:
    """AC7: with no licence and no permission the document is cited only (``source: null``), and
    a quoted phrase, a label or a line range against it is refused; with the permission recorded
    on its held source the same grouping passes."""
    held = grouping_doc()
    assert refused(root, held) == []
    cited = edited(held, None, "documents", 0, "source")
    assert sorted(set(refused(root, cited))) == [
        "grouping-anchor-unresolved",
        "grouping-quote-forbidden",
    ]
    quote_only = edited(cited, {"document": "alon", "section": "2", "quote": "The upper bound"},
                        "groups", 0, "anchor")  # fmt: skip
    quote_only = edited(quote_only, {"document": "alon", "page": 4}, "groups", 1, "anchor")
    assert refused(root, quote_only) == ["grouping-quote-forbidden"]


def test_a_source_held_without_licence_or_permission_is_not_quoted(root: Path) -> None:
    """Defence in depth: the source mode refuses such a directory, and a grouping reads one that
    reached the tree all the same as a document cited only."""
    bare = source_record(permission=None, licence=None, sha256="d" * 64)
    write_source(root, bare)
    doc = edited(grouping_doc(), "d" * 64, "documents", 0, "source")
    assert "grouping-quote-forbidden" in refused(root, doc)
    licensed = source_record(permission=None, licence="CC-BY-4.0", sha256="e" * 64)
    write_source(root, licensed)
    assert refused(root, edited(grouping_doc(), "e" * 64, "documents", 0, "source")) == []


# --- R10: signatures ------------------------------------------------------------------------------


def sign(root: Path, digest: str, by: str, key: Path, **overrides: Any) -> Change:
    path = groupings.sign(
        target_dir(root), digest, target_id=TARGET, signer_login=by, date="2026-11-29",
        key_path=key, signer=SIGNER,
    )  # fmt: skip
    if overrides:
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
        doc.update(overrides)
        path.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    return Change("A", path.relative_to(root).as_posix())


def test_a_curator_or_a_steward_signs_a_grouping(root: Path, keys: dict[str, Path]) -> None:
    digest, added = write_grouping(root)
    first = sign(root, digest, CURATOR, keys[CURATOR])
    assert first.path == f"targets/{TARGET}/groupings/signed/{digest}-1.yaml"
    doc = schemas.load_yaml(root / first.path, "grouping-signature/v1")
    assert doc["affirmation"] == groupings.AFFIRMATION
    assert groupings.AFFIRMATION == "I stand behind this reading of the Lean against the paper."
    assert codes(root, first, opened_by=CURATOR) == []
    # arriving with the grouping it signs, in one pull request
    assert codes(root, added, first, opened_by=CURATOR) == []
    second = sign(root, digest, STEWARD, keys[STEWARD])
    assert second.path.endswith(f"{digest}-2.yaml")
    assert codes(root, second, opened_by="someone-carrying-it") == []  # the steward's own key


def test_each_way_a_signature_is_invalid_is_refused_by_name(
    root: Path, keys: dict[str, Path]
) -> None:
    digest, _ = write_grouping(root)
    stranger = sign(root, digest, STRANGER, keys[STRANGER])
    assert codes(root, stranger, opened_by=STRANGER) == ["signer-unlisted"]
    other = sign(root, digest, CURATOR, keys[CURATOR], affirmation="I agree.")
    assert "affirmation-differs" in codes(root, other, opened_by=CURATOR)
    tampered = sign(root, digest, CURATOR, keys[CURATOR], date="2026-12-01")
    assert codes(root, tampered, opened_by=CURATOR) == ["signature-invalid"]
    elsewhere = sign(root, digest, CURATOR, keys[CURATOR], target="another-target")
    assert "signature-node" in codes(root, elsewhere, opened_by=CURATOR)
    not_theirs = sign(root, digest, CURATOR, keys[CURATOR])
    assert codes(root, not_theirs, opened_by=STRANGER) == ["signer-not-opener"]


def test_a_signature_names_a_grouping_on_the_record_and_is_named_for_it(
    root: Path, keys: dict[str, Path]
) -> None:
    digest, _ = write_grouping(root)
    with pytest.raises(groupings.GroupingError, match="nothing to sign"):
        sign(root, "f" * 64, CURATOR, keys[CURATOR])
    good = sign(root, digest, CURATOR, keys[CURATOR])
    misnamed = root / good.path.replace(f"{digest}-1", f"{'f' * 64}-1")
    (root / good.path).rename(misnamed)
    assert codes(root, Change("A", misnamed.relative_to(root).as_posix()), opened_by=CURATOR) == [
        "signature-name"
    ]
    # the grouping it signs is gone from the tree: nothing to stand behind
    for path in (target_dir(root) / "groupings").glob("*.yaml"):
        path.unlink()
    again = misnamed.rename(root / good.path)
    assert codes(root, Change("A", again.relative_to(root).as_posix()), opened_by=CURATOR) == [
        "grouping-absent"
    ]


def test_an_approval_key_signature_is_held_to_the_published_key(
    root: Path, keys: dict[str, Path]
) -> None:
    """D-3 v3.33, as an explainer is signed: the service signs for a signed-in login with the
    network's approval key, which must be ``keys/approval.pub`` in the parent tree."""
    from opn_gate import signed  # noqa: PLC0415

    digest, _ = write_grouping(root)
    doc = groupings.signature_document(
        target_id=TARGET, grouping_hash=digest, signer_login=CURATOR, date="2026-11-29"
    )
    assert doc["via"] == "approval-key"
    record = signed.sign(doc, keys[STRANGER], SIGNER)  # stands in for the approval key
    path = groupings.next_signature_path(target_dir(root), digest)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(record, sort_keys=False), encoding="utf-8")
    change = Change("A", path.relative_to(root).as_posix())
    assert codes(root, change, opened_by="opn-service") == ["signature-invalid"]
    (root / "keys").mkdir()
    public = subprocess.run(
        ["ssh-keygen", "-y", "-f", str(keys[STRANGER])], check=True, capture_output=True, text=True
    ).stdout
    (root / "keys" / "approval.pub").write_text(public, encoding="utf-8")
    assert codes(root, change, opened_by="opn-service") == []


# --- AC5: coexistence, and which one is shown ----------------------------------------------------


def shown(root: Path) -> tuple[str | None, list[dict[str, Any]]]:
    doc = groupings.product_doc(root, TARGET, "5" * 40, signer=SIGNER)
    assert doc is not None and schemas.violations(doc, "groupings/v1") == []
    return doc["shown"], doc["groupings"]


def test_two_groupings_of_one_target_coexist(root: Path) -> None:
    first, a = write_grouping(root)
    second, b = write_grouping(root, grouping_doc(title="Another reading", date="2026-11-30"))
    assert codes(root, a) == [] and codes(root, b) == [] and codes(root, a, b) == []
    current, listed = shown(root)
    assert {g["hash"] for g in listed} == {first, second}
    assert not any(g["superseded"] for g in listed)
    assert current == second  # the newer, neither signed


def test_a_superseding_grouping_replaces_the_first_as_shown(
    root: Path, keys: dict[str, Path]
) -> None:
    first, _ = write_grouping(root)
    sign(root, first, CURATOR, keys[CURATOR])
    assert shown(root)[0] == first
    second, _ = write_grouping(root, grouping_doc(title="Corrected", supersedes=first))
    current, listed = shown(root)
    assert current == second  # the signed one is superseded, so it is no longer shown
    by_hash = {g["hash"]: g for g in listed}
    assert by_hash[first]["superseded"] is True and by_hash[second]["superseded"] is False
    assert [s["signer"] for s in by_hash[first]["signers"]] == [CURATOR]
    assert by_hash[second]["signers"] == []


def test_a_signed_grouping_outranks_a_newer_unsigned_one(root: Path, keys: dict[str, Path]) -> None:
    older, _ = write_grouping(root)
    newer, _ = write_grouping(root, grouping_doc(title="Newer, unsigned", date="2026-12-05"))
    assert shown(root)[0] == newer
    sign(root, older, STEWARD, keys[STEWARD])
    assert shown(root)[0] == older
    sign(root, newer, CURATOR, keys[CURATOR])
    assert shown(root)[0] == newer  # both signed: the newer again


def test_a_signature_that_does_not_verify_counts_for_nothing(
    root: Path, keys: dict[str, Path]
) -> None:
    older, _ = write_grouping(root)
    newer, _ = write_grouping(root, grouping_doc(title="Newer, unsigned", date="2026-12-05"))
    sign(root, older, CURATOR, keys[CURATOR], date="2026-12-01")  # tampered after signing
    current, listed = shown(root)
    assert current == newer
    assert all(g["signers"] == [] for g in listed)


def test_a_target_with_no_grouping_has_no_product(root: Path) -> None:
    assert groupings.product_doc(root, TARGET, "5" * 40, signer=SIGNER) is None
    assert PAPER_SHA  # the source alone is no grouping
