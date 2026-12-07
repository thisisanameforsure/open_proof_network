"""F41-T4 (R10-R13; AC8): the main video in the Studio, part by part, driven in a browser.

The page is served with a media store beside it: one four-second test card and three manifests
for it, which name the same two parts with different render keys, as the studio writes them:
the head's, the one a job on ``p2`` gives (``p2`` rendered again, ``p1`` reused), and the one a
later job on ``p1`` gives. The network service is a stand-in on Playwright's ``page.route`` that
answers the spec's section 5 for a video draft (``POST /studio/video``, ``GET /studio`` with
``video``, ``GET /studio/draft`` for ``v-…``, ``POST /studio/drafts/revise`` with ``part``, and
keep, restore, discard and publish by id) and refuses any field the contract does not name. One
answer draft sits beside it, so the page is shown to keep both. Synthetic words only.

Run with Playwright (not part of ``make verify``), naming this file:
``uv run --frozen --with 'playwright==1.58.0' python -m pytest site/tests/<this file>``
Set ``OPN_SHOTS=<dir>`` to also capture the page with a part open at 1440 and 390 wide.
"""

from __future__ import annotations

import contextlib
import copy
import json
import os
import shutil
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import fixture
import pytest
from harness import TARGET
from test_f39_questions_browser import RefusalError, _serve
from test_watch import REPO, proved_tree, put, record, statement_hashes
from test_watch_browser import sha, video_bytes

from opn_gate import answers, explanations
from opn_site import model, render

sync_api = pytest.importorskip("playwright.sync_api")
Browser = Any
Page = Any

API = "https://api.example.test"
PAGE = f"/problems/{TARGET}/studio/"
FITS = "() => document.documentElement.scrollWidth <= innerWidth"
VIDEO = "document.querySelector('.studio-clip video')"
PR_URL = "https://github.com/example/graph/pull/91"
FILED = "Filed as pull request #91. The problem page plays it once it merges."
OVERRUN = "Row p2r2 runs 1.1 s longer than its narration."
QUESTION = "Why swap before regrouping and not after?"
AS_ANSWERED = "Why is the swap made before the regrouping?"
NOTHING = ["Nothing is left."]
PLAY_P1 = "Play part 1, “Where it starts”, to its end."
PLAY_P2 = "Play part 2, “The two lemmas”, to its end."
RUNNING_P2 = "Part 2, “The two lemmas”, is still being made again."
UNSENT = "You have changes on this page that are not saved or sent."
WARNING = "1 warning to clear, or to keep with a reason."
WORKING_P2 = (
    "Part 2, “The two lemmas”, is being made again. This takes a few minutes. Nothing more "
    "can be asked of the video until it is done."
)
#: the part each part of the card spans, in seconds; the card is four long
SPANS = {"p1": (0.0, 1.5), "p2": (1.5, 4.0)}
ROWS = {"p1r1": (0.0, 1.5), "p2r1": (1.5, 2.8), "p2r2": (2.8, 4.0)}

#: What each write reads (F40's, with ``part`` on revise, and the one new route); the service
#: refuses any other top-level key first.
ACCEPTED = {
    "/studio/video": ("target_id",),
    "/studio/drafts/revise": ("target_id", "id", "part", "ask", "rows"),
    "/studio/drafts/keep": ("target_id", "id", "warning", "why"),
    "/studio/drafts/restore": ("target_id", "id", "version"),
    "/studio/drafts/discard": ("target_id", "id"),
    "/studio/drafts/publish": ("target_id", "id", "also"),
}


def manifest(keys: dict[str, str]) -> dict[str, Any]:
    """An explanation's manifest as the studio writes one: each part's span, its rows' times
    and the render it was cut from."""
    return {
        "schema": "studio-manifest/v1",
        "parts": [
            {"id": pid, "start": start, "end": end, "render_key": keys[pid],
             "rows": [{"id": rid, "start": a, "end": b} for rid, (a, b) in ROWS.items()
                      if rid.startswith(pid)]}
            for pid, (start, end) in SPANS.items()
        ],
    }  # fmt: skip


@dataclass
class Built:
    """The served page, the explanation's hash, its record, and the media of three versions:
    the head's, after a job on ``p2``, and after a job on ``p1`` that followed it."""

    url: str
    head: str
    doc: dict[str, Any]
    media: dict[str, dict[str, Any]]


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Built]:
    if shutil.which("ffmpeg") is None:
        pytest.skip("a part is played to its end, which needs ffmpeg")
    tmp = tmp_path_factory.mktemp("f41-studio-browser")
    root = proved_tree(tmp / "g")
    doc = record(statement_hashes(root))
    head = put(root, doc)
    out = tmp / "site"
    site = model.load_site(root, fixture.COMMIT)
    render.write(render.render_site(site, repo_url=REPO, api_url=API), out)
    store = out / "media"
    store.mkdir()
    clip = video_bytes(tmp, seconds=4)
    captions = b"WEBVTT\n\n00:00.000 --> 00:04.000\nSwap the halves.\n"
    for data, ext in ((clip, "mp4"), (captions, "vtt")):
        (store / f"{sha(data)}.{ext}").write_bytes(data)
    media = {}
    for name, keys in (("head", {"p1": "k-p1-a", "p2": "k-p2-a"}),
                       ("p2", {"p1": "k-p1-a", "p2": "k-p2-b"}),
                       ("p1", {"p1": "k-p1-c", "p2": "k-p2-b"})):  # fmt: skip
        listing = json.dumps(manifest(keys)).encode("utf-8")
        (store / f"{sha(listing)}.json").write_bytes(listing)
        media[name] = {"video": sha(clip), "manifest": sha(listing), "captions": sha(captions),
                       "seconds": 4.0}  # fmt: skip
    gen = _serve(out)
    yield Built(next(gen) + PAGE, head, doc, media)
    next(gen, None)


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with sync_api.sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


def script_of(doc: dict[str, Any]) -> dict[str, Any]:
    """SCRIPT: the explanation's script without its media (F41 section 5)."""
    keep = ("title", "voice", "row_pause", "parts")
    return copy.deepcopy({k: doc[k] for k in keep})


def version(n: int, kind: str, what: str, part: str | None = None, ask: str | None = None) -> Any:
    return {"n": n, "by": "tester", "at": f"2026-12-07T10:0{n}:00Z", "kind": kind, "part": part,
            "ask": ask, "what": what, "rendered": True}  # fmt: skip


def answer_draft(head: str, media: dict[str, Any]) -> dict[str, Any]:
    """F40's answer draft, ready, as the service reads it."""
    return {
        "id": "d-1", "target_id": TARGET, "question": "q-1", "state": "ready", "reason": None,
        "same_as": None, "version": 1,
        "versions": [{"n": 1, "by": "drafter", "at": "2026-12-07T09:00:00Z", "kind": "draft",
                      "ask": None, "what": "The first draft.", "rendered": True}],
        "answer": {
            "at": {"part": "p2", "row": "p2r1"}, "question": AS_ANSWERED,
            "text": "Swapping first puts the halves where the regrouping lemma expects them.",
            "statements": ["and-swap-reassoc"],
            "rows": [{"id": "r1", "narration": "Suppose the regrouping came first.",
                      "screen": "The two lemmas", "context": False, "speaks_formula": False}],
        },
        "at_explanation": head, "media": media, "warnings": [], "pending": None,
        "published": None,
    }  # fmt: skip


@dataclass
class Service:
    """The network service, as far as the Studio calls it for the main video. Signed in, the
    viewer is ``tester``, a steward. ``job_done`` says whether a pending job finishes at the
    next read of its draft; a finished job on a part makes the next version, with that part's
    rows as sent and the media a job on that part gives."""

    built: Built
    video: dict[str, Any] | None = None
    answer: dict[str, Any] | None = None
    job_done: bool = False
    #: the warnings a finished job leaves
    warn: list[dict[str, Any]] = field(default_factory=list)
    kept: dict[int, Any] = field(default_factory=dict)
    staged: list[dict[str, Any]] = field(default_factory=list)
    refuse: dict[tuple[str, str], tuple[int, dict[str, Any]]] = field(default_factory=dict)
    calls: list[tuple[str, str, Any]] = field(default_factory=list)

    def posts(self, path: str) -> list[Any]:
        return [body for method, p, body in self.calls if method == "POST" and p == path]

    def gets(self, path: str) -> list[Any]:
        return [q for method, p, q in self.calls if method == "GET" and p == path]

    def handle(self, route: Any) -> None:
        req = route.request
        url = urlparse(req.url)
        cors = {
            "access-control-allow-origin": req.headers.get("origin", "*"),
            "access-control-allow-credentials": "true",
            "access-control-allow-headers": "x-opn-web, content-type",
            "access-control-allow-methods": "GET, POST, OPTIONS",
        }
        if req.method == "OPTIONS":
            route.fulfill(status=204, headers=cors)
            return
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        body = req.post_data_json if req.method == "POST" else query
        self.calls.append((req.method, url.path, body))
        try:
            status, data = self.answer_(req.method, url.path, body)
        except RefusalError as no:
            status, data = no.status, no.doc
        headers = {**cors, "content-type": "application/json", "cache-control": "no-store"}
        route.fulfill(status=status, headers=headers, body=json.dumps(data))

    def answer_(self, method: str, path: str, body: Any) -> tuple[int, dict[str, Any]]:
        if path == "/session":
            return 200, {"signed_in": True, "login": "tester", "stewards": [TARGET],
                         "curator": False}  # fmt: skip
        if (method, path) in self.refuse:
            return self.refuse[(method, path)]
        if method == "POST":
            if path not in ACCEPTED:
                raise RefusalError(404, "not-found", "No such route.")
            unknown = sorted(k for k in body if k not in ACCEPTED[path])
            if unknown:
                raise RefusalError(400, "unknown-field", f"unknown field {', '.join(unknown)}")
        if method == "GET" and path == "/studio":
            return 200, self.listing()
        if method == "GET" and path == "/studio/draft":
            return 200, {"draft": self.read(body.get("id"))}
        if method != "POST":
            raise RefusalError(404, "not-found", "No such route.")
        return self.write(path, body)

    def listing(self) -> dict[str, Any]:
        live = (
            self.video
            if self.video and self.video["state"] not in ("published", "discarded")
            else None
        )
        q = {
            "id": "q-1", "explanation": self.built.head, "part": "p2", "row": "p2r1", "t": 2.0,
            "text": QUESTION, "by": "ada", "asked_at": "2026-12-04T10:00:00Z", "same": 1,
            "i_same": False, "mine": False, "answer": None, "follows": None,
            "draft": self.answer["id"] if self.answer else None,
            "draft_state": self.answer["state"] if self.answer else None,
        }  # fmt: skip
        return {
            "target_id": TARGET, "explanation": self.built.head,
            "spend": {"month": 1.84, "ceiling": 100.0}, "drafts_today": 2, "drafts_per_day": 10,
            "questions": [q], "answers": [],
            "video": {"draft": live["id"] if live else None,
                      "state": live["state"] if live else None},
        }  # fmt: skip

    def found(self, did: Any) -> dict[str, Any]:
        if self.video and did == self.video["id"]:
            return self.video
        if self.answer and did == self.answer["id"]:
            return self.answer
        raise RefusalError(404, "draft-unknown", "That draft is not on this problem.")

    def opened(self) -> dict[str, Any]:
        """Version 1 is the head as merged, with no job (R1)."""
        self.video = {
            "id": "v-1", "target_id": TARGET, "kind": "video", "question": None, "state": "ready",
            "reason": None, "head": self.built.head, "version": 1,
            "versions": [version(1, "open", "The video as it is on the problem page.")],
            "script": script_of(self.built.doc), "media": self.built.media["head"],
            "changed": [], "warnings": [], "pending": None, "published": None,
        }  # fmt: skip
        return self.video

    def read(self, did: Any) -> dict[str, Any]:
        d = self.found(did)
        job = d.get("pending")
        if job is not None and self.job_done and d.get("kind") == "video":
            d["pending"] = None
            d["state"] = "ready"
            self.grow(d, "video", f"Part {job['part'][1:]} was made again.", job["part"],
                      job["ask"])  # fmt: skip
            part = next(p for p in d["script"]["parts"] if p["id"] == job["part"])
            for row in self.staged:
                hit = next(r for r in part["rows"] if r["id"] == row["id"])
                hit.update({k: v for k, v in row.items() if k != "id"})
            self.staged = []
            d["media"] = self.built.media[job["part"]]
            d["changed"] = sorted({*d["changed"], job["part"]})
            d["warnings"] = copy.deepcopy(self.warn)
        return copy.deepcopy(d)

    def grow(self, d: dict[str, Any], kind: str, what: str, part: str | None = None,
             ask: str | None = None) -> None:  # fmt: skip
        self.kept[d["version"]] = copy.deepcopy(
            (d["script"], d["media"], d["changed"], d["warnings"])
        )
        d["version"] += 1
        d["versions"].append(version(d["version"], kind, what, part, ask))

    def write(self, path: str, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:  # noqa: PLR0912 — one branch per route
        if path == "/studio/video":
            if self.video and self.video["state"] not in ("published", "discarded"):
                return 200, {"draft": copy.deepcopy(self.video)}
            return 201, {"draft": copy.deepcopy(self.opened())}
        d = self.found(body.get("id"))
        video = d.get("kind") == "video"
        if path == "/studio/drafts/revise":
            if not video:
                if "part" in body:
                    raise RefusalError(400, "draft-invalid", "An answer draft has no part.")
                return 202, {"draft": copy.deepcopy(d)}
            parts = [p["id"] for p in d["script"]["parts"]]
            if body.get("part") not in parts:
                raise RefusalError(400, "draft-invalid", "Name the part to change.")
            if d["pending"] is not None:
                raise RefusalError(409, "draft-busy", "A job is already running on this draft.")
            if not body.get("ask") and not body.get("rows"):
                raise RefusalError(400, "draft-invalid", "Give a request in words, or rows.")
            for row in body.get("rows") or []:
                if not str(row.get("id", "")).startswith(body["part"]):
                    raise RefusalError(400, "draft-invalid", "Rows only of that part.")
            self.staged = body.get("rows") or []
            d["state"] = "rendering"  # read so while the job runs; the version is still the last
            d["pending"] = {"kind": "video", "part": body["part"], "since": "2026-12-07T11:00:00Z",
                            "ask": body.get("ask"), "run": None}  # fmt: skip
            return 202, {"draft": copy.deepcopy(d)}
        if path == "/studio/drafts/keep":
            if not isinstance(body.get("why"), str) or not body["why"].strip():
                raise RefusalError(400, "draft-invalid", "Say why the warning is kept.")
            d["warnings"][body["warning"]]["kept"] = body["why"]
        elif path == "/studio/drafts/restore":
            then = self.kept.get(int(body.get("version") or 0))
            if then is None:
                raise RefusalError(404, "version-unknown", "This draft has no such version.")
            self.grow(d, "restore", f"Version {body['version']}, restored.")
            d["script"], d["media"], d["changed"], d["warnings"] = copy.deepcopy(then)
        elif path == "/studio/drafts/discard":
            d["state"] = "discarded"
        else:
            unkept = [w for w in d["warnings"] if w["kept"] is None]
            if d["state"] != "ready" or d["pending"] is not None or unkept:
                raise RefusalError(409, "draft-not-ready", "This draft cannot be published yet.")
            d["state"] = "published"
            d["published"] = {"hash": "f" * 64, "pr_number": 91, "pr_url": PR_URL, "by": "tester",
                              "at": "2026-12-07T12:00:00Z"}  # fmt: skip
            return 201, {"draft": copy.deepcopy(d), "pr_number": 91, "pr_url": PR_URL,
                         "hash": "f" * 64}  # fmt: skip
        return 200, {"draft": copy.deepcopy(d)}


def service(built: Built, *, video: bool = False, **more: Any) -> Service:
    """A steward's Studio with one answer draft; with ``video``, the video draft already open."""
    svc = Service(built, answer=answer_draft(built.head, built.media["head"]), **more)
    if video:
        svc.opened()
    return svc


def changed_p2(svc: Service, **over: Any) -> dict[str, Any]:
    """The video draft at version 2: a job on ``p2`` made it again."""
    d = svc.opened()
    svc.grow(d, "video", "Row p2r2 now waits a second before it speaks.", "p2", "Slow down here")
    d["media"] = svc.built.media["p2"]
    d["changed"] = ["p2"]
    d.update(over)
    return d


def opened(browser: Browser, built: Built, svc: Service, width: int = 1440) -> Page:
    """The Studio, once its script has had its chance to draw. The wait is allowed to run out,
    so that without the script each test fails on what it asserts and not here."""
    page = browser.new_page(viewport={"width": width, "height": 900})
    page.set_default_timeout(8000)
    page.errors = []
    page.on("pageerror", lambda e: page.errors.append(str(e)))
    page.route(API + "/**", svc.handle)
    page.goto(built.url)
    with contextlib.suppress(sync_api.TimeoutError):
        page.wait_for_selector("[data-studio].studio-ready", timeout=4000)
    return page


def part_control(page: Page, pid: str) -> Any:
    return page.locator(f'.studio-parts > li[data-part="{pid}"] .studio-part-open')


def choose(page: Page, pid: str) -> None:
    """Choose a part in the left column, and wait for its rows and its checked player."""
    part_control(page, pid).click()
    page.wait_for_selector(f'.studio-draft[data-part="{pid}"] .studio-row')
    page.wait_for_selector(".studio-clip video, .studio-unavailable:not([hidden])")


def at(page: Page) -> float:
    """Where the player stands, once it has stopped seeking."""
    page.wait_for_function(f"() => {VIDEO} && !{VIDEO}.seeking && {VIDEO}.readyState >= 1")
    t: float = page.evaluate(f"() => {VIDEO}.currentTime")
    return t


def in_part(page: Page, pid: str) -> bool:
    """The player stands in the part: it was put at the part's start, and may have played on
    since (choosing a part plays it), but not past the part's end."""
    start, end = SPANS[pid]
    return start - 0.05 <= at(page) < end


def play_part(page: Page) -> float:
    """Play the part in view from its start with the page's own control, muted, until the page
    stops it; returns where it stopped."""
    page.wait_for_function(f"() => {VIDEO} && {VIDEO}.readyState >= 1")
    # choosing a part starts it: let that stop first, so the pause waited for is this play's
    page.evaluate(
        "() => new Promise(done => { const v = " + VIDEO + "; v.muted = true;"
        " if (v.paused) { done(); return; }"
        " v.addEventListener('pause', () => setTimeout(done, 80), {once: true}); v.pause(); })"
    )
    stopped = page.evaluate(
        "() => new Promise(done => { const v = " + VIDEO + ";"
        " v.addEventListener('pause', () => setTimeout(done, 80), {once: true});"
        " document.querySelector('.studio-play-part').click(); })"
    )
    del stopped
    t: float = page.evaluate(f"() => {VIDEO}.currentTime")
    return t


def todo(page: Page) -> list[str]:
    found: list[str] = page.locator(".studio-todo li").all_text_contents()
    return found


def publish(page: Page) -> Any:
    return page.locator(".studio-publish")


def finish(page: Page, svc: Service) -> None:
    """Let the job finish at the page's next read of the draft (every ten seconds at most)."""
    svc.job_done = True
    page.wait_for_function(
        "() => !document.querySelector('.studio-working') ||"
        " document.querySelector('.studio-working').hidden",
        timeout=15000,
    )


# -- the parts are controls (R10; AC8)


def test_each_part_is_a_control_a_keyboard_reaches(browser: Browser, built: Built) -> None:
    svc = service(built)
    page = opened(browser, built, svc)
    controls = page.locator(".studio-parts > li[data-part] .studio-part-open")
    assert controls.count() == 2
    assert [c.evaluate("e => e.tagName") for c in controls.all()] == ["BUTTON", "BUTTON"]
    assert controls.nth(1).inner_text().replace("\n", " ").startswith("2 The two lemmas")
    controls.nth(1).focus()
    page.keyboard.press("Enter")
    page.wait_for_selector('.studio-draft[data-part="p2"] .studio-row')
    assert svc.posts("/studio/video") == [{"target_id": TARGET}]
    assert page.errors == []


def test_choosing_a_part_opens_the_video_and_shows_its_rows(browser: Browser, built: Built) -> None:
    """AC8: its rows show, what is said editable and what is drawn in words, and the player
    stands at the part's start."""
    svc = service(built)
    page = opened(browser, built, svc)
    choose(page, "p2")
    box = page.locator(".studio-draft")
    assert box.locator(".studio-part-name").inner_text() == "Part 2 · The two lemmas"
    rows = box.locator(".studio-row")
    assert rows.count() == 2
    says = box.locator("textarea.studio-narration")
    assert [says.nth(i).input_value() for i in range(2)] == [
        "Swap the halves, then regroup.",
        "Both are proved.",
    ]
    assert says.nth(0).is_editable()
    assert box.locator(".studio-screen-words").all_text_contents() == ["graph", "graph"]
    assert box.locator("textarea.studio-screen").count() == 0, "a screen changes by a request"
    assert in_part(page, "p2")
    assert page.locator(".studio-part-when").inner_text() == "0:01\u20130:04"  # an en dash
    assert part_control(page, "p2").get_attribute("aria-current") == "true"
    assert part_control(page, "p1").get_attribute("aria-current") is None
    assert page.errors == []


def test_an_open_video_draft_is_read_not_opened_again(browser: Browser, built: Built) -> None:
    svc = service(built, video=True)
    page = opened(browser, built, svc)
    choose(page, "p1")
    assert svc.posts("/studio/video") == []
    assert {"target_id": TARGET, "id": "v-1"} in svc.gets("/studio/draft")
    assert in_part(page, "p1")


def test_choosing_another_part_moves_the_player_to_its_start(
    browser: Browser, built: Built
) -> None:
    svc = service(built, video=True)
    page = opened(browser, built, svc)
    choose(page, "p1")
    choose(page, "p2")
    assert in_part(page, "p2")
    choose(page, "p1")
    assert in_part(page, "p1")
    assert page.locator(".studio-narration").count() == 1


def test_a_part_played_from_its_start_stops_at_its_end(browser: Browser, built: Built) -> None:
    svc = service(built, video=True)
    page = opened(browser, built, svc)
    choose(page, "p1")
    stopped = play_part(page)
    assert SPANS["p1"][1] - 0.05 <= stopped < SPANS["p1"][1] + 0.6


def test_a_refused_open_is_said_in_the_service_s_words(browser: Browser, built: Built) -> None:
    svc = service(built)
    svc.refuse[("POST", "/studio/video")] = (
        404, {"error": "no-explanation", "message": "This problem has no video to change."},
    )  # fmt: skip
    page = opened(browser, built, svc)
    part_control(page, "p2").click()
    out = page.locator(".studio-open-out")
    out.wait_for(state="visible")
    assert out.inner_text() == "This problem has no video to change."
    assert page.locator(".studio-draft *").count() == 0


# -- asking for a change to the part in view (R11; AC8)


def test_a_request_in_words_sends_the_part(browser: Browser, built: Built) -> None:
    svc = service(built, video=True)
    page = opened(browser, built, svc)
    choose(page, "p2")
    page.locator("textarea.studio-ask").fill("Say why the order matters.")
    page.locator(".studio-send").click()
    page.locator(".studio-working").wait_for(state="visible")
    assert svc.posts("/studio/drafts/revise") == [
        {"target_id": TARGET, "id": "v-1", "part": "p2", "ask": "Say why the order matters."}
    ]


def test_a_one_tap_request_names_the_part_and_the_row(browser: Browser, built: Built) -> None:
    svc = service(built, video=True)
    page = opened(browser, built, svc)
    choose(page, "p2")
    page.locator(".studio-narration").nth(1).focus()
    tap = page.locator(".studio-tap-row")
    assert tap.inner_text() == "About part 2, row 2 of 2: “Both are proved.”"
    page.locator(".studio-taps [data-tap]", has_text="Slow down here").click()
    page.locator(".studio-working").wait_for(state="visible")
    assert svc.posts("/studio/drafts/revise") == [
        {"target_id": TARGET, "id": "v-1", "part": "p2",
         "ask": "Slow down here. Row p2r2: “Both are proved.”"}
    ]  # fmt: skip


def test_rows_changed_by_hand_are_sent_with_their_part_and_only_its_rows(
    browser: Browser, built: Built
) -> None:
    svc = service(built, video=True)
    page = opened(browser, built, svc)
    choose(page, "p2")
    again = page.locator(".studio-rerender")
    assert again.is_disabled(), "nothing changed yet"
    page.locator(".studio-narration").nth(0).fill("Swap the two halves first, then regroup.")
    assert again.is_enabled()
    again.click()
    page.locator(".studio-working").wait_for(state="visible")
    assert svc.posts("/studio/drafts/revise") == [
        {"target_id": TARGET, "id": "v-1", "part": "p2", "rows": [
            {"id": "p2r1", "narration": "Swap the two halves first, then regroup.",
             "screen": "graph"},
            {"id": "p2r2", "narration": "Both are proved.", "screen": "graph"}]}
    ]  # fmt: skip


def test_while_a_job_runs_the_page_says_which_part_and_refuses_a_second(
    browser: Browser, built: Built
) -> None:
    svc = service(built)
    d = svc.opened()
    d["pending"] = {"kind": "video", "part": "p2", "since": "2026-12-07T11:00:00Z",
                    "ask": "Slow down here", "run": None}  # fmt: skip
    d["state"] = "rendering"
    page = opened(browser, built, svc)
    choose(page, "p1")
    working = page.locator(".studio-working")
    assert working.is_visible() and working.inner_text() == WORKING_P2
    page.locator("textarea.studio-ask").fill("Cut the first line.")
    assert page.locator(".studio-send").is_disabled()
    assert all(b.is_disabled() for b in page.locator(".studio-taps [data-tap]").all())
    assert page.locator(".studio-narration").first.get_attribute("readonly") is not None
    tag = page.locator('.studio-parts > li[data-part="p2"] .studio-part-tag')
    assert tag.inner_text() == "Being made again"
    assert RUNNING_P2 in todo(page) and publish(page).is_disabled()
    assert svc.posts("/studio/drafts/revise") == []


def test_a_finished_job_is_the_next_version_and_its_part_is_to_be_played(
    browser: Browser, built: Built
) -> None:
    svc = service(built, video=True)
    page = opened(browser, built, svc)
    choose(page, "p2")
    page.locator("textarea.studio-ask").fill("Slow down at the end.")
    page.locator(".studio-send").click()
    page.locator(".studio-working").wait_for(state="visible")
    finish(page, svc)
    page.wait_for_function(
        "() => document.querySelector('.studio-state').textContent.endsWith('version 2')"
    )
    assert todo(page) == [PLAY_P2]
    asks = page.locator(".studio-asks > li")
    assert asks.count() == 1
    assert asks.first.locator(".studio-ask-text").inner_text() == "Part 2: Slow down at the end."
    assert asks.first.locator(".studio-ask-what").inner_text() == "Part 2 was made again."


# -- versions (R5; R13 of F40)


def test_the_versions_say_which_part_and_what_changed_and_one_is_restored(
    browser: Browser, built: Built
) -> None:
    svc = service(built)
    changed_p2(svc)
    page = opened(browser, built, svc)
    choose(page, "p2")
    page.locator(".studio-versions > summary").click()
    items = page.locator(".studio-versions li")
    assert [i.locator(".studio-vwhat").inner_text() for i in items.all()] == [
        "Part 2 · Row p2r2 now waits a second before it speaks.",
        "The video as it is on the problem page.",
    ]
    items.nth(1).locator(".studio-restore").click()
    page.wait_for_function(
        "() => document.querySelector('.studio-state').textContent.endsWith('version 3')"
    )
    assert svc.posts("/studio/drafts/restore") == [{"target_id": TARGET, "id": "v-1", "version": 1}]
    assert todo(page) == NOTHING, "version 1 is the head: no part is changed"
    assert part_control(page, "p2").get_attribute("aria-current") == "true", "the part stays"


def test_a_warning_is_kept_only_with_a_reason(browser: Browser, built: Built) -> None:
    svc = service(built)
    changed_p2(svc, warnings=[{"part": "p2", "row": "p2r2", "kind": "overrun", "text": OVERRUN,
                               "kept": None}])  # fmt: skip
    page = opened(browser, built, svc)
    choose(page, "p2")
    warning = page.locator(".studio-warning")
    assert warning.locator(".studio-warning-text").inner_text() == (
        "Runs over. In part 2, row 2: " + OVERRUN
    )
    play_part(page)
    assert todo(page) == [WARNING]
    warning.locator(".studio-keep").click()
    assert warning.locator(".form-error").inner_text() == "Say why it is kept."
    warning.locator(".studio-why").fill("The pause is wanted.")
    warning.locator(".studio-keep").click()
    page.locator(".studio-kept").wait_for()
    assert svc.posts("/studio/drafts/keep") == [
        {"target_id": TARGET, "id": "v-1", "warning": 0, "why": "The pause is wanted."}
    ]
    assert todo(page) == NOTHING and publish(page).is_enabled()


def test_discard_asks_once_more_and_closes_the_draft(browser: Browser, built: Built) -> None:
    svc = service(built, video=True)
    page = opened(browser, built, svc)
    choose(page, "p1")
    page.locator(".studio-discard").click()
    page.locator(".studio-discard-yes").click()
    page.locator(".studio-empty").wait_for(state="visible")
    assert svc.posts("/studio/drafts/discard") == [{"target_id": TARGET, "id": "v-1"}]
    assert part_control(page, "p1").get_attribute("aria-current") is None


# -- the Sign step (R12; AC8)


def test_the_sign_step_says_what_the_video_signature_stands_for(
    browser: Browser, built: Built
) -> None:
    svc = service(built, video=True)
    page = opened(browser, built, svc)
    choose(page, "p1")
    says = page.locator(".studio-sign").inner_text()
    assert explanations.AFFIRMATION in says
    assert answers.AFFIRMATION not in says
    assert "It does not make the video checked by the network" in says
    assert not page.locator(".studio-also").is_visible()


def test_the_head_unchanged_leaves_nothing_but_nothing_to_publish(
    browser: Browser, built: Built
) -> None:
    """Version 1 is the head: no part changed and nothing to play. The list says nothing is
    left; publishing it is the service's to refuse or accept."""
    svc = service(built, video=True)
    page = opened(browser, built, svc)
    choose(page, "p1")
    assert todo(page) == NOTHING


def test_a_changed_part_is_left_until_it_is_played_to_its_end(
    browser: Browser, built: Built
) -> None:
    svc = service(built)
    changed_p2(svc)
    page = opened(browser, built, svc)
    choose(page, "p1")
    assert todo(page) == [PLAY_P2] and publish(page).is_disabled()
    tag = page.locator('.studio-parts > li[data-part="p2"] .studio-part-tag')
    assert tag.inner_text() == "Changed · to play"
    play_part(page)
    assert todo(page) == [PLAY_P2], "playing a part that did not change does not count"
    # choosing a part plays it; held here, so that what is played next is only what this test plays
    page.evaluate(
        "() => { window.realPlay = HTMLMediaElement.prototype.play;"
        " HTMLMediaElement.prototype.play = function () { return Promise.resolve(); }; }"
    )
    choose(page, "p2")
    page.evaluate("() => { HTMLMediaElement.prototype.play = window.realPlay; }")
    page.evaluate(f"() => {{ {VIDEO}.currentTime = 3.6; }}")
    page.wait_for_function(f"() => !{VIDEO}.seeking")
    page.evaluate(f"() => {{ {VIDEO}.muted = true; {VIDEO}.play(); }}")
    page.wait_for_function(f"() => {VIDEO}.ended")
    assert todo(page) == [PLAY_P2], "moving to the end is not playing it"
    play_part(page)
    page.wait_for_function("() => document.querySelector('.studio-todo li').textContent"
                           " === 'Nothing is left.'")  # fmt: skip
    assert tag.inner_text() == "Changed · played"
    assert publish(page).is_enabled()


def test_a_part_played_in_one_version_counts_where_its_render_is_reused(
    browser: Browser, built: Built
) -> None:
    """A job keeps every other part's render (F41-R2, Q2): a part played to its end is not asked
    for again while the manifest names the same render for it."""
    svc = service(built)
    changed_p2(svc)
    page = opened(browser, built, svc)
    choose(page, "p2")
    play_part(page)
    assert todo(page) == NOTHING
    choose(page, "p1")
    page.locator(".studio-narration").first.fill("Where the problem starts.")
    page.locator(".studio-rerender").click()
    page.locator(".studio-working").wait_for(state="visible")
    assert todo(page) == ["Part 1, “Where it starts”, is still being made again."]
    finish(page, svc)
    page.wait_for_function(
        "() => document.querySelector('.studio-state').textContent.endsWith('version 3')"
    )
    assert todo(page) == [PLAY_P1], "p2's render is the one already played"


def test_rows_changed_and_not_sent_are_left(browser: Browser, built: Built) -> None:
    svc = service(built, video=True)
    page = opened(browser, built, svc)
    choose(page, "p2")
    page.locator(".studio-narration").nth(1).fill("Both lemmas are proved.")
    assert todo(page) == [UNSENT] and publish(page).is_disabled()


def test_publishing_signs_and_names_the_pull_request(browser: Browser, built: Built) -> None:
    svc = service(built)
    changed_p2(svc)
    page = opened(browser, built, svc)
    choose(page, "p2")
    play_part(page)
    publish(page).click()
    receipt = page.locator(".studio-published")
    receipt.wait_for(state="visible")
    assert receipt.inner_text() == FILED
    assert receipt.locator("a").get_attribute("href") == PR_URL
    assert svc.posts("/studio/drafts/publish") == [{"target_id": TARGET, "id": "v-1"}]
    page.wait_for_function(
        "() => document.querySelector('.studio-state').textContent.startsWith('Published')"
    )
    assert page.locator(".studio-state").inner_text() == (
        "Published · signed by tester · pull request #91"
    )


def test_a_moved_head_is_said_and_the_draft_stays(browser: Browser, built: Built) -> None:
    svc = service(built)
    changed_p2(svc)
    moved = "The video on the problem page has changed since this draft was opened."
    svc.refuse[("POST", "/studio/drafts/publish")] = (
        409,
        {"error": "head-moved", "message": moved},
    )
    page = opened(browser, built, svc)
    choose(page, "p2")
    play_part(page)
    publish(page).click()
    out = page.locator(".studio-publish-out")
    out.wait_for(state="visible")
    assert out.inner_text() == moved and publish(page).is_enabled()


# -- answers keep working beside the video


def test_an_answer_draft_still_opens_and_asks_without_a_part(
    browser: Browser, built: Built
) -> None:
    svc = service(built, video=True)
    page = opened(browser, built, svc)
    choose(page, "p2")
    page.locator('.studio-part-qs > li[data-question="q-1"] .studio-pick').click()
    page.wait_for_selector("textarea.studio-question")
    assert page.locator(".studio-draft").get_attribute("data-part") is None
    assert part_control(page, "p2").get_attribute("aria-current") is None
    says = page.locator(".studio-sign").inner_text()
    assert answers.AFFIRMATION in says and explanations.AFFIRMATION not in says
    assert (
        page.locator(".studio-working").inner_text() == "Working on it. This takes a few minutes."
    )
    page.locator("textarea.studio-ask").fill("Shorter, please.")
    page.locator(".studio-send").click()
    page.wait_for_function("() => document.querySelector('textarea.studio-ask').value === ''")
    assert svc.posts("/studio/drafts/revise") == [
        {"target_id": TARGET, "id": "d-1", "ask": "Shorter, please."}
    ]
    choose(page, "p1")
    assert page.locator("textarea.studio-question").count() == 0
    assert page.errors == []


# -- the layout

SMALL = (
    "() => [...document.querySelectorAll('.studio button, .studio a, .studio input,"
    " .studio textarea, .studio select, .studio summary')]"
    ".filter(e => e.type !== 'checkbox')"
    ".filter(e => e.checkVisibility() && e.getBoundingClientRect().height < 43.5)"
    ".map(e => e.tagName + '.' + e.className + ' ' + (e.textContent || '').trim().slice(0, 30))"
)


def test_at_390_nothing_scrolls_sideways_and_every_control_can_be_touched(
    browser: Browser, built: Built
) -> None:
    svc = service(built)
    changed_p2(svc, warnings=[{"part": "p2", "row": "p2r2", "kind": "overrun", "text": OVERRUN,
                               "kept": None}])  # fmt: skip
    page = opened(browser, built, svc, 390)
    assert page.evaluate(FITS) and page.evaluate(SMALL) == []
    choose(page, "p2")
    page.locator(".studio-versions > summary").click()
    page.locator(".studio-discard").click()
    assert page.evaluate(FITS)
    assert page.evaluate(SMALL) == []
    assert page.evaluate("() => document.querySelectorAll('main [style]').length") == 0
    assert page.evaluate("() => document.querySelectorAll('main form').length") == 0
    assert page.errors == []


def test_at_1440_the_part_stands_beside_the_parts_and_the_assistant(
    browser: Browser, built: Built
) -> None:
    svc = service(built, video=True)
    page = opened(browser, built, svc)
    choose(page, "p2")
    assert page.evaluate(FITS)
    boxes = page.evaluate(
        "() => ['.studio-left', '.studio-centre', '.studio-right'].map(s =>"
        " Math.round(document.querySelector(s).getBoundingClientRect().top))"
    )
    assert len(set(boxes)) == 1
    assert page.evaluate("() => document.querySelectorAll('main [style]').length") == 0


@pytest.mark.skipif(not os.environ.get("OPN_SHOTS"), reason="set OPN_SHOTS=<dir> to capture")
@pytest.mark.parametrize("width", [1440, 390])
def test_screenshots(browser: Browser, built: Built, width: int) -> None:
    shots = Path(os.environ["OPN_SHOTS"])
    shots.mkdir(parents=True, exist_ok=True)
    svc = service(built)
    changed_p2(svc, warnings=[{"part": "p2", "row": "p2r2", "kind": "overrun", "text": OVERRUN,
                               "kept": None}])  # fmt: skip
    page = opened(browser, built, svc, width)
    choose(page, "p2")
    page.locator(".studio-narration").nth(1).focus()
    page.locator(".studio-versions > summary").click()
    page.evaluate(
        f"() => new Promise(done => {{ const v = {VIDEO}; v.muted = true;"
        " v.addEventListener('seeked', () => done(), {once: true}); v.currentTime = 2.0; })"
    )
    page.evaluate("() => window.scrollTo(0, 0)")
    page.screenshot(path=str(shots / f"task-4-{width}.png"), full_page=True)
