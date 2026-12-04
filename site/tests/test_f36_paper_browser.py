"""F36-T5: the paper page measured in a browser, its labels shut and then all open.

No sideways scroll at 1440 or 390 (the laid-out width, not the screenshot's), no Lean line and no
formula past its box, every formula set, an opened label leaving the paper where it was, and the
whole paper readable with JavaScript off. Synthetic TeX only.

Run with Playwright (not part of ``make verify``):
``uv run --with 'playwright==1.58.0' python -m pytest site/tests/test_f36_paper_browser.py``
"""

from __future__ import annotations

import functools
import http.server
import socketserver
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import test_grouping_outline as outline
from grouping_support import PAPER_NAME, make_keys, source_record, write_grouping, write_source
from harness import TARGET

from opn_gate import schemas
from opn_site import render

sync_api = pytest.importorskip("playwright.sync_api")
Browser = Any  # playwright is not a dependency of the type check (``--with`` at run time)

WIDE = (
    "$$\\left\\{ (a, b) \\in A \\times A : a \\neq b,\\ \\gcd(a, b) > 1,\\ "
    "a + b \\equiv 0 \\pmod{4} \\mbox{ and } a b \\le n^2 \\right\\}$$"
)
MEASURE = """() => {
  const seen = e => e.checkVisibility();
  const all = q => [...document.querySelectorAll(q)].filter(seen);
  const scrolls = e => {
    for (let p = e.parentElement; p && p.tagName !== "MAIN"; p = p.parentElement) {
      if (["auto", "scroll"].includes(getComputedStyle(p).overflowX)) return true;
    }
    return false;
  };
  const past = e => {
    const box = e.closest(".paper-col, .mk, .checked, .drafted");
    return box && e.getBoundingClientRect().right > box.getBoundingClientRect().right + 1;
  };
  return {
    page: document.documentElement.scrollWidth, width: innerWidth,
    lean: all(".paper-lean .ll").filter(e => e.scrollWidth > e.clientWidth + 1).length,
    formulas: all(".katex").filter(e => !scrolls(e) && past(e)).length,
    set: document.querySelectorAll(".katex").length,
    errors: document.querySelectorAll(".katex-error").length,
    last: Math.round(document.querySelector(".fold").getBoundingClientRect().top + scrollY),
  };
}"""


class _Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        pass


@pytest.fixture(scope="module")
def url(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    tmp = tmp_path_factory.mktemp("f36-paper")
    root = outline.base(tmp, make_keys(tmp_path_factory.mktemp("f36-paper-keys")))
    text = outline.PAPER.replace("A last remark", f"{WIDE}\nA last remark").encode("utf-8")
    sha = schemas.content_hash(text)
    write_source(root, source_record(sha256=sha), files={PAPER_NAME: text})
    doc = outline.shown_doc("f" * 64)
    doc["supersedes"] = None
    doc["documents"][0]["source"] = sha
    doc["groups"][0]["summary"] = f"The upper bound. {WIDE.replace('$$', '$')}"
    write_grouping(root, doc)
    outline.publish(root)
    out: Path = tmp / "site"
    render.write(outline.Built(root).files, out)
    handler = functools.partial(_Quiet, directory=str(out))
    with socketserver.ThreadingTCPServer(("127.0.0.1", 0), handler) as srv:
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        yield f"http://127.0.0.1:{srv.server_address[1]}/problems/{TARGET}/paper/"
        srv.shutdown()


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with sync_api.sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


@pytest.mark.parametrize("width", [1440, 390])
def test_nothing_runs_past_its_box(browser: Browser, url: str, width: int) -> None:
    page = browser.new_page(viewport={"width": width, "height": 900})
    page.goto(url)
    page.wait_for_selector(".katex")
    shut = page.evaluate(MEASURE)
    page.evaluate("document.querySelectorAll('main details').forEach(d => { d.open = true; })")
    opened = page.evaluate(MEASURE)
    for m in (shut, opened):
        assert m["page"] <= m["width"], m
        assert (m["lean"], m["formulas"], m["errors"]) == (0, 0, 0), m
        assert m["set"] > 0


def test_an_opened_label_leaves_the_paper_where_it_was(browser: Browser, url: str) -> None:
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    page.goto(url)
    page.wait_for_selector(".katex")
    before = page.evaluate(MEASURE)["last"]
    page.click("#group-upper-bound > summary")
    assert page.locator("#group-upper-bound .mk-body").is_visible()
    assert page.evaluate(MEASURE)["last"] == before


def test_the_paper_reads_without_javascript(browser: Browser, url: str) -> None:
    page = browser.new_context(java_script_enabled=False).new_page()
    page.goto(url)
    assert page.locator("text=The matching lower bound holds").is_visible()
    page.click(".fold > summary")
    assert page.locator("text=Synthetic line 9 of").is_visible()
    page.click("#group-upper-bound > summary")
    assert page.locator("text=the case r > m is not covered").is_visible()
