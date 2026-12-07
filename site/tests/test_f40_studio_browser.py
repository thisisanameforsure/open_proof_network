"""F40-T6 (R11-R17; AC11, AC12): the Steward Studio, driven in a browser.

The page is served with a media store beside it: two two-second test cards for a draft's clip
before and after a request, their manifests and captions, and one manifest whose bytes do not
hash to its name. The network service is a stand-in on Playwright's ``page.route`` that answers
the spec's section 5 and refuses what the service refuses: signed out, a stranger, a steward, a
curator, or not answering. A job finishes when the stand-in is told to, at the next read of the
draft. Synthetic words only.

Run with Playwright (not part of ``make verify``), naming this file:
``uv run --with 'playwright==1.58.0' python -m pytest site/tests/<this file>``
Set ``OPN_SHOTS=<dir>`` to also capture the page with a draft open at 1440 and 390 wide.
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
from urllib.parse import parse_qs, quote, urlparse

import fixture
import pytest
from harness import TARGET
from test_f39_questions_browser import RefusalError, _serve
from test_watch import REPO, proved_tree, put, record, statement_hashes
from test_watch_browser import sha, video_bytes

from opn_gate import answers
from opn_site import model, render

sync_api = pytest.importorskip("playwright.sync_api")
Browser = Any
Page = Any

API = "https://api.example.test"
PAGE = f"/problems/{TARGET}/studio/"
FITS = "() => document.documentElement.scrollWidth <= innerWidth"
VIDEO = "document.querySelector('.studio-clip video')"
MARKUP = "<img src=x onerror=window.xss=1> is this markup or only text?"
OTHERS = "Why swap before regrouping and not after?"
FORCED = "Is the order of the two lemmas forced?"
ORIGIN = "Where does the problem come from in the first place?"
COVERED = "What is being swapped at this point?"
WAITING = "Could one lemma do the work of both?"
AS_ANSWERED = "Why is the swap made before the regrouping?"
TEXT = "Swapping first puts the halves where the regrouping lemma expects them."
OVERRUN = "Row r2 runs 1.4 s longer than its narration."
DECLINED = "The line already says this, in the same words."
FAILED = "The voice could not be made. Nothing was charged."
WORKING = "Working on it. This takes a few minutes."
STEWARDS_ONLY = "This page is for the stewards of this problem and for curators."
SIGN_IN_AGAIN = "Your sign-in has ended. Sign in again, then send it once more."
TOO_MANY = "This problem has had its 10 drafts for today. Try again tomorrow."
NOT_READY = "This draft cannot be published yet: its clip is still being made."
PR_URL = "https://github.com/example/graph/pull/77"
FILED = "Filed as pull request #77. It shows on the video once it merges."
NOT_MADE = "The change was not made. The voice could not be made."
BUSY = "A change to this draft is being made now. Wait for it to finish, then try again."

#: What each write reads; the service refuses any other top-level key first.
ACCEPTED = {
    "/studio/drafts": ("target_id", "question", "write"),
    "/studio/drafts/words": ("target_id", "id", "question", "text"),
    "/studio/drafts/revise": ("target_id", "id", "ask", "rows"),
    "/studio/drafts/keep": ("target_id", "id", "warning", "why"),
    "/studio/drafts/restore": ("target_id", "id", "version"),
    "/studio/drafts/discard": ("target_id", "id"),
    "/studio/drafts/publish": ("target_id", "id", "also"),
    "/explanations/questions/answered": ("target_id", "ids", "answer"),
    "/explanations/questions/hide": ("target_id", "id"),
}


def manifest(second_row: float) -> dict[str, Any]:
    return {
        "schema": "studio-answer-manifest/v1",
        "seconds": 2.0,
        "parts": [
            {"id": "a", "start": 0, "end": 2.0,
             "rows": [{"id": "r1", "start": 0.0, "end": second_row},
                      {"id": "r2", "start": second_row, "end": 2.0}]}
        ],
    }  # fmt: skip


@dataclass
class Built:
    """The served page, the explanation's hash, and the media of the two clips and the bad one."""

    url: str
    head: str
    first: dict[str, Any]
    second: dict[str, Any]
    bad: dict[str, Any]


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Built]:
    if shutil.which("ffmpeg") is None:
        pytest.skip("a draft's clip is played to its end, which needs ffmpeg")
    tmp = tmp_path_factory.mktemp("f40-studio-browser")
    root = proved_tree(tmp / "g")
    head = put(root, record(statement_hashes(root)))
    out = tmp / "site"
    site = model.load_site(root, fixture.COMMIT)
    render.write(render.render_site(site, repo_url=REPO, api_url=API), out)
    media = out / "media"
    media.mkdir()
    captions = b"WEBVTT\n\n00:00.000 --> 00:02.000\nSwapping first.\n"
    found = []
    for source, second_row in (("testsrc", 1.0), ("testsrc2", 1.2)):
        clip = video_bytes(tmp, seconds=2, source=source)
        listing = json.dumps(manifest(second_row)).encode("utf-8")
        for data, ext in ((clip, "mp4"), (listing, "json"), (captions, "vtt")):
            (media / f"{sha(data)}.{ext}").write_bytes(data)
        found.append({"video": sha(clip), "manifest": sha(listing), "captions": sha(captions),
                      "seconds": 2.0})  # fmt: skip
    named = json.dumps(manifest(0.5)).encode("utf-8")
    (media / f"{sha(named)}.json").write_bytes(named.replace(b"0.5", b"0.9"))
    bad = {**found[0], "manifest": sha(named)}
    gen = _serve(out)
    yield Built(next(gen) + PAGE, head, found[0], found[1], bad)
    next(gen, None)


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with sync_api.sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


def question(qid: str, text: str, by: str, *, row: str, t: float, head: str, **more: Any) -> Any:
    return {
        "id": qid, "explanation": head, "part": row.split("r", maxsplit=1)[0], "row": row, "t": t,
        "text": text, "by": by, "asked_at": "2026-12-04T10:00:00Z", "same": 1, "i_same": False,
        "mine": False, "answer": None, "follows": None, "draft": None, "draft_state": None,
        **more,
    }  # fmt: skip


def the_answer() -> dict[str, Any]:
    return {
        "at": {"part": "p2", "row": "p2r1"},
        "question": AS_ANSWERED,
        "text": TEXT,
        "statements": ["and-swap-reassoc"],
        "rows": [
            {"id": "r1", "narration": "Suppose the regrouping came first.",
             "screen": "The two lemmas, side by side", "context": False, "speaks_formula": False},
            {"id": "r2", "narration": "Then the halves would be in the wrong places.",
             "screen": "The halves, swapped", "context": False, "speaks_formula": False},
        ],
    }  # fmt: skip


def version(n: int, by: str, kind: str, what: str, ask: str | None = None) -> dict[str, Any]:
    return {"n": n, "by": by, "at": f"2026-12-04T10:0{n}:00Z", "kind": kind, "ask": ask,
            "what": what, "rendered": True}  # fmt: skip


def draft(did: str, qid: str, head: str, state: str, **more: Any) -> dict[str, Any]:
    return {
        "id": did, "target_id": TARGET, "question": qid, "state": state, "reason": None,
        "same_as": None, "version": 1,
        "versions": [version(1, "drafter", "draft", "The first draft.")],
        "answer": None, "at_explanation": head, "media": None, "warnings": [], "pending": None,
        "published": None, **more,
    }  # fmt: skip


@dataclass
class Service:
    """The network service, as far as the Studio calls it (the spec's section 5). Signed in, the
    viewer is ``tester``. ``job_done`` says whether a pending job finishes at the next read of
    its draft; a finished request carries ``built.second``'s clip and ``what``."""

    built: Built
    mode: str = "steward"  # out | stranger | steward | curator | down | gone
    questions: list[dict[str, Any]] = field(default_factory=list)
    drafts: dict[str, dict[str, Any]] = field(default_factory=dict)
    merged: list[dict[str, Any]] = field(default_factory=list)
    kept: dict[str, dict[int, Any]] = field(default_factory=dict)
    hidden: set[str] = field(default_factory=set)
    job_done: bool = False
    what: str = "Row r2 now waits a second before it speaks."
    #: why the next requested change fails, when it does (the service's words after its own
    #: "The change was not made.")
    fails: str | None = None
    #: drafts whose reads are answered only at ``release``, so a test can act while one is out
    hold: set[str] = field(default_factory=set)
    held: list[Any] = field(default_factory=list)
    staged: dict[str, Any] = field(default_factory=dict)
    refuse: dict[tuple[str, str], tuple[int, dict[str, Any]]] = field(default_factory=dict)
    calls: list[tuple[str, str, Any]] = field(default_factory=list)
    seen: list[dict[str, str]] = field(default_factory=list)

    @property
    def signed_in(self) -> bool:
        return self.mode in ("stranger", "steward", "curator")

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
        if self.mode == "gone":
            route.abort()
            return
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        body = req.post_data_json if req.method == "POST" else query
        self.calls.append((req.method, url.path, body))
        self.seen.append({"path": url.path, "web": req.headers.get("x-opn-web", "")})
        try:
            status, data = self.answer(req.method, url.path, body)
        except RefusalError as no:
            status, data = no.status, no.doc
        headers = {**cors, "content-type": "application/json", "cache-control": "no-store"}
        if url.path == "/studio/draft" and query.get("id") in self.hold:
            self.held.append((route, status, headers, json.dumps(data)))
            return
        route.fulfill(status=status, headers=headers, body=json.dumps(data))

    def release(self) -> None:
        held, self.held, self.hold = self.held, [], set()
        for route, status, headers, body in held:
            route.fulfill(status=status, headers=headers, body=body)

    def answer(self, method: str, path: str, body: Any) -> tuple[int, dict[str, Any]]:
        if self.mode == "down":
            raise RefusalError(503, "unavailable", "The service is restarting.")
        if path == "/session":
            me = (
                {"login": "tester", "stewards": [TARGET] if self.mode == "steward" else [],
                 "curator": self.mode == "curator"}
                if self.signed_in
                else {}
            )  # fmt: skip
            return 200, {"signed_in": self.signed_in, **me}
        if (method, path) in self.refuse:
            return self.refuse[(method, path)]
        if method == "POST":
            if path not in ACCEPTED:
                raise RefusalError(404, "not-found", "No such route.")
            unknown = sorted(k for k in body if k not in ACCEPTED[path])
            if unknown:
                raise RefusalError(400, "unknown-field", f"unknown field {', '.join(unknown)}")
        if not self.signed_in:
            raise RefusalError(401, "not-signed-in", "Sign in with GitHub on the site first.")
        if self.mode == "stranger":
            raise RefusalError(
                403, "not-a-steward",
                "Only a steward of this problem or a curator can open its Studio.",
            )  # fmt: skip
        if method == "GET" and path == "/studio":
            return 200, self.listing()
        if method == "GET" and path == "/studio/draft":
            return 200, {"draft": self.read(body.get("id"))}
        if method != "POST":
            raise RefusalError(404, "not-found", "No such route.")
        return self.write(path, body)

    def listing(self) -> dict[str, Any]:
        shown = []
        for q in self.questions:
            if q["id"] in self.hidden:
                continue
            live = next(
                (d for d in self.drafts.values()
                 if d["question"] == q["id"] and d["state"] != "discarded"),
                None,
            )  # fmt: skip
            shown.append({**q, "draft": live["id"] if live else None,
                          "draft_state": live["state"] if live else None})  # fmt: skip
        return {
            "target_id": TARGET, "explanation": self.built.head,
            "spend": {"month": 1.84, "ceiling": 100.0}, "drafts_today": 2, "drafts_per_day": 10,
            "questions": shown, "answers": self.merged,
        }  # fmt: skip

    def found(self, did: Any) -> dict[str, Any]:
        if did not in self.drafts:
            raise RefusalError(404, "draft-unknown", "That draft is not on this problem.")
        return self.drafts[did]

    def read(self, did: Any) -> dict[str, Any]:
        """A read advances a pending job, when the stand-in was told the job is done."""
        d = self.found(did)
        job = d["pending"]
        if job is not None and self.job_done:
            d["pending"] = None
            if job["kind"] == "draft":
                d.update(state="ready", answer=the_answer(), media=self.built.first, version=1,
                         versions=[version(1, "drafter", "draft", "The first draft.")])  # fmt: skip
            elif self.fails is not None:
                # the draft stays ready at the version it had, and says why
                d["reason"] = f"The change was not made. {self.fails}"
                self.staged.pop(did, None)
            else:
                d["reason"] = None
                self.grow(d, "revise", self.what, ask=job["ask"])  # the old version is kept first
                for row in self.staged.pop(did, []):
                    target = next(r for r in d["answer"]["rows"] if r["id"] == row["id"])
                    target.update({k: v for k, v in row.items() if k != "id"})
                d["media"] = self.built.second
        return copy.deepcopy(d)

    def grow(self, d: dict[str, Any], kind: str, what: str, ask: str | None = None) -> None:
        self.kept.setdefault(d["id"], {})[d["version"]] = copy.deepcopy(
            (d["answer"], d["media"], d["warnings"])
        )
        d["version"] += 1
        d["versions"].append(version(d["version"], "tester", kind, what, ask))

    def write(self, path: str, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:  # noqa: PLR0912, PLR0915 — one branch per route
        if path == "/explanations/questions/hide":
            self.hidden.add(body["id"])
            return 200, {"hidden": True}
        if path == "/explanations/questions/answered":
            if body.get("answer") not in {a["hash"] for a in self.merged}:
                raise RefusalError(404, "answer-unknown", "That is not an answer on the record.")
            for q in self.questions:
                if q["id"] in body["ids"]:
                    q["answer"] = body["answer"]
            return 200, {"answered": len(body["ids"])}
        if path == "/studio/drafts":
            asked = str(body.get("question"))
            if not any(x["id"] == asked for x in self.questions):
                raise RefusalError(404, "question-unknown", "That question is not here.")
            for d in list(self.drafts.values()):
                if d["question"] == asked and d["state"] in ("declined", "failed"):
                    del self.drafts[d["id"]]
                elif d["question"] == asked and d["state"] != "discarded":
                    raise RefusalError(409, "draft-exists", "This question has a draft already.")
            did = f"d-new-{len(self.drafts) + 1}"
            self.drafts[did] = draft(
                did, asked, self.built.head, "queued", versions=[], version=0,
                pending={"kind": "write" if "write" in body else "draft",
                         "since": "2026-12-04T11:00:00Z", "ask": None, "run": None},
            )  # fmt: skip
            return 202, {"draft": copy.deepcopy(self.drafts[did])}
        d = self.found(body.get("id"))
        if path == "/studio/drafts/words":
            for key in ("question", "text"):
                if key in body:
                    if not isinstance(body[key], str) or not body[key].strip():
                        raise RefusalError(400, "draft-invalid", f"{key} cannot be empty.")
                    d["answer"][key] = body[key]
            self.grow(d, "words", "The words were edited.")
        elif path == "/studio/drafts/revise":
            if d["pending"] is not None:
                raise RefusalError(409, "draft-busy", "A job is already running on this draft.")
            if not body.get("ask") and not body.get("rows"):
                raise RefusalError(400, "draft-invalid", "Give a request in words, or rows.")
            if len(body.get("ask") or "") > 500:
                raise RefusalError(400, "draft-invalid", "A request is at most 500 characters.")
            self.staged[d["id"]] = body.get("rows") or []
            d["pending"] = {"kind": "revise", "since": "2026-12-04T11:00:00Z",
                            "ask": body.get("ask"), "run": None}  # fmt: skip
            return 202, {"draft": copy.deepcopy(d)}
        elif path == "/studio/drafts/keep":
            if not isinstance(body.get("why"), str) or not body["why"].strip():
                raise RefusalError(400, "draft-invalid", "Say why the warning is kept.")
            d["warnings"][body["warning"]]["kept"] = body["why"]
        elif path == "/studio/drafts/restore":
            then = self.kept.get(d["id"], {}).get(int(body.get("version") or 0))
            if then is None:
                raise RefusalError(404, "version-unknown", "This draft has no such version.")
            now = body["version"]
            self.grow(d, "restore", f"Version {now}, restored.")
            d["answer"], d["media"], d["warnings"] = copy.deepcopy(then)
        elif path == "/studio/drafts/discard":
            d["state"] = "discarded"
        else:
            unkept = [w for w in d["warnings"] if w["kept"] is None]
            if d["state"] != "ready" or d["pending"] is not None or d["media"] is None or unkept:
                raise RefusalError(409, "draft-not-ready", NOT_READY)
            d["state"] = "published"
            d["published"] = {"hash": "f" * 64, "pr_number": 77, "pr_url": PR_URL, "by": "tester",
                              "at": "2026-12-04T12:00:00Z"}  # fmt: skip
            return 201, {"draft": copy.deepcopy(d), "pr_number": 77, "pr_url": PR_URL,
                         "hash": "f" * 64}  # fmt: skip
        return 200, {"draft": copy.deepcopy(d)}


def service(built: Built, mode: str = "steward", **more: Any) -> Service:
    """Seven questions: one with a draft to read, one in markup's clothes with none, one whose
    draft was declined, one whose draft failed, one a merged answer answers, one being drafted,
    and one more waiting with no draft."""
    head = built.head
    questions = [
        question("q-4", ORIGIN, "dee", row="p1r1", t=1.0, head=head),
        question("q-6", "Who first asked this?", "eve", row="p1r1", t=2.5, head=head),
        question("q-1", OTHERS, "ada", row="p2r1", t=6.0, head=head, same=3),
        question("q-2", MARKUP, "bob", row="p2r1", t=6.2, head=head),
        question("q-5", COVERED, "cy", row="p2r1", t=5.5, head=head, answer="c" * 64),
        question("q-3", FORCED, "fay", row="p2r2", t=9.0, head=head),
        question("q-7", WAITING, "gus", row="p2r2", t=10.0, head=head),
    ]  # fmt: skip
    warning = {"row": "r2", "kind": "overrun", "text": OVERRUN, "kept": None}
    drafts = {
        "d-1": draft("d-1", "q-1", head, "ready", answer=the_answer(), media=built.first,
                     warnings=[warning]),
        "d-3": draft("d-3", "q-3", head, "declined", reason=DECLINED, versions=[], version=0),
        "d-4": draft("d-4", "q-4", head, "failed", reason=FAILED, versions=[], version=0),
        "d-6": draft("d-6", "q-6", head, "drafting", versions=[], version=0,
                     pending={"kind": "draft", "since": "2026-12-04T10:30:00Z", "ask": None,
                              "run": None}),
    }  # fmt: skip
    merged = [
        {"hash": "c" * 64, "part": "p2", "row": "p2r1", "question": COVERED,
         "asked_by": "viewers", "author": "opn-studio", "signed_by": ["alice-steward"]},
        {"hash": "e" * 64, "part": "p2", "row": "p2r2", "question": "Why two lemmas?",
         "asked_by": "drafter", "author": "opn-studio", "signed_by": []},
    ]  # fmt: skip
    return Service(built, mode, questions, drafts, merged, **more)


def opened(
    browser: Browser, built: Built, svc: Service, width: int = 1440, *, clock: bool = False,
    script: str | None = None,
) -> Page:  # fmt: skip
    """The Studio, once its script has had its chance to draw. The wait is allowed to run out,
    so that without the script each test fails on what it asserts and not here. ``script`` runs
    in the page before any of the page's own."""
    page = browser.new_page(viewport={"width": width, "height": 900})
    page.set_default_timeout(6000)
    page.errors = []
    page.on("pageerror", lambda e: page.errors.append(str(e)))
    page.route(API + "/**", svc.handle)
    if clock:
        page.clock.install()
    if script:
        page.add_init_script(script)
    page.goto(built.url)
    with contextlib.suppress(sync_api.TimeoutError):
        page.wait_for_selector("[data-studio].studio-ready", timeout=2500)
    return page


def entry(page: Page, qid: str) -> Any:
    return page.locator(f'.studio-questions > li[data-question="{qid}"]')


def open_draft(page: Page, qid: str = "q-1") -> None:
    entry(page, qid).locator(".studio-open").click()
    page.wait_for_selector(".studio-draft .studio-row")
    page.wait_for_selector(".studio-clip video, .studio-unavailable:not([hidden])")


def play(page: Page, *, start: float = 0.0) -> None:
    """Play the clip in view from ``start`` to its end."""
    page.evaluate(
        "(start) => new Promise(done => {"
        f" const v = {VIDEO}; v.muted = true;"
        " v.addEventListener('ended', () => setTimeout(done, 50), {once: true});"
        " const go = () => { v.currentTime = start; v.play(); };"
        " if (v.readyState >= 1) { go(); } else { v.addEventListener('loadedmetadata', go,"
        " {once: true}); } })",
        start,
    )


def todo(page: Page) -> list[str]:
    found: list[str] = page.locator(".studio-todo li").all_text_contents()
    return found


def publish(page: Page) -> Any:
    return page.locator(".studio-publish")


def draft_reads(svc: Service, did: str = "d-1") -> int:
    """How often one draft was read: the one in view unless another is named."""
    return sum(1 for q in svc.gets("/studio/draft") if q.get("id") == did)


def wait_reads(page: Page, svc: Service, n: int, did: str = "d-1") -> None:
    """Until the draft has been read ``n`` times; the stand-in answers while the page waits."""
    for _ in range(80):
        if draft_reads(svc, did) >= n:
            return
        page.wait_for_timeout(50)
    raise AssertionError(f"{did} was read {draft_reads(svc, did)} times, not {n}")


# -- who may see a draft (R11, R17; AC11) ----------------------------------------------------------


def test_signed_out_the_page_offers_sign_in_and_asks_the_studio_nothing(
    browser: Browser, built: Built
) -> None:
    svc = service(built, "out")
    page = opened(browser, built, svc)
    gate = page.locator(".studio-gate")
    assert gate.is_visible() and "Sign in with GitHub to open the Studio" in gate.inner_text()
    href = gate.locator("a").get_attribute("href")
    assert href == f"{API}/auth/github/start?return={quote(PAGE, safe='')}"
    assert not page.locator(".studio-grid").is_visible()
    assert not page.locator(".studio-sign").is_visible()
    assert [p for _, p, _ in svc.calls] == ["/session"], "nothing is asked of the Studio"
    assert page.locator(".studio-draft *").count() == 0
    assert page.errors == []


def test_a_stranger_is_told_who_the_page_is_for_and_sees_no_draft(
    browser: Browser, built: Built
) -> None:
    svc = service(built, "stranger")
    page = opened(browser, built, svc)
    gate = page.locator(".studio-gate")
    assert gate.is_visible() and gate.inner_text().startswith(STEWARDS_ONLY)
    assert "tester" in gate.inner_text(), "it names who is signed in"
    assert not page.locator(".studio-grid").is_visible()
    assert page.locator(".studio-draft *").count() == 0
    assert page.locator(".studio-questions li").count() == 0
    assert svc.gets("/studio/draft") == [] and len(svc.gets("/studio")) == 1
    assert "/media/" not in page.content()
    assert page.errors == []


@pytest.mark.parametrize("mode", ["down", "gone"])
def test_with_the_service_not_answering_the_shell_says_so(
    browser: Browser, built: Built, mode: str
) -> None:
    page = opened(browser, built, service(built, mode))
    gate = page.locator(".studio-gate")
    assert gate.is_visible()
    assert gate.inner_text() == (
        "The network's service did not answer, so the Studio cannot open. Reload the page to "
        "try again."
    )
    assert not page.locator(".studio-grid").is_visible()


def test_every_call_carries_the_web_header_and_names_the_target(
    browser: Browser, built: Built
) -> None:
    svc = service(built)
    page = opened(browser, built, svc)
    open_draft(page)
    assert {s["web"] for s in svc.seen} == {"1"}
    assert svc.gets("/studio") == [{"target_id": TARGET}]
    # the draft that was opened, and the one still being made, which the page reads on its own
    assert sorted(svc.gets("/studio/draft"), key=lambda q: q["id"]) == [
        {"target_id": TARGET, "id": "d-1"},
        {"target_id": TARGET, "id": "d-6"},
    ]


# -- the questions, by part and in the list (R12) --------------------------------------------------


def test_a_steward_sees_the_questions_by_part_each_with_its_state(
    browser: Browser, built: Built
) -> None:
    page = opened(browser, built, service(built))
    assert (
        page.locator(".studio-grid").is_visible() and not page.locator(".studio-gate").is_visible()
    )
    by_part = page.evaluate(
        "() => [...document.querySelectorAll('.studio-parts > li[data-part]')].map(li =>"
        " [li.dataset.part, [...li.querySelectorAll('.studio-part-qs > li')].map(q =>"
        " [q.dataset.question, q.querySelector('.studio-qstate').textContent])])"
    )
    assert by_part == [
        ["p1", [["q-4", "Failed"], ["q-6", "Being drafted"]]],
        ["p2", [["q-1", "Draft to read"], ["q-2", "No draft"], ["q-5", "Answered"],
                ["q-3", "Declined"], ["q-7", "No draft"]]],
    ]  # fmt: skip
    assert page.locator(".studio-empty").is_visible()
    assert page.errors == []


def test_a_curator_sees_the_same(browser: Browser, built: Built) -> None:
    page = opened(browser, built, service(built, "curator"))
    assert page.locator(".studio-grid").is_visible()
    assert page.locator(".studio-questions > li").count() == 7


def test_the_list_gives_each_question_its_time_asker_count_and_controls(
    browser: Browser, built: Built
) -> None:
    page = opened(browser, built, service(built))
    assert (
        page.locator('.panel-tabs [data-tab="questions"]').get_attribute("aria-selected") == "true"
    )
    assert page.locator('.panel-tabs [data-tab="questions"]').inner_text() == "Viewer questions · 7"
    first = entry(page, "q-1")
    assert first.locator(".q-question").inner_text() == OTHERS
    assert first.locator(".q-who").inner_text() == "0:06 · asked by ada · 3 have this question"
    assert first.locator(".studio-qstate").inner_text() == "Draft to read"
    assert first.locator(".studio-open").inner_text() == "Open the draft"
    assert first.locator(".studio-start").count() == 0
    none = entry(page, "q-2")
    assert none.locator(".q-who").inner_text() == "0:06 · asked by bob"
    assert none.locator(".studio-start").inner_text() == "Start a draft"
    assert none.locator(".studio-covered").inner_text() == "A merged answer already answers this"
    assert none.locator(".studio-hide").inner_text() == "Hide"
    answered = entry(page, "q-5")
    assert answered.locator(".studio-start").count() == 0
    assert answered.locator(".studio-covered").count() == 0
    assert page.locator(".studio-quota").inner_text() == (
        "Drafts started today: 2 of 10 · Drafting this month: about $1.84 of $100.00"
    )


def test_a_question_in_markup_s_clothes_is_shown_as_text(browser: Browser, built: Built) -> None:
    page = opened(browser, built, service(built))
    assert entry(page, "q-2").locator(".q-question").inner_text() == MARKUP
    assert page.locator(".studio img").count() == 0
    assert page.evaluate("() => window.xss") is None


def test_starting_a_draft_asks_the_service_and_shows_it_being_drafted(
    browser: Browser, built: Built
) -> None:
    svc = service(built)
    page = opened(browser, built, svc)
    entry(page, "q-2").locator(".studio-start").click()
    page.wait_for_selector(".studio-draft .studio-state")
    assert svc.posts("/studio/drafts") == [{"target_id": TARGET, "question": "q-2"}]
    assert "Being drafted" in page.locator(".studio-state").inner_text()
    assert page.locator(".studio-working").is_visible()
    assert page.locator(".studio-working").inner_text() == WORKING
    assert page.locator(".studio-asked").inner_text() == MARKUP
    assert page.locator(".studio-clip video").count() == 0
    assert not page.locator(".studio-sign").is_visible()
    assert entry(page, "q-2").locator(".studio-qstate").text_content() == "Being drafted"


def test_a_refused_start_is_said_in_the_service_s_words(browser: Browser, built: Built) -> None:
    svc = service(built)
    svc.refuse[("POST", "/studio/drafts")] = (
        429, {"error": "drafts-capped", "message": TOO_MANY},
    )  # fmt: skip
    page = opened(browser, built, svc)
    entry(page, "q-2").locator(".studio-start").click()
    out = entry(page, "q-2").locator(".q-out")
    out.wait_for(state="visible")
    assert out.inner_text() == TOO_MANY
    assert page.locator(".studio-empty").is_visible()


def test_saying_a_merged_answer_answers_a_question(browser: Browser, built: Built) -> None:
    svc = service(built)
    page = opened(browser, built, svc)
    q = entry(page, "q-7")
    assert not q.locator(".studio-answer-choice").is_visible()
    q.locator(".studio-covered").click()
    choice = q.locator(".studio-answer-choice")
    assert choice.is_visible()
    assert choice.locator("option").all_text_contents() == [
        f"{COVERED} (signed by alice-steward)",
        "Why two lemmas? (not signed)",
    ]
    choice.select_option("e" * 64)
    q.locator(".studio-covered-yes").click()
    page.wait_for_function(
        '() => document.querySelector(\'.studio-questions > li[data-question="q-7"]'
        " .studio-qstate').textContent === 'Answered'"
    )
    assert svc.posts("/explanations/questions/answered") == [
        {"target_id": TARGET, "ids": ["q-7"], "answer": "e" * 64}
    ]
    assert len(svc.gets("/studio")) == 2, "the list is read again"


def test_hiding_a_question_takes_it_off_both_lists(browser: Browser, built: Built) -> None:
    svc = service(built)
    page = opened(browser, built, svc)
    entry(page, "q-2").locator(".studio-hide").click()
    entry(page, "q-2").wait_for(state="detached")
    assert svc.posts("/explanations/questions/hide") == [{"target_id": TARGET, "id": "q-2"}]
    assert page.locator('.studio-part-qs > li[data-question="q-2"]').count() == 0
    assert page.locator('.panel-tabs [data-tab="questions"]').inner_text() == "Viewer questions · 6"


# -- the draft in view (R13) -----------------------------------------------------------------------


def test_opening_a_draft_shows_the_question_the_line_the_clip_the_rows_and_the_answer(
    browser: Browser, built: Built
) -> None:
    page = opened(browser, built, service(built))
    open_draft(page)
    assert not page.locator(".studio-empty").is_visible()
    assert page.locator(".studio-state").inner_text() == "Draft to read · version 1"
    assert page.locator(".studio-asked").inner_text() == OTHERS
    assert page.locator(".studio-question").input_value() == AS_ANSWERED
    pinned = page.locator(".studio-pinned").inner_text()
    assert "The two lemmas" in pinned and "Swap the halves, then regroup." in pinned
    assert "0:06" in pinned
    video = page.locator(".studio-clip video")
    assert video.get_attribute("src") == f"/media/{built.first['video']}.mp4"
    track = page.locator(".studio-clip track")
    assert track.get_attribute("src") == f"/media/{built.first['captions']}.vtt"
    assert track.get_attribute("kind") == "captions"
    rows = page.locator(".studio-rows .studio-row")
    assert rows.count() == 2
    assert page.locator(".studio-time").all_text_contents() == ["0:00", "0:01"]
    assert rows.nth(1).locator(".studio-narration").input_value() == (
        "Then the halves would be in the wrong places."
    )
    assert rows.nth(1).locator(".studio-screen").input_value() == "The halves, swapped"
    assert page.locator(".studio-text").input_value() == TEXT
    warning = page.locator(".studio-warning")
    assert warning.count() == 1 and OVERRUN in warning.inner_text()
    assert (
        page.locator('.panel-tabs [data-tab="assistant"]').get_attribute("aria-selected") == "true"
    )
    assert page.locator('[data-panel="assistant"]').is_visible()
    assert page.locator(".studio-sign").is_visible()
    assert page.errors == []


def test_the_left_column_opens_a_draft_too(browser: Browser, built: Built) -> None:
    svc = service(built)
    page = opened(browser, built, svc)
    page.locator('.studio-part-qs > li[data-question="q-1"] .studio-pick').click()
    page.wait_for_selector(".studio-draft .studio-row")
    assert draft_reads(svc) == 1
    assert page.locator('.studio-part-qs > li[data-question="q-1"]').get_attribute("aria-current")


def test_a_clip_whose_manifest_is_not_the_one_named_is_not_played(
    browser: Browser, built: Built
) -> None:
    svc = service(built)
    svc.drafts["d-1"]["media"] = built.bad
    svc.drafts["d-1"]["warnings"] = []
    page = opened(browser, built, svc)
    open_draft(page)
    assert page.locator(".studio-clip video").count() == 0
    assert page.locator(".studio-unavailable").inner_text() == "The clip is unavailable."
    assert page.locator(".studio-time").all_text_contents() == ["", ""], "no time is trusted"
    assert publish(page).is_disabled()
    assert todo(page) == ["The clip could not be checked, so it cannot be played here."]


@pytest.mark.parametrize("case", [
    ("d-3", "q-3", "Declined", DECLINED), ("d-4", "q-4", "Failed", FAILED),
])  # fmt: skip
def test_a_declined_or_failed_draft_gives_its_reason_and_starts_again(
    browser: Browser, built: Built, case: tuple[str, str, str, str]
) -> None:
    did, qid, label, reason = case
    svc = service(built)
    page = opened(browser, built, svc)
    entry(page, qid).locator(".studio-open").click()
    page.wait_for_selector(".studio-stopped")
    assert page.locator(".studio-state").inner_text() == label
    assert page.locator(".studio-reason").inner_text() == reason
    assert page.locator(".studio-rows").count() == 0
    assert not page.locator(".studio-sign").is_visible()
    page.locator(".studio-again").click()
    page.wait_for_function(
        "() => document.querySelector('.studio-state').textContent.startsWith('Being drafted')"
    )
    assert svc.posts("/studio/drafts") == [{"target_id": TARGET, "question": qid}]
    assert did not in svc.drafts


def written(n: int) -> str:
    """``n`` words of a steward's own answer."""
    return " ".join(["swapping"] * (n - 1)) + " regroups."


@pytest.mark.parametrize("case", [
    ("d-3", "q-3", "Declined", DECLINED), ("d-4", "q-4", "Failed", FAILED),
])  # fmt: skip
def test_a_steward_writes_the_answer_the_drafter_did_not_give(
    browser: Browser, built: Built, case: tuple[str, str, str, str]
) -> None:
    """AC17 (R23): under a stopped draft, one box for the answer as it is to be spoken; the
    words go to the service as they were typed, and the page shows them being drafted."""
    did, qid, _, _ = case
    svc = service(built)
    page = opened(browser, built, svc)
    entry(page, qid).locator(".studio-open").click()
    page.wait_for_selector(".studio-stopped")
    box = page.locator(".studio-stopped .studio-write-text")
    assert box.count() == 1
    assert page.locator(f'label[for="{box.get_attribute("id")}"]').count() == 1, "it is labelled"
    text = written(40)
    box.fill(text)
    assert page.locator(".studio-write-count").inner_text() == "40 words."
    page.locator(".studio-write-send").click()
    page.wait_for_function(
        "() => document.querySelector('.studio-state').textContent.startsWith('Being drafted')"
    )
    assert svc.posts("/studio/drafts") == [{"target_id": TARGET, "question": qid, "write": text}]
    assert did not in svc.drafts
    assert page.errors == []


@pytest.mark.parametrize(("n", "says"), [
    (0, "Write the answer as it is to be spoken: 12 to 240 words."),
    (11, "11 words. An answer is at least 12."),
    (241, "241 words. An answer is at most 240."),
])  # fmt: skip
def test_too_few_or_too_many_words_are_said_before_sending(
    browser: Browser, built: Built, n: int, says: str
) -> None:
    """AC17: the count says what is wrong, and nothing can be sent until it is right."""
    svc = service(built)
    page = opened(browser, built, svc)
    entry(page, "q-3").locator(".studio-open").click()
    page.wait_for_selector(".studio-stopped")
    page.locator(".studio-write-text").fill(written(n) if n else "")
    assert page.locator(".studio-write-count").inner_text() == says
    assert page.locator(".studio-write-send").is_disabled()
    page.locator(".studio-write-text").fill(written(12))
    assert page.locator(".studio-write-send").is_enabled()
    assert svc.posts("/studio/drafts") == []


def test_the_box_says_to_write_maths_in_words(browser: Browser, built: Built) -> None:
    """ST-Q27, the owner's ruling of 2026-12-07: the voice reads the words as typed, so the
    steward is told to write a formula as it is said, and the note is the box's description."""
    page = opened(browser, built, service(built))
    entry(page, "q-3").locator(".studio-open").click()
    page.wait_for_selector(".studio-stopped")
    note = page.locator(".studio-write-note")
    assert note.inner_text() == (
        "The voice reads exactly what you type, so write maths in words, as you would say it:"
        " \u201cx is at most y\u201d, not TeX."
    )
    described = page.locator(".studio-write-text").get_attribute("aria-describedby") or ""
    assert note.get_attribute("id") in described.split()


def test_a_draft_in_hand_offers_no_writing(browser: Browser, built: Built) -> None:
    """The box is for a question the drafter did not answer; a ready draft is edited as it is."""
    svc = service(built)
    page = opened(browser, built, svc)
    open_draft(page)
    assert page.locator(".studio-write-text").count() == 0


def test_on_a_phone_the_writing_controls_are_a_thumb_s_size(browser: Browser, built: Built) -> None:
    svc = service(built)
    page = opened(browser, built, svc, 390)
    entry(page, "q-3").locator(".studio-open").click()
    page.wait_for_selector(".studio-stopped")
    page.locator(".studio-write-text").fill(written(20))
    for sel in (".studio-write-text", ".studio-write-send"):
        b = page.locator(sel).bounding_box()
        assert b is not None and b["height"] >= 44, sel
    assert page.evaluate("() => document.documentElement.scrollWidth <= innerWidth")
    assert page.locator(".studio-stopped form, .studio-stopped [style]").count() == 0


def test_the_words_are_saved_without_a_job_and_only_what_changed_is_sent(
    browser: Browser, built: Built
) -> None:
    svc = service(built)
    page = opened(browser, built, svc)
    open_draft(page)
    save = page.locator(".studio-save")
    assert save.is_disabled()
    page.locator(".studio-text").fill("Swapping first is what the regrouping lemma needs.")
    assert save.is_enabled()
    save.click()
    page.wait_for_function(
        "() => document.querySelector('.studio-state').textContent.endsWith('version 2')"
    )
    assert svc.posts("/studio/drafts/words") == [
        {"target_id": TARGET, "id": "d-1",
         "text": "Swapping first is what the regrouping lemma needs."}
    ]  # fmt: skip
    assert svc.posts("/studio/drafts/revise") == []
    assert page.locator(".studio-text").input_value().startswith("Swapping first is what")


def test_a_warning_is_kept_only_with_a_reason(browser: Browser, built: Built) -> None:
    svc = service(built)
    page = opened(browser, built, svc)
    open_draft(page)
    assert "1 warning to clear, or to keep with a reason." in todo(page)
    warning = page.locator(".studio-warning")
    assert warning.locator(".studio-why").get_attribute("placeholder") == "Keep, because…"
    warning.locator(".studio-keep").click()
    assert svc.posts("/studio/drafts/keep") == [], "no reason, nothing sent"
    warning.locator(".studio-why").fill("The pause lets the picture land.")
    warning.locator(".studio-keep").click()
    page.wait_for_selector(".studio-kept")
    assert svc.posts("/studio/drafts/keep") == [
        {"target_id": TARGET, "id": "d-1", "warning": 0, "why": "The pause lets the picture land."}
    ]
    assert (
        page.locator(".studio-kept").inner_text()
        == "Kept, because: The pause lets the picture land."
    )
    assert not any("warning" in line for line in todo(page))
    assert page.locator(".studio-state").inner_text().endswith("version 1"), "keeping is no version"


# -- requests, jobs and versions (R14, R15) --------------------------------------------------------


def test_a_request_in_words_is_counted_capped_and_sent(browser: Browser, built: Built) -> None:
    svc = service(built)
    page = opened(browser, built, svc)
    open_draft(page)
    box, send = page.locator("textarea.studio-ask"), page.locator(".studio-send")
    assert send.is_disabled() and page.locator(".studio-count").inner_text() == "0 / 500"
    box.fill("x" * 600)
    assert (
        len(box.input_value()) == 500 and page.locator(".studio-count").inner_text() == "500 / 500"
    )
    box.fill("Say why the order matters before showing the swap.")
    assert page.locator(".studio-count").inner_text() == f"{len(box.input_value())} / 500"
    send.click()
    page.locator(".studio-working").wait_for(state="visible")
    assert svc.posts("/studio/drafts/revise") == [
        {"target_id": TARGET, "id": "d-1",
         "ask": "Say why the order matters before showing the swap."}
    ]  # fmt: skip
    assert box.input_value() == "" and send.is_disabled()
    asks = page.locator(".studio-asks > li")
    assert asks.count() == 1
    assert asks.locator(".studio-ask-text").inner_text() == (
        "Say why the order matters before showing the swap."
    )
    assert asks.locator(".studio-undo").count() == 0, "nothing to undo until the job is back"
    assert page.locator(".studio-working").inner_text() == WORKING


def test_a_one_tap_request_names_the_selected_row(browser: Browser, built: Built) -> None:
    svc = service(built)
    page = opened(browser, built, svc)
    open_draft(page)
    assert page.locator(".studio-taps .chip").all_text_contents() == [
        "Slow down here", "Add an example", "Cut this", "Explain more",
    ]  # fmt: skip
    assert page.locator(".studio-tap-row").inner_text() == (
        "About row 1 of 2: “Suppose the regrouping came first.”"
    )
    page.locator('.studio-row[data-row="r2"] .studio-narration').focus()
    assert page.locator(".studio-tap-row").inner_text().startswith("About row 2 of 2:")
    page.locator(".studio-taps .chip", has_text="Slow down here").click()
    page.locator(".studio-working").wait_for(state="visible")
    assert svc.posts("/studio/drafts/revise") == [
        {"target_id": TARGET, "id": "d-1",
         "ask": "Slow down here. Row r2: “Then the halves would be in the wrong places.”"}
    ]  # fmt: skip
    assert page.locator(".studio-taps .chip").first.is_disabled(), "one job at a time"


def test_a_refused_request_is_said_and_the_words_are_kept(browser: Browser, built: Built) -> None:
    svc = service(built)
    svc.refuse[("POST", "/studio/drafts/revise")] = (
        409, {"error": "draft-busy", "message": "A job is already running on this draft."},
    )  # fmt: skip
    page = opened(browser, built, svc)
    open_draft(page)
    page.locator("textarea.studio-ask").fill("Explain the swap again, more slowly.")
    page.locator(".studio-send").click()
    out = page.locator(".studio-ask-out")
    out.wait_for(state="visible")
    assert out.inner_text() == "A job is already running on this draft."
    assert (
        page.locator("textarea.studio-ask").input_value() == "Explain the swap again, more slowly."
    )
    assert not page.locator(".studio-working").is_visible()


def test_a_running_job_is_read_no_more_often_than_every_ten_seconds(
    browser: Browser, built: Built
) -> None:
    svc = service(built)
    page = opened(browser, built, svc, clock=True)
    open_draft(page)
    page.locator("textarea.studio-ask").fill("Explain the swap again, more slowly.")
    page.locator(".studio-send").click()
    page.locator(".studio-working").wait_for(state="visible")
    reads = draft_reads(svc)
    page.clock.fast_forward(9000)
    page.wait_for_timeout(300)
    assert draft_reads(svc) == reads, "nine seconds: no read yet"
    page.clock.fast_forward(1500)
    wait_reads(page, svc, reads + 1)
    page.wait_for_timeout(200)
    assert draft_reads(svc) == reads + 1
    page.clock.fast_forward(9000)
    page.wait_for_timeout(300)
    assert draft_reads(svc) == reads + 1, "the next read waits ten seconds from the last"
    assert page.locator(".studio-working").is_visible()
    svc.job_done = True
    page.clock.fast_forward(1500)
    page.wait_for_function(
        "() => document.querySelector('.studio-state').textContent.endsWith('version 2')"
    )
    assert draft_reads(svc) == reads + 2
    assert not page.locator(".studio-working").is_visible()
    page.clock.fast_forward(60000)
    page.wait_for_timeout(300)
    assert draft_reads(svc) == reads + 2, "no job, no reads"


def test_a_hidden_tab_stops_the_reads_and_a_shown_one_takes_them_up(
    browser: Browser, built: Built
) -> None:
    svc = service(built)
    page = opened(browser, built, svc, clock=True)
    open_draft(page)
    page.locator("textarea.studio-ask").fill("Explain the swap again, more slowly.")
    page.locator(".studio-send").click()
    page.locator(".studio-working").wait_for(state="visible")
    reads = draft_reads(svc)
    see = (
        "(state) => { Object.defineProperty(document, 'visibilityState',"
        " {configurable: true, get: () => state});"
        " document.dispatchEvent(new Event('visibilitychange')); }"
    )
    page.evaluate(see, "hidden")
    page.clock.fast_forward(60000)
    page.wait_for_timeout(300)
    assert draft_reads(svc) == reads, "hidden: nothing is read"
    page.evaluate(see, "visible")
    page.clock.fast_forward(100)
    wait_reads(page, svc, reads + 1)
    page.wait_for_timeout(300)
    assert draft_reads(svc) == reads + 1, "shown again after more than ten seconds: one read"


# -- drafts nobody has open: the service finishes a job only when its draft is read, so the page
# -- reads each one still being made, or the lists would say "Being drafted" for ever --------------

SEE = (
    "(state) => { Object.defineProperty(document, 'visibilityState',"
    " {configurable: true, get: () => state});"
    " document.dispatchEvent(new Event('visibilitychange')); }"
)
# Counts the reads of drafts that are in flight at once, and the timers the page sets, from
# before the page's own script runs.
IN_FLIGHT = (
    "(() => { const real = window.fetch; window.flying = 0; window.most = 0;"
    " const later = window.setTimeout; window.timers = 0;"
    " window.setTimeout = function () { window.timers += 1;"
    "   return later.apply(window, arguments); };"
    " window.fetch = function (url) {"
    "   const draft = String(url).includes('/studio/draft?');"
    "   if (draft) { window.flying += 1; window.most = Math.max(window.most, window.flying); }"
    "   const done = () => { if (draft) { window.flying -= 1; } };"
    "   const p = real.apply(this, arguments); p.then(done, done); return p; }; })()"
)


def chips(page: Page, qid: str) -> list[str]:
    """A question's state, in the left column and in the list."""
    found: list[str] = page.locator(
        f'.studio-part-qs > li[data-question="{qid}"] .studio-qstate,'
        f' .studio-questions > li[data-question="{qid}"] .studio-qstate'
    ).all_text_contents()
    return found


def second_in_the_making(svc: Service) -> None:
    """A second draft nobody has open: queued, for the question that had none."""
    svc.drafts["d-7"] = draft(
        "d-7", "q-7", svc.built.head, "queued", versions=[], version=0,
        pending={"kind": "draft", "since": "2026-12-04T10:40:00Z", "ask": None, "run": None},
    )  # fmt: skip


def test_a_draft_being_made_turns_ready_in_the_lists_without_being_opened(
    browser: Browser, built: Built
) -> None:
    svc = service(built, job_done=True)
    page = opened(browser, built, svc)
    page.wait_for_function(
        "() => [...document.querySelectorAll('li[data-question=\"q-6\"] .studio-qstate')]"
        ".every(c => c.textContent === 'Draft to read')"
    )
    assert chips(page, "q-6") == ["Draft to read", "Draft to read"]
    assert [q["id"] for q in svc.gets("/studio/draft")] == ["d-6"], "only the one being made"
    assert page.locator(".studio-empty").is_visible(), "and nothing was opened to do it"
    assert page.locator(".studio-draft *").count() == 0
    assert chips(page, "q-1") == ["Draft to read", "Draft to read"]
    assert chips(page, "q-3") == ["Declined", "Declined"]
    assert page.errors == []


def test_a_draft_still_being_made_keeps_saying_so(browser: Browser, built: Built) -> None:
    svc = service(built)
    page = opened(browser, built, svc)
    wait_reads(page, svc, 1, "d-6")
    page.wait_for_timeout(300)
    assert chips(page, "q-6") == ["Being drafted", "Being drafted"]


def test_drafts_being_made_are_read_one_at_a_time_and_each_every_ten_seconds_at_most(
    browser: Browser, built: Built
) -> None:
    svc = service(built)
    second_in_the_making(svc)
    page = opened(browser, built, svc, clock=True, script=IN_FLIGHT)
    wait_reads(page, svc, 1, "d-6")
    wait_reads(page, svc, 1, "d-7")
    page.clock.fast_forward(8000)
    page.wait_for_timeout(300)
    assert (draft_reads(svc, "d-6"), draft_reads(svc, "d-7")) == (1, 1), "eight seconds: no read"
    page.clock.fast_forward(2500)
    wait_reads(page, svc, 2, "d-6")
    wait_reads(page, svc, 2, "d-7")
    page.wait_for_timeout(300)
    assert (draft_reads(svc, "d-6"), draft_reads(svc, "d-7")) == (2, 2)
    assert page.evaluate("() => window.most") == 1, "never two reads at once"
    # one is done: it is read no more, the other still is
    svc.drafts["d-7"].update(state="failed", pending=None, reason=FAILED)
    page.clock.fast_forward(10500)
    wait_reads(page, svc, 3, "d-6")
    wait_reads(page, svc, 3, "d-7")
    page.wait_for_function(
        '() => document.querySelector(\'.studio-questions > li[data-question="q-7"]'
        " .studio-qstate').textContent === 'Failed'"
    )
    page.clock.fast_forward(10500)
    wait_reads(page, svc, 4, "d-6")
    page.wait_for_timeout(300)
    assert draft_reads(svc, "d-7") == 3, "a draft that stopped is not read again"
    assert page.evaluate("() => window.most") == 1
    assert page.evaluate("() => window.timers") < 40, "it waits for the next read; it does not spin"
    assert [q["id"] for q in svc.gets("/studio/draft") if q["id"] not in ("d-6", "d-7")] == []


def test_a_hidden_tab_reads_no_draft_and_a_shown_one_takes_it_up(
    browser: Browser, built: Built
) -> None:
    svc = service(built)
    page = opened(browser, built, svc, clock=True, script=IN_FLIGHT)
    wait_reads(page, svc, 1, "d-6")
    page.evaluate(SEE, "hidden")
    timers = page.evaluate("() => window.timers")
    page.clock.fast_forward(60000)
    page.wait_for_timeout(300)
    assert draft_reads(svc, "d-6") == 1, "hidden: nothing is read"
    assert page.evaluate("() => window.timers") == timers, "and nothing is waited for"
    svc.job_done = True
    page.evaluate(SEE, "visible")
    page.clock.fast_forward(100)
    wait_reads(page, svc, 2, "d-6")
    page.wait_for_function(
        '() => document.querySelector(\'.studio-questions > li[data-question="q-6"]'
        " .studio-qstate').textContent === 'Draft to read'"
    )
    page.clock.fast_forward(60000)
    page.wait_for_timeout(300)
    assert draft_reads(svc, "d-6") == 2, "ready: it is read no more"


def test_each_draft_keeps_its_own_ten_seconds(browser: Browser, built: Built) -> None:
    """Two drafts last read five seconds apart: when the first is due the second is not."""
    svc = service(built)
    second_in_the_making(svc)
    page = opened(browser, built, svc, clock=True)
    wait_reads(page, svc, 1, "d-6")
    wait_reads(page, svc, 1, "d-7")
    page.clock.fast_forward(5000)
    entry(page, "q-7").locator(".studio-open").click()  # a read of d-7, five seconds in
    page.locator(".studio-working").wait_for(state="visible")
    # another draft is opened from the left column: d-7 is out of view again, still being made
    page.locator('.studio-part-qs > li[data-question="q-1"] .studio-pick').click()
    page.wait_for_selector(".studio-draft .studio-row")
    assert (draft_reads(svc, "d-6"), draft_reads(svc, "d-7")) == (1, 2)
    page.clock.fast_forward(5500)
    wait_reads(page, svc, 2, "d-6")
    page.wait_for_timeout(300)
    assert draft_reads(svc, "d-7") == 2, "read five and a half seconds ago: not yet"
    page.clock.fast_forward(5000)
    wait_reads(page, svc, 3, "d-7")
    page.wait_for_timeout(300)
    assert draft_reads(svc, "d-7") == 3, "and once it is due, it is read once"


def test_a_tab_hidden_between_two_reads_does_not_make_the_second(
    browser: Browser, built: Built
) -> None:
    svc = service(built, hold={"d-6"})
    second_in_the_making(svc)
    page = opened(browser, built, svc)
    for _ in range(80):
        if svc.held:
            break
        page.wait_for_timeout(50)
    assert draft_reads(svc, "d-6") == 1 and draft_reads(svc, "d-7") == 0, "one at a time"
    page.evaluate(SEE, "hidden")
    svc.release()
    page.wait_for_timeout(400)
    assert draft_reads(svc, "d-7") == 0, "hidden before its turn: not read"
    page.evaluate(SEE, "visible")
    wait_reads(page, svc, 1, "d-7")
    page.wait_for_timeout(300)
    assert (draft_reads(svc, "d-6"), draft_reads(svc, "d-7")) == (1, 1)


def test_a_draft_the_lists_now_say_has_stopped_is_not_read_in_that_round(
    browser: Browser, built: Built
) -> None:
    """While one read is out, the lists are read again and say the next draft has stopped (as
    after another steward's page read it): its turn comes and it is passed over."""
    svc = service(built, hold={"d-6"})
    second_in_the_making(svc)
    page = opened(browser, built, svc)
    for _ in range(80):
        if svc.held:
            break
        page.wait_for_timeout(50)
    assert draft_reads(svc, "d-6") == 1 and draft_reads(svc, "d-7") == 0
    svc.drafts["d-7"].update(state="failed", pending=None, reason=FAILED)
    entry(page, "q-2").locator(".studio-hide").click()  # any write the lists are read after
    entry(page, "q-2").wait_for(state="detached")
    assert chips(page, "q-7") == ["Failed", "Failed"]
    svc.release()
    page.wait_for_timeout(400)
    assert draft_reads(svc, "d-7") == 0


def test_the_draft_in_view_is_read_by_one_loop_only(browser: Browser, built: Built) -> None:
    """Opened, a draft being made is the centre's to read: ten seconds between its reads, not two
    loops each keeping their own time."""
    svc = service(built)
    page = opened(browser, built, svc, clock=True)
    wait_reads(page, svc, 1, "d-6")
    entry(page, "q-6").locator(".studio-open").click()
    page.locator(".studio-working").wait_for(state="visible")
    reads = draft_reads(svc, "d-6")
    assert reads == 2, "the read at the start, and the one that opened it"
    page.clock.fast_forward(8000)
    page.wait_for_timeout(300)
    assert draft_reads(svc, "d-6") == reads
    page.clock.fast_forward(2500)
    wait_reads(page, svc, reads + 1, "d-6")
    page.wait_for_timeout(300)
    assert draft_reads(svc, "d-6") == reads + 1, "one read for the ten seconds, not two"


def test_opening_a_draft_that_has_turned_ready_says_so_in_the_lists_too(
    browser: Browser, built: Built
) -> None:
    svc = service(built)
    page = opened(browser, built, svc)
    wait_reads(page, svc, 1, "d-6")
    svc.job_done = True
    open_draft(page, "q-6")
    assert page.locator(".studio-state").inner_text() == "Draft to read · version 1"
    assert chips(page, "q-6") == ["Draft to read", "Draft to read"]


def test_a_draft_whose_read_is_refused_is_left_alone(browser: Browser, built: Built) -> None:
    svc = service(built)
    svc.refuse[("GET", "/studio/draft")] = (
        404, {"error": "draft-unknown", "message": "That draft is not on this problem."},
    )  # fmt: skip
    page = opened(browser, built, svc, clock=True)
    wait_reads(page, svc, 1, "d-6")
    page.clock.fast_forward(35000)
    page.wait_for_timeout(300)
    assert draft_reads(svc, "d-6") == 1, "a refusal is not asked for again and again"
    assert chips(page, "q-6") == ["Being drafted", "Being drafted"]
    assert page.errors == []


# -- a change that was not made says why (the draft stays ready, at the version it had) ------------


def test_a_change_that_was_not_made_says_why_and_the_draft_stays_ready(
    browser: Browser, built: Built
) -> None:
    svc = service(built, job_done=True, fails="The voice could not be made.")
    page = opened(browser, built, svc, clock=True)
    open_draft(page)
    note = page.locator(".studio-note")
    assert not note.is_visible(), "a draft with nothing to say says nothing"
    page.locator("textarea.studio-ask").fill("Explain the swap again, more slowly.")
    page.locator(".studio-send").click()
    page.locator(".studio-working").wait_for(state="visible")
    page.clock.fast_forward(10500)
    note.wait_for(state="visible")
    assert note.inner_text() == NOT_MADE
    assert page.locator(".studio-state").inner_text() == "Draft to read · version 1"
    assert not page.locator(".studio-working").is_visible()
    assert page.locator(".studio-sign").is_visible()
    assert page.locator(".studio-stopped").count() == 0
    assert page.locator(".studio-asks > li").count() == 0, "no change was made, so none is listed"
    # the next change that is made takes the line away
    svc.fails = None
    page.locator("textarea.studio-ask").fill("Explain the swap again, more slowly.")
    page.locator(".studio-send").click()
    page.locator(".studio-working").wait_for(state="visible")
    page.clock.fast_forward(10500)
    page.wait_for_function(
        "() => document.querySelector('.studio-state').textContent.endsWith('version 2')"
    )
    assert not note.is_visible() and note.inner_text() == ""


def test_a_ready_draft_opened_with_a_reason_shows_it_as_text(
    browser: Browser, built: Built
) -> None:
    svc = service(built)
    svc.drafts["d-1"]["reason"] = "The change was not made. <img src=x onerror=window.xss=1>"
    page = opened(browser, built, svc)
    open_draft(page)
    note = page.locator(".studio-note")
    assert note.is_visible()
    assert note.inner_text() == "The change was not made. <img src=x onerror=window.xss=1>"
    assert page.locator(".studio img").count() == 0 and page.evaluate("() => window.xss") is None
    assert page.locator(".studio-rows-head").is_visible(), "and the draft is all there under it"
    # the line follows the draft: once the service no longer gives a reason, it goes
    svc.drafts["d-1"]["reason"] = None
    page.locator(".studio-why").fill("The pause lets the picture land.")
    page.locator(".studio-keep").click()
    page.wait_for_selector(".studio-kept")
    assert not note.is_visible() and note.text_content() == ""


@pytest.mark.parametrize("state", ["declined", "failed"])
def test_a_stopped_draft_gives_its_reason_once(browser: Browser, built: Built, state: str) -> None:
    svc = service(built)
    page = opened(browser, built, svc)
    entry(page, "q-3" if state == "declined" else "q-4").locator(".studio-open").click()
    page.wait_for_selector(".studio-stopped .studio-reason")
    reason = DECLINED if state == "declined" else FAILED
    assert page.locator(".studio-reason").inner_text() == reason
    assert not page.locator(".studio-note").is_visible()


# -- the service's other refusals, each said in its words beside the control that asked ------------

REFUSALS: list[tuple[str, int, str, dict[str, Any], str]] = [
    ("start", 429, "drafts-capped", {"cap": "day"},
     "This problem has had its drafts for today. Try again tomorrow."),
    ("start", 429, "drafts-capped", {"cap": "month"},
     "This month's budget for drafting is spent. Drafting starts again next month."),
    ("start", 429, "drafts-capped", {"cap": "off"}, "Drafting is switched off for now."),
    ("start", 502, "dispatch-failed", {"retry_after_s": 60},
     "The drafting job could not be started. Try again in a minute."),
    ("start", 503, "host-budget-exhausted", {}, "The record's host is not taking requests now."),
    ("revise", 502, "dispatch-failed", {"retry_after_s": 60},
     "The drafting job could not be started. Try again in a minute."),
    ("revise", 429, "drafts-capped", {"cap": "month"},
     "This month's budget for drafting is spent. Drafting starts again next month."),
    ("revise", 503, "host-budget-exhausted", {}, "The record's host is not taking requests now."),
    ("words", 409, "draft-busy", {}, BUSY),
    ("words", 400, "draft-invalid", {"field": "text"}, "The answer's text cannot be empty."),
    ("restore", 409, "draft-busy", {}, BUSY),
    ("publish", 503, "host-budget-exhausted", {}, "The record's host is not taking requests now."),
]  # fmt: skip


@pytest.mark.parametrize(
    "refusal",
    REFUSALS,
    ids=[f"{r[0]}-{r[2]}-{next(iter(r[3].values()), '')}" for r in REFUSALS],
)
def test_each_refusal_is_said_in_the_service_s_words_beside_its_control(
    browser: Browser, built: Built, refusal: tuple[str, int, str, dict[str, Any], str]
) -> None:
    what, status, code, details, message = refusal
    path = {"start": "/studio/drafts", "revise": "/studio/drafts/revise",
            "words": "/studio/drafts/words", "restore": "/studio/drafts/restore",
            "publish": "/studio/drafts/publish"}[what]  # fmt: skip
    svc = service(built)
    svc.refuse[("POST", path)] = (status, {"error": code, "message": message, "details": details})
    if what == "restore":
        svc.grow(svc.drafts["d-1"], "words", "The words were edited.")
    start = ready_to_sign if what == "publish" else opened
    page = start(browser, built, svc)
    if what == "start":
        entry(page, "q-2").locator(".studio-start").click()
        out = entry(page, "q-2").locator(".q-out")
    elif what == "publish":
        publish(page).click()
        out = page.locator(".studio-publish-out")
    else:
        open_draft(page)
        if what == "revise":
            page.locator("textarea.studio-ask").fill("Explain the swap again, more slowly.")
            page.locator(".studio-send").click()
            out = page.locator(".studio-ask-out")
        elif what == "words":
            page.locator("textarea.studio-text").fill("Swapping first is what the lemma expects.")
            page.locator(".studio-save").click()
            out = page.locator(".studio-words-out")
        else:
            page.locator(".studio-versions > summary").click()
            page.locator(".studio-versions .studio-restore").click()
            out = page.locator(".studio-versions .form-error")
    out.wait_for(state="visible")
    assert out.inner_text() == message
    assert len(svc.posts(path)) == 1
    assert page.errors == []


def test_while_a_change_is_being_made_nothing_else_can_be_asked_of_the_draft(
    browser: Browser, built: Built
) -> None:
    """A write while a job is pending is refused by the service, so the page does not offer one."""
    svc = service(built)
    svc.grow(svc.drafts["d-1"], "words", "The words were edited.")
    page = opened(browser, built, svc)
    open_draft(page)
    page.locator("textarea.studio-ask").fill("Explain the swap again, more slowly.")
    page.locator(".studio-send").click()
    page.locator(".studio-working").wait_for(state="visible")
    page.locator(".studio-versions > summary").click()
    off = page.evaluate(
        "() => ['.studio-save', '.studio-rerender', '.studio-send', '.studio-restore',"
        " '.studio-taps [data-tap]', '.studio-publish'].map(s =>"
        " [...document.querySelectorAll('.studio ' + s)].map(b => b.disabled))"
    )
    assert off == [[True], [True], [True], [True], [True, True, True, True], [True]]
    fixed = page.evaluate(
        "() => [...document.querySelectorAll('.studio-draft textarea')].map(t => t.readOnly)"
    )
    assert fixed and all(fixed)


# -- a field says "edit here" only while it can be edited ------------------------------------------

LABELS = [
    "The question, as the clip answers it",
    "What the answer says",
    "On screen, in words",
    "The written answer",
]
# Each label's own words, its hint's words, and whether the hint is hidden.
HINTS = (
    "() => [...document.querySelectorAll('.studio-draft .studio-edit-hint')].map(h =>"
    " [h.parentElement.firstChild.textContent, h.textContent, h.hidden])"
)
FIXED = "() => [...document.querySelectorAll('.studio-draft textarea')].map(t => t.readOnly)"


def shown_words(page: Page) -> str:
    """What a reader sees of the draft, in one case (two of the labels are set in capitals)."""
    seen: str = page.locator(".studio-draft").inner_text()
    return seen.lower()


def test_a_field_that_can_be_edited_says_edit_here(browser: Browser, built: Built) -> None:
    page = opened(browser, built, service(built))
    open_draft(page)
    assert shown_words(page).count("edit here") == 4
    assert page.evaluate(HINTS) == [[words, " · edit here", False] for words in LABELS]
    assert page.evaluate(FIXED) == [False] * 6


@pytest.mark.parametrize("case", ["pending", "published"])
def test_a_field_that_cannot_be_edited_does_not_say_edit_here(
    browser: Browser, built: Built, case: str
) -> None:
    svc = service(built)
    if case == "pending":
        page = opened(browser, built, svc)
        open_draft(page)
        page.locator("textarea.studio-ask").fill("Explain the swap again, more slowly.")
        page.locator(".studio-send").click()
        page.locator(".studio-working").wait_for(state="visible")
    else:
        page = ready_to_sign(browser, built, svc)
        publish(page).click()
        page.locator(".studio-published").wait_for(state="visible")
        page.wait_for_function(
            "() => document.querySelector('.studio-state').textContent.startsWith('Published')"
        )
    assert page.evaluate(FIXED) == [True] * 6, "nothing here can be edited"
    assert "edit here" not in shown_words(page)
    for words in LABELS:
        assert words.lower() in shown_words(page), "each label keeps its own words"
    assert page.evaluate(HINTS) == [[words, " · edit here", True] for words in LABELS]


def test_the_hint_comes_back_with_the_field(browser: Browser, built: Built) -> None:
    svc = service(built, job_done=True)
    page = opened(browser, built, svc, clock=True)
    open_draft(page)
    page.locator("textarea.studio-ask").fill("Explain the swap again, more slowly.")
    page.locator(".studio-send").click()
    page.locator(".studio-working").wait_for(state="visible")
    page.clock.fast_forward(10500)
    page.wait_for_function(
        "() => document.querySelector('.studio-state').textContent.endsWith('version 2')"
    )
    assert page.evaluate(FIXED) == [False] * 6
    assert shown_words(page).count("edit here") == 4


def test_the_versions_are_listed_with_who_and_what_and_one_is_restored(
    browser: Browser, built: Built
) -> None:
    svc = service(built)
    d = svc.drafts["d-1"]
    svc.grow(d, "revise", "Row r2 now waits a second.", ask="Slow down here.")
    d["media"] = built.second
    page = opened(browser, built, svc)
    open_draft(page)
    page.locator(".studio-versions > summary").click()
    listed = page.locator(".studio-versions li[data-version]")
    assert listed.count() == 2
    assert listed.nth(0).get_attribute("data-version") == "2", "newest first"
    assert "Row r2 now waits a second." in listed.nth(0).inner_text()
    assert "tester" in listed.nth(0).inner_text()
    assert listed.nth(0).locator(".studio-here").inner_text() == "you are here"
    assert listed.nth(0).locator(".studio-restore").count() == 0
    assert (
        "The first draft." in listed.nth(1).inner_text() and "drafter" in listed.nth(1).inner_text()
    )
    listed.nth(1).locator(".studio-restore").click()
    page.wait_for_function(
        "() => document.querySelector('.studio-state').textContent.endsWith('version 3')"
    )
    assert svc.posts("/studio/drafts/restore") == [{"target_id": TARGET, "id": "d-1", "version": 1}]
    assert page.locator(".studio-clip video").get_attribute("src") == (
        f"/media/{built.first['video']}.mp4"
    )


# -- the whole of it (AC11) ------------------------------------------------------------------------


def test_a_steward_reviews_edits_undoes_and_publishes(  # noqa: PLR0915 — AC11 is one visit
    browser: Browser, built: Built
) -> None:
    """AC11: opens a draft, plays it, edits a narration and sends it, sees the job pending and
    then the new version, undoes it, and can publish only after playing the clip to its end."""
    svc = service(built)
    page = opened(browser, built, svc, clock=True)
    open_draft(page)
    assert publish(page).is_disabled()
    assert todo(page) == [
        "Play the clip to its end.",
        "1 warning to clear, or to keep with a reason.",
    ]
    play(page)
    assert todo(page) == ["1 warning to clear, or to keep with a reason."]
    assert publish(page).is_disabled()

    # edits a narration and sends it
    rerender = page.locator(".studio-rerender")
    assert rerender.is_disabled(), "nothing to render yet"
    narration = page.locator('.studio-row[data-row="r2"] .studio-narration')
    narration.fill("Then each half would sit where the other belongs.")
    assert rerender.is_enabled()
    rerender.click()
    page.locator(".studio-working").wait_for(state="visible")
    assert svc.posts("/studio/drafts/revise") == [
        {"target_id": TARGET, "id": "d-1", "rows": [
            {"id": "r1", "narration": "Suppose the regrouping came first.",
             "screen": "The two lemmas, side by side"},
            {"id": "r2", "narration": "Then each half would sit where the other belongs.",
             "screen": "The halves, swapped"},
        ]}
    ]  # fmt: skip
    # the job is pending: the page says so, nothing can be sent or signed meanwhile
    assert page.locator(".studio-working").inner_text() == WORKING
    assert publish(page).is_disabled() and "The job is still running." in todo(page)
    assert page.locator(".studio-send").is_disabled() and rerender.is_disabled()
    assert narration.evaluate("e => e.readOnly")

    # then the new version
    svc.job_done = True
    page.clock.fast_forward(10500)
    page.wait_for_function(
        "() => document.querySelector('.studio-state').textContent.endsWith('version 2')"
    )
    assert page.locator(".studio-clip video").get_attribute("src") == (
        f"/media/{built.second['video']}.mp4"
    )
    assert page.locator(".studio-time").all_text_contents() == ["0:00", "0:01"]
    assert page.locator('.studio-row[data-row="r2"] .studio-narration').input_value() == (
        "Then each half would sit where the other belongs."
    )
    asks = page.locator(".studio-asks > li")
    assert asks.count() == 1
    assert asks.locator(".studio-ask-who").inner_text() == "tester"
    assert asks.locator(".studio-ask-text").inner_text() == "Changed the rows by hand."
    assert asks.locator(".studio-ask-what").inner_text() == svc.what
    assert asks.locator(".studio-play").inner_text() == "Play the result"
    assert "Play the clip to its end." in todo(page), "a new version has not been watched"
    assert publish(page).is_disabled()

    # "Play the result" plays the clip in view
    page.evaluate(f"() => {{ {VIDEO}.muted = true; }}")
    asks.locator(".studio-play").click()
    page.wait_for_function(f"() => {VIDEO}.ended", timeout=8000)
    assert "Play the clip to its end." not in todo(page)

    # undoes it
    asks.locator(".studio-undo").click()
    page.wait_for_function(
        "() => document.querySelector('.studio-state').textContent.endsWith('version 3')"
    )
    assert svc.posts("/studio/drafts/restore") == [{"target_id": TARGET, "id": "d-1", "version": 1}]
    assert page.locator('.studio-row[data-row="r2"] .studio-narration').input_value() == (
        "Then the halves would be in the wrong places."
    )
    assert todo(page) == [
        "Play the clip to its end.",
        "1 warning to clear, or to keep with a reason.",
    ]

    # skipping to the end is not playing it
    play(page, start=1.8)
    assert "Play the clip to its end." in todo(page)
    page.locator(".studio-why").fill("The pause lets the picture land.")
    page.locator(".studio-keep").click()
    page.wait_for_selector(".studio-kept")
    assert todo(page) == ["Play the clip to its end."] and publish(page).is_disabled()
    play(page)
    assert todo(page) == ["Nothing is left."]
    assert publish(page).is_enabled()

    publish(page).click()
    done = page.locator(".studio-published")
    done.wait_for(state="visible")
    assert svc.posts("/studio/drafts/publish") == [{"target_id": TARGET, "id": "d-1"}]
    assert done.locator("a").get_attribute("href") == PR_URL
    assert done.locator("a").inner_text() == "pull request #77"
    assert done.inner_text() == FILED
    assert done.locator("a").count() == 1, "the pull request, and no clip on the video's page"
    assert not page.locator(".studio-sign").is_visible()
    assert page.locator(".studio-state").inner_text() == (
        "Published · signed by tester · pull request #77"
    )
    assert entry(page, "q-1").locator(".studio-qstate").text_content() == "Published"
    assert page.errors == []


# -- signing (R16) ---------------------------------------------------------------------------------


def ready_to_sign(browser: Browser, built: Built, svc: Service, width: int = 1440) -> Page:
    svc.drafts["d-1"]["warnings"] = []
    page = opened(browser, built, svc, width)
    open_draft(page)
    play(page)
    return page


def test_the_sign_step_says_what_the_signature_stands_for(browser: Browser, built: Built) -> None:
    page = opened(browser, built, service(built))
    open_draft(page)
    says = page.locator(".studio-sign").inner_text()
    assert answers.AFFIRMATION in says
    assert "It does not make the answer checked by the network" in says
    assert "Left before you can sign" in says
    assert publish(page).inner_text() == "Sign and publish" and publish(page).is_disabled()


def test_other_waiting_questions_can_be_ticked_as_answered_by_it(
    browser: Browser, built: Built
) -> None:
    svc = service(built)
    page = ready_to_sign(browser, built, svc)
    also = page.locator(".studio-also label")
    assert also.all_text_contents() == [ORIGIN, "Who first asked this?", MARKUP, FORCED, WAITING], (
        "every other question that has no answer yet"
    )
    also.nth(4).locator("input").check()
    publish(page).click()
    page.locator(".studio-published").wait_for(state="visible")
    assert svc.posts("/studio/drafts/publish") == [
        {"target_id": TARGET, "id": "d-1", "also": ["q-7"]}
    ]


def test_a_refused_publish_is_said_and_the_draft_stays(browser: Browser, built: Built) -> None:
    svc = service(built)
    svc.refuse[("POST", "/studio/drafts/publish")] = (
        409, {"error": "draft-not-ready", "message": NOT_READY},
    )  # fmt: skip
    page = ready_to_sign(browser, built, svc)
    publish(page).click()
    out = page.locator(".studio-publish-out")
    out.wait_for(state="visible")
    assert out.inner_text() == NOT_READY
    assert page.locator(".studio-sign").is_visible() and publish(page).is_enabled()
    assert not page.locator(".studio-published").is_visible()


def test_an_ended_sign_in_offers_to_sign_in_again(browser: Browser, built: Built) -> None:
    svc = service(built)
    svc.refuse[("POST", "/studio/drafts/publish")] = (
        401, {"error": "not-signed-in", "message": "Sign in with GitHub on the site first."},
    )  # fmt: skip
    page = ready_to_sign(browser, built, svc)
    publish(page).click()
    out = page.locator(".studio-publish-out")
    out.wait_for(state="visible")
    assert out.inner_text() == SIGN_IN_AGAIN
    assert out.locator("a").get_attribute("href").startswith(f"{API}/auth/github/start?return=")


def test_discard_asks_once_more_with_a_second_button(browser: Browser, built: Built) -> None:
    svc = service(built)
    page = opened(browser, built, svc)
    open_draft(page)
    yes, no = page.locator(".studio-discard-yes"), page.locator(".studio-discard-no")
    assert not yes.is_visible() and not no.is_visible()
    page.locator(".studio-discard").click()
    assert yes.is_visible() and no.is_visible()
    assert svc.posts("/studio/drafts/discard") == []
    no.click()
    assert not yes.is_visible() and svc.posts("/studio/drafts/discard") == []
    page.locator(".studio-discard").click()
    yes.click()
    page.locator(".studio-empty").wait_for(state="visible")
    assert svc.posts("/studio/drafts/discard") == [{"target_id": TARGET, "id": "d-1"}]
    assert page.locator(".studio-draft *").count() == 0
    assert not page.locator(".studio-sign").is_visible()
    page.wait_for_function(
        '() => document.querySelector(\'.studio-questions > li[data-question="q-1"]'
        " .studio-qstate').textContent === 'No draft'"
    )


# -- the layout (R17; AC12) ------------------------------------------------------------------------

COLUMNS = (
    "() => ['.studio-left', '.studio-centre', '.studio-right'].map(s => {"
    " const r = document.querySelector(s).getBoundingClientRect();"
    " return [Math.round(r.left), Math.round(r.top), Math.round(r.width)]; })"
)
SMALL = (
    "() => [...document.querySelectorAll('.studio button, .studio a, .studio input,"
    " .studio textarea, .studio select, .studio summary, .studio label.studio-tick')]"
    ".filter(e => e.type !== 'checkbox')"
    ".filter(e => e.checkVisibility() && e.getBoundingClientRect().height < 43.5)"
    ".map(e => e.tagName + '.' + e.className + ' ' + (e.textContent || '').trim().slice(0, 30))"
)


def test_at_1440_the_three_columns_stand_side_by_side(browser: Browser, built: Built) -> None:
    page = opened(browser, built, service(built))
    open_draft(page)
    assert page.evaluate(FITS)
    (lx, ly, lw), (cx, cy, cw), (rx, ry, rw) = page.evaluate(COLUMNS)
    assert lx < cx < rx and ly == cy == ry
    assert 280 <= lw <= 320 and 330 <= rw <= 370 and cw > 600
    assert page.evaluate("() => document.querySelectorAll('main [style]').length") == 0
    assert page.evaluate("() => document.querySelectorAll('main form').length") == 0


@pytest.mark.parametrize("width", [390, 880])
def test_below_900_the_columns_stack_and_nothing_scrolls_sideways(
    browser: Browser, built: Built, width: int
) -> None:
    page = opened(browser, built, service(built), width)
    assert page.evaluate(FITS)
    open_draft(page)
    page.locator(".studio-versions > summary").click()
    page.locator(".studio-discard").click()
    assert page.evaluate(FITS)
    (lx, ly, lw), (cx, cy, cw), (rx, ry, rw) = page.evaluate(COLUMNS)
    assert lx == cx == rx and lw == cw == rw
    assert ly < cy < ry, "the parts, then the draft, then the assistant and the questions"
    assert page.evaluate("() => document.querySelectorAll('main [style]').length") == 0


def test_at_390_every_control_is_tall_enough_to_touch(browser: Browser, built: Built) -> None:
    svc = service(built)
    page = ready_to_sign(browser, built, svc, 390)
    page.locator(".studio-versions > summary").click()
    page.locator(".studio-discard").click()
    assert page.evaluate(SMALL) == []
    page.locator('.panel-tabs [data-tab="questions"]').click()
    entry(page, "q-7").locator(".studio-covered").click()
    assert page.evaluate(SMALL) == []
    assert page.evaluate(FITS)
    assert page.errors == []


def test_signed_out_at_390_the_sign_in_link_can_be_touched(browser: Browser, built: Built) -> None:
    page = opened(browser, built, service(built, "out"), 390)
    assert page.evaluate(FITS) and page.evaluate(SMALL) == []


@pytest.mark.skipif(not os.environ.get("OPN_SHOTS"), reason="set OPN_SHOTS=<dir> to capture")
@pytest.mark.parametrize("width", [1440, 390])
def test_screenshots(browser: Browser, built: Built, width: int) -> None:
    shots = Path(os.environ["OPN_SHOTS"])
    shots.mkdir(parents=True, exist_ok=True)
    svc = service(built)
    d = svc.drafts["d-1"]
    svc.grow(d, "revise", "Row r2 now waits a second before it speaks.", ask="Slow down here.")
    d["media"] = built.second
    page = opened(browser, built, svc, width)
    open_draft(page)
    page.evaluate(
        f"() => new Promise(done => {{ const v = {VIDEO}; v.muted = true;"
        " v.addEventListener('seeked', () => done(), {once: true}); v.currentTime = 1.2; })"
    )
    page.locator(".studio-versions > summary").click()
    page.evaluate("() => window.scrollTo(0, 0)")
    page.screenshot(path=str(shots / f"task-6-studio-{width}.png"), full_page=True)
    page.locator('.panel-tabs [data-tab="questions"]').click()
    page.evaluate("() => window.scrollTo(0, 0)")
    page.screenshot(path=str(shots / f"task-6-studio-questions-{width}.png"), full_page=True)


@pytest.mark.skipif(not os.environ.get("OPN_SHOTS"), reason="set OPN_SHOTS=<dir> to capture")
@pytest.mark.parametrize("width", [1440, 390])
def test_screenshots_of_a_change_not_made_and_of_an_answer_filed(
    browser: Browser, built: Built, width: int
) -> None:
    shots = Path(os.environ["OPN_SHOTS"])
    shots.mkdir(parents=True, exist_ok=True)
    svc = service(built)
    svc.drafts["d-1"]["reason"] = NOT_MADE
    page = ready_to_sign(browser, built, svc, width)
    page.evaluate("() => window.scrollTo(0, 0)")
    page.screenshot(path=str(shots / f"task-6-followup-note-{width}.png"), full_page=True)
    publish(page).click()
    page.locator(".studio-published").wait_for(state="visible")
    page.wait_for_function(
        "() => document.querySelector('.studio-state').textContent.startsWith('Published')"
    )
    page.evaluate("() => window.scrollTo(0, 0)")
    page.screenshot(path=str(shots / f"task-6-followup-filed-{width}.png"), full_page=True)


@pytest.mark.skipif(not os.environ.get("OPN_SHOTS"), reason="set OPN_SHOTS=<dir> to capture")
@pytest.mark.parametrize("width", [1440, 390])
def test_screenshots_of_writing_the_answer(browser: Browser, built: Built, width: int) -> None:
    shots = Path(os.environ["OPN_SHOTS"])
    shots.mkdir(parents=True, exist_ok=True)
    page = opened(browser, built, service(built), width)
    entry(page, "q-3").locator(".studio-open").click()
    page.wait_for_selector(".studio-stopped")
    page.locator(".studio-write-text").fill(written(11))
    page.locator(".studio-stopped").scroll_into_view_if_needed()
    page.screenshot(path=str(shots / f"task-12-{width}.png"))
