"""F34-T58 (the owner, 2026-12-01: "for proven routes, the proven nodes are not collapsed").

A route with nothing open is a finished proof, and its reader wants the proof: erdos-753's page
opened on its root alone, because the published set stops at a proved statement (F27-R13) and
the root is proved, and nothing on the page opened it. Such a route is drawn *whole*: read past
its proved statements (its ``follow/`` twin) and never folded. A route with something open is
drawn as before, its proved subtrees folded.
"""

from __future__ import annotations

import functools
import http.server
import json
import re
import socketserver
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from test_one_view import followed_doc, with_proof
from test_routes_view import node

from opn_site import one_view

STATEMENTS = {"t", "t--a", "t--b", "t--a--h1", "t--a--h2"}


def proved_doc() -> dict[str, Any]:
    """Root ``t`` proved from its route ``[a, b]``; ``a`` proved from its route ``[h1, h2]``."""
    return {
        "schema": "graph/v12",
        "target_id": "t",
        "root": "t",
        "nodes": [
            with_proof(
                node("t", "proved", origin="authored", routes=[["t--a", "t--b"]]),
                ["t--a", "t--b"],
            ),
            with_proof(
                node("t--a", "proved", routes=[["t--a--h1", "t--a--h2"]]),
                ["t--a--h1", "t--a--h2"],
            ),
            with_proof(node("t--b", "proved"), []),
            with_proof(node("t--a--h1", "proved"), []),
            with_proof(node("t--a--h2", "proved"), []),
        ],
    }


def closable_doc() -> dict[str, Any]:
    """``proved_doc`` before the root's proof merged: the route has nothing open, the root is
    not proved, and the plain view holds a proved subtree a fold would take."""
    g = proved_doc()
    g["nodes"][0] = node("t", origin="authored", routes=[["t--a", "t--b"]])
    g["nodes"][1] = with_proof(
        node("t--a", "proved", routes=[["t--a--h1", "t--a--h2"]]), ["t--a--h1", "t--a--h2"]
    )
    return g


def drawing(g: dict[str, Any]) -> one_view.Drawing:
    return one_view.drawing(g, [], href={n["node_id"]: "#" for n in g["nodes"]}, prefix="t")


def layouts_of(d: one_view.Drawing) -> dict[str, Any]:
    m = re.search(r">(.*)</script>", d.layouts_json, re.S)
    assert m is not None
    return dict(json.loads(m.group(1).replace("<\\/", "</")))


def whole_of(d: one_view.Drawing) -> list[str]:
    m = re.search(r'<svg class="dag"[^>]* data-whole="([^"]*)"', d.svg)
    return m.group(1).split() if m else []


def statements(lay: dict[str, Any]) -> set[str]:
    return {n for n in lay["nodes"] if "@" not in n and not n.startswith(one_view.FOLD)}


@pytest.mark.parametrize("doc", [proved_doc, closable_doc])
def test_a_route_with_nothing_open_is_named_whole_and_never_folded(doc: Any) -> None:
    d = drawing(doc())
    lays = layouts_of(d)
    whole = whole_of(d)
    assert whole == [d.home], (whole, d.home)
    twin = one_view.FOLLOW + d.home
    assert statements(lays[twin]) == STATEMENTS
    assert not [k for k in lays if one_view.FOLD_OPEN in k or k.endswith(one_view.ALL_OPEN)]
    assert not [n for lay in lays.values() for n in lay["nodes"] if n.startswith(one_view.FOLD)]
    assert 'class="node fold' not in d.svg
    # the route's count is of what it draws
    assert re.search(r'data-count="5 statements, 0 open"', d.selector), d.selector


def test_a_route_with_something_open_is_not_named_whole() -> None:
    d = drawing(followed_doc())
    assert whole_of(d) == []


# -- in a browser ------------------------------------------------------------------------------


class _Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        pass


STATIC = Path(one_view.__file__).parent / "static"


@pytest.fixture
def served(tmp_path: Path) -> Iterator[str]:
    d = drawing(proved_doc())
    panel = '<div class="panel" data-node="t"></div>'
    (tmp_path / "index.html").write_text(
        "<!doctype html><meta charset=utf-8>"
        f"<style>{(STATIC / 'site.css').read_text(encoding='utf-8')}</style><div class='dag-wrap'>"
        f"{d.svg}</div>{d.selector}{panel}{d.layouts_json}"
        f"<script>{(STATIC / 'graph.js').read_text(encoding='utf-8')}</script>",
        encoding="utf-8",
    )
    handler = functools.partial(_Quiet, directory=str(tmp_path))
    with socketserver.TCPServer(("127.0.0.1", 0), handler) as srv:
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        yield f"http://127.0.0.1:{srv.server_address[1]}/"
        srv.shutdown()


SHOWN = """() => [...document.querySelectorAll('svg.dag:not(.band) g.node[data-node]')]
  .filter(g => getComputedStyle(g).display !== 'none')
  .map(g => g.dataset.node)"""


def test_the_page_opens_with_the_proof_drawn(served: str) -> None:
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p:
        b = p.chromium.launch()
        page = b.new_page(viewport={"width": 1280, "height": 900})
        page.emulate_media(reduced_motion="reduce")
        page.goto(served, wait_until="load")
        page.wait_for_timeout(300)
        shown = set(page.evaluate(SHOWN))
        pressed = page.evaluate(
            "[...document.querySelectorAll('svg.selector [aria-pressed=\"true\"]')]"
            ".map(e => e.getAttribute('data-view'))"
        )
        b.close()
    assert shown == STATEMENTS, shown
    assert all(not v.startswith(one_view.FOLLOW) for v in pressed)
