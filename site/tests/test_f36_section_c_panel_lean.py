"""F36-T9 (the owner's feedback of 2026-12-03, item 17): a statement the page calls proved shows
its Lean in the problem page's panel without the closing ``sorry``, and says so.

The ``sorry`` is the slot a proof fills, so on a proved statement it read as the proof missing. An
open statement keeps it, and so does the file itself, which the panel still links.
"""

from __future__ import annotations

import re
from html import unescape
from pathlib import Path

import fixture
import pytest
from harness import TARGET
from panel_text import visible_text
from test_routes_view import REPO

from opn_site import model, render

SAID = "Shown without the closing sorry, the slot a proof fills."


@pytest.fixture(scope="module")
def panels(tmp_path_factory: pytest.TempPathFactory) -> dict[str, tuple[str, str]]:
    """Each statement's status and its panel's "What is claimed"."""
    root: Path = fixture.build(tmp_path_factory.mktemp("f36-t9"))
    site = model.load_site(root, fixture.COMMIT)
    tv = site.targets[TARGET]
    r = render.Renderer(site, repo_url=REPO)
    out = {}
    for nid, nv in tv.nodes.items():
        m = re.search(
            r'<section class="panel-sec" data-section="claim">(.*?)</section>',
            r.statement_panel(tv, nv),
            re.S,
        )
        assert m is not None, nid
        out[nid] = (nv.status, m.group(1))
    assert {"proved"} < {s for s, _ in out.values()}, "guard: proved and open statements both"
    return out


def lean_of(claim: str) -> str:
    m = re.search(r'<pre class="lean[^"]*">(.*?)</pre>', claim, re.S)
    assert m is not None
    return unescape(m.group(1))


def test_a_proved_statements_panel_lean_has_no_closing_sorry(
    panels: dict[str, tuple[str, str]],
) -> None:
    for nid, (status, claim) in panels.items():
        if status == "proved":
            assert "sorry" not in lean_of(claim), (nid, lean_of(claim))
            assert "theorem" in lean_of(claim) and not lean_of(claim).rstrip().endswith(":="), nid
            assert SAID in " ".join(visible_text(claim.replace("<details", "<div")).split()), nid


def test_an_open_statements_panel_lean_keeps_its_sorry(panels: dict[str, tuple[str, str]]) -> None:
    for nid, (status, claim) in panels.items():
        if status != "proved":
            assert lean_of(claim).rstrip().endswith("sorry"), nid
            assert "the slot a proof fills" not in claim, nid


def test_only_the_slot_is_taken_out_and_only_what_was_removed_is_said() -> None:
    doc = "/-- why `x` -- and so on -/\n"
    kept, words = render.without_slot(doc + "theorem Opn.x : 1 = 1 := by\n  sorry\n")
    assert kept == doc + "theorem Opn.x : 1 = 1"  # the panel's doc comment stays
    assert "comments" not in words
    # a comment after the slot: the comments go too, and that is said
    kept, words = render.without_slot(doc + "theorem Opn.x : 1 = 1 := by\n  sorry -- TODO\n")
    assert kept == "theorem Opn.x : 1 = 1"
    assert "without its comments" in words
    # no slot, nothing removed, nothing said
    assert render.without_slot("def a := 1") == ("def a := 1", "")


def test_a_proved_hole_listed_in_a_panel_has_no_closing_sorry_either(tmp_path: Path) -> None:
    site = model.load_site(fixture.build(tmp_path / "g"), fixture.COMMIT)
    tv = site.targets[TARGET]
    r = render.Renderer(site, repo_url=REPO)
    for nv in tv.nodes.values():
        shown = r.hole_statement(tv, nv)
        assert ("sorry</pre>" in shown) == (nv.status != "proved"), (nv.node_id, shown)
        assert ("the slot a proof fills" in shown) == (nv.status == "proved")
