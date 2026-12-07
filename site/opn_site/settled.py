"""F36-T7, T8 (D-37, D-3 v3.54; the owner's feedback of 2026-12-03): a settled problem's page.

One page with one head: the statement, one status line, the box the network vouches for beside the
drafter's, then the dashed fence, then the paper and the video as two views under one switch. The
paper is first and is what the page opens on; the script only hides the view not chosen, so
without it both are read in order. What the problem page shows while a problem is open (the
routes, the review, the record) is folded beneath.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from opn_site import explained, paper_view
from opn_site.paper_view import esc, words

if TYPE_CHECKING:
    from opn_gate import answers
    from opn_site.model import TargetView
    from opn_site.render import Renderer

CONTEXT = "Context, not from the checked proof."
#: F39-R8, R15: who asked, as the record says it; never a count, which only the service knows.
ASKED = {"drafter": "A question the drafter expected", "viewers": "Asked by viewers"}
UNSIGNED = "Not signed. It may be wrong."


def clock(seconds: float) -> str:
    """``7:07``: whole seconds, as the player's own clock shows them."""
    return f"{int(seconds) // 60}:{int(seconds) % 60:02d}"


class Settled:
    def __init__(self, r: Renderer, tv: TargetView) -> None:
        self.r, self.tv = r, tv
        self.reading = r.paper_reading(tv) if tv.groupings is not None else None
        self.told = (
            explained.read(self.reading.doc, tv.explanation.doc)
            if self.reading is not None and tv.explanation is not None
            else None
        )
        self.paper = (
            paper_view.Page(r, tv, tv.groupings, self.reading, self.told)
            if self.reading is not None and tv.groupings is not None
            else None
        )
        #: F39-R8: part id -> the answers shown at its rows, in the order the video speaks them
        self.asked: dict[str, list[answers.Shown]] = {}
        if tv.explanation is not None and tv.answers is not None:
            spoken = [
                str(row["id"])
                for part in tv.explanation.doc.get("parts") or []
                for row in part.get("rows") or []
            ]
            order = {rid: n for n, rid in enumerate(spoken)}
            for shown in sorted(tv.answers.at, key=lambda s: order.get(s.row, len(order))):
                self.asked.setdefault(shown.part, []).append(shown)

    # -- the head --

    def status_line(self) -> str:
        """The stages, then one sentence: what kind of result this is, and what is still open
        about the statement itself."""
        tv, r = self.tv, self.r
        if tv.calibration:
            authors = [str(a) for d in self.reading.doc["documents"] for a in d["authors"]] if (
                self.reading is not None
            ) else []  # fmt: skip
            by = f" ({esc(', '.join(dict.fromkeys(authors)))})" if authors else ""
            said = f"A known result{by}, formalized here to test the pipeline"
        elif tv.stewards:
            said = f"Stewarded by {', '.join(r.steward_named(tv, s) for s in tv.stewards)}"
        elif r.takes_steward(tv):
            said = f'No steward yet (<a href="{esc(r.steward_path(tv.target_id))}">steward it</a>)'
        else:
            said = "Settled on the record"
        review = ""
        if r.statement_unchecked(tv):
            state = str((tv.review or {}).get("state") or "none")
            what = "The review" if state != "none" else "A review"
            if tv.review_records is not None:
                what = f'<a href="{esc(r.review_path(tv.target_id))}">{what}</a>'
            review = (
                f". {what} of its statement is still open: what is proved is the Lean, and nobody "
                "has signed that the Lean says what the problem asks"
            )
        open_ = r.open_count(tv)
        more = (
            f' {open_} statement{"" if open_ == 1 else "s"} proposed under it '
            f'{"is" if open_ == 1 else "are"} <a href="#not-on-route">still open</a>.'
            if open_
            else ""
        )  # fmt: skip
        tutorial = r.target_claimable(tv) if r.is_tutorial(tv) else ""
        return (
            f'<p class="status-line">{r.stage_mark(tv, worded=True)} {r.imported_mark(tv)}'
            f"<span>{said}{review}.{more}</span></p>{tutorial}"
        )

    def head(self) -> str:
        r, tv = self.r, self.tv
        kicker = " · ".join(p for p in (r.problem_kicker(tv), "settled") if p)
        root = tv.nodes.get(tv.root)
        if self.paper is None:
            h1, under, credit = r.informal_words(tv), "", ""
            checked, drafted = paper_view.checked_box(r, tv, tv.root), ""
        else:
            lead = self.paper.lead()
            gid = str(lead["id"]) if lead else None
            what = f"{self.paper.name(gid)}, in" if gid else "In"
            same = str(self.reading.doc["leads"]) == tv.root if self.reading else True
            stated = (
                " It is the problem&rsquo;s own statement."
                if same or root is None
                else f" The problem&rsquo;s own statement: {self.paper.node_words(tv.root)}."
            )
            h1 = self.paper.headline()
            under = (
                f'<p class="root-line"><span class="head-note">{what} the drafter&rsquo;s words, '
                f"which nothing checked.</span>{stated}</p>"
            )
            credit = self.paper.credit(state=False) + self.paper.import_line()
            checked, drafted = self.paper.checked(), self.paper.drafter()
        zones = self.zone(
            "checked",
            "Checked by the network",
            "The Lean statement, its proof record and definitions",
            checked,
        )
        if drafted:
            zones += self.zone(
                "drafted",
                "Read by the drafter. Not checked",
                "The verdict and the results, one label each",
                drafted,
            )
        return (
            '<section class="paper-top settled-top">'
            f'<p class="crumbs"><a href="/problems/">Problems</a> / {esc(tv.target_id)}</p>'
            f'<p class="kicker">{kicker}</p><h1 class="informal-big">{h1}</h1>{under}'
            f"{self.status_line()}{credit}"
            f'<div class="two-boxes">{zones}</div></section>'
        )

    @staticmethod
    def zone(kind: str, title: str, says: str, box: str) -> str:
        return (
            f'<details class="zone zone-{kind}"><summary><span class="zone-t">{title}</span> '
            f'<span class="zone-s">{says}</span></summary>{box}</details>'
        )

    # -- the two views --

    def switch(self) -> str:
        ex = self.tv.explanation
        assert ex is not None
        seconds = clock(float(ex.doc["media"]["seconds"]))
        return (
            '<div class="view-switch" hidden><span role="tablist" aria-label="The paper or the '
            'video"><button type="button" role="tab" id="tab-paper" aria-controls="paper" '
            'aria-selected="true">The paper</button><button type="button" role="tab" '
            'id="tab-video" aria-controls="video" aria-selected="false"><span aria-hidden="true">▶'
            f"</span> The video · {seconds}</button></span>"
            '<span class="switch-says" data-paper="One click to the video, at the passage you are '
            'reading." data-video="One click back to the paper, at the part that is playing.">One '
            "click to the video, at the passage you are reading.</span></div>"
        )

    def paper_html(self) -> str:
        assert self.paper is not None
        return f'<div class="view" id="paper">{self.paper.after_fence()}</div><!-- /paper -->'

    def part_row(self, part: dict[str, Any]) -> str:
        """One part: its title, what it says, and the passage it explains under the paper's own
        name for it, with the label the paper's side gives that passage."""
        pid = str(part["id"])
        found = self.told.groups_of.get(pid, []) if self.told is not None else []
        paper = self.paper
        if paper is not None and self.told is not None and pid in self.told.summary:
            where = (
                f'<p class="watch-about">in the paper: the {len(found)} passages named above '
                '<span class="st st-summary">Summary</span></p>'
            )
        elif paper is not None and found:
            where = "".join(
                '<p class="watch-about">in the paper: '
                f'<a href="#group-{esc(g)}">{paper.name(g)}</a> {paper.label(g)}'.rstrip()
                + "</p>"
                for g in found
            )
        else:
            told = [self.tv.nodes.get(str(s["id"])) for s in part.get("statements") or []]
            named = "; ".join(self.statement_words(nv.node_id) for nv in told if nv is not None)
            lead = "not a passage of the paper" if paper is not None else "about"
            where = (
                f'<p class="watch-about">{lead}: {named}</p>'
                if named
                else '<p class="watch-about">In a steward&rsquo;s own words.</p>'
            )
        rows = part.get("rows") or []
        aside = [row for row in rows if row.get("context")]
        mark = (
            ""
            if not aside
            else f'<p><span class="watch-context">{CONTEXT}</span></p>'
            if len(aside) == len(rows)
            else '<p><span class="watch-context">In part context, not from the checked proof.'
            "</span></p>"
        )
        asked = self.asked.get(pid, [])
        questions = (
            f'<div class="q-static"><p class="q-head">Questions in this part · {len(asked)}</p>'
            f'<ul class="q-list">{"".join(self.answer_html(a) for a in asked)}</ul></div>'
            if asked
            else ""
        )
        return (
            f'<li id="part-{esc(pid)}" data-part="{esc(pid)}"><p class="watch-part-head">'
            f'<strong class="watch-part-title">{words(str(part["title"]))}</strong></p>'
            f'<p class="watch-says">{words(str(part["says"]))}</p>{where}{mark}{questions}'
            "</li><!-- part -->"
        )

    def statement_words(self, nid: str) -> str:
        """A statement's own name, linked; its id only where the record gives it no name."""
        nv = self.tv.nodes[nid]
        name = self.r.node_label(nv)
        href = esc(self.r.node_path(self.tv.target_id, nid))
        return f'<a href="{href}">{words(name) if name else esc(nid)}</a>'

    # -- questions on the video (F39) --

    def answer_html(self, shown: answers.Shown) -> str:
        """F39-R8, R15: one answer on the record, read whole with no script: the question, who
        asked as the record says it, who signed it or that nobody has (F40-R20), the prose, the
        clip's rows as a transcript and a plain link to the clip. Its data attributes are what the
        page's script
        needs to play the clip in the player's place: the hash, where it is pinned, the manifest's
        hash (checked before any time is used, R11) and the media paths."""
        a = shown.answer
        doc = a.doc
        drafted = doc.get("drafted_with")
        label = (
            "An AI system drafted this answer, and a synthetic voice reads it. Drafted with "
            f'<span class="watch-model">{esc(drafted)}</span>.'
            if drafted
            # F40-Q29: a person's own words; every answer clip's pictures are drawn by the
            # studio's model, so the page says so
            else f"Words by {esc(doc.get('author'))}; an AI system drew the pictures, and "
            "a synthetic voice reads it."
        )
        prose = "".join(
            f"<p>{words(p.strip())}</p>"
            for p in re.split(r"\n\s*\n", str(doc["text"]))
            if p.strip()
        )
        rows = "".join(
            f'<li data-arow="{esc(row["id"])}">'
            + (f'<span class="watch-context">{CONTEXT}</span> ' if row.get("context") else "")
            + f'<span class="watch-line">{words(str(row["narration"]))}</span></li>'
            for row in doc.get("rows") or []
        )
        seconds = float(a.media["seconds"])
        video = "/" + a.media_path("video")
        # F40-R20: an answer says who signed it, as the explanation above it does, or that
        # nobody has. A signature is a steward's or curator's word that they read and watched
        # the answer; the page never says the network checked one.
        signers = self.tv.answer_signers.get(a.hash, [])
        signed_by = f"Signed by {esc(', '.join(signers))}."
        beside = (
            f'<span class="q-signed">{signed_by}</span>'
            if signers
            else f'<span class="q-unsigned">{UNSIGNED}</span>'
        )
        lead = (
            f"<strong>{signed_by}</strong>"
            if signers
            else f"<strong>{paper_view.COMMENTARY}.</strong> {UNSIGNED}"
        )
        return (
            f'<li class="q-item" id="answer-{esc(a.hash[:12])}" data-answer="{esc(a.hash)}" '
            f'data-part="{esc(shown.part)}" data-row="{esc(shown.row)}" '
            f'data-asked="{esc(doc["asked_by"])}" '
            f'data-manifest="{esc(a.media["manifest"])}" data-video="{esc(video)}" '
            f'data-captions="{esc("/" + a.media_path("captions"))}" data-seconds="{seconds}">'
            f'<p class="q-question">{words(str(doc["question"]))}</p>'
            f'<p class="q-who"><span class="q-asked">{ASKED[str(doc["asked_by"])]}</span>. '
            f"{beside}</p>"
            f'<p class="q-acts"><a class="q-clip" href="{esc(video)}">Watch the answer · '
            f"{clock(seconds)}</a></p>"
            '<details class="q-read"><summary>Read the answer</summary><div class="q-body">'
            f'<p class="notice q-notice">{lead} '
            f'{label}</p><div class="q-prose">{prose}</div>'
            f'<p class="q-rows-label">What the clip says</p><ol class="q-rows">{rows}</ol>'
            "</div></details></li><!-- answer -->"
        )

    def questions_block(self) -> str:
        """The block the page's script turns into the questions panel. With no script it lists
        every answer shown, by part, each a link to where it stands under its part; with no answer
        on the record it is empty and hidden, since a viewer's question is read by script alone."""
        ex, tv = self.tv.explanation, self.tv
        assert ex is not None
        titles = {str(p["id"]): str(p["title"]) for p in ex.doc.get("parts") or []}
        n = sum(len(found) for found in self.asked.values())
        listed = "".join(
            f'<li><span class="q-part">{words(titles[pid])}</span><ul>'
            + "".join(
                f'<li><a href="#answer-{esc(s.answer.hash[:12])}">'
                f"{words(str(s.answer.doc['question']))}</a></li>"
                for s in self.asked[pid]
            )
            + "</ul></li>"
            for pid in titles
            if pid in self.asked
        )
        body = (
            f'<h3 class="q-title">Questions on this video · {n}</h3>'
            f'<ol class="q-index">{listed}</ol>'
            if n
            else ""
        )
        return (
            f'<div class="q-panel" id="questions" data-target="{esc(tv.target_id)}" '
            f'data-explanation="{esc(ex.hash)}"{"" if n else " hidden"}>{body}</div>'
            "<!-- /questions -->"
        )

    def held(self) -> str:
        """F39-R3: the answers on the record that the page does not show beside the video, each
        with its question and the reader's reason, for the record fold."""
        found = self.tv.answers.held if self.tv.answers is not None else []
        if not found:
            return ""
        items = "".join(
            f'<li><span class="q-question">{words(str(h.answer.doc["question"]))}</span> '
            f'<span class="q-why">Not shown beside the video: {esc(h.why)}.</span></li>'
            for h in found
        )
        return (
            '<details class="record-fold" id="answers-held"><summary><h3>Answers to questions, '
            f'held back</h3></summary><ul class="q-held">{items}</ul></details>'
        )

    def video_html(self) -> str:
        """F38-R6, R7, on the settled page: the video is the site's own ``/media/`` file, named by
        the hash the merged record names. ``watch.js`` checks the manifest's hash before it uses a
        time from it, and hides the player when it differs (R8)."""
        ex = self.tv.explanation
        assert ex is not None
        doc = ex.doc
        drafted = doc.get("drafted_with")
        label = (
            "An AI system drafted this explanation, and a synthetic voice reads it. Drafted with "
            f'<span class="watch-model">{esc(drafted)}</span>.'
            if drafted
            else f"Drafted by {esc(doc.get('author'))}, with no model named; "
            "a synthetic voice reads it."
        )
        signed = (
            f"<strong>Signed by {esc(', '.join(ex.signers))}.</strong>"
            if ex.signers
            else f"<strong>{paper_view.COMMENTARY}.</strong> {UNSIGNED}"
        )
        rows = "".join(
            f'<li data-row="{esc(row["id"])}">'
            + (f'<span class="watch-context">{CONTEXT}</span> ' if row.get("context") else "")
            + f'<span class="watch-line">{words(str(row["narration"]))}</span></li>'
            for part in doc.get("parts") or []
            for row in part.get("rows") or []
        )
        length = clock(float(doc["media"]["seconds"]))
        title = words(str(doc.get("title")))
        parts = "".join(self.part_row(p) for p in doc.get("parts") or [])
        return (
            '<div class="view" id="video">'
            f'<section class="watch" id="watch" data-manifest="{esc(doc["media"]["manifest"])}"'
            f' data-seconds="{float(doc["media"]["seconds"])}">'
            f'<h2 id="watch-heading">The video</h2>'
            '<div class="watch-grid"><div class="watch-main"><div class="watch-player">'
            f'<video controls preload="metadata" src="{esc(ex.media_path("video"))}">'
            '<track kind="captions" srclang="en" label="English" default '
            f'src="{esc(ex.media_path("captions"))}"></video>'
            f'<button type="button" class="watch-card" hidden><span class="card-title">{title}'
            f'</span><span class="card-play"><span aria-hidden="true">▶</span> Play · {length}'
            "</span></button></div>"
            '<div class="watch-segments" aria-hidden="true" hidden></div>'
            '<p class="watch-caption" hidden></p>'
            '<p class="watch-unavailable" hidden>The video is unavailable.</p>'
            f'<p class="notice watch-notice">{signed} {label}</p>'
            '<details class="watch-transcript"><summary>Transcript</summary>'
            f"<ol>{rows}</ol></details></div>"
            # F39-T10 (R16): the questions have the column beside the player, as the design has
            # them; the parts list runs under the player. A phone reads the three in this order.
            f'<div class="watch-side">{self.questions_block()}</div>'
            f'<div class="watch-list"><p class="col-label">The video, part by part'
            f"{' · the same labels as the paper' if self.paper is not None else ''}</p>"
            f'<ol class="watch-parts">{parts}</ol></div></div></section></div><!-- /video -->'
        )

    # -- the page --

    def views(self) -> str:
        what = (
            "the paper and the video"
            if self.paper is not None and self.tv.explanation is not None
            else "the paper, and the drafter&rsquo;s reading of it against the Lean"
            if self.paper is not None
            else "the video"
        )
        out = (
            f'<p class="fence">From here: {what}. {paper_view.COMMENTARY}. '
            "Not checked by any program.</p>"
        )
        if self.paper is not None and self.tv.explanation is not None:
            out += self.switch()
        if self.paper is not None:
            out += self.paper_html()
        if self.tv.explanation is not None:
            out += self.video_html()
        return f'<div class="views">{out}</div>'

    def html(self, parts: dict[str, str]) -> str:
        """``parts`` are the problem page's own pieces (``templates/settled.html``)."""
        # "proved" only when it is true of everything listed there
        other = (
            "Other statements, not on the route to the proof"
            if self.r.open_count(self.tv)
            else "Other results proved along the way"
        )
        listed = [
            ("proof", "How it was proved, statement by statement", parts["proof"]),
            ("not-on-route", other, parts["off_route"]),
            ("statement", "The statement and its review", parts["statement"]),
            ("record", "Record", parts["record"]),
        ]
        shown = [(i, t, h) for i, t, h in listed if h.strip()]
        folds = "".join(
            f'<details class="settled-fold" id="{i}"><summary><h2><span class="sec">§{k}</span> {t}'
            f"</h2></summary>{headless(h)}</details>"
            for k, (i, t, h) in enumerate(shown, 1)
        )
        return f"{self.head()}{self.views()}{folds}"


def headless(html: str) -> str:
    """A section whose heading is now its fold's: that ``h2`` is taken off, and the numbers the
    open problem's page gives the headings left inside, which the folds number again."""
    out = re.sub(
        r'<h2 id="(?:proof|not-on-route|statement|record)".*?</h2>', "", html, count=1, flags=re.S
    )
    return re.sub(r'<span class="sec">§\d</span> ', "", out)
