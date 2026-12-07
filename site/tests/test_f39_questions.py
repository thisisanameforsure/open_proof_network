"""F39-T4 (R8, R13, R15; AC6): the answers to questions on an explanation, listed with no script.

A settled problem's video view lists, under each part, the answers the shared reader shows at
that part's rows: the question, whether viewers asked it or the drafter expected it, that an AI
system drafted the answer and nobody has signed it, the prose, the clip's rows as a transcript and
a plain link to the clip. An answer the reader holds back is listed in the record fold with the
reason. Nothing of a question stands above the fence. Synthetic words only.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterator
from dataclasses import replace
from html import escape
from pathlib import Path
from typing import Any

import fixture
import pytest
import test_grouping_outline as outline
import yaml
from grouping_support import make_keys, write_grouping
from harness import TARGET
from test_f36_one_page import ROOT_NODE, Site, settled_grouping, view
from test_finding_csp_fonts import directives, served_policy
from test_watch import put, record, statement_hashes

from opn_gate import answers
from opn_site import links, render, settled

PAGE = f"problems/{TARGET}/index.html"
DRAFTED_WITH = "a model through opn-studio <b>bold</b>"
INJECTION = "<script>alert('answer')</script>"
CHANGED = "A different word on where this problem comes from."

Q_DRAFTER = "Why are both lemmas needed and not just one of them?"
Q_VIEWERS = "What does swapping the two halves mean here?"
Q_HELD = "Where does the problem come from in the first place?"
PROSE_DRAFTER = (
    f"Each lemma moves one thing: $p \\land q$ becomes $q \\land p$. {INJECTION}\n\n"
    "Together they give the statement at the top."
)
PROSE_VIEWERS = "The left half and the right half change places."


def answer(
    version: str,
    hashes: dict[str, str],
    *,
    row: str,
    question: str,
    asked_by: str,
    text: str,
    date: str,
    media: str,
    drafted_with: str | None = DRAFTED_WITH,
    seconds: float = 31.5,
) -> dict[str, Any]:
    """An ``explanation-answer/v1`` record pinned to ``row`` of ``version``; its three media
    hashes are ``media`` repeated with a different last character each."""
    return {
        "schema": "explanation-answer/v1",
        "target": TARGET,
        "supersedes": None,
        "author": "opn-studio",
        "drafted_with": drafted_with,
        "date": date,
        "licence": "CC-BY-4.0",
        "read_at": fixture.COMMIT,
        "at": {"explanation": version, "part": row.split("r", maxsplit=1)[0], "row": row},
        "question": question,
        "asked_by": asked_by,
        "text": text,
        "statements": [{"id": ROOT_NODE, "hash": hashes[ROOT_NODE]}],
        "voice": {"provider": "polly-neural", "voice_id": "Matthew", "rate": 86},
        "row_pause": 1.0,
        "media": {"video": media * 63 + "1", "manifest": media * 63 + "2",
                  "captions": media * 63 + "3", "seconds": seconds},
        "rows": [
            {"id": "r1", "narration": "Suppose there were only one lemma.",
             "screen": "one lemma", "context": True, "speaks_formula": False},
            {"id": "r2", "narration": "Then the halves would be swapped and never regrouped.",
             "screen": "two lemmas", "context": False, "speaks_formula": False},
        ],
    }  # fmt: skip


def put_answer(root: Path, doc: dict[str, Any]) -> str:
    data = yaml.safe_dump(doc, sort_keys=False, allow_unicode=True).encode("utf-8")
    digest = hashlib.sha256(data).hexdigest()
    path = answers.directory(root / "targets" / TARGET) / f"{digest}.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return digest


def two_versions(root: Path) -> tuple[str, str]:
    """The fixture's explanation, then a version that changes what its first row says: an
    answer pinned to that row is held back, and one pinned to any other row is still shown."""
    hashes = statement_hashes(root)
    first = put(root, record(hashes))
    later = record(hashes)
    later["supersedes"] = first
    later["parts"][0]["rows"][0]["narration"] = CHANGED
    return first, put(root, later)


class Asked:
    """The settled fixture with two versions of its explanation and three answers: the
    drafter's at the second row of part two, viewers' at its first row (filed later, so row
    order and filing order disagree), and one held back because its row was changed."""

    def __init__(self, tmp: Path, keys: dict[str, Path]) -> None:
        root = outline.base(tmp, keys)
        fixture.attest(root, ROOT_NODE, 3)
        write_grouping(root, settled_grouping())
        outline.publish(root)
        hashes = statement_hashes(root)
        self.first, self.head = two_versions(root)
        self.drafter_doc = answer(
            self.first, hashes, row="p2r2", question=Q_DRAFTER, asked_by="drafter",
            text=PROSE_DRAFTER, date="2026-12-03", media="7",
        )  # fmt: skip
        self.viewers_doc = answer(
            self.first, hashes, row="p2r1", question=Q_VIEWERS, asked_by="viewers",
            text=PROSE_VIEWERS, date="2026-12-04", media="8", seconds=75.0,
        )  # fmt: skip
        self.held_doc = answer(
            self.first, hashes, row="p1r1", question=Q_HELD, asked_by="drafter",
            text="It was asked long ago.", date="2026-12-04", media="9",
        )  # fmt: skip
        self.drafter = put_answer(root, self.drafter_doc)
        self.viewers = put_answer(root, self.viewers_doc)
        self.held = put_answer(root, self.held_doc)
        self.root = root
        self.site = Site(root)
        self.page = self.site.page


@pytest.fixture(scope="module")
def keys(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    return make_keys(tmp_path_factory.mktemp("f39-keys"))


@pytest.fixture(scope="module")
def asked(tmp_path_factory: pytest.TempPathFactory, keys: dict[str, Path]) -> Iterator[Asked]:
    yield Asked(tmp_path_factory.mktemp("f39-asked"), keys)


def words(html: str) -> str:
    return outline.plain(html)


def part_row(page: str, pid: str) -> str:
    m = re.search(rf'<li[^>]* data-part="{pid}".*?</li><!-- part -->', page, re.S)
    assert m is not None, f"the page has no part {pid}"
    return m.group(0)


def answer_block(page: str, digest: str) -> str:
    m = re.search(
        rf'<li class="q-item"[^>]* data-answer="{digest}".*?</li><!-- answer -->', page, re.S
    )
    assert m is not None, f"the page does not list answer {digest[:12]}"
    return m.group(0)


def attr(tag_html: str, name: str) -> str | None:
    m = re.search(rf' {name}="([^"]*)"', tag_html.split(">", 1)[0])
    return m.group(1) if m else None


def record_fold(page: str) -> str:
    return page[page.index('<details class="settled-fold" id="record"') :]


# --- the reader's answer reaches the page -----------------------------------------------------


def test_the_view_holds_what_the_shared_reader_shows(asked: Asked) -> None:
    shown = asked.site.tv.answers
    assert shown is not None
    assert {s.answer.hash: (s.part, s.row) for s in shown.at} == {
        asked.drafter: ("p2", "p2r2"),
        asked.viewers: ("p2", "p2r1"),
    }
    assert [(h.answer.hash, h.why) for h in shown.held] == [(asked.held, answers.HELD_CHANGED)]


def test_a_target_that_plays_no_explanation_reads_no_answers(
    tmp_path: Path, keys: dict[str, Path]
) -> None:
    root = outline.base(tmp_path, keys)
    write_grouping(root, settled_grouping())
    outline.publish(root)
    hashes = statement_hashes(root)
    version = put(root, record(hashes))
    put_answer(
        root,
        answer(version, hashes, row="p2r1", question=Q_VIEWERS, asked_by="viewers",
               text=PROSE_VIEWERS, date="2026-12-04", media="8"),
    )  # fmt: skip
    s = Site(root)
    assert s.tv.explanation is None, "guard: the root is open, so no video is played"
    assert s.tv.answers is None
    assert Q_VIEWERS not in s.page and "q-item" not in s.page


# --- under each part, with no script (R8) -----------------------------------------------------


def test_each_part_lists_its_answers_in_row_order(asked: Asked) -> None:
    video = view(asked.page, "video")
    two = part_row(video, "p2")
    listed = re.findall(r'<li class="q-item"[^>]* data-answer="([0-9a-f]{64})"', two)
    assert listed == [asked.viewers, asked.drafter], "the first row's answer first"
    assert "q-item" not in part_row(video, "p1"), "the held answer is not shown at its row"
    assert video.count('class="q-item"') == 2


def test_an_answer_says_who_asked_and_that_nobody_signed_it(asked: Asked) -> None:
    video = view(asked.page, "video")
    drafter, viewers = answer_block(video, asked.drafter), answer_block(video, asked.viewers)
    assert Q_DRAFTER in words(drafter) and Q_VIEWERS in words(viewers)
    assert "A question the drafter expected" in words(drafter)
    assert "Asked by viewers" in words(viewers)
    assert "Asked by viewers" not in words(drafter)
    assert "the drafter expected" not in words(viewers)
    for block in (drafter, viewers):
        said = words(block)
        assert "An AI system drafted this answer" in said
        assert "Not signed. It may be wrong." in said
        assert escape(DRAFTED_WITH) in block and DRAFTED_WITH not in block
    # R15: no count of askers comes from the record
    assert not re.search(r"\d+ (?:people|person|viewers?) (?:asked|have)", words(video))
    assert "steward notified" not in words(video)


def test_an_answer_names_no_model_it_was_not_drafted_with(asked: Asked) -> None:
    """``drafted_with`` is null for a person's own script; the page then names the writer and
    says the pictures were drawn by an AI system, since every answer clip's screens are
    (F40-Q29, the owner's ruling of 2026-12-07)."""
    shown = next(s for s in asked.site.tv.answers.at if s.answer.hash == asked.viewers)  # type: ignore[union-attr]
    own = replace(
        shown, answer=replace(shown.answer, doc={**shown.answer.doc, "drafted_with": None})
    )
    page = settled.Settled(render.Renderer(asked.site.site, repo_url=outline.REPO), asked.site.tv)
    said = words(page.answer_html(own))
    assert "Words by opn-studio; an AI system drew the pictures" in said
    assert "drafted" not in said.casefold() and "no model named" not in said
    assert "Not signed. It may be wrong." in said


def test_an_answer_s_prose_is_escaped_and_handed_to_the_maths_renderer(asked: Asked) -> None:
    block = answer_block(view(asked.page, "video"), asked.drafter)
    prose = re.search(r'<div class="q-prose">(.*?)</div>', block, re.S)
    assert prose is not None
    body = prose.group(1)
    assert body.count("<p>") == 2, "one paragraph for each of the record's"
    assert INJECTION not in block and escape(INJECTION) in body
    for para in re.findall(r"<p>(.*?)</p>", body, re.S):
        assert para.startswith('<span class="math">') and para.endswith("</span>")
    assert "$p \\land q$" in body, "the TeX is left for the renderer, inside a marked element"
    assert "Together they give the statement at the top." in words(body)
    question = re.search(r'<p class="q-question">(.*?)</p>', block, re.S)
    assert question is not None and question.group(1).startswith('<span class="math">')


def test_an_answer_s_rows_are_a_transcript_with_context_marked(asked: Asked) -> None:
    block = answer_block(view(asked.page, "video"), asked.drafter)
    rows = re.findall(r'<li data-arow="(r\d)">(.*?)</li>', block, re.S)
    assert [r for r, _ in rows] == ["r1", "r2"]
    assert "Suppose there were only one lemma." in words(rows[0][1])
    assert f'<span class="watch-context">{settled.CONTEXT}</span>' in rows[0][1]
    assert "watch-context" not in rows[1][1]
    assert 'data-row="r1"' not in block, "the video's own transcript rows are not confused"


def test_an_answer_links_its_clip_and_carries_what_the_script_needs(asked: Asked) -> None:
    video = view(asked.page, "video")
    for digest, doc, row in (
        (asked.drafter, asked.drafter_doc, "p2r2"),
        (asked.viewers, asked.viewers_doc, "p2r1"),
    ):
        block = answer_block(video, digest)
        media = doc["media"]
        assert f'<a class="q-clip" href="/media/{media["video"]}.mp4">' in block
        assert attr(block, "id") == f"answer-{digest[:12]}"
        assert attr(block, "data-part") == "p2" and attr(block, "data-row") == row
        assert attr(block, "data-manifest") == media["manifest"]
        assert attr(block, "data-video") == f"/media/{media['video']}.mp4"
        assert attr(block, "data-captions") == f"/media/{media['captions']}.vtt"
        assert float(attr(block, "data-seconds") or 0) == media["seconds"]
    assert "Watch the answer · 0:31" in words(answer_block(video, asked.drafter))
    assert "Watch the answer · 1:15" in words(answer_block(video, asked.viewers))
    assert "http" not in answer_block(video, asked.drafter), "never a hostname in a page"


def test_the_questions_block_lists_every_answer_by_part(asked: Asked) -> None:
    video = view(asked.page, "video")
    m = re.search(r'<div class="q-panel".*?</div><!-- /questions -->', video, re.S)
    assert m is not None, "the video view has no Questions block"
    block = m.group(0)
    assert attr(block, "data-target") == TARGET
    assert attr(block, "data-explanation") == asked.head
    assert "hidden" not in block.split(">", 1)[0], "with answers it is read without script"
    assert "Questions on this video · 2" in words(block)
    assert "The two lemmas" in words(block)
    hrefs = re.findall(r'<a href="#(answer-[0-9a-f]{12})">(.*?)</a>', block, re.S)
    assert [h for h, _ in hrefs] == [f"answer-{asked.viewers[:12]}", f"answer-{asked.drafter[:12]}"]
    assert [words(t).strip() for _, t in hrefs] == [Q_VIEWERS, Q_DRAFTER]
    for anchor, _ in hrefs:
        assert video.count(f'id="{anchor}"') == 1
    # F39-T10 (R16) moved it from under the player's notice to its own column beside the player
    assert (
        video.index('class="watch-transcript"')
        < video.index('class="watch-side"')
        < video.index('class="q-panel"')
        < video.index('class="watch-list"')
    ), "in its own column, between the player's and the parts"


def test_a_video_with_no_answers_keeps_an_empty_block_for_the_script(
    tmp_path: Path, keys: dict[str, Path]
) -> None:
    root = outline.base(tmp_path, keys)
    fixture.attest(root, ROOT_NODE, 3)
    outline.publish(root)
    put(root, record(statement_hashes(root)))
    s = Site(root)
    assert s.tv.answers is not None and not s.tv.answers.at and not s.tv.answers.held
    block = re.search(r'<div class="q-panel"[^>]*>.*?</div><!-- /questions -->', s.page, re.S)
    assert block is not None
    assert " hidden" in block.group(0).split(">", 1)[0], "nothing to read without script"
    assert "q-item" not in s.page and "q-held" not in s.page


# --- held back (R3) ---------------------------------------------------------------------------


def test_an_answer_held_back_is_listed_in_the_record_fold_with_the_reason(asked: Asked) -> None:
    assert Q_HELD not in view(asked.page, "video")
    fold = record_fold(asked.page)
    m = re.search(r'<ul class="q-held">(.*?)</ul>', fold, re.S)
    assert m is not None, "the record fold does not list the held answer"
    items = re.findall(r"<li>(.*?)</li>", m.group(1), re.S)
    assert len(items) == 1
    said = words(items[0])
    assert Q_HELD in said
    assert "the line it answers was changed in a later version of the explanation" in said
    assert asked.page.count(Q_HELD) == 1
    for shown in (Q_DRAFTER, Q_VIEWERS):
        assert shown not in fold, "an answer shown beside the video is not listed as held"


# --- the fence, the words, the links, the policy (R13) ----------------------------------------


def test_nothing_of_a_question_is_above_the_fence_or_in_the_checked_box(asked: Asked) -> None:
    page = asked.page
    fence = page.index('class="fence"')
    above = page[:fence]
    box = re.search(r'<section class="checked".*?</section>', page, re.S)
    assert box is not None and box.end() < fence
    for needle in ('class="q-', "data-answer", Q_DRAFTER, Q_VIEWERS, Q_HELD, "/media/"):
        assert needle not in above, needle
    assert page.index('class="q-panel"') > page.index("<video") > fence


def test_no_raw_id_or_rule_number_in_what_the_reader_reads(asked: Asked) -> None:
    video = words(view(asked.page, "video"))
    held = re.search(
        r'<details class="record-fold" id="answers-held">.*?</details>', asked.page, re.S
    )
    assert held is not None
    for said in (video, words(held.group(0))):
        for digest in (asked.drafter, asked.viewers, asked.held, asked.first, asked.head):
            assert digest not in said and digest[:12] not in said
        assert not re.search(r"\b(?:D-\d+|F\d+-[A-Z]+\d+|v\d\.\d+)\b", said), "a rule number"
        for word in ("node", "gate", "mapping", "p2r1", "p2r2"):
            assert not re.search(rf"\b{word}\b", said), word
        for media in ("7" * 63, "8" * 63, "9" * 63):
            assert media not in said


def test_a_clip_s_link_passes_the_checker_and_an_invented_one_does_not(asked: Asked) -> None:
    """The media store is not among the generated files, so a link into it is allowed only when
    a record the site read names that file; the renderer cannot invent one."""
    files = asked.site.files
    clip = f"/media/{asked.drafter_doc['media']['video']}.mp4"
    assert f'href="{clip}"' in files[PAGE], "guard: the page links the clip"
    invented = "/media/" + "0" * 64 + ".mp4"
    page = {PAGE: f'<a href="{clip}">a</a><a href="{invented}">b</a>'}
    problems = links.check(page, repo_url=outline.REPO, stored=frozenset({clip}))
    assert problems == [f"{PAGE}: internal link {invented} does not resolve"]


def test_the_served_policy_fits_what_the_questions_need(asked: Asked) -> None:
    """The script asks the service for viewers' questions and the site's own origin for each
    clip and its manifest; the page posts no form and carries no inline handler or style."""
    d = directives(served_policy("https://api.example.org"))
    assert d["connect-src"] == ["'self'", "https://api.example.org"]
    assert d["media-src"] == ["'self'"] and d["script-src"] == ["'self'"]
    assert d["form-action"] == ["'none'"] and d["style-src"] == ["'self'"]
    video = view(asked.page, "video")
    assert "<form" not in video
    for block in re.findall(r'<li class="q-item".*?</li><!-- answer -->', video, re.S):
        assert not re.search(r'\son\w+="| style="', block)


# --- the script (F39-T5), as far as a run with no browser can hold it ---------------------------
# What the script does is driven in a browser (test_f39_questions_browser.py), which the fast
# tier does not run. These hold the three facts about it that need none.


def test_the_questions_script_is_shipped_and_loads_after_the_video_s(asked: Asked) -> None:
    watch = '<script src="/watch.js"></script>'
    questions = '<script src="/questions.js"></script>'
    assert asked.page.count(questions) == 1
    assert asked.page.index(watch) < asked.page.index(questions), "it waits on the video's script"
    assert "questions.js" in asked.site.files and "window.OPNWatch" in asked.site.files["watch.js"]


def test_a_page_with_no_video_loads_no_questions_script(
    tmp_path: Path, keys: dict[str, Path]
) -> None:
    root = outline.base(tmp_path, keys)
    write_grouping(root, settled_grouping())
    outline.publish(root)
    put(root, record(statement_hashes(root)))
    s = Site(root)
    assert s.tv.explanation is None, "guard: the root is open, so no video is played"
    assert "/questions.js" not in s.page


def test_the_questions_script_writes_text_and_never_markup(asked: Asked) -> None:
    """A viewer's question and the service's words reach the page as text. The script has no
    way to write markup from a string at all; what it reuses of the page it copies as nodes."""
    source = asked.site.files["questions.js"]
    for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(",
                 "new Function", "srcdoc", "javascript:"):  # fmt: skip
        assert sink not in source, sink
    assert "textContent" in source and "cloneNode(true)" in source
