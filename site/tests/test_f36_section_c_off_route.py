"""F36-T10 (the owner's feedback of 2026-12-03, item 18): one count of what is on no route, and no
statement in both places.

On erdos-753 "Not on a route" listed nine statements that Figure 1 draws on Route 1, and the
figure's link said "5 more statements" where the section listed twenty. Two causes, each held here:

* A route with nothing open is drawn whole, as its ``follow/`` twin (F34-T58), while "on a route"
  still read its plain view, which stops at the proved root.
* The link counted what the old all-routes layout left out, never the statements of the
  speculative column (which no page draws any more) nor the superseded ones; §2 lists both.

Now ``one_view.off_route`` decides, for both, from what the picker can draw: each numbered end as it
is drawn, a strictly harder one included, and each finished proof ("P").
"""

from __future__ import annotations

import re
from collections.abc import Callable
from html import unescape
from pathlib import Path
from typing import Any

import pytest
from harness import TARGET
from test_column_rules import every_kind
from test_crux_band import band_tree
from test_f34_not_on_route import placed
from test_finding_proved_route_open import closable_doc, layouts_of, proved_doc, statements
from test_one_view import followed_doc, off_route, with_proof
from test_one_view_dominated import harder_doc, harder_tree
from test_routes_view import node, render_tree, two_routes

from opn_site import dag, one_view

PAGE = f"problems/{TARGET}/index.html"


def link_count(html: str) -> int:
    """How many statements the figure's link says are not on a route (no link: none)."""
    m = re.search(r'<p class="off-route-line"><a href="#not-on-route">(\d+) more', html)
    return int(m.group(1)) if m else 0


def drawn_from_the_picker(d: one_view.Drawing) -> set[str]:
    """Every statement some end of the picker draws: an end named whole draws its ``follow/`` twin
    (graph.js's ``whole``), a folded one counts with its folds open."""
    lays = layouts_of(d)
    m = re.search(r'<svg class="dag"[^>]* data-whole="([^"]*)"', d.svg)
    whole = m.group(1).split() if m else []
    out: set[str] = set()
    ends = re.findall(
        r'<g class="sel-node kind-(?:leaf|proof)[^"]*" data-view="([^"]+)"',
        d.selector + d.harder_selector,
    )
    for end in map(unescape, ends):
        key = one_view.FOLLOW + end if end in whole else end
        out |= statements(lays.get(f"{key}{one_view.ALL_OPEN}", lays[key]))
    return out


def stray_doc() -> dict[str, Any]:
    """A finished proof with a statement beside it that its term never used."""
    g = proved_doc()
    g["nodes"].append(with_proof(node("u", "proved", origin="authored"), []))
    return g


def two_proofs() -> dict[str, Any]:
    """``closable_doc`` with a statement only a proof's closure holds."""
    g = closable_doc()
    g["nodes"].append(with_proof(node("w", "proved", origin="authored"), []))
    return g


@pytest.mark.parametrize(
    "doc", [proved_doc, closable_doc, stray_doc, followed_doc, harder_doc, every_kind]
)
def test_on_a_route_is_everything_an_end_of_the_picker_draws(
    doc: Callable[[], dict[str, Any]],
) -> None:
    g = doc()
    d = one_view.drawing(g, [], href={})
    every = {str(n["node_id"]) for n in g["nodes"]}
    drawn = drawn_from_the_picker(d) & every
    assert drawn
    assert d.on_route == drawn
    assert link_count(d.toggle) == d.hidden == len(every - drawn)


def test_a_finished_proof_the_picker_draws_is_on_a_route() -> None:
    g = two_proofs()
    marks = [dag.ProofMarks(frozenset({"t", "w"}), frozenset({("w", "t")}))]
    d = one_view.drawing(g, [], href={}, proofs=marks, proof_labels=["Proof 1 · root"])
    assert 'data-view="proof/0"' in d.selector, "guard: the proof is an end of the picker"
    assert "w" in d.on_route and d.toggle == ""


@pytest.mark.parametrize("tree", [two_routes, band_tree, off_route, harder_tree])
def test_the_figures_link_counts_the_rows_of_section_two(
    tree: Callable[[Path], Path], tmp_path: Path
) -> None:
    page = render_tree(tree(tmp_path / "g"))[PAGE]
    assert link_count(page) == sum(placed(page).values())
