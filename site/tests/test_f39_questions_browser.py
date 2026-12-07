"""F39-T5 (R9-R13; AC7, AC8, AC9): questions on the video, driven in a browser.

The settled page is served with its media store beside it: a twelve-second test card for the
video, a two-second one for every answer's clip, and their manifests and captions. Three answers
are on the record: viewers' at 0:05, the drafter's at 0:08, and one at 0:00 whose manifest in the
store does not hash to what its record names. The network service is a stand-in on
Playwright's ``page.route`` that refuses what the service refuses, in its words: signed out,
signed in, signed in as a moderator, or not answering. Synthetic words only.

Run with Playwright (not part of ``make verify``), naming this file:
``uv run --frozen --with 'playwright==1.58.0' python -m pytest site/tests/<this file>``
Set ``OPN_SHOTS=<dir>`` to also capture the video view and the pop-in at 1440 and 390 wide.
"""

from __future__ import annotations

import contextlib
import functools
import io
import json
import os
import re
import shutil
import socketserver
import threading
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlparse

import fixture
import pytest
import test_grouping_outline as outline
from grouping_support import make_keys, write_grouping
from harness import TARGET
from test_f36_one_page import ROOT_NODE, settled_grouping
from test_f39_questions import PROSE_VIEWERS, Q_DRAFTER, Q_HELD, Q_VIEWERS, answer, put_answer
from test_watch import put, record, statement_hashes
from test_watch_browser import _Quiet, sha, video_bytes

from opn_site import model, render

sync_api = pytest.importorskip("playwright.sync_api")
Browser = Any
Page = Any

API = "https://api.example.test"
PAGE = f"/problems/{TARGET}/"
MAIN = {
    "schema": "studio-manifest/v1",
    "parts": [
        {"id": "p1", "start": 0.0, "rows": [{"id": "p1r1", "start": 0.0}]},
        {"id": "p2", "start": 5.0,
         "rows": [{"id": "p2r1", "start": 5.0}, {"id": "p2r2", "start": 8.0}]},
    ],
}  # fmt: skip
CLIP = {
    "seconds": 2.0,
    "parts": [
        {"id": "a", "start": 0, "rows": [{"id": "r1", "start": 0.0}, {"id": "r2", "start": 1.0}]}
    ],
}
MAIN_CAPTIONS = (
    "WEBVTT\n\n00:00.000 --> 00:05.000\nWhere it starts.\n\n"
    "00:05.000 --> 00:12.000\nThe two lemmas.\n"
)
CLIP_CAPTIONS = (
    "WEBVTT\n\n00:00.000 --> 00:01.000\nSuppose there were only one lemma.\n\n"
    "00:01.000 --> 00:02.000\nThen the halves would be swapped.\n"
)
#: the page's own video, whatever else the player's column holds
MAINV = "document.querySelector('.watch-main > .watch-player video')"
FITS = "() => document.documentElement.scrollWidth <= innerWidth"
CANNOT = "Questions cannot be asked right now."
#: F40 reversed F39-R7: a question may start a draft answer, which a model writes.
FINE = (
    "Posted under your GitHub name. A steward or curator can hide a question. "
    "An AI system may read your question, without your name, to draft an answer for the "
    "stewards to review."
)
PROSE_DRAFTER = "Each lemma moves one thing: $p \\land q$ becomes $q \\land p$."
MARKUP = "<img src=x onerror=window.xss=1> is this markup or only text?"
OTHERS = "Why swap before regrouping and not after?"
MINE = "Is the order of the two lemmas forced?"
ANSWERED = "What is being swapped at this point?"
#: the video's rows in its own order, and its length as the record gives it
ROWS = ("p1r1", "p2r1", "p2r2")
LENGTH = 12.0
MALFORMED = "This could not be sent as the page had it. Reload the page and try again."


class _Ranged(_Quiet):
    """The site's origin answers a request for part of a file, which is how a browser moves to a
    time in a video it has not finished loading. The standard library's handler answers every
    request with the whole file, and a move then lands at the start."""

    def send_head(self) -> Any:
        asked = re.fullmatch(r"bytes=(\d+)-(\d*)", self.headers.get("Range") or "")
        path = Path(self.translate_path(self.path))
        if asked is None or not path.is_file():
            return super().send_head()
        data = path.read_bytes()
        first = int(asked[1])
        last = min(int(asked[2]) if asked[2] else len(data) - 1, len(data) - 1)
        if first > last:
            self.send_error(416)
            return None
        self.send_response(206)
        self.send_header("Content-Type", self.guess_type(str(path)))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Range", f"bytes {first}-{last}/{len(data)}")
        self.send_header("Content-Length", str(last - first + 1))
        self.end_headers()
        return io.BytesIO(data[first : last + 1])


class _Threaded(socketserver.ThreadingTCPServer):
    daemon_threads = True


def _serve(directory: Path) -> Iterator[str]:
    handler = functools.partial(_Ranged, directory=str(directory))
    with _Threaded(("127.0.0.1", 0), handler) as srv:
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        yield f"http://127.0.0.1:{srv.server_address[1]}"
        srv.shutdown()


@dataclass
class Built:
    """The served pages, the explanation's hash and the three answers'."""

    with_service: str
    without_service: str
    head: str
    viewers: str
    drafter: str
    bad: str


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Built]:
    if shutil.which("ffmpeg") is None:
        pytest.skip("the pop-in is driven against real media, which needs ffmpeg")
    tmp = tmp_path_factory.mktemp("f39-browser")
    root = outline.base(tmp / "g", make_keys(tmp_path_factory.mktemp("f39-browser-keys")))
    fixture.attest(root, ROOT_NODE, 3)
    write_grouping(root, settled_grouping())
    outline.publish(root)
    hashes = statement_hashes(root)

    video = video_bytes(tmp, seconds=12)
    clip = video_bytes(tmp, seconds=2, source="testsrc2")
    manifest = json.dumps(MAIN).encode("utf-8")
    captions = MAIN_CAPTIONS.encode("utf-8")
    clip_manifest = json.dumps(CLIP).encode("utf-8")
    clip_captions = CLIP_CAPTIONS.encode("utf-8")
    # what the third answer's record names, and the different bytes the store serves under it
    recorded = json.dumps({**CLIP, "seconds": 3.0}).encode("utf-8")
    served_instead = recorded.replace(b'"start": 1.0', b'"start": 1.5')
    assert sha(served_instead) != sha(recorded), "guard: the served manifest differs"

    doc = record(hashes, manifest=sha(manifest))
    doc["media"] = {
        "video": sha(video), "manifest": sha(manifest), "captions": sha(captions), "seconds": 12.0,
    }  # fmt: skip
    head = put(root, doc)

    def filed(row: str, question: str, asked_by: str, text: str, manifest_hash: str) -> str:
        a = answer(head, hashes, row=row, question=question, asked_by=asked_by, text=text,
                   date="2026-12-04", media="0", seconds=2.0)  # fmt: skip
        a["media"] = {
            "video": sha(clip), "manifest": manifest_hash, "captions": sha(clip_captions),
            "seconds": 2.0,
        }  # fmt: skip
        return put_answer(root, a)

    viewers = filed("p2r1", Q_VIEWERS, "viewers", PROSE_VIEWERS, sha(clip_manifest))
    drafter = filed("p2r2", Q_DRAFTER, "drafter", PROSE_DRAFTER, sha(clip_manifest))
    bad = filed("p1r1", Q_HELD, "drafter", "It was asked long ago.", sha(recorded))

    site = model.load_site(root, fixture.COMMIT)
    urls: list[str] = []
    servers: list[Iterator[str]] = []
    for name, api in (("with", API), ("without", None)):
        out: Path = tmp / name
        render.write(render.render_site(site, repo_url=outline.REPO, api_url=api), out)
        media = out / "media"
        media.mkdir()
        for data, ext in ((video, "mp4"), (captions, "vtt"), (manifest, "json"), (clip, "mp4"),
                          (clip_captions, "vtt"), (clip_manifest, "json")):  # fmt: skip
            (media / f"{sha(data)}.{ext}").write_bytes(data)
        (media / f"{sha(recorded)}.json").write_bytes(served_instead)
        gen = _serve(out)
        urls.append(next(gen) + PAGE)
        servers.append(gen)
    yield Built(urls[0], urls[1], head, viewers, drafter, bad)
    for gen in servers:
        next(gen, None)


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with sync_api.sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


def question(
    qid: str, text: str, by: str, *, row: str, t: float, head: str, **more: Any
) -> dict[str, Any]:
    return {
        "id": qid, "explanation": head, "part": row.split("r", maxsplit=1)[0], "row": row, "t": t,
        "text": text, "by": by, "asked_at": "2026-12-04T10:00:00Z", "same": 1, "i_same": False,
        "mine": False, "answer": None, "follows": None, **more,
    }  # fmt: skip


class RefusalError(Exception):
    """A refusal as the service sends one: a status and ``{error, message, details?}``."""

    def __init__(self, status: int, error: str, message: str, **details: Any) -> None:
        super().__init__(message)
        self.status = status
        self.doc: dict[str, Any] = {"error": error, "message": message}
        if details:
            self.doc["details"] = details


def invalid(field_name: str, message: str) -> RefusalError:
    return RefusalError(400, "question-invalid", message, field=field_name)


def bad(field_name: str, message: str) -> RefusalError:
    return RefusalError(400, "arguments-invalid", message, field=field_name)


#: What each route reads; the service refuses any other top-level key before anything else.
ACCEPTED = {
    "/explanations/questions": ("target_id", "row", "t", "text", "follows"),
    "/explanations/questions/same": ("target_id", "id"),
    "/explanations/questions/hide": ("target_id", "id"),
    "/explanations/questions/verdict": ("target_id", "answer", "helped"),
}
SIGN_IN = (
    "Sign in with GitHub on the site to ask, to say you have the same question, or to say "
    "whether an answer helped."
)
TOO_MANY = "You can ask {n} questions an hour, and you have. Try again later."


@dataclass
class Service:
    """The network service, as far as this page calls it: the spec's section 5 as the service
    was built (its refusals in its order and its words; ``same`` counts the asker; the list in
    the video's row order, newest first within a row). Signed in, the viewer is ``tester``."""

    mode: str = "in"  # out | in | mod | down | gone
    questions: list[dict[str, Any]] = field(default_factory=list)
    head: str = ""
    answers: frozenset[str] = frozenset()
    votes: dict[str, dict[str, bool]] = field(default_factory=dict)
    hidden: set[str] = field(default_factory=set)
    limit: int = 10
    seconds: float = LENGTH
    refuse: dict[tuple[str, str], tuple[int, dict[str, Any]]] = field(default_factory=dict)
    calls: list[tuple[str, str, Any]] = field(default_factory=list)
    seen: list[dict[str, str]] = field(default_factory=list)
    asked: int = 0

    @property
    def signed_in(self) -> bool:
        return self.mode in ("in", "mod")

    def posts(self, path: str) -> list[Any]:
        return [body for method, p, body in self.calls if method == "POST" and p == path]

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
        if self.mode == "gone":
            route.abort()
            return
        body = req.post_data_json if req.method == "POST" else None
        self.calls.append((req.method, path, body))
        self.seen.append({"path": path, "web": req.headers.get("x-opn-web", "")})
        try:
            status, data = self.answer(req.method, path, body)
        except RefusalError as no:
            status, data = no.status, no.doc
        route.fulfill(
            status=status,
            headers={**cors, "content-type": "application/json", "cache-control": "no-store"},
            body=json.dumps(data),
        )

    def answer(self, method: str, path: str, body: Any) -> tuple[int, dict[str, Any]]:
        if self.mode == "down":
            raise RefusalError(503, "unavailable", "The service is restarting.")
        if path == "/session":
            me = {"login": "tester", "stewards": [], "curator": False} if self.signed_in else {}
            return 200, {"signed_in": self.signed_in, **me}
        if (method, path) in self.refuse:
            return self.refuse[(method, path)]
        if method == "GET" and path == "/explanations/questions":
            return 200, self.listing()
        if method != "POST" or path not in ACCEPTED:
            raise RefusalError(404, "not-found", "No such route.")
        return self.write(path, body if isinstance(body, dict) else {})

    def listing(self) -> dict[str, Any]:
        """Row by row in the video's order, newest first within a row."""
        shown = [q for q in self.questions if q["id"] not in self.hidden]
        shown.sort(key=lambda q: q["asked_at"], reverse=True)
        shown.sort(key=lambda q: ROWS.index(q["row"]))
        verdicts = {
            a: self.tally(a) | {"mine": {True: "yes", False: "no", None: None}[v.get("tester")]}
            for a, v in sorted(self.votes.items())
        }
        return {
            "target_id": TARGET, "explanation": self.head, "signed_in": self.signed_in,
            "login": "tester" if self.signed_in else None, "may_moderate": self.mode == "mod",
            "questions": shown, "verdicts": verdicts,
        }  # fmt: skip

    def tally(self, answer_hash: str) -> dict[str, Any]:
        said = list(self.votes.get(answer_hash, {}).values())
        return {"yes": said.count(True), "no": said.count(False)}

    def write(self, path: str, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        unknown = sorted(k for k in body if k not in ACCEPTED[path])
        if unknown:
            raise RefusalError(400, "unknown-field", f"unknown field {', '.join(unknown)}")
        if not self.signed_in:
            raise RefusalError(401, "not-signed-in", SIGN_IN)
        if path == "/explanations/questions":
            return 201, {"question": self.ask(body)}
        if path == "/explanations/questions/verdict":
            return 200, self.verdict(body)
        if path == "/explanations/questions/same":
            q = self.found(body.get("id"))
            if not q["mine"] and not q["i_same"]:
                q.update(same=q["same"] + 1, i_same=True)
            return 200, {"same": q["same"]}
        q = self.found(body.get("id"), hidden=True)
        if not (q["mine"] or self.mode == "mod"):
            raise RefusalError(
                403, "not-yours",
                "Only the person who asked a question, a steward of this problem or a curator "
                "can hide it.",
            )  # fmt: skip
        self.hidden.add(q["id"])
        return 200, {"hidden": True}

    def found(self, qid: Any, *, hidden: bool = False) -> dict[str, Any]:
        if not isinstance(qid, str) or not qid:
            raise bad("id", "id is the id of a question, as the list gives it.")
        for q in self.questions:
            if q["id"] == qid and (hidden or qid not in self.hidden):
                return q
        raise RefusalError(404, "question-unknown", "That question is not on this problem.", id=qid)

    def ask(self, body: dict[str, Any]) -> dict[str, Any]:
        text, t, row, follows = (body.get(k) for k in ("text", "t", "row", "follows"))
        if not isinstance(text, str):
            raise invalid("text", "text is the question, in words.")
        text = text.strip()
        if "\n" in text or "\r" in text:
            raise invalid("text", "A question is one line; this one has a line break in it.")
        if not 10 <= len(text) <= 300:
            edge = "at least 10" if len(text) < 10 else "at most 300"
            raise invalid("text", f"A question is {edge} characters; this one is {len(text)}.")
        if isinstance(t, bool) or not isinstance(t, int | float) or t < 0:
            raise invalid("t", "t is the second of the video the question is about, as a number.")
        if not isinstance(row, str) or not row:
            raise invalid("row", "row is the id of the line of the video the question is about.")
        if t > self.seconds:
            raise invalid(
                "t", f"t is at most {self.seconds:g}, the length of the video in seconds."
            )
        if row not in ROWS:
            raise RefusalError(
                404, "row-unknown",
                "That line is not in the current version of the video. Reload the page and ask "
                "again.",
                row=row, explanation=self.head,
            )  # fmt: skip
        if follows is not None and follows not in self.answers:
            raise RefusalError(
                404, "answer-unknown", "That is not an answer on this problem's record.",
                answer=follows,
            )  # fmt: skip
        if self.asked >= self.limit:
            raise RefusalError(429, "rate-limited", TOO_MANY.format(n=self.limit))
        self.asked += 1
        asked = question(f"q-new-{self.asked}", text, "tester", row=row, t=float(t),
                         head=self.head, mine=True, follows=follows,
                         asked_at=f"2026-12-04T11:00:{self.asked:02d}Z")  # fmt: skip
        self.questions.append(asked)
        return asked

    def verdict(self, body: dict[str, Any]) -> dict[str, Any]:
        answer_hash, helped = body.get("answer"), body.get("helped")
        if not isinstance(answer_hash, str) or not answer_hash:
            raise bad("answer", "answer is the hash of an answer on this problem's record.")
        if not isinstance(helped, bool):
            raise bad("helped", "helped is true or false: did this answer it?")
        if answer_hash not in self.answers:
            raise RefusalError(
                404, "answer-unknown", "That is not an answer on this problem's record.",
                answer=answer_hash,
            )  # fmt: skip
        self.votes.setdefault(answer_hash, {})["tester"] = helped
        return self.tally(answer_hash)


def service(built: Built, mode: str, *, asked: bool = True) -> Service:
    """The stub, with four viewers' questions unless ``asked`` is off: two close together at
    0:06, one of them in markup's clothes; the signed-in viewer's own at 0:09; and one that the
    viewers' answer on the record answers, which two more people said they have too."""
    head = built.head
    questions = [
        question("q-1", OTHERS, "ada", row="p2r1", t=6.0, head=head),
        question("q-2", MARKUP, "bob", row="p2r1", t=6.2, head=head,
                 asked_at="2026-12-04T10:05:00Z"),
        question("q-3", MINE, "tester", row="p2r2", t=9.0, head=head, mine=mode != "out",
                 asked_at="2026-12-04T10:10:00Z"),
        question("q-4", ANSWERED, "cy", row="p2r1", t=5.5, head=head, same=3,
                 answer=built.viewers, asked_at="2026-12-04T10:15:00Z"),
    ]  # fmt: skip
    answers = frozenset((built.viewers, built.drafter, built.bad))
    return Service(mode, questions if asked else [], head=head, answers=answers)


def opened(browser: Browser, url: str, width: int = 1440, svc: Service | None = None) -> Page:
    """The page on its video view, once the script has had its chance to take over. The last
    wait is allowed to run out, so that without the script each test fails on what it asserts
    and not here."""
    page = browser.new_page(viewport={"width": width, "height": 800})
    page.set_default_timeout(6000)
    page.errors = []
    page.on("pageerror", lambda e: page.errors.append(str(e)))
    if svc is not None:
        page.route(API + "/**", svc.handle)
    page.goto(url + "#video")
    page.wait_for_selector("section.watch.times-ready", state="attached")
    page.evaluate(f"() => {{ {MAINV}.muted = true; }}")
    with contextlib.suppress(sync_api.TimeoutError):
        page.wait_for_function(
            "() => { const a = document.querySelector('.q-ask');"
            " return a && a.childElementCount > 0 && document.querySelector('.q-watch'); }",
            timeout=4000,
        )
    return page


def stand_at(page: Page, t: float, *, playing: bool = False) -> None:
    """Put the page's video at ``t``, paused unless ``playing``."""
    page.evaluate(
        "([t, playing]) => new Promise(done => {"
        f" const v = {MAINV};"
        " const go = () => { v.addEventListener('seeked', () => done(), { once: true });"
        " v.currentTime = t; if (playing) { v.play(); } };"
        " if (v.readyState >= 1) { go(); }"
        " else { v.addEventListener('loadedmetadata', go, { once: true }); } })",
        [t, playing],
    )
    page.wait_for_selector(".watch-parts > li.now", state="attached")


def main_video(page: Page) -> dict[str, Any]:
    state: dict[str, Any] = page.evaluate(
        f"() => {{ const v = {MAINV};"
        " return { t: v.currentTime, paused: v.paused, shown: v.checkVisibility() }; }"
    )
    return state


def open_panel(page: Page, width: int) -> None:
    if width < 760:
        page.click(".q-bar-list")


def entry(page: Page, text: str) -> Any:
    return page.locator(".q-entry", has_text=text)


# -- marks and the panel (R9) ----------------------------------------------------------------------


def test_marks_stand_on_the_bar_where_questions_are_pinned(browser: Browser, built: Built) -> None:
    page = opened(browser, built.with_service, svc=service(built, "in"))
    marks = page.locator(".q-marks .q-mark")
    # 0:00 one answer; 0:05 the viewers' answer; 0:06 and 0:06.2 together; 0:08; 0:09
    assert marks.all_text_contents() == ["?1", "?1", "?2", "?1", "?1"]
    wide = page.locator(".q-marks").bounding_box()
    line = page.locator(".watch-segments").bounding_box()
    assert wide["y"] + wide["height"] <= line["y"] + 1, "the marks stand above the bar"
    for n, t in enumerate([0.0, 5.0, 6.0, 8.0, 9.0]):
        box = marks.nth(n).bounding_box()
        assert abs((box["x"] - wide["x"]) / wide["width"] - t / 12.0) < 0.03, (n, t)
    assert marks.nth(2).get_attribute("aria-label") == "2 questions at 0:06"
    marks.nth(2).click()
    page.wait_for_function(f"() => {MAINV}.currentTime >= 5.9")
    assert page.locator(".q-title").text_content() == "Questions in this part · 5"
    assert page.evaluate("() => document.activeElement.closest('.q-entry').dataset.key") == "q:q-1"
    assert page.errors == []


def test_the_panel_lists_every_part_first_and_then_the_part_that_plays(
    browser: Browser, built: Built
) -> None:
    page = opened(browser, built.without_service)
    assert page.locator(".q-title").text_content() == "Questions on this video · 3"
    heads = page.locator(".q-entries > .q-part").all_text_contents()
    assert heads == ["Where it starts", "The two lemmas"]
    assert page.locator(".q-entry .q-time").all_text_contents() == ["0:00", "0:05", "0:08"]
    assert not page.locator(".q-static").first.is_visible(), "the panel takes the lists' place"
    stand_at(page, 7.3)
    assert page.locator(".q-title").text_content() == "Questions in this part · 2"
    assert page.locator(".q-entry .q-time").all_text_contents() == ["0:05", "0:08"]
    first, second = entry(page, Q_VIEWERS), entry(page, Q_DRAFTER)
    assert "Asked by viewers. Not signed. It may be wrong." in first.text_content()
    assert "A question the drafter expected. Not signed. It may be wrong." in second.text_content()
    for e in (first, second):
        assert e.locator(".q-watch").text_content() == "Watch answer · 0:02"
        assert e.locator(".q-readit").text_content() == "Read"
    second.locator(".q-time").click()
    page.wait_for_function(f"() => {MAINV}.currentTime >= 7.9")
    assert page.errors == []


def test_viewers_questions_are_listed_with_who_asked_and_how_many(
    browser: Browser, built: Built
) -> None:
    page = opened(browser, built.with_service, svc=service(built, "out"))
    stand_at(page, 7.3)
    assert page.locator(".q-title").text_content() == "Questions in this part · 5"
    other = entry(page, OTHERS)
    assert other.locator(".q-time").text_content() == "0:06"
    assert other.locator(".q-who").text_content() == "asked by ada"
    assert other.locator(".q-none").text_content() == "Not answered yet"
    assert "steward" not in other.text_content()
    assert "have this question" not in other.text_content(), "a count of one is not shown"
    # one that the record's answer answers stands with that answer, and says how many share it
    answered = entry(page, Q_VIEWERS)
    assert ANSWERED in answered.locator(".q-also").text_content()
    assert "asked by cy · 3 have this question" in answered.locator(".q-also").text_content()
    assert answered.locator(".q-none").count() == 0
    assert page.locator(".q-entry", has_text=ANSWERED).count() == 1


def test_a_viewer_s_words_are_text_and_never_markup(browser: Browser, built: Built) -> None:
    page = opened(browser, built.with_service, svc=service(built, "in"))
    stand_at(page, 7.3)
    shown = entry(page, "is this markup or only text?").locator(".q-question")
    assert shown.text_content() == MARKUP
    assert page.locator("#questions img").count() == 0
    assert page.evaluate("() => window.xss") is None


# -- the pop-in (R10, R11; AC7, AC9) ---------------------------------------------------------------


@pytest.mark.parametrize("width", [1440, 390])
def test_an_answer_plays_in_the_player_s_place_and_back_returns(
    browser: Browser, built: Built, width: int
) -> None:
    page = opened(browser, built.without_service, width)
    stand_at(page, 7.3)
    history = page.evaluate("() => history.length")
    open_panel(page, width)
    entry(page, Q_DRAFTER).locator(".q-watch").click()
    pop = page.locator(".popin")
    assert pop.is_visible()
    was = main_video(page)
    assert was["paused"] and not was["shown"], "the video is paused and out of sight"
    where = " ".join(pop.locator(".popin-where").text_content().split())
    assert where == f"Popped in · The two lemmas (paused at 0:07) \u203a {Q_DRAFTER}"
    assert pop.locator(".popin-back").text_content() == "Back to 0:07"
    page.wait_for_function(
        "() => { const c = document.querySelector('.popin video');"
        " return !c.paused && c.currentTime > 0.2; }"
    )
    page.wait_for_function(
        "() => document.querySelector('.popin-caption').textContent.trim().length > 0"
    )
    caption = pop.locator(".popin-caption")
    said = " ".join(caption.text_content().split())
    assert said in (
        "Context, not from the checked proof. Suppose there were only one lemma.",
        "Then the halves would be swapped and never regrouped.",
    )
    clip, cap = pop.locator("video").bounding_box(), caption.bounding_box()
    assert cap["y"] >= clip["y"] + clip["height"] - 1, "the caption stands under the clip"
    assert "Not signed. It may be wrong." in pop.text_content()
    assert "An AI system drafted this answer" in pop.text_content()
    # nothing in the pop-in, or in sight beside it, leads to another clip; the questions may stay
    # beside it since F39-T10, their clips may not
    assert pop.locator("a[href*='/media/']").count() == 0 and pop.locator(".q-watch").count() == 0
    others = page.evaluate(
        "() => [...document.querySelectorAll('#video .q-watch, #video a.q-clip')]"
        ".filter(e => e.checkVisibility()).length"
    )
    assert others == 0
    pop.locator(".popin-tab", has_text="Read it instead").click()
    prose = pop.locator(".q-prose")
    assert prose.is_visible() and "Each lemma moves one thing" in prose.text_content()
    assert prose.locator(".katex").count() >= 1, "the prose's mathematics is set"
    assert pop.locator(".q-rows li").count() == 2 and not pop.locator("video").is_visible()
    assert page.evaluate("() => document.querySelector('.popin video').paused")
    assert page.evaluate(FITS)
    pop.locator(".popin-back").click()
    assert page.locator(".popin").count() == 0
    now = main_video(page)
    assert now["shown"] and now["paused"], "it was paused, so it stays paused"
    assert abs(now["t"] - 7.3) <= 0.3
    assert page.evaluate("() => history.length") == history and page.url.endswith("#video")
    assert page.errors == []


def test_back_plays_again_only_if_it_was_playing_and_escape_goes_back(
    browser: Browser, built: Built
) -> None:
    page = opened(browser, built.without_service)
    stand_at(page, 5.2, playing=True)
    page.wait_for_function(f"() => !{MAINV}.paused")
    entry(page, Q_VIEWERS).locator(".q-watch").click()
    page.wait_for_selector(".popin")
    left = main_video(page)
    assert left["paused"] and not left["shown"]
    assert page.locator(".popin-back").text_content() == f"Back to 0:{int(left['t']):02d}"
    page.keyboard.press("Escape")
    assert page.locator(".popin").count() == 0
    page.wait_for_function(f"() => !{MAINV}.paused")
    assert -0.3 <= main_video(page)["t"] - left["t"] < 3
    assert page.errors == []


def test_an_answer_whose_manifest_differs_is_offered_as_prose_only(
    browser: Browser, built: Built
) -> None:
    page = opened(browser, built.without_service)
    # both good manifests are checked by now; give the third time to be (wrongly) accepted
    page.wait_for_function("() => document.querySelectorAll('.q-watch').length >= 2")
    page.wait_for_timeout(400)
    bad = entry(page, Q_HELD)
    assert bad.locator(".q-readit").text_content() == "Read"
    assert bad.locator(".q-watch").count() == 0, "no clip without a checked manifest"
    bad.locator(".q-readit").click()
    pop = page.locator(".popin")
    assert pop.locator("video").count() == 0 and pop.locator(".popin-tab").count() == 0
    assert "It was asked long ago." in pop.locator(".q-prose").text_content()
    assert pop.locator(".popin-back").text_content() == "Back to 0:00"
    pop.locator(".popin-back").click()
    assert page.locator(".popin").count() == 0 and main_video(page)["shown"]
    assert page.errors == []


def test_the_switch_still_keeps_the_reader_s_place_after_an_answer(
    browser: Browser, built: Built
) -> None:
    page = opened(browser, built.without_service)
    page.click("#tab-paper")
    page.locator("text=A last remark").scroll_into_view_if_needed()
    page.evaluate("() => window.scrollBy(0, 40)")
    y = page.evaluate("() => scrollY")
    page.click("#tab-video")
    # the switch stands the video at the part of the passage that was in view
    page.wait_for_selector(".watch-parts > li.now", state="attached")
    before = main_video(page)["t"]
    entry(page, Q_DRAFTER).locator(".q-watch").click()
    page.wait_for_function("() => document.querySelector('.popin video').currentTime > 0.2")
    page.click("#tab-paper")
    assert page.locator(".popin").count() == 0, "a clip does not go on playing out of sight"
    assert abs(page.evaluate("() => scrollY") - y) <= 2, "back at the same passage"
    assert "#video" not in page.url
    page.click("#tab-video")
    now = main_video(page)
    assert now["shown"] and now["paused"]
    assert abs(now["t"] - before) <= 0.05, "the clip's time was never the video's"
    assert page.errors == []


# -- below the switch (F39-T9) ---------------------------------------------------------------------

#: the sticky paper/video switch's bottom edge, and the top of what must not stand under it
BELOW = (
    "(q) => { const bar = document.querySelector('.view-switch').getBoundingClientRect();"
    " const el = document.querySelector(q).getBoundingClientRect();"
    " return { stuck: Math.round(bar.top), bar: Math.round(bar.bottom),"
    " top: Math.round(el.top) }; }"
)


@pytest.mark.parametrize("width", [1440, 390])
def test_arriving_at_the_video_the_player_stands_below_the_switch(
    browser: Browser, built: Built, width: int
) -> None:
    """The link to a page's video is ``#video``. The switch sticks to the top of the window, so
    the player must land beneath it, not behind it."""
    page = opened(browser, built.without_service, width)
    page.wait_for_function("() => scrollY > 0")
    at = page.evaluate(BELOW, ".watch-main > .watch-player video")
    assert at["stuck"] == 0, "the page is long enough that the switch is stuck at the top"
    assert at["top"] >= at["bar"], f"the player's top is behind the switch: {at}"
    assert at["top"] <= at["bar"] + 40, f"and it stands just beneath it: {at}"


@pytest.mark.parametrize("gap", [0, 30])
def test_a_pop_in_s_way_back_is_never_behind_the_switch(
    browser: Browser, built: Built, gap: int
) -> None:
    """A reader who has scrolled the player's column up to the window's top, or part way behind
    the switch, still sees where they popped in from and the way back."""
    page = opened(browser, built.without_service)
    stand_at(page, 7.3)
    page.evaluate(
        "(gap) => window.scrollBy(0,"
        " document.querySelector('.watch-main').getBoundingClientRect().top - gap)",
        gap,
    )
    before = page.evaluate(BELOW, ".watch-main")
    assert before["stuck"] == 0 and before["top"] == gap, before
    page.evaluate(
        "(q) => [...document.querySelectorAll('.q-entry')]"
        ".find(e => e.textContent.includes(q)).querySelector('.q-watch').click()",
        Q_DRAFTER,
    )
    page.wait_for_selector(".popin")
    for part in (".popin-where", ".popin-back"):
        at = page.evaluate(BELOW, part)
        assert at["top"] >= at["bar"], f"{part} is behind the switch: {at}"
    assert page.errors == []


# -- asking (R12; AC8) -----------------------------------------------------------------------------


def test_a_signed_in_viewer_asks_at_the_time_the_video_stands_at(
    browser: Browser, built: Built
) -> None:
    svc = service(built, "in")
    page = opened(browser, built.with_service, svc=svc)
    stand_at(page, 7.3)
    assert page.locator(".q-at").text_content() == "at 0:07"
    box = page.locator(".q-input")
    assert box.get_attribute("placeholder") == "Ask a question about this moment…"
    assert page.locator(".q-send").text_content() == "Ask"
    assert page.locator(".q-fine").text_content() == FINE
    asked = "Does the first lemma use the second one anywhere?"
    box.fill(asked)
    page.locator(".q-send").click()
    mine = entry(page, asked)
    assert mine.locator(".q-none").text_content() == "Not answered yet"
    assert mine.locator(".q-who").text_content() == "asked by tester"
    assert mine.locator(".q-time").text_content() == "0:07"
    assert svc.posts("/explanations/questions") == [
        {"target_id": TARGET, "row": "p2r1", "t": 7.3, "text": asked}
    ]
    assert box.input_value() == ""
    assert page.locator(".q-title").text_content() == "Questions in this part · 6"
    assert page.errors == []


def refused(page: Page, text: str) -> str:
    """Ask ``text`` at 0:07 and give back what the page says of it."""
    stand_at(page, 7.3)
    page.locator(".q-input").fill(text)
    page.locator(".q-input").press("Enter")
    page.wait_for_function("() => document.querySelector('.q-ask .q-out').textContent.length > 0")
    said: str = page.locator(".q-ask .q-out").text_content()
    return said


@pytest.mark.parametrize(
    ("text", "already", "says"),
    [
        ("short one", 0, "A question is at least 10 characters; this one is 9."),
        ("Why is the swap made at this point?", 10,
         "You can ask 10 questions an hour, and you have. Try again later."),
    ],
)  # fmt: skip
def test_a_refusal_is_said_in_the_service_s_words_and_nothing_is_listed(
    browser: Browser, built: Built, text: str, already: int, says: str
) -> None:
    """The service words its refusals for a reader, and it knows what the page does not: how
    long this question is, and which of its two limits was met."""
    svc = service(built, "in", asked=False)
    svc.asked = already
    page = opened(browser, built.with_service, svc=svc)
    assert refused(page, text) == says
    assert page.locator(".q-entry", has_text=text).count() == 0
    assert page.locator(".q-input").input_value() == text, "the words are kept to mend"
    assert svc.questions == []


@pytest.mark.parametrize(
    ("status", "doc", "says"),
    [
        # a refusal about what the page sent, not what the viewer wrote: the page's own words
        (400, {"error": "question-invalid", "details": {"field": "t"},
               "message": "t is at most 12, the length of the video in seconds."}, MALFORMED),
        (400, {"error": "unknown-field", "message": "unknown field x; this route accepts t"},
         MALFORMED),
        # a refusal with no words of its own
        (404, {"error": "row-unknown"},
         "The video has changed since this page loaded. Reload the page and ask again."),
        (502, {}, "The service answered 502."),
        # anything else, as the service says it
        (500, {"error": "internal", "message": "The service said no in its own words."},
         "The service said no in its own words."),
    ],
)  # fmt: skip
def test_a_refusal_the_viewer_cannot_mend_is_said_in_the_page_s_words(
    browser: Browser, built: Built, status: int, doc: dict[str, Any], says: str
) -> None:
    svc = service(built, "in", asked=False)
    svc.refuse[("POST", "/explanations/questions")] = (status, doc)
    page = opened(browser, built.with_service, svc=svc)
    text = "Why is the swap made at this point?"
    assert refused(page, text) == says
    assert page.locator(".q-entry", has_text=text).count() == 0
    assert page.locator(".q-input").input_value() == text


def test_the_time_sent_is_never_past_the_video_s_length(browser: Browser, built: Built) -> None:
    """A time is sent to a tenth of a second, and rounding up at the very end of a video whose
    length is not a whole tenth would pass its length, which the service refuses."""
    svc = service(built, "in", asked=False)
    svc.seconds = 11.97
    page = opened(browser, built.with_service, svc=svc)
    page.evaluate("() => document.querySelector('section.watch').dataset.seconds = '11.97'")
    stand_at(page, 11.96)
    text = "Is this the last step of the proof?"
    page.locator(".q-input").fill(text)
    page.locator(".q-send").click()
    page.wait_for_function("() => document.querySelector('.q-ask .q-out').textContent.length > 0")
    assert (
        page.locator(".q-ask .q-out").text_content() == "Asked. It is listed as not answered yet."
    )
    assert svc.posts("/explanations/questions") == [
        {"target_id": TARGET, "row": "p2r2", "t": 11.9, "text": text}
    ]


def test_a_question_that_is_gone_says_so_where_it_was_clicked(
    browser: Browser, built: Built
) -> None:
    svc = service(built, "in")
    page = opened(browser, built.with_service, svc=svc)
    stand_at(page, 7.3)
    svc.questions[:] = [q for q in svc.questions if q["id"] not in ("q-1", "q-3")]
    for text, act in ((OTHERS, ".q-same"), (MINE, ".q-hide")):
        entry(page, text).locator(act).click()
        out = entry(page, text).locator(".q-out")
        page.wait_for_function(
            "(text) => [...document.querySelectorAll('.q-entry')]"
            ".some(e => e.textContent.includes(text) && e.querySelector('.q-out').textContent)",
            arg=text,
        )
        assert out.text_content() == "That question is not on this problem."
    assert page.errors == []


def test_same_question_and_hide(browser: Browser, built: Built) -> None:
    svc = service(built, "in")
    page = opened(browser, built.with_service, svc=svc)
    stand_at(page, 7.3)
    other, mine = entry(page, OTHERS), entry(page, MINE)
    assert other.locator(".q-same").text_content() == "Same question"
    assert other.locator(".q-hide").count() == 0, "another's question is not this viewer's to hide"
    assert mine.locator(".q-same").count() == 0 and mine.locator(".q-hide").text_content() == "Hide"
    other.locator(".q-same").click()
    page.wait_for_function("() => document.querySelectorAll('.q-same').length === 1")
    assert other.locator(".q-who").text_content() == "asked by ada · 2 have this question"
    assert svc.posts("/explanations/questions/same") == [{"target_id": TARGET, "id": "q-1"}]
    mine.locator(".q-hide").click()
    page.wait_for_function("() => document.querySelectorAll('.q-entry').length === 4")
    assert page.locator(".q-entry", has_text=MINE).count() == 0
    assert svc.posts("/explanations/questions/hide") == [{"target_id": TARGET, "id": "q-3"}]
    assert {c["web"] for c in svc.seen} == {"1"}, "every call, the reads too, says it is the site's"


def test_a_moderator_may_hide_any_question(browser: Browser, built: Built) -> None:
    page = opened(browser, built.with_service, svc=service(built, "mod"))
    stand_at(page, 7.3)
    assert page.locator(".q-hide").count() == 4, "every viewer's question, answered or not"


def test_a_signed_out_viewer_is_sent_to_the_sign_in(browser: Browser, built: Built) -> None:
    svc = service(built, "out")
    page = opened(browser, built.with_service, svc=svc)
    stand_at(page, 7.3)
    link = page.locator(".q-ask a")
    assert link.text_content() == "Sign in with GitHub to ask a question"
    back_to = quote(f"/problems/{TARGET}/#video", safe="")
    assert link.get_attribute("href") == f"{API}/auth/github/start?return={back_to}"
    assert page.locator(".q-input").count() == 0
    assert page.locator(".q-same").count() == 0 and page.locator(".q-hide").count() == 0
    entry(page, Q_DRAFTER).locator(".q-watch").click()
    row = page.locator(".popin-verdict")
    assert row.locator("button").all_text_contents() == ["Not quite — ask a follow-up"]
    row.locator("button").click()
    assert page.locator(".popin").count() == 0
    focused = page.evaluate("() => document.activeElement.textContent")
    assert focused == "Sign in with GitHub to ask a question"
    assert svc.posts("/explanations/questions/verdict") == []


def test_did_this_answer_it(browser: Browser, built: Built) -> None:
    svc = service(built, "in")
    page = opened(browser, built.with_service, svc=svc)
    stand_at(page, 7.3)
    entry(page, Q_DRAFTER).locator(".q-watch").click()
    row = page.locator(".popin-verdict")
    assert "Did this answer it?" in row.text_content()
    assert row.locator("button").all_text_contents() == ["Yes", "Not quite — ask a follow-up"]
    row.locator(".popin-yes").click()
    page.wait_for_function(
        "() => document.querySelector('.popin-yes').getAttribute('aria-pressed') === 'true'"
    )
    assert svc.posts("/explanations/questions/verdict") == [
        {"target_id": TARGET, "answer": built.drafter, "helped": True}
    ]
    row.locator(".popin-follow").click()
    assert page.locator(".popin").count() == 0
    now = main_video(page)
    assert now["shown"] and now["paused"] and abs(now["t"] - 7.3) <= 0.3
    assert page.evaluate("() => document.activeElement.className") == "q-input"
    assert page.locator(".q-at").text_content() == "at 0:07"
    assert Q_DRAFTER in page.locator(".q-follow").text_content()
    asked = "Then why is the second lemma stated first?"
    page.locator(".q-input").fill(asked)
    page.locator(".q-send").click()
    entry(page, asked).wait_for()
    assert svc.posts("/explanations/questions/verdict")[-1] == {
        "target_id": TARGET, "answer": built.drafter, "helped": False,
    }  # fmt: skip
    assert svc.posts("/explanations/questions") == [
        {"target_id": TARGET, "row": "p2r1", "t": 7.3, "text": asked, "follows": built.drafter}
    ]
    assert not page.locator(".q-follow").is_visible(), "the next question is not a follow-up"
    assert page.errors == []


@pytest.mark.parametrize("mode", ["down", "gone", "absent"])
def test_without_the_service_the_record_s_answers_still_work(
    browser: Browser, built: Built, mode: str
) -> None:
    svc = None if mode == "absent" else service(built, mode)
    url = built.without_service if mode == "absent" else built.with_service
    page = opened(browser, url, svc=svc)
    assert page.locator(".q-ask").text_content() == CANNOT
    assert page.locator(".q-input").count() == 0
    assert page.locator(".q-title").text_content() == "Questions on this video · 3"
    assert page.locator(".q-marks .q-mark").all_text_contents() == ["?1", "?1", "?1"]
    stand_at(page, 7.3)
    entry(page, Q_VIEWERS).locator(".q-watch").click()
    page.wait_for_function("() => document.querySelector('.popin video').currentTime > 0.2")
    assert page.locator(".popin-verdict").count() == 0, "nothing can be recorded, so none is asked"
    page.locator(".popin-back").click()
    assert main_video(page)["shown"]


# -- a phone (R13) ---------------------------------------------------------------------------------


def small(page: Page, selector: str) -> list[str]:
    """Every control in sight under ``selector`` that a thumb could miss."""
    found: list[str] = page.evaluate(
        "(sel) => [...document.querySelectorAll(sel)].flatMap(root =>"
        " [...root.querySelectorAll('button, a, input, summary')])"
        ".filter(e => e.checkVisibility() && e.getBoundingClientRect().height < 43.5)"
        ".map(e => e.className + ' ' + e.textContent.trim().slice(0, 30))",
        selector,
    )
    return found


def test_on_a_phone_two_buttons_open_the_panel_and_the_ask_box(
    browser: Browser, built: Built
) -> None:
    page = opened(browser, built.with_service, 390, service(built, "in"))
    assert page.evaluate(FITS)
    assert not page.locator(".q-marks").is_visible() and not page.locator("#questions").is_visible()
    listed, asks = page.locator(".q-bar-list"), page.locator(".q-bar-ask")
    assert listed.text_content() == "? 6 questions" and asks.text_content() == "Ask at 0:00"
    stand_at(page, 7.3)
    assert listed.text_content() == "? 5 questions here" and asks.text_content() == "Ask at 0:07"
    a, b = listed.bounding_box(), asks.bounding_box()
    player = page.locator(".watch-main > .watch-player").bounding_box()
    assert a["height"] >= 44 and b["height"] >= 44
    assert a["y"] >= player["y"] + player["height"], "under the player"
    assert a["width"] + b["width"] >= player["width"] - 12, "the two fill the width"
    listed.click()
    assert page.locator("#questions").is_visible()
    assert listed.get_attribute("aria-expanded") == "true"
    stuck = page.locator(".view-switch").bounding_box()
    title = page.locator(".q-title").bounding_box()
    assert title["y"] >= stuck["y"] + stuck["height"] - 1, "the panel's head is clear of the bar"
    assert small(page, "#questions") == []
    assert page.evaluate(FITS)
    listed.click()
    assert not page.locator("#questions").is_visible()
    asks.click()
    assert page.locator("#questions").is_visible()
    assert page.evaluate("() => document.activeElement.className") == "q-input"
    entry(page, Q_DRAFTER).locator(".q-watch").click()
    page.wait_for_selector(".popin")
    assert small(page, ".popin") == []
    assert page.evaluate(FITS)
    assert page.errors == []


def test_on_a_wide_window_the_marks_show_and_the_two_buttons_do_not(
    browser: Browser, built: Built
) -> None:
    page = opened(browser, built.with_service, svc=service(built, "in"))
    assert page.evaluate(FITS)
    assert page.locator(".q-marks").is_visible() and page.locator("#questions").is_visible()
    assert not page.locator(".q-bar").is_visible()
    stand_at(page, 7.3)
    entry(page, Q_DRAFTER).locator(".q-watch").click()
    page.wait_for_selector(".popin")
    assert page.evaluate(FITS)


def test_without_script_the_lists_are_read_as_before(browser: Browser, built: Built) -> None:
    page = browser.new_context(java_script_enabled=False).new_page()
    page.goto(built.with_service)
    assert page.locator(".q-static").first.is_visible()
    assert page.locator(".q-item a.q-clip").count() == 3
    assert page.locator(".q-marks").count() == 0 and page.locator(".popin").count() == 0


@pytest.mark.skipif(not os.environ.get("OPN_SHOTS"), reason="set OPN_SHOTS=<dir> to capture")
@pytest.mark.parametrize("width", [1440, 390])
def test_screenshots(browser: Browser, built: Built, width: int) -> None:
    shots = Path(os.environ["OPN_SHOTS"])
    shots.mkdir(parents=True, exist_ok=True)
    page = opened(browser, built.with_service, width, service(built, "in"))
    stand_at(page, 7.3)
    open_panel(page, width)
    # the whole page from its top, so the bar that sticks to the top of the window is drawn where
    # it starts and over nothing
    page.evaluate("() => window.scrollTo(0, 0)")
    page.screenshot(path=str(shots / f"task-5-{width}.png"), full_page=True)
    entry(page, Q_DRAFTER).locator(".q-watch").click()
    page.wait_for_function("() => document.querySelector('.popin video').currentTime > 1.1")
    page.evaluate("() => document.querySelector('.popin video').pause()")
    page.evaluate("() => window.scrollTo(0, 0)")
    page.screenshot(path=str(shots / f"task-5-popin-{width}.png"), full_page=True)
