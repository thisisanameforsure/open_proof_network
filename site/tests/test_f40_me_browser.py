"""F40-T7 (R22; AC13): the notices, driven in a browser.

Two places tell a person that the Studio has something for them. ``/me/`` gains two lists from
the service's ``GET /session``: the problems whose viewers' questions wait for an answer, each a
link to that problem's Studio with how many wait and how many drafts are ready to read; and the
reader's own questions that were answered, each a link to the video. Neither is shown when it has
nothing in it. The questions panel under a video links a steward or curator to the Studio, and
tells an asker that a draft answer is being made only when the service's answer says one was
started.

The network service is a stand-in on Playwright's ``page.route``. Synthetic words only.

Run with Playwright (not part of ``make verify``), naming this file:
``uv run --with 'playwright==1.58.0' python -m pytest site/tests/<this file>``
Set ``OPN_SHOTS=<dir>`` to also capture ``/me/`` with both lists at 1440 and 390 wide.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import fixture
import pytest
from grouping_support import make_keys
from harness import TARGET
from test_f39_questions_browser import (  # noqa: F401 — the questions panel's pages and browser
    Built,
    Service,
    _serve,
    browser,
    built,
    entry,
    open_panel,
    opened,
    service,
    stand_at,
)
from test_f40_studio import STEWARD, Signed, sign_answer
from test_watch import REPO, proved_tree, put, record, statement_hashes

from opn_site import model, render

sync_api = pytest.importorskip("playwright.sync_api")
Browser = Any
Page = Any

API = "https://api.example.test"
FITS = "() => document.documentElement.scrollWidth <= innerWidth"
STUDIO = f"/problems/{TARGET}/studio/"
VIDEO = f"/problems/{TARGET}/#video"
OTHER = "other-problem"
ASKED = "Why swap before regrouping and not after?"
MARKUP = "<img src=x onerror=window.xss=1> is this markup or only text?"
WAITING = "Questions waiting for an answer"
ANSWERED = "Your questions that were answered"
LISTED = "Asked. It is listed as not answered yet."
DRAFTING = "A draft answer is being made for this problem's stewards to review."
FINE = (
    "Posted under your GitHub name. A steward or curator can hide a question. "
    "An AI system may read your question, without your name, to draft an answer for the "
    "stewards to review."
)

QUESTIONS = [
    {"target": TARGET, "waiting": 3, "to_read": 2, "page": STUDIO},
    {"target": OTHER, "waiting": 1, "to_read": 0, "page": f"/problems/{OTHER}/studio/"},
]
ANSWERS = [{"target": TARGET, "text": ASKED, "answer": "a" * 64, "page": VIDEO}]


def session(**more: Any) -> dict[str, Any]:
    """``GET /session`` for a signed-in steward, as the service answered it before F40."""
    return {
        "signed_in": True, "login": "carol", "pseudonym": "carol", "curator": False,
        "stewards": [], "expires": "2026-12-13T12:00:00Z",
        "awaiting": {"votes": [], "invitations": []}, "reviews": [], **more,
    }  # fmt: skip


@dataclass
class Me:
    """The service, as far as ``/me/`` calls it: the session and the public open listing."""

    doc: dict[str, Any]

    def handle(self, route: Any) -> None:
        req = route.request
        path = urlparse(req.url).path
        cors = {
            "access-control-allow-origin": req.headers.get("origin", "*"),
            "access-control-allow-credentials": "true",
            "access-control-allow-headers": "x-opn-web, content-type",
            "access-control-allow-methods": "GET, POST, OPTIONS",
        }
        if req.method == "OPTIONS":
            route.fulfill(status=204, headers=cors)
            return
        found = {"/session": self.doc, "/submissions.json": {"open": [], "recent": []}}.get(path)
        route.fulfill(
            status=200 if found is not None else 404,
            headers={**cors, "content-type": "application/json"},
            body=json.dumps(found if found is not None else {"error": "not-found"}),
        )


@pytest.fixture(scope="module")
def site(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    """A site whose one problem plays an explanation, so the pages the lists link to exist."""
    tmp = tmp_path_factory.mktemp("f40-me")
    root = proved_tree(tmp / "g")
    put(root, record(statement_hashes(root)))
    out = tmp / "site"
    loaded = model.load_site(root, fixture.COMMIT)
    render.write(render.render_site(loaded, repo_url=REPO, api_url=API), out)
    gen = _serve(out)
    yield next(gen)
    next(gen, None)


def me(browser: Browser, site: str, doc: dict[str, Any], width: int = 1440) -> Page:  # noqa: F811
    page = browser.new_page(viewport={"width": width, "height": 900})
    page.set_default_timeout(6000)
    page.errors = []
    page.on("pageerror", lambda e: page.errors.append(str(e)))
    page.route(API + "/**", Me(doc).handle)
    page.goto(site + "/me/")
    # the last thing the script draws from the session: a list that is still empty
    page.wait_for_selector(".me-prs", state="attached")
    return page


def heading(page: Page, words: str) -> Any:
    return page.locator(".me-section h2", has_text=words)


# -- /me/ (R22; AC13) ------------------------------------------------------------------------------


def test_me_lists_the_waiting_questions_and_the_answered_ones_with_their_links(
    browser: Browser,  # noqa: F811
    site: str,
) -> None:
    page = me(browser, site, session(stewards=[TARGET], questions=QUESTIONS, answered=ANSWERS))
    assert heading(page, WAITING).count() == 1 and heading(page, ANSWERED).count() == 1
    rows = page.locator(".me-questions li")
    assert rows.count() == 2
    assert rows.nth(0).inner_text() == f"{TARGET} · 3 questions waiting · 2 drafts ready to read"
    assert rows.nth(0).locator("a").get_attribute("href") == STUDIO
    assert rows.nth(1).inner_text() == f"{OTHER} · 1 question waiting · no draft to read yet"
    assert rows.nth(1).locator("a").get_attribute("href") == f"/problems/{OTHER}/studio/"
    mine = page.locator(".me-answered li")
    assert mine.count() == 1
    assert mine.inner_text() == f"{ASKED} · {TARGET}"
    assert mine.locator("a").get_attribute("href") == VIDEO
    assert mine.locator("a").text_content() == ASKED
    # the pages the two lists name are pages of this site
    assert page.request.get(site + STUDIO).status == 200
    assert page.request.get(site + f"/problems/{TARGET}/").status == 200
    assert page.errors == []


def test_the_studio_s_link_opens_the_studio(browser: Browser, site: str) -> None:  # noqa: F811
    page = me(browser, site, session(questions=QUESTIONS[:1]))
    page.locator(".me-questions a").click()
    page.wait_for_selector("section.studio")
    assert urlparse(page.url).path == STUDIO


def test_an_answered_question_s_link_opens_the_video(browser: Browser, site: str) -> None:  # noqa: F811
    page = me(browser, site, session(answered=ANSWERS))
    page.locator(".me-answered a").click()
    page.wait_for_selector("section.watch")
    assert urlparse(page.url).path == f"/problems/{TARGET}/"
    assert urlparse(page.url).fragment == "video"


@pytest.mark.parametrize(
    "more",
    [{}, {"questions": [], "answered": []}, {"questions": None, "answered": "soon"}],
    ids=["an-older-service", "nothing-waits", "not-lists"],
)
def test_a_list_with_nothing_in_it_is_not_shown(
    browser: Browser,  # noqa: F811
    site: str,
    more: dict[str, Any],
) -> None:
    page = me(browser, site, session(**more))
    assert heading(page, "Your open pull requests").count() == 1, "guard: the page was drawn"
    assert heading(page, WAITING).count() == 0 and heading(page, ANSWERED).count() == 0
    assert page.locator(".me-questions, .me-answered").count() == 0
    assert page.errors == []


def test_only_the_list_that_has_something_is_shown(browser: Browser, site: str) -> None:  # noqa: F811
    page = me(browser, site, session(answered=ANSWERS))
    assert heading(page, ANSWERED).count() == 1 and heading(page, WAITING).count() == 0
    page = me(browser, site, session(questions=QUESTIONS))
    assert heading(page, WAITING).count() == 1 and heading(page, ANSWERED).count() == 0


@pytest.mark.parametrize(
    "elsewhere",
    ["https://elsewhere.example.test/x", "//elsewhere.example.test/x", "javascript:xss=1", 7],
)
def test_a_link_never_leaves_the_site_and_words_are_shown_as_text(
    browser: Browser,  # noqa: F811
    site: str,
    elsewhere: Any,
) -> None:
    """What the service sent is set as text, and a page that is not a path of this site is not
    followed: the link is built from the problem's id instead."""
    doc = session(
        questions=[{"target": TARGET, "waiting": 1, "to_read": 1, "page": elsewhere}],
        answered=[{"target": TARGET, "text": MARKUP, "answer": "a" * 64, "page": elsewhere}],
    )
    page = me(browser, site, doc)
    assert page.locator(".me-questions a").get_attribute("href") == STUDIO
    assert page.locator(".me-answered a").get_attribute("href") == VIDEO
    assert page.locator(".me-answered a").text_content() == MARKUP
    assert page.locator(".me-answered img").count() == 0
    assert page.evaluate("() => window.xss") is None
    assert page.errors == []


@pytest.mark.parametrize("width", [1440, 390])
def test_both_lists_fit_the_page(browser: Browser, site: str, width: int) -> None:  # noqa: F811
    long = "Why is the swap made before the regrouping and not after it, " * 4
    doc = session(
        stewards=[TARGET],
        questions=QUESTIONS,
        answered=[*ANSWERS, {"target": TARGET, "text": long.strip(), "answer": "b" * 64}],
    )
    page = me(browser, site, doc, width)
    assert page.locator(".me-answered li").count() == 2
    assert page.evaluate(FITS)
    if os.environ.get("OPN_SHOTS"):
        shots = Path(os.environ["OPN_SHOTS"])
        shots.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(shots / f"task-7-me-{width}.png"), full_page=True)


# -- the questions panel (R22) ---------------------------------------------------------------------


@dataclass
class Drafting(Service):
    """The questions service of F39, whose answer to an accepted question may also say whether a
    draft answer was started (F40's section 5); ``None`` is the service before F40."""

    drafting: Any = None

    def write(self, path: str, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        status, data = super().write(path, body)
        if path == "/explanations/questions" and self.drafting is not None:
            data = {**data, "drafting": self.drafting}
        return status, data


def asking(built: Built, drafting: Any) -> Drafting:  # noqa: F811
    base = service(built, "in")
    return Drafting(
        base.mode, base.questions, head=base.head, answers=base.answers, drafting=drafting
    )


def ask(page: Page, words: str) -> None:
    stand_at(page, 7.3)
    page.locator(".q-input").fill(words)
    page.locator(".q-send").click()
    entry(page, words).wait_for()


@pytest.mark.parametrize("width", [1440, 390])
def test_a_steward_or_curator_is_linked_to_the_studio(
    browser: Browser,  # noqa: F811
    built: Built,  # noqa: F811
    width: int,
) -> None:
    """``mod`` is the service saying the viewer may moderate here: a steward of this problem or a
    curator, the same people the Studio is for."""
    page = opened(browser, built.with_service, width, svc=service(built, "mod"))
    open_panel(page, width)
    link = page.locator(".q-studio a")
    link.wait_for()
    assert link.text_content() == "Open the Studio"
    assert link.get_attribute("href") == STUDIO
    assert page.locator(".q-studio").count() == 1, "one link for the panel, not one a question"
    assert page.locator(".q-hide").count() == 4, "guard: beside the controls only they have"
    assert page.evaluate(FITS)
    if width == 390:
        assert link.bounding_box()["height"] >= 44, "tall enough to touch"
    assert page.errors == []
    if os.environ.get("OPN_SHOTS"):
        shots = Path(os.environ["OPN_SHOTS"])
        shots.mkdir(parents=True, exist_ok=True)
        page.locator("#questions").screenshot(path=str(shots / f"task-7-panel-{width}.png"))


@pytest.mark.parametrize("mode", ["in", "out", "down"])
def test_nobody_else_is_offered_the_studio(
    browser: Browser,  # noqa: F811
    built: Built,  # noqa: F811
    mode: str,
) -> None:
    page = opened(browser, built.with_service, svc=service(built, mode))
    assert page.locator(".q-title").count() == 1, "guard: the panel was drawn"
    assert page.locator(".q-studio:visible").count() == 0
    assert page.locator("a[href$='/studio/']:visible").count() == 0


def test_with_no_service_the_page_names_no_studio(
    browser: Browser,  # noqa: F811
    built: Built,  # noqa: F811
) -> None:
    page = opened(browser, built.without_service)
    assert page.locator(".q-title").count() == 1, "guard: the panel was drawn"
    assert page.locator("a[href$='/studio/']:visible").count() == 0


def test_an_asker_is_told_a_draft_is_being_made_when_one_was_started(
    browser: Browser,  # noqa: F811
    built: Built,  # noqa: F811
) -> None:
    svc = asking(built, True)
    page = opened(browser, built.with_service, svc=svc)
    ask(page, "Does the first lemma use the second one anywhere?")
    assert page.locator(".q-ask .q-out").text_content() == f"{LISTED} {DRAFTING}"
    assert page.errors == []


@pytest.mark.parametrize("said", [False, None, "true", 1], ids=["false", "absent", "text", "one"])
def test_an_asker_is_not_told_so_otherwise(
    browser: Browser,  # noqa: F811
    built: Built,  # noqa: F811
    said: Any,
) -> None:
    """At the day's cap, with the host failing, or from a service that says nothing of drafts,
    the line is the one it was."""
    page = opened(browser, built.with_service, svc=asking(built, said))
    ask(page, "Does the first lemma use the second one anywhere?")
    assert page.locator(".q-ask .q-out").text_content() == LISTED


def test_the_ask_box_says_who_may_read_a_question(
    browser: Browser,  # noqa: F811
    built: Built,  # noqa: F811
) -> None:
    """A viewer's question is read by a model in the drafting job, without the asker's name; the
    line under the box no longer says that no question is sent to one."""
    page = opened(browser, built.with_service, svc=service(built, "in"))
    assert page.locator(".q-fine").text_content() == FINE
    script = (Path(render.__file__).parent / "static" / "questions.js").read_text(encoding="utf-8")
    assert "No question is sent to an AI system" not in script


# -- the signer on an answer, as a reader sees it (R20; AC13) --------------------------------------


@pytest.mark.parametrize("width", [1440, 390])
def test_a_signed_answer_names_its_signer_on_the_page_and_an_unsigned_one_says_so(
    browser: Browser,  # noqa: F811
    tmp_path_factory: pytest.TempPathFactory,
    width: int,
) -> None:
    """The page as it reads with no service and no media: each answer under its part, the signed
    one naming who signed it, the other saying nobody has."""
    tmp = tmp_path_factory.mktemp("f40-signed")
    tree = Signed(tmp / "g", make_keys(tmp_path_factory.mktemp("f40-signed-keys"))[STEWARD])
    sign_answer(tree.root, tree.signed, tree.signed_doc, tree.key, STEWARD)
    out = tmp / "site"
    loaded = model.load_site(tree.root, fixture.COMMIT)
    render.write(render.render_site(loaded, repo_url=REPO, api_url=None), out)
    gen = _serve(out)
    try:
        page = browser.new_page(viewport={"width": width, "height": 900})
        page.set_default_timeout(6000)
        page.goto(next(gen) + f"/problems/{TARGET}/#video")
        signed_one = page.locator(f"#answer-{tree.signed[:12]}")
        other = page.locator(f"#answer-{tree.unsigned[:12]}")
        signed_one.locator(".q-who").wait_for()
        assert signed_one.locator(".q-who").inner_text() == (
            f"Asked by viewers. Signed by {STEWARD}."
        )
        assert other.locator(".q-who").inner_text() == (
            "A question the drafter expected. Not signed. It may be wrong."
        )
        for item in (signed_one, other):
            item.locator("summary").click()
        assert (
            signed_one.locator(".q-notice")
            .inner_text()
            .startswith(f"Signed by {STEWARD}. An AI system drafted this answer")
        )
        assert (
            other.locator(".q-notice")
            .inner_text()
            .startswith(
                "Commentary, unverified until signed. Not signed. It may be wrong. An AI system"
            )
        )
        assert page.evaluate(FITS)
        if os.environ.get("OPN_SHOTS"):
            shots = Path(os.environ["OPN_SHOTS"])
            shots.mkdir(parents=True, exist_ok=True)
            signed_one.scroll_into_view_if_needed()
            page.screenshot(path=str(shots / f"task-7-signer-{width}.png"))
    finally:
        next(gen, None)
