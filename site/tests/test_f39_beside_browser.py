"""F39-T10 (R16; AC12): the questions beside the player, driven in a browser.

On a wide window the questions and the ask box stand beside the player from the moment the
video view opens, and stay in sight while the reader scrolls the parts list under it. While an
answer's clip plays in the player's place, the questions stay and the ask box with them, and
nothing in sight leads to another clip (R10). On a phone the order is the player, the
questions, then the parts. F39's fixture and stub service; synthetic words only.

Run with Playwright (not part of ``make verify``), naming this file:
``uv run --frozen --with 'playwright==1.58.0' python -m pytest site/tests/<this file>``
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest
import test_f39_questions_browser as qb
from test_f39_questions import Q_DRAFTER
from test_f39_questions_browser import (
    BELOW,
    Browser,
    Built,
    entry,
    opened,
    service,
    stand_at,
)

# F39's fixtures, by name, for pytest
browser = qb.browser
built = qb.built

PLAYER = ".watch-main > .watch-player video"


def box(page: Any, selector: str) -> dict[str, float]:
    found: dict[str, float] = page.locator(selector).first.bounding_box()
    assert found is not None, f"{selector} is not laid out"
    return found


def in_sight(page: Any, selector: str) -> None:
    """``selector`` stands wholly between the bottom of the sticky switch and the window's foot."""
    at = page.evaluate(
        "(q) => { const bar = document.querySelector('.view-switch').getBoundingClientRect();"
        " const el = document.querySelector(q).getBoundingClientRect();"
        " return { bar: bar.bottom, top: el.top, bottom: el.bottom, foot: innerHeight }; }",
        selector,
    )
    assert at["top"] >= at["bar"] - 1, f"{selector} is behind the switch: {at}"
    assert at["bottom"] <= at["foot"] + 1, f"{selector} runs below the window: {at}"


def test_on_a_wide_window_the_questions_stand_beside_the_player(
    browser: Browser, built: Built
) -> None:
    page = opened(browser, built.with_service, svc=service(built, "in"))
    player, panel = box(page, PLAYER), box(page, "#questions")
    assert panel["x"] >= player["x"] + player["width"], "the questions are right of the player"
    assert abs(panel["y"] - player["y"]) <= 2, "and level with its top"
    in_sight(page, ".q-askrow")
    assert page.errors == []


def test_on_a_wide_window_the_parts_list_runs_under_the_player(
    browser: Browser, built: Built
) -> None:
    page = opened(browser, built.without_service)
    player, parts = box(page, PLAYER), box(page, ".watch-parts")
    assert parts["y"] >= player["y"] + player["height"], "under the player"
    assert abs(parts["x"] - player["x"]) <= 2, "in the player's column"


def test_anywhere_in_the_video_view_the_questions_and_the_ask_box_stay_in_sight(
    browser: Browser, built: Built
) -> None:
    """From the player at the top of the view to the view's end, a step at a time."""
    page = opened(browser, built.with_service, svc=service(built, "in"))
    start, end = page.evaluate(
        "() => { const v = document.getElementById('watch').getBoundingClientRect();"
        " return [scrollY, scrollY + v.bottom - innerHeight]; }"
    )
    y = start
    while True:
        page.evaluate("(y) => window.scrollTo(0, y)", y)
        in_sight(page, "#questions .q-title")
        in_sight(page, ".q-askrow")
        if y >= end:
            break
        y = min(y + 300, end)


def test_while_a_clip_plays_the_questions_stay_and_lead_to_no_other_clip(
    browser: Browser, built: Built
) -> None:
    page = opened(browser, built.with_service, svc=service(built, "in"))
    stand_at(page, 7.3)
    entry(page, Q_DRAFTER).locator(".q-watch").click()
    page.wait_for_selector(".popin")
    assert page.locator("#questions").is_visible(), "the questions stay beside the clip"
    assert page.locator(".q-askrow").is_visible(), "and so does the ask box"
    shown = page.evaluate(
        "() => [...document.querySelectorAll('#video .q-watch, #video a.q-clip')]"
        ".filter(e => e.checkVisibility()).length"
    )
    assert shown == 0, "nothing in sight leads to another clip"
    at = page.evaluate(BELOW, ".popin-back")
    assert at["top"] >= at["bar"]
    assert page.errors == []


def test_on_a_phone_the_questions_come_between_the_player_and_the_parts(
    browser: Browser, built: Built
) -> None:
    page = opened(browser, built.with_service, 390, svc=service(built, "in"))
    page.click(".q-bar-list")
    player, panel, parts = box(page, PLAYER), box(page, "#questions"), box(page, ".watch-parts")
    assert player["y"] + player["height"] <= panel["y"] < parts["y"]
    assert page.evaluate("() => document.documentElement.scrollWidth <= innerWidth")
    assert page.errors == []


@pytest.mark.skipif(not os.environ.get("OPN_SHOTS"), reason="set OPN_SHOTS=<dir> to capture")
def test_screenshots(browser: Browser, built: Built) -> None:
    """What the window shows, not the whole page: arriving at the video, scrolled to the view's
    end, and with a clip open; then a phone's page from its top."""
    shots = Path(os.environ["OPN_SHOTS"])
    shots.mkdir(parents=True, exist_ok=True)
    page = opened(browser, built.with_service, svc=service(built, "in"))
    stand_at(page, 7.3)
    page.screenshot(path=str(shots / "task-10-1440-arrive.png"))
    page.evaluate(
        "() => window.scrollTo(0, scrollY"
        " + document.getElementById('watch').getBoundingClientRect().bottom - innerHeight)"
    )
    page.screenshot(path=str(shots / "task-10-1440-end.png"))
    page.evaluate("() => document.getElementById('video').scrollIntoView({ block: 'start' })")
    entry(page, Q_DRAFTER).locator(".q-watch").click()
    page.wait_for_function("() => document.querySelector('.popin video').currentTime > 1.1")
    page.evaluate("() => document.querySelector('.popin video').pause()")
    page.screenshot(path=str(shots / "task-10-1440-clip.png"))
    phone = opened(browser, built.with_service, 390, svc=service(built, "in"))
    phone.click(".q-bar-list")
    phone.evaluate("() => window.scrollTo(0, 0)")
    phone.screenshot(path=str(shots / "task-10-390.png"), full_page=True)
