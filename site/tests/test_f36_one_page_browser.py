"""F36-T8: the switch between the paper and the video, driven in a browser.

Opens on the paper; one click shows the video with no load and no jump; a second click returns to
the passage. Every label's time is the manifest's, the playing part is marked, the caption stands
under the picture. Synthetic TeX and a test card only.

Run with Playwright (not part of ``make verify``):
``uv run --with 'playwright==1.58.0' python -m pytest site/tests/test_f36_one_page_browser.py``
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import fixture
import pytest
import test_grouping_outline as outline
from grouping_support import make_keys, write_grouping
from harness import TARGET
from test_f36_one_page import settled_grouping
from test_watch import put, record, statement_hashes
from test_watch_browser import CAPTIONS, _serve, sha, video_bytes

from opn_site import render

sync_api = pytest.importorskip("playwright.sync_api")
Browser = Any
MANIFEST = {
    "schema": "studio-manifest/v1",
    "parts": [
        {"id": "p1", "start": 0.0, "rows": [{"id": "p1r1", "start": 0.0}]},
        {"id": "p2", "start": 1.5,
         "rows": [{"id": "p2r1", "start": 1.5}, {"id": "p2r2", "start": 2.2}]},
    ],
}  # fmt: skip


@pytest.fixture(scope="module")
def url(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    tmp = tmp_path_factory.mktemp("one-page-browser")
    root = outline.base(tmp / "g", make_keys(tmp_path_factory.mktemp("one-page-browser-keys")))
    fixture.attest(root, "and-swap-reassoc", 3)
    write_grouping(root, settled_grouping())
    outline.publish(root)
    video, captions = video_bytes(tmp), CAPTIONS.encode("utf-8")
    manifest = json.dumps(MANIFEST).encode("utf-8")
    doc = record(statement_hashes(root), manifest=sha(manifest))
    doc["media"] = {**doc["media"], "video": sha(video), "captions": sha(captions)}
    put(root, doc)
    out: Path = tmp / "site"
    render.write(outline.Built(root).files, out)
    media = out / "media"
    media.mkdir()
    for data, ext in ((video, "mp4"), (captions, "vtt"), (manifest, "json")):
        (media / f"{sha(data)}.{ext}").write_bytes(data)
    yield from (f"{base}/problems/{TARGET}/" for base in _serve(out))


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with sync_api.sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


def opened(browser: Browser, url: str, width: int = 1440) -> Any:
    page = browser.new_page(viewport={"width": width, "height": 800})
    page.errors = []
    page.on("pageerror", lambda e: page.errors.append(str(e)))
    page.goto(url)
    page.wait_for_selector("section.watch.times-ready", state="attached")
    page.evaluate("() => { document.querySelector('video').muted = true; window.same = true; }")
    return page


@pytest.mark.parametrize("width", [1440, 390])
def test_one_click_each_way_and_the_place_is_kept(browser: Browser, url: str, width: int) -> None:
    page = opened(browser, url, width)
    assert page.locator("#paper").is_visible() and not page.locator("#video").is_visible()
    page.locator("text=A last remark").scroll_into_view_if_needed()
    page.evaluate("() => window.scrollBy(0, 40)")
    y = page.evaluate("() => scrollY")
    bar = page.locator(".view-switch").bounding_box()
    assert bar["y"] >= 0, "the switch stays in view"
    page.click("#tab-video")
    assert page.locator("#video").is_visible() and not page.locator("#paper").is_visible()
    assert page.url.endswith("#video") and page.evaluate("() => window.same"), "no load"
    box = page.locator(".view-switch").bounding_box()
    assert 0 <= box["y"] < 800 and page.locator("video").bounding_box()["y"] < 800
    page.click("#tab-paper")
    assert "#video" not in page.url
    assert abs(page.evaluate("() => scrollY") - y) <= 2, "back at the same passage"
    assert page.evaluate("() => document.querySelector('video').paused")
    assert page.errors == []


@pytest.mark.parametrize("width", [1440, 390])
def test_the_page_fits_and_its_controls_can_be_touched(
    browser: Browser, url: str, width: int
) -> None:
    page = opened(browser, url, width)
    for tab in ("#tab-paper", "#tab-video"):
        page.click(tab)
        assert page.evaluate("() => document.documentElement.scrollWidth <= innerWidth"), tab
        assert page.locator(tab).bounding_box()["height"] >= 44
    if width < 700:
        small = page.evaluate(
            "() => [...document.querySelectorAll('.watch-jump, a.mk-time')]"
            ".filter(e => e.checkVisibility() && e.getBoundingClientRect().height < 43.5).length"
        )
        assert small == 0
    over = page.evaluate(
        "() => [...document.querySelectorAll('a.mk-time, .no-part')].filter(t => {"
        " const a = t.getBoundingClientRect(), s = t.parentElement.querySelector('summary .mk-t');"
        " const r = document.createRange(); r.selectNodeContents(s);"
        " return [...r.getClientRects()].some(b => b.right > a.left + 1 && b.top < a.bottom"
        " && b.bottom > a.top); }).length"
    )
    assert over == 0, "a time is written over its label"


def test_a_label_s_time_plays_the_part_on_its_passage(browser: Browser, url: str) -> None:
    page = opened(browser, url)
    times = page.locator("a.mk-time .mk-at").all_text_contents()
    assert times and set(times) == {"0:01"}
    link = page.locator(".mk-wrap:has(#group-the-swap) a.mk-time")
    link.scroll_into_view_if_needed()
    link.click()
    assert page.locator("#video").is_visible()
    page.wait_for_function("() => document.querySelector('video').currentTime >= 1.49")
    page.wait_for_selector('.watch-parts > li.now[data-part="p2"]')
    now = page.locator(".watch-parts > li.now")
    assert now.count() == 1 and now.get_attribute("data-part") == "p2"
    assert now.get_attribute("aria-current") == "true"
    assert page.locator(".watch-segments > span").count() == 2
    page.click("#tab-paper")
    assert page.locator(".mk-wrap.told").count() >= 1
    assert page.locator(".mk-wrap:has(#group-the-swap)").get_attribute("class") == "mk-wrap told"


def test_a_part_s_name_leads_to_its_passage(browser: Browser, url: str) -> None:
    page = opened(browser, url)
    page.click("#tab-video")
    page.click('li[data-part="p2"] .watch-about a')
    assert page.locator("#group-upper-bound").is_visible()
    top = page.locator("#group-upper-bound").bounding_box()["y"]
    bar = page.locator(".view-switch").bounding_box()
    assert bar["y"] + bar["height"] - 1 <= top < 800


def test_the_card_the_caption_and_the_transcript(browser: Browser, url: str) -> None:
    page = opened(browser, url)
    page.click("#tab-video")
    card = page.locator(".watch-card")
    assert card.is_visible() and "Swapping and reassociating" in card.text_content()
    assert page.evaluate("() => document.querySelector('video').textTracks[0].mode") == "hidden"
    page.click(".watch-transcript summary")
    page.click('li[data-row="p2r1"] .watch-jump')
    page.wait_for_function("() => document.querySelector('video').currentTime >= 1.49")
    assert not card.is_visible()
    assert page.locator(".watch-transcript .watch-jump").all_text_contents() == [
        "0:00", "0:01", "0:02",
    ]  # fmt: skip
    page.wait_for_function("() => document.querySelector('.watch-caption').textContent.length > 0")
    cap, vid = page.locator(".watch-caption").bounding_box(), page.locator("video").bounding_box()
    assert cap["y"] >= vid["y"] + vid["height"]


def test_a_link_can_open_on_the_video(browser: Browser, url: str) -> None:
    page = opened(browser, url + "#video")
    assert page.locator("#video").is_visible() and page.url.endswith("#video")


def test_a_link_into_a_fold_opens_it(browser: Browser, url: str) -> None:
    page = opened(browser, url + "#people")
    assert page.locator("#people").is_visible()
    page = opened(browser, url + "#node=and-reassoc")
    assert page.locator("#proof .graph-grid").is_visible()


def test_without_script_both_are_read_in_order(browser: Browser, url: str) -> None:
    page = browser.new_context(java_script_enabled=False).new_page()
    page.goto(url)
    assert page.locator("#paper").is_visible() and page.locator("#video").is_visible()
    assert not page.locator(".view-switch").is_visible()
    assert not page.locator(".watch-card").is_visible()
