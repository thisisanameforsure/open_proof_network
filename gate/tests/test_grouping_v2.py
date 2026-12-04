"""F36-T1 (D-37 v3.55): what ``grouping/v2`` adds to the form the gate checks.

A published match must be able to say that a passage is a heading, that another group carries it,
that the Lean has part of it and why, and it must compare the statement a reader meets first."""

from __future__ import annotations

from pathlib import Path

import pytest
from grouping_support import NODE, edited, grouping_doc, leads_comparison, write_grouping
from test_grouping import keys, refused, root  # noqa: F401 — the prepared tree

from opn_gate import groupings, schemas


def test_the_leading_statement_is_compared(root: Path) -> None:  # noqa: F811
    doc = grouping_doc()
    doc["comparisons"] = doc["comparisons"][:1]
    assert refused(root, doc) == ["grouping-leads-uncompared"]


def test_the_leading_statement_is_a_node_of_the_target(root: Path) -> None:  # noqa: F811
    doc = edited(grouping_doc(), "no-such-node", "leads")
    assert "grouping-member-unknown" in refused(root, doc)


def test_a_heading_holds_no_lean_of_its_own(root: Path) -> None:  # noqa: F811
    doc = grouping_doc()
    heading = {**doc["groups"][0], "id": "section-2", "members": [], "anchor": None}
    doc["groups"] = [heading, {**doc["groups"][0], "parent": "section-2"}, *doc["groups"][1:]]
    assert refused(root, doc) == []
    alone = [{**heading, "id": "section-3"}, *doc["groups"]]
    assert refused(root, {**doc, "groups": alone}) == ["grouping-group-empty"]


def test_a_passage_may_be_carried_by_another_group(root: Path) -> None:  # noqa: F811
    doc = edited(grouping_doc(), "full", "groups", 1, "coverage")
    assert refused(root, edited(doc, "upper-bound", "groups", 1, "covered_by")) == []
    assert refused(root, edited(doc, "nowhere", "groups", 1, "covered_by")) == [
        "grouping-reference-unknown"
    ]
    own = edited(doc, "lower-bound", "groups", 1, "covered_by")
    assert refused(root, own) == ["grouping-reference-unknown"]


@pytest.mark.parametrize("coverage", ["part", "none"])
def test_what_is_missing_has_a_reason(root: Path, coverage: str) -> None:  # noqa: F811
    doc = edited(
        edited(grouping_doc(), coverage, "groups", 0, "coverage"), None, "groups", 0, "why"
    )
    assert refused(root, doc) == ["grouping-invalid"]


def test_an_equal_comparison_is_never_material() -> None:
    doc = grouping_doc(comparisons=[{**leads_comparison("upper-bound"), "material": True}])
    assert schemas.violations(doc, groupings.SCHEMA)


def test_proof_lines_are_lines_of_the_source(root: Path) -> None:  # noqa: F811
    anchor = {"document": "alon", "label": "p21"}
    good = edited(grouping_doc(), {**anchor, "proof_lines": [1, 2]}, "groups", 0, "anchor")
    assert refused(root, good) == []
    bad = edited(grouping_doc(), {**anchor, "proof_lines": [1, 4000]}, "groups", 0, "anchor")
    assert refused(root, bad) == ["grouping-anchor-unresolved"]


def test_an_external_theorem_is_named_and_not_resolved(root: Path) -> None:  # noqa: F811
    members = [{"node": NODE}, {"external": "Finset.all_card_le_biUnion_card_iff_exists_injective"}]
    doc = edited(grouping_doc(), members, "groups", 0, "members")
    assert refused(root, doc) == []
    # two groups may each rest on the same theorem of Mathlib's
    twice = edited(doc, [members[1]], "groups", 1, "members")
    assert refused(root, edited(twice, "full", "groups", 1, "coverage")) == []


def test_a_modules_member_lists_prefixes(root: Path) -> None:  # noqa: F811
    digest, _ = write_grouping(root)
    assert digest
    doc = grouping_doc()
    doc["groups"][2]["members"][0]["modules"].append("No.Such.Module")
    assert refused(root, doc) == ["grouping-member-unknown"]
