"""F36-T11 (the owner's feedback of 2026-12-03, item 19): Figure 1 of a problem with one route.

* The selected box is ink with white text. A proved box kept an old ``fill-opacity: .22``, so the
  selected root of a solved problem was grey with white text.
* The "row of dots" over the drawing was the bottom of a label ("Statements no line joins to the
  rest"), drawn at the top edge of a view that has no such group: its ``group_y`` is 0, which the
  script read as a place.
* With one route there is nothing to pick: the picker and its Tree/List switch are not shown.
  "P" was a finished proof; the figure says so in words, links how to read it, and offers to draw
  it when it is not what the route already draws. Where the picker stays, its hint explains P.
"""

from __future__ import annotations

import functools
import re
import threading
from collections.abc import Iterator
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from harness import TARGET, copy_graph
from panel_text import visible_text
from test_decompositions import HOLE_IDS, add_hole, merged_partial
from test_finding_proved_route_open import STATIC, _Quiet, drawing, proved_doc
from test_one_view import browser, with_proof
from test_products import ROOT_NODE, nodes_dir
from test_proof_selector import erdos_shape
from test_routes_view import node, render_tree, two_routes

PAGE = f"problems/{TARGET}/index.html"


def grouped_doc() -> dict[str, Any]:
    """A finished proof beside a statement no line joins to it: the resting layouts have that group,
    the route's own view has none."""
    g = proved_doc()
    g["nodes"].append(with_proof(node("u", "proved", origin="authored"), []))
    return g


def one_route(tmp_path: Path) -> Path:
    root = copy_graph(tmp_path, publish=True)
    (nodes_dir(root) / ROOT_NODE / "Proof.lean").unlink()
    add_hole(root, HOLE_IDS[0], "hden")
    add_hole(root, HOLE_IDS[1], "hrem")
    merged_partial(root, 7, ["hden", "hrem"], annex=None)
    return root


def section_one(page: str) -> str:
    start = page.index('<h2 id="proof">')
    return page[start : page.index('<section class="off-route">')]


def test_one_route_shows_no_picker(tmp_path: Path) -> None:
    page = render_tree(one_route(tmp_path / "g"))[PAGE]
    assert page.count('data-route="Route 1') == 1, "guard: one route"
    said = " ".join(visible_text(section_one(page)).split())
    assert "Route 1" in said, "the figure still names its route"
    for gone in ("Each numbered end", "Tree List", "Drawn below", "Choose a route"):
        assert gone not in said, said


def test_two_routes_keep_the_picker(tmp_path: Path) -> None:
    said = " ".join(
        visible_text(section_one(render_tree(two_routes(tmp_path / "g"))[PAGE])).split()
    )
    assert "Each numbered end is a route" in said and "Choose a route" in said
    assert "marked P" not in said, "no finished proof, so no word on P"


def test_a_finished_proof_is_said_in_words_where_p_was(tmp_path: Path) -> None:
    """``erdos_shape``: no route, one proof whose term uses less than the drawing holds."""
    said_at = section_one(render_tree(erdos_shape(tmp_path / "g"))[PAGE])
    said = " ".join(visible_text(said_at).split())
    assert "Proof 1 · root" in said and "what its Lean term rests on" in said
    assert "Read proof 1" in said
    line = re.search(r'<p class="figure-proof">.*?</p>', said_at, re.S)
    assert line is not None
    assert re.search(r'<a class="route-ref" href="#view=proof/0">Draw it in Figure 1</a>', line[0])


def test_where_the_picker_stays_its_hint_says_what_p_is() -> None:
    from opn_site import render  # noqa: PLC0415

    assert "marked <strong>P</strong> is a finished proof" in render.picker_hint(
        refutes=False, proofs=True
    )
    assert "<strong>P</strong>" not in render.picker_hint(refutes=False)


# -- in a browser ------------------------------------------------------------------------------


@pytest.fixture
def page_of(tmp_path: Path) -> Iterator[Any]:
    """The drawing alone, with the site's stylesheet and script, in Chromium."""
    sync_api = pytest.importorskip("playwright.sync_api")
    handler = functools.partial(_Quiet, directory=str(tmp_path))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    with sync_api.sync_playwright() as p:
        b = p.chromium.launch()

        def show(doc: dict[str, Any]) -> Any:
            d = drawing(doc)
            (tmp_path / "index.html").write_text(
                "<!doctype html><meta charset=utf-8>"
                f"<style>{(STATIC / 'site.css').read_text(encoding='utf-8')}</style>"
                f"<div class='dag-wrap'>{d.svg}</div>{d.selector}"
                f"<div class='panel' data-node='t'></div>{d.layouts_json}"
                f"<script>{(STATIC / 'graph.js').read_text(encoding='utf-8')}</script>",
                encoding="utf-8",
            )
            pg = b.new_page(viewport={"width": 1280, "height": 900})
            pg.emulate_media(reduced_motion="reduce")
            pg.goto(f"http://127.0.0.1:{srv.server_address[1]}/", wait_until="load")
            pg.wait_for_timeout(300)
            return pg

        yield show
        b.close()
    srv.shutdown()


def luminance(rgb: str) -> float:
    parts = [int(v) / 255 for v in re.findall(r"\d+", rgb)[:3]]
    lin = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in parts]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def test_the_selected_proved_box_is_ink_with_white_text(page_of: Any) -> None:
    pg = page_of(proved_doc())
    got = pg.evaluate(
        """() => { const g = document.querySelector('svg.dag g.node.selected');
          const r = getComputedStyle(g.querySelector('rect.pill'));
          return {fill: r.fill, opacity: r.fillOpacity, text: getComputedStyle(
            g.querySelector('text')).fill, own: getComputedStyle(g).opacity}; }"""
    )
    assert got["opacity"] == "1" and got["own"] == "1", got
    light, dark = luminance(got["text"]), luminance(got["fill"])
    assert (light + 0.05) / (dark + 0.05) >= 7, got


def test_a_view_with_no_group_draws_no_group_label(page_of: Any) -> None:
    pg = page_of(grouped_doc())
    shown = pg.evaluate(
        """() => ['text.dag-group', 'line.dag-divider'].map(s => document.querySelector(
          'svg.dag ' + s)).map(e => e === null ? 'absent' : getComputedStyle(e).display)"""
    )
    assert shown == ["none", "none"], shown


def test_the_proof_is_drawn_from_its_line_and_named(tmp_path: Path) -> None:
    with browser(erdos_shape(tmp_path / "g"), tmp_path / "out") as pg:
        assert not pg.locator(".picker-card").is_visible()
        pg.locator("a.route-ref", has_text="Draw it in Figure 1").click()
        pg.wait_for_timeout(200)
        assert pg.locator("svg.dag").first.get_attribute("data-view") == "proof/0"
        pg.keyboard.press("Escape")
        pg.wait_for_timeout(200)
        assert pg.locator("svg.dag").first.get_attribute("data-view") == "routes"
