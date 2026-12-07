"""F40-T6 (R11, R16, R17; D-36 v3.57): the Steward Studio's page, ``/problems/<id>/studio/``.

Written for every target whose page plays an explanation. What this module writes is a shell and
nothing else: who may use the page, the video's parts and the lines they speak (the merged
record, already public on the problem's page), the fixed words of the controls, and what a
signature stands for. It names no question, no draft and no clip. ``static/studio.js`` asks the
service who is signed in and, only for a steward of the problem or a curator, fills the three
columns; until then the columns and the sign step are hidden, and with no script or no service
they stay so (C7).

The page keeps the site's content policy: classes from ``site.css``, no inline style, no inline
script, no form. The address of the service is the page frame's configuration (``session.js``),
never written here.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from opn_gate import answers, explanations
from opn_site.paper_view import esc, words

if TYPE_CHECKING:
    from opn_site.model import TargetView
    from opn_site.render import Renderer

#: R14: the four one-tap requests, in the design's order. The script sends each as a request in
#: words that names the row in view.
TAPS = ("Slow down here", "Add an example", "Cut this", "Explain more")
#: R14: a request in words is at most this long (the service refuses a longer one).
ASK_MAX = 500
WORKING = "Working on it. This takes a few minutes."
NO_SERVICE = (
    "This copy of the site was built without the network&rsquo;s service, so the Studio cannot "
    "open here."
)


def part_item(n: int, part: dict[str, Any]) -> str:
    """One part of the video, to place questions against: its number, its title, and the lines
    it speaks (hidden; the script quotes the one a question is pinned to)."""
    rows = "".join(
        f'<li data-row="{esc(row["id"])}">{words(str(row["narration"]))}</li>'
        for row in part.get("rows") or []
    )
    return (
        f'<li data-part="{esc(part["id"])}"><p class="studio-part-head">'
        f'<span class="studio-part-n">{n}</span>'
        f'<span class="studio-part-title">{words(str(part["title"]))}</span></p>'
        f'<ol class="studio-part-rows" hidden>{rows}</ol>'
        '<ul class="studio-part-qs"></ul></li>'
    )


def left(doc: dict[str, Any]) -> str:
    parts = "".join(part_item(n, p) for n, p in enumerate(doc.get("parts") or [], start=1))
    return (
        '<aside class="studio-col studio-left"><p class="col-label">Parts</p>'
        '<p class="studio-quiet">The video&rsquo;s own parts. Choose one to read what it says '
        "and draws, and to ask for a change to it. The questions viewers asked are under the part "
        "they were asked at.</p>"
        f'<ol class="studio-parts">{parts}</ol></aside>'
    )


def centre() -> str:
    return (
        '<div class="studio-col studio-centre">'
        '<p class="studio-empty">Choose a part of the video to read and change it, or a question '
        "to read its draft answer. Nothing is published until a steward or curator has watched "
        "what changed and signed it.</p>"
        '<p class="form-error studio-open-out" role="alert"></p>'
        '<div class="studio-draft" hidden></div>'
        '<p class="receipt studio-published" role="status" hidden></p></div>'
    )


def right() -> str:
    taps = "".join(f'<button type="button" class="chip" data-tap>{esc(t)}</button>' for t in TAPS)
    return (
        '<aside class="studio-col studio-right">'
        '<div class="panel-tabs" role="tablist">'
        '<button type="button" role="tab" data-tab="assistant" aria-selected="false">Assistant'
        "</button>"
        '<button type="button" role="tab" data-tab="questions" aria-selected="true">Viewer '
        'questions<span class="studio-tab-n"></span></button></div>'
        '<div class="studio-panel" data-panel="assistant" hidden>'
        '<p class="studio-quiet">Ask for a change to the draft in view, in words. Each request '
        "is a job: the clip is made again and comes back as a new version.</p>"
        '<p class="studio-none">Open a draft to ask for a change to it.</p>'
        '<ol class="studio-asks"></ol>'
        f'<p class="studio-working" role="status" hidden>{WORKING}</p>'
        '<div class="studio-request" hidden>'
        f'<div class="studio-taps">{taps}</div>'
        '<p class="studio-tap-row"></p>'
        f'<textarea class="input studio-ask" rows="3" maxlength="{ASK_MAX}" '
        'aria-label="A request for a change, in words" '
        'placeholder="Say what to change…"></textarea>'
        f'<p class="studio-ask-foot"><span class="studio-count">0 / {ASK_MAX}</span>'
        '<button type="button" class="btn btn-primary studio-send" disabled>Send</button></p>'
        '<p class="form-error studio-ask-out" role="alert"></p></div></div>'
        '<div class="studio-panel" data-panel="questions">'
        '<p class="studio-quota"></p>'
        '<ul class="studio-questions"></ul></div></aside>'
    )


def sign() -> str:
    """R16: the sign step. Disabled as written; the script enables it when nothing is left. It
    says what a signature on an answer stands for and, hidden until the main video is the draft
    in view (F41-R12), what a signature on the video stands for: each its own fixed sentence."""
    return (
        '<div class="studio-sign" hidden><div class="studio-sign-says">'
        '<p class="studio-sign-for" data-for="answer"><strong>Signing.</strong> Your signature '
        f"says: &ldquo;{esc(answers.AFFIRMATION)}&rdquo; It goes on the record with your GitHub "
        "name, in place of &ldquo;Not signed. It may be wrong.&rdquo; "
        "It does not make the answer checked by the network.</p>"
        '<p class="studio-sign-for" data-for="video" hidden><strong>Signing.</strong> Your '
        f"signature says: &ldquo;{esc(explanations.AFFIRMATION)}&rdquo; It goes on the record "
        "with your GitHub name, and the problem page names you beside the video once it merges. "
        "It does not make the video checked by the network.</p>"
        '<p class="studio-left-label">Left before you can sign:</p>'
        '<ul class="studio-todo"></ul>'
        '<div class="studio-also" hidden><p class="studio-also-label">This answer also answers '
        "(tick any that it does):</p><ul></ul></div></div>"
        '<div class="studio-sign-acts">'
        '<button type="button" class="btn btn-primary studio-publish" disabled>Sign and publish'
        "</button>"
        '<p class="form-error studio-publish-out" role="alert"></p>'
        '<p class="studio-discard-row">'
        '<button type="button" class="q-link studio-discard">Discard this draft</button>'
        '<button type="button" class="btn btn-secondary btn-small studio-discard-yes" hidden>'
        "Yes, discard it</button>"
        '<button type="button" class="btn btn-ghost btn-small studio-discard-no" hidden>'
        "Keep it</button></p></div></div>"
    )


def body(r: Renderer, tv: TargetView) -> str:
    ex = tv.explanation
    assert ex is not None, "the Studio is written only where a video plays"
    home = esc(r.target_path(tv.target_id))
    gate = (
        '<p class="studio-gate" role="status" hidden></p>'
        if r.api_url
        else f'<p class="studio-gate">{NO_SERVICE}</p>'
    )
    return (
        f'<section class="studio" data-studio data-target="{esc(tv.target_id)}" '
        f'data-explanation="{esc(ex.hash)}">'
        '<div class="studio-head">'
        f'<p class="crumbs"><a href="/problems/">Problems</a> / <a href="{home}">'
        f"{esc(tv.target_id)}</a> / studio</p>"
        '<p class="kicker">Steward Studio · the video and answers to viewers&rsquo; questions</p>'
        f'<h1 class="studio-title">{words(str(ex.doc.get("title")))}</h1>'
        '<p class="lead studio-who">This page is for the stewards of this problem and for '
        "curators. Signed in, they read the video part by part and change it, read what viewers "
        "asked about it, review the draft answer to each question, and sign what they publish. "
        "Nobody else is shown a draft."
        f"</p>{gate}</div>"
        f'<div class="studio-grid" hidden>{left(ex.doc)}{centre()}{right()}</div>'
        f"{sign()}</section>"
    )


def page(r: Renderer, tv: TargetView) -> str:
    ex = tv.explanation
    assert ex is not None, "the Studio is written only where a video plays"
    html = body(r, tv)
    frame = r.math_frame(html)
    script = frame.get("script", "") + ('<script src="/studio.js"></script>' if r.api_url else "")
    return r.page(
        f"Studio · {tv.target_id}",
        html,
        renders=[f"targets/{tv.target_id}/{explanations.EXPLANATION_DIR}/{ex.hash}.yaml"],
        head=frame.get("head", ""),
        script=script,
    )
