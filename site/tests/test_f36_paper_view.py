"""F36-T5: what the paper page says is derived in one place (``paper_view``).

Labels are words computed from the record, only "As the paper has it" counts as such, a passage
with no Lean folds only when it is long and holds nothing else, and the Lean a reader is shown has
lost its comments and nothing more. In-memory records; the page itself is ``test_grouping_outline``.
"""

from __future__ import annotations

from typing import Any

import pytest

from opn_site import model, paper_view, tex

SHA = "a" * 64


def group(gid: str = "g", **over: Any) -> dict[str, Any]:
    g: dict[str, Any] = {
        "id": gid,
        "title": f"Group {gid}",
        "short": None,
        "summary": "One sentence.",
        "kind": "statement",
        "parent": None,
        "members": [{"node": "n"}],
        "anchor": {"document": "paper", "lines": [1, 2]},
        "coverage": "full",
        "covered_by": None,
        "why": None,
        "route": None,
        "basis": "read",
    }
    return {**g, **over}


def compared(relation: str, *, material: bool = True, of: str = "g") -> dict[str, Any]:
    return {
        "group": of,
        "member": None,
        "document_says": "a",
        "lean_says": "b",
        "relation": relation,
        "material": material,
        "cost": None,
    }


def record(*groups: dict[str, Any], comparisons: Any = (), documents: Any = None) -> dict[str, Any]:
    paper = {"id": "paper", "title": "P", "authors": ["A"], "url": "https://x.org/", "source": SHA}
    return {
        "leads": "n",
        "documents": [paper] if documents is None else documents,
        "groups": list(groups),
        "comparisons": list(comparisons),
    }


def label(g: dict[str, Any], *comparisons: dict[str, Any]) -> str | None:
    return paper_view.label_of(record(g, comparisons=comparisons), g)


# --- labels ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("relations", "expected"),
    [
        ((), "as-paper"),
        (("equal",), "as-paper"),
        (("weaker",), "weaker"),
        (("partial",), "part"),
        (("stronger",), "more"),
        (("more-general",), "more"),
        (("different-definition",), "different"),
        (("weaker", "stronger"), "both"),
        (("partial", "more-general"), "both"),
        (("weaker", "different-definition"), "weaker"),
        (("more-general", "different-definition"), "different"),
    ],
)
def test_a_full_group_s_label_is_its_material_relations(
    relations: tuple[str, ...], expected: str
) -> None:
    assert label(group(), *(compared(r) for r in relations)) == expected


def test_a_comparison_that_is_not_material_changes_no_label() -> None:
    found = [compared(r, material=False) for r in paper_view.RELATION_WORDS]
    assert label(group(), *found) == "as-paper"


def test_another_group_s_comparison_changes_no_label() -> None:
    assert label(group(), compared("weaker", of="other")) == "as-paper"


def test_coverage_outranks_every_relation() -> None:
    more = compared("stronger")
    assert label(group(coverage="part", why="w"), more) == "part"
    assert label(group(coverage="none", why="w", members=[]), more) == "none"
    assert label(group(coverage="none", why="w", anchor=None, members=[])) == "none"


def test_a_route_is_the_label_only_when_nothing_lesser_is() -> None:
    assert label(group(route="by counting")) == "route"
    assert label(group(route="by counting"), compared("stronger")) == "route"
    assert label(group(route="by counting"), compared("weaker")) == "weaker"
    assert label(group(route="by counting", coverage="part", why="w")) == "part"


def test_lean_with_no_place_in_the_paper_says_so_and_no_paper_means_no_label() -> None:
    g = group(anchor=None)
    assert label(g) == "only"
    assert paper_view.label_of(record(g, documents=[]), g) is None


def test_a_bare_heading_wears_no_label_and_is_counted_nowhere() -> None:
    heading, step = group("h", members=[]), group("s", parent="h")
    doc = record(heading, step)
    labels = [paper_view.label_of(doc, g) for g in doc["groups"]]
    assert labels == [None, "as-paper"]
    assert paper_view.tally(labels).total == 1
    # carried by another group, it is no bare heading
    carried = group("h", members=[], covered_by="s")
    assert paper_view.label_of(record(carried, step), carried) == "as-paper"


def test_only_as_the_paper_has_it_counts_as_such() -> None:
    t = paper_view.tally(["as-paper", "route", "more", "part", "none", None, "as-paper"])
    assert (t.as_paper, t.total) == (2, 6)
    assert t.words() == (
        "2 as the paper has it, 1 where the Lean says more, 1 proved another way, "
        "1 in part, 1 not in the Lean"
    )


# --- the Lean -------------------------------------------------------------------------------------


def test_comments_go_and_strings_stay() -> None:
    lean = (
        "import Mathlib\n/-! a /- nested -/ note -/\n\n\n-- line\n"
        'def s : String := "-- no /- comment \\" -/"  -- tail\n'
    )
    assert paper_view.without_comments(lean) == (
        'import Mathlib\n\ndef s : String := "-- no /- comment \\" -/"'
    )


def test_a_quoted_name_is_no_comment() -> None:
    """Found on the live record: ``--`` inside a node's module name cut the import line short."""
    lean = "import Nodes.«erdos-753--h1».Context -- note\ndef q := '\"' -- x\n"
    assert paper_view.without_comments(lean) == (
        "import Nodes.«erdos-753--h1».Context\ndef q := '\"'"
    )


@pytest.mark.parametrize("slot", [":= by\n  sorry", ":= by sorry", ":= sorry", ":=\n  sorry"])
def test_a_statement_loses_only_its_slot(slot: str) -> None:
    lean = f"import Mathlib\nopen Finset\n\n/-- doc -/\ntheorem t (h : a := b) : True {slot}\n"
    assert paper_view.statement_lean(lean) == (
        "import Mathlib\nopen Finset\n\ntheorem t (h : a := b) : True"
    )
    short = paper_view.statement_lean(lean, header=False)
    assert short == "open Finset\n\ntheorem t (h : a := b) : True"


def test_a_phrase_cut_inside_a_formula_is_shown_as_source() -> None:
    assert paper_view.quoted("a $k$-set") == '<span class="math">a $k$-set</span>'
    for cut in ("c_1 r \\log m", "at most $c r", "x^2 < y"):
        assert paper_view.quoted(cut).startswith("<code>"), cut
    assert "&lt;" in paper_view.quoted("x^2 < y")


def test_a_lean_block_is_escaped_and_holds_every_line() -> None:
    html = paper_view.lean_block("theorem t :\n    a < b")
    assert '<span class="ll i0">theorem t :</span>' in html
    assert '<span class="ll i2">a &lt; b</span>' in html
    assert "style=" not in html  # the CSP allows no inline style attribute to rely on


# --- folds ----------------------------------------------------------------------------------------

LONG = "\n".join(f"Line {k} of a passage nobody has formalized yet." for k in range(9))
PAPER = (
    "\\documentclass{amsart}\n\\newtheorem{theorem}{Theorem}\n\\begin{document}\n"  # 1-3
    "\\begin{theorem}\\label{t1}\nAll is well.\n\\end{theorem}\n\n"  # 4-7
    f"{LONG}\n\n"  # 8-16, 17
    "A short last word.\n"  # 18
    "\\end{document}\n"
)


def reading(*groups: dict[str, Any], text: str = PAPER) -> paper_view.Reading:
    view = model.GroupingsView(
        product={"shown": SHA, "groupings": []},
        shown=record(*groups),
        texts={"paper": (text, None)},
    )
    found = paper_view.read(view)
    assert found is not None
    return found


def folded(*groups: dict[str, Any], text: str = PAPER) -> list[tuple[int, int, list[str]]]:
    r = reading(*groups, text=text)
    [t] = r.texts
    assert t.paper is not None
    found = paper_view.folds(r, t)
    return [(t.paper.blocks[a].first, t.paper.blocks[b - 1].last, w) for a, (b, w) in found.items()]


def uncovered(**anchor: Any) -> dict[str, Any]:
    a = {"document": "paper", **anchor}
    return group("gone", coverage="none", why="not done", members=[], anchor=a)


def test_a_long_passage_with_no_lean_folds_and_its_statement_does_not() -> None:
    g = uncovered(label="t1", lines=[4, 6], proof_lines=[8, 16])
    assert folded(g) == [(8, 16, ["gone"])]
    assert reading(g).names == {"gone": "Theorem 1"}


def test_a_short_passage_stays_open() -> None:
    assert folded(uncovered(lines=[18, 18])) == []
    short = PAPER.replace(LONG, "\n".join(LONG.splitlines()[:7]))
    assert folded(uncovered(lines=[8, 14]), text=short) == []


def test_a_passage_with_lean_beside_it_never_folds() -> None:
    step = group("step", anchor={"document": "paper", "lines": [10, 11]})
    assert folded(uncovered(lines=[8, 16]), step) == []


def test_a_numbered_statement_inside_an_uncovered_range_stays_visible() -> None:
    [(first, last, _)] = folded(uncovered(lines=[4, 16]))
    assert (first, last) == (8, 16)


def test_the_results_are_the_paper_s_numbered_ones_and_a_remark_is_not() -> None:
    r = reading(
        group("t", anchor={"document": "paper", "label": "t1"}),
        group("remark", anchor={"document": "paper", "lines": [18, 18]}),
    )
    assert [g["id"] for g in r.numbered] == ["t"]
    assert (r.results.as_paper, r.results.total, r.passages.total) == (1, 1, 2)


def test_a_paper_the_converter_refuses_keeps_the_record_and_names_the_construct() -> None:
    bad = PAPER.replace("All is well.", "All is \\zzz{well}.")
    r = reading(group("t", anchor={"document": "paper", "label": "t1"}), text=bad)
    [t] = r.texts
    assert t.paper is None
    assert isinstance(t.refused, tex.TexError) and "zzz" in t.refused.construct
    assert [g["id"] for g in r.numbered] == ["t"]  # every statement, with no text to number them
