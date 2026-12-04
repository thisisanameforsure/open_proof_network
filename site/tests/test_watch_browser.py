"""F38-T4 (R8; AC6): the Watch section's manifest check in a browser.

The rendered problem page is served with a ``media/`` folder beside it, as the site's origin
serves the media store. With the manifest the record names, each part gets a time button that
moves the video; with a manifest whose bytes do not hash to the record's value, or none at all,
the player is hidden, the page says "The video is unavailable." and no part is a jump.

Run with Playwright (not part of ``make verify``):
``uv run --frozen --with 'playwright==1.58.0' python -m pytest site/tests/test_watch_browser.py``
Set ``OPN_SHOTS=<dir>`` to also capture the Watch section at 1280 and 390 wide.
"""

from __future__ import annotations

import functools
import hashlib
import http.server
import json
import os
import shutil
import socketserver
import subprocess
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import fixture
import pytest
from harness import TARGET
from test_watch import proved_tree, put, record, statement_hashes

from opn_site import model, render

sync_api = pytest.importorskip("playwright.sync_api")
Browser = Any

REPO = "https://github.com/example/graph"
PAGE = f"/problems/{TARGET}/"
STARTS = {"p1": 0.0, "p2": 1.5}
CAPTIONS = (
    "WEBVTT\n\n00:00.000 --> 00:01.500\nWhere it starts.\n\n"
    "00:01.500 --> 00:03.000\nThe two lemmas.\n"
)


class _Quiet(http.server.SimpleHTTPRequestHandler):
    extensions_map = {  # noqa: RUF012 — the base class declares it so
        **http.server.SimpleHTTPRequestHandler.extensions_map,
        ".mp4": "video/mp4",
        ".vtt": "text/vtt",
        ".js": "text/javascript",
    }

    def log_message(self, format: str, *args: object) -> None:
        pass


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def video_bytes(tmp: Path, *, seconds: int = 3, source: str = "testsrc") -> bytes:
    """A three-second test card (VP9 in MP4, which every Chromium build plays), or a stand-in
    when ffmpeg is absent: the manifest check does not depend on the video decoding. F39-T5
    asks for a longer one, and for a second card that looks different (``testsrc2``)."""
    if shutil.which("ffmpeg") is None:
        return b"not a video"
    out = tmp / "card.mp4"
    subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
         f"{source}=d={seconds}:s=320x180:r=10", "-c:v", "libvpx-vp9", "-b:v", "60k",
         "-pix_fmt", "yuv420p", str(out)],
        check=True,
    )  # fmt: skip
    data = out.read_bytes()
    out.unlink()
    return data


def _serve(directory: Path) -> Iterator[str]:
    handler = functools.partial(_Quiet, directory=str(directory))
    with socketserver.TCPServer(("127.0.0.1", 0), handler) as srv:
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        yield f"http://127.0.0.1:{srv.server_address[1]}"
        srv.shutdown()


@pytest.fixture(scope="module")
def sites(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, str]]:
    """Three copies of the site, one per state of the media store: the manifest as recorded,
    a manifest whose bytes differ from the record's hash, and no manifest at all."""
    tmp = tmp_path_factory.mktemp("watch-browser")
    video = video_bytes(tmp)
    manifest = json.dumps(
        {
            "schema": "studio-manifest/v1",
            "parts": [{"id": k, "start": v} for k, v in STARTS.items()],
        }
    ).encode("utf-8")
    captions = CAPTIONS.encode("utf-8")
    root = proved_tree(tmp / "g")
    doc = record(statement_hashes(root), manifest=sha(manifest))
    doc["media"] = {**doc["media"], "video": sha(video), "captions": sha(captions)}
    put(root, doc)
    out = tmp / "site"
    render.write(render.render_site(model.load_site(root, fixture.COMMIT), repo_url=REPO), out)
    states = {
        "good": manifest,
        "tampered": manifest.replace(b'"start": 1.5', b'"start": 2.5'),
        "missing": None,
    }
    servers: list[Iterator[str]] = []
    urls: dict[str, str] = {}
    for name, served in states.items():
        d = tmp / name
        shutil.copytree(out, d)
        media = d / "media"
        media.mkdir()
        (media / f"{sha(video)}.mp4").write_bytes(video)
        (media / f"{sha(captions)}.vtt").write_bytes(captions)
        if served is not None:
            (media / f"{sha(manifest)}.json").write_bytes(served)
        gen = _serve(d)
        urls[name] = next(gen)
        servers.append(gen)
    yield urls
    for gen in servers:
        next(gen, None)


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with sync_api.sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


def open_page(browser: Browser, url: str, width: int = 1280) -> Any:
    page = browser.new_page(viewport={"width": width, "height": 900})
    page.goto(url + PAGE)
    return page


def settled(page: Any) -> None:
    """Wait until the script has decided: the jumps are drawn or the player is hidden."""
    page.wait_for_function(
        "() => document.querySelector('section.watch.times-ready') !== null"
        " || document.querySelector('.watch-player').hidden"
    )


def test_a_matching_manifest_makes_each_part_a_jump(
    browser: Browser, sites: dict[str, str]
) -> None:
    page = open_page(browser, sites["good"])
    settled(page)
    assert page.locator(".watch-player").is_visible()
    assert not page.locator(".watch-unavailable").is_visible()
    jumps = page.locator(".watch-parts .watch-jump")
    assert jumps.all_text_contents() == ["0:00", "0:01"]
    assert page.locator('li[data-part="p2"] .watch-jump').get_attribute("aria-label") == (
        "Play from 0:01: The two lemmas"
    )
    page.evaluate("() => document.querySelector('video').muted = true")
    page.locator('li[data-part="p2"] .watch-jump').click()
    page.wait_for_function(
        f"() => document.querySelector('video').currentTime >= {STARTS['p2'] - 0.01}",
        timeout=5000,
    )
    shots = os.environ.get("OPN_SHOTS")
    if shots:
        for width in (1280, 390):
            p = open_page(browser, sites["good"], width)
            settled(p)
            p.evaluate(
                "() => new Promise(r => { const v = document.querySelector('video');"
                " if (v.readyState >= 2) r(); else v.addEventListener('loadeddata', r);"
                " setTimeout(r, 3000); })"
            )
            p.locator("section.watch").scroll_into_view_if_needed()
            p.locator("section.watch").screenshot(path=str(Path(shots) / f"watch-{width}.png"))
            p.close()
    page.close()


@pytest.mark.parametrize("state", ["tampered", "missing"])
def test_a_manifest_that_does_not_match_shows_no_player(
    browser: Browser, sites: dict[str, str], state: str
) -> None:
    page = open_page(browser, sites[state])
    settled(page)
    assert not page.locator(".watch-player").is_visible()
    assert page.locator(".watch-unavailable").is_visible()
    assert page.locator(".watch-unavailable").text_content() == "The video is unavailable."
    assert page.locator(".watch-jump").count() == 0
    assert page.evaluate("() => document.querySelector('video').getAttribute('src')") is None
    page.close()


def test_the_section_fits_a_phone(browser: Browser, sites: dict[str, str]) -> None:
    """At 390 wide nothing in the Watch section is wider than the section itself."""
    page = open_page(browser, sites["good"], 390)
    settled(page)
    over = page.evaluate(
        "() => { const s = document.querySelector('section.watch').getBoundingClientRect();"
        " return [...document.querySelectorAll('section.watch *')]"
        ".filter(e => e.getBoundingClientRect().right > s.right + 0.5).map(e => e.className); }"
    )
    assert over == [], over
    page.close()
