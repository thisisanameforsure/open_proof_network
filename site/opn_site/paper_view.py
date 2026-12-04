"""F36-T5 (D-37): a settled proof beside its paper, at ``/problems/<id>/paper/``.

Two zones. *Checked by the network* holds the network's own Lean and the facts a program
established, and nothing of anyone's reading. Everything else is the drafter's: the labels, the
counts, the comparisons, read off one grouping record (``grouping/v2``) and shown as commentary.

Every label is a word computed from the record by ``label_of`` and every count by ``tally``;
nothing on the page or on the problem page counts anything again. Everything from a record or a
paper is escaped. The page is static HTML and reads without JavaScript (math.js sets formulas).
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from html import escape
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Any

from opn_site import explained, prose, tex

if TYPE_CHECKING:
    from opn_site.model import GroupingsView, NodeView, TargetView
    from opn_site.render import Renderer

#: The label a grouping is shown under, signed or not (D-37): a signature confirms a reading.
COMMENTARY = "Commentary, unverified until signed"
#: The page's own footer line: the site's says every result is checked by Lean, and most of this
#: page is a reading, which nothing checks.
MOTTO = (
    "On this page Lean checked the statement in the box “Checked by the network” "
    "and the proofs linked as proved. The labels and comparisons are the drafter's reading."
)
#: A passage with no Lean is folded when it is at least this many lines of the paper's source.
FOLD_LINES = 8

AS_PAPER = "as-paper"
#: Label -> (the words, what they mean), in the order the key and the counts list them.
LABELS: dict[str, tuple[str, str]] = {
    AS_PAPER: (
        "As the paper has it",
        "The Lean covers the passage, and no difference the drafter calls material was found.",
    ),
    "more": (
        "The Lean says more",
        "Stronger or more general than the paper, in a way the drafter calls material.",
    ),
    "route": ("Proved another way", "The Lean gets there by a different argument."),
    "different": (
        "Different definition",
        "The Lean uses another definition, and the drafter calls the difference material.",
    ),
    "both": ("Differs both ways", "The Lean says more in one respect and less in another."),
    "weaker": ("Weaker than the paper", "The Lean proves less than the paper states here."),
    "part": ("In part", "Some of the passage has Lean, some has none."),
    "none": ("Not in the Lean", "The paper says this and the Lean does not prove it."),
    "only": ("Only in the Lean", "Lean with no passage of the paper it corresponds to."),
}
#: A label after a count, where its own words would not read.
COUNTED = {
    "more": "where the Lean says more",
    "different": "with a different definition",
    "both": "differing both ways",
}
KIND_WORDS = {
    "statement": "statement",
    "proof-step": "step of a proof",
    "cited-result": "result the paper cites",
    "definitions": "definitions",
    "plumbing": "plumbing",
    "agent-proposed": "group proposed from the Lean alone",
}
RELATION_WORDS = {
    "equal": "The Lean says the same",
    "stronger": "The Lean is stronger",
    "weaker": "The Lean is weaker",
    "more-general": "The Lean is more general",
    "different-definition": "The Lean uses a different definition",
    "partial": "The Lean proves part of it",
}
BASIS_WORDS = {
    "read": "The drafter read the Lean of this group.",
    "read-in-part": "The drafter read only part of the Lean of this group.",
    "names-only": "The drafter did not read this Lean: the group was guessed from names.",
}
#: Where a licence is stated, printed beside its name (an off-site address the site does not link).
LICENCE_URLS = {"CC-BY-4.0": "https://creativecommons.org/licenses/by/4.0/"}
_LESS = frozenset({"weaker", "partial"})
_MORE = frozenset({"stronger", "more-general"})


def esc(value: object) -> str:
    return escape(str(value), quote=True)


def words(text: str) -> str:
    """Record prose with TeX between dollar signs, escaped, for the same-origin renderer."""
    return f'<span class="math">{prose.inline_statement(text, allowed_urls=frozenset())}</span>'


def quoted(text: str) -> str:
    """A phrase as the paper's source has it: set when its formulas are whole, and shown as source
    when it was cut inside one."""
    outside = re.sub(r"\$[^$]*\$", "", text)
    return f"<code>{esc(text)}</code>" if re.search(r"[\\$_^]", outside) else words(text)


# --- labels and counts ----------------------------------------------------------------------------


def label_of(doc: dict[str, Any], group: dict[str, Any]) -> str | None:  # noqa: PLR0911 — one return a label
    """The group's label, from the record alone; ``None`` for a record that names no paper and for
    a heading that only holds other groups. ``route`` is the label only when nothing lesser is."""
    if not doc["documents"]:
        return None
    if group["coverage"] == "none":
        return "none"
    if group["anchor"] is None:
        return "only"
    if group["coverage"] == "part":
        return "part"
    heading = any(g["parent"] == group["id"] for g in doc["groups"])
    if heading and not group["members"] and group["covered_by"] is None:
        return None
    found = {
        str(c["relation"])
        for c in doc["comparisons"]
        if c["group"] == group["id"] and c["material"] and c["relation"] != "equal"
    }
    less, more = found & _LESS, found & _MORE
    if less and more:
        return "both"
    if "weaker" in less:
        return "weaker"
    if less:
        return "part"
    if group["route"] is not None:
        return "route"
    if "different-definition" in found:
        return "different"
    return "more" if more else AS_PAPER


@dataclass(frozen=True)
class Tally:
    """How many groups carry each label, over the numbered results or over every labelled group."""

    total: int
    by_label: dict[str, int]

    @property
    def as_paper(self) -> int:
        return self.by_label.get(AS_PAPER, 0)

    def words(self, *, skip: str = "") -> str:
        """``4 as the paper has it, 1 weaker than the paper``, in the key's order."""
        return ", ".join(
            f"{self.by_label[k]} {COUNTED.get(k) or text[0].lower() + text[1:]}"
            for k, (text, _) in LABELS.items()
            if self.by_label.get(k) and k != skip
        )


def tally(labels: list[str | None]) -> Tally:
    counted = Counter(k for k in labels if k is not None)
    return Tally(total=sum(counted.values()), by_label=dict(counted))


# --- Lean for reading -----------------------------------------------------------------------------


#: What may hold ``--`` or ``/-`` and is no comment: a quoted name (``«erdos-753--h1»``), a string,
#: a quote character.
_OPAQUE_RE = re.compile(r'«[^»\n]*»|"(?:\\.|[^"\\])*"|\'\\?"\'', re.S)


def without_comments(lean: str) -> str:
    """Lean text with its comments taken out, quoted names and strings kept whole, and the gaps
    the comments leave closed up."""
    out: list[str] = []
    i, depth = 0, 0
    while i < len(lean):
        two = lean[i : i + 2]
        if two == "/-":
            depth, i = depth + 1, i + 2
        elif depth:
            if two == "-/":
                depth, i = depth - 1, i + 2
            else:
                i += 1
        elif two == "--":
            end = lean.find("\n", i)
            i = len(lean) if end < 0 else end
        elif m := _OPAQUE_RE.match(lean, i):
            out.append(m.group(0))
            i = m.end()
        else:
            out.append(lean[i])
            i += 1
    text = re.sub(r"[ \t]+$", "", "".join(out), flags=re.M)
    return re.sub(r"\n{3,}", "\n\n", text).strip("\n")


_SLOT_RE = re.compile(r"\s*:=\s*(?:by\s+)?sorry\s*$")


def statement_lean(lean: str, *, header: bool = True) -> str:
    """A statement's Lean without comments and without the closing ``sorry``, the slot a proof
    fills; ``header=False`` leaves out the import lines as well."""
    text = _SLOT_RE.sub("", without_comments(lean))
    if not header:
        text = re.sub(r"^import [^\n]*\n?", "", text, flags=re.M).strip("\n")
    return text


_INDENTS = 12


def lean_block(text: str) -> str:
    """Lean, one element a line, so a long line wraps under itself and is never cut (the indent is
    a class, not an inline style)."""
    lines = []
    for line in text.splitlines():
        indent = min((len(line) - len(line.lstrip(" "))) // 2, _INDENTS)
        lines.append(f'<span class="ll i{indent}">{esc(line.strip()) or " "}</span>')
    return f'<pre class="lean paper-lean">{"".join(lines)}</pre>'


#: What stands before a statement's own claim: imports, opens, and its name when nothing is bound
#: between the name and the colon.
_NAMED_RE = re.compile(r"^(?:theorem|lemma) +\S+\s*:\s*", re.M)


def statement_parts(lean: str) -> tuple[str, str]:
    """A statement's Lean for reading as (what comes before its claim, the claim); the first is
    empty when the claim cannot be cut off without hiding a binder."""
    text = statement_lean(lean)
    m = _NAMED_RE.search(text)
    if m is None:
        body = re.search(r"^(?:theorem|lemma) ", text, re.M)
        cut = body.start() if body else 0
        return text[:cut].strip("\n"), text[cut:]
    return text[: m.end()].strip(), text[m.end() :]


def defs_used(tv: TargetView, lean: str) -> list[Any]:
    """The ``defs/`` files a statement imports and those they import, each once, in import order."""
    by_module = {
        "Defs." + ".".join(PurePosixPath(d.path.split("/defs/", 1)[1]).with_suffix("").parts): d
        for d in tv.definitions
        if "/defs/" in d.path
    }
    found: list[Any] = []
    seen: set[str] = set()

    def visit(text: str) -> None:
        for module in re.findall(r"^(?:public )?import (Defs\.\S+)", without_comments(text), re.M):
            if module in by_module and module not in seen:
                seen.add(module)
                found.append(by_module[module])
                visit(by_module[module].text)

    visit(lean)
    return found


# --- the paper's text -----------------------------------------------------------------------------


@dataclass(frozen=True)
class Text:
    """A document of the record and, when its source is held and reads, its converted text."""

    doc: dict[str, Any]
    paper: tex.Paper | None = None
    refused: tex.TexError | None = None


def _place(group: dict[str, Any]) -> tex.Place:
    anchor = group["anchor"]
    lines = anchor.get("lines")
    return tex.Place(
        str(group["id"]),
        label=anchor.get("label"),
        lines=(int(lines[0]), int(lines[1])) if lines else None,
        quote=anchor.get("quote"),
    )


def read_text(view: GroupingsView, document: dict[str, Any]) -> Text:
    did = str(document["id"])
    held = view.texts.get(did)
    if held is None or view.shown is None:
        return Text(document)
    places = [
        _place(g) for g in view.shown["groups"] if g["anchor"] and g["anchor"]["document"] == did
    ]
    try:
        paper = tex.convert(held[0], places=places, bbl=held[1], prefix=f"tex-{tex.slug(did)}-")
    except tex.TexError as exc:
        return Text(document, refused=exc)
    return Text(document, paper=paper)


@dataclass(frozen=True)
class Reading:
    """The shown grouping, its documents' texts, and everything the page says in numbers."""

    doc: dict[str, Any]
    texts: tuple[Text, ...]
    labels: dict[str, str | None]
    names: dict[str, str]  # group id -> the number the paper prints for its result
    numbered: tuple[dict[str, Any], ...]
    results: Tally
    passages: Tally


def read(view: GroupingsView) -> Reading | None:
    """The shown grouping as the page reads it; ``None`` when none is shown."""
    doc = view.shown
    if doc is None:
        return None
    texts = tuple(read_text(view, d) for d in doc["documents"])
    names: dict[str, str] = {}
    by_doc = {str(t.doc["id"]): t for t in texts}
    numbered: list[dict[str, Any]] = []
    for g in doc["groups"]:
        anchor = g["anchor"]
        if g["kind"] != "statement" or anchor is None:
            continue
        paper = by_doc[str(anchor["document"])].paper if str(anchor["document"]) in by_doc else None
        if paper is None:  # no text to say which results are numbered: every statement is listed
            numbered.append(g)
            continue
        block = next(
            (b for b in paper.blocks if b.label and b.name and b.label == anchor.get("label")), None
        )
        if block is not None:
            numbered.append(g)
            names[str(g["id"])] = str(block.name)
    labels = {str(g["id"]): label_of(doc, g) for g in doc["groups"]}
    return Reading(
        doc=doc,
        texts=texts,
        labels=labels,
        names=names,
        numbered=tuple(numbered),
        results=tally([labels[str(g["id"])] for g in numbered]),
        passages=tally(list(labels.values())),
    )


def folds(reading: Reading, text: Text) -> dict[int, tuple[int, list[str]]]:
    """First block of each folded run -> (the block after it, the uncovered groups it belongs to).

    A run is a stretch of the paper inside the passage or the proof of groups with no Lean, at
    least ``FOLD_LINES`` source lines long, with no numbered statement in it and nothing that has
    Lean beside it."""
    if text.paper is None:
        return {}
    blocks = text.paper.blocks
    statements = {b.label for b in blocks if b.kind == "statement"}
    ranges: list[tuple[int, int, str]] = []
    covered: list[tuple[int, int]] = []
    for g in reading.doc["groups"]:
        a = g["anchor"]
        if a is None or a["document"] != text.doc["id"]:
            continue
        spans = [a["proof_lines"]] if "proof_lines" in a else []
        if "lines" in a and a.get("label") not in statements:
            spans.append(a["lines"])
        for lo, hi in spans:
            if g["coverage"] == "none":
                ranges.append((int(lo), int(hi), str(g["id"])))
            elif "proof_lines" not in a:
                covered.append((int(lo), int(hi)))

    def owners(k: int) -> list[str]:
        b = blocks[k]
        if b.kind != "para" or any(lo <= b.last and b.first <= hi for lo, hi in covered):
            return []
        if any(reading.labels.get(m) != "none" for m in b.marks):
            return []
        return [gid for lo, hi, gid in ranges if lo <= b.first and b.last <= hi]

    out: dict[int, tuple[int, list[str]]] = {}
    k = 0
    while k < len(blocks):
        j, who = k, dict[str, None]()
        while j < len(blocks) and owners(j):
            who.update(dict.fromkeys(owners(j)))
            j += 1
        if j > k and blocks[j - 1].last - blocks[k].first + 1 >= FOLD_LINES:
            out[k] = (j, list(who))
        k = max(j, k + 1)
    return out


# --- the box the network vouches for --------------------------------------------------------------


def proof_link(r: Renderer, tv: TargetView, nv: NodeView) -> str:
    """The file that records the network's check of the node's proof."""
    if nv.status != "proved":
        return ""
    if nv.closure is not None and nv.closure.get("record") and nv.proof_path is None:
        path = f"targets/{tv.target_id}/nodes/{nv.closure['record']}"
        return r.file_link(path, label="closure record")  # joined by the gate (F28)
    if nv.attestation_path is not None:
        return r.file_link(nv.attestation_path, label="attestation")
    return ""


def checked_box(r: Renderer, tv: TargetView, nid: str, *, facts: str = "") -> str:
    """One statement's Lean, its proof record and the definitions it is stated over. What comes
    before the claim (the imports, the theorem's name) is folded (F36-T7)."""
    nv = tv.nodes.get(nid)
    if nv is None:
        return (
            '<section class="checked"><h2 class="col-label">Checked by the network</h2>'
            f"<p>The leading statement, <code>{esc(nid)}</code>, is not on the graph at this "
            "commit.</p></section>"
        )
    proof = proof_link(r, tv, nv)
    state = (
        f"Proved: Lean&rsquo;s kernel accepted a proof of exactly this statement ({proof})."
        if nv.status == "proved" and proof
        else f"Status on the graph: {r.status_mark(nv.status)}."
    )
    folds_ = "".join(
        f'<details class="def-fold"><summary>Definition file <code>'
        f"{esc(PurePosixPath(d.path).name)}</code></summary>"
        f"{lean_block(without_comments(d.text))}"
        f"<p class='lean-note'>{r.file_link(d.path, label='The file, with comments')}</p>"
        "</details>"
        for d in defs_used(tv, nv.statement)
    )
    defs = (
        '<p class="lean-note">The network&rsquo;s own definitions it is stated over:</p>' + folds_
        if folds_
        else ""
    )
    before, claim = statement_parts(nv.statement)
    head = (
        '<details class="lean-head def-fold"><summary>Its imports and its name in Lean</summary>'
        f"{lean_block(before)}</details>"
        if before
        else ""
    )
    return (
        '<section class="checked" aria-labelledby="checked-head">'
        '<h2 class="col-label" id="checked-head">Checked by the network</h2>'
        f"{lean_block(claim)}{head}"
        '<p class="lean-note">Shown without its comments and without the closing '
        "<code>sorry</code>, the slot a proof fills. "
        f"{r.file_link(nv.statement_path, label='The file')}.</p>"
        f'<p class="checked-state">{state}</p>{defs}{facts}</section>'
    )


# --- the page -------------------------------------------------------------------------------------


class Page:
    """The HTML of one reading. ``r`` gives the links, the marks and the checkout it all names."""

    def __init__(
        self,
        r: Renderer,
        tv: TargetView,
        view: GroupingsView,
        reading: Reading,
        told: explained.Explained | None = None,
    ) -> None:
        self.r, self.tv, self.view, self.reading = r, tv, view, reading
        self.told = told  # F36-T8: which part of the video explains which passage, if there is one
        self.doc = reading.doc
        self.groups = {str(g["id"]): g for g in self.doc["groups"]}
        self.entry = next(
            g for g in view.product["groupings"] if g["hash"] == view.product["shown"]
        )
        self.placed: set[str] = set()

    # -- small pieces --

    def st(self, key: str | None) -> str:
        return f'<span class="st st-{key}">{esc(LABELS[key][0])}</span>' if key else ""

    def label(self, gid: str) -> str:
        return self.st(self.reading.labels.get(gid))

    def group_link(self, gid: str) -> str:
        g = self.groups.get(gid)
        return f'<a href="#group-{esc(gid)}">{words(str(g["title"]))}</a>' if g else esc(gid)

    def node(self, nid: str) -> NodeView | None:
        return self.tv.nodes.get(nid)

    def node_words(self, nid: str) -> str:
        """The node's label or id, linked to its page, and its status."""
        nv = self.node(nid)
        if nv is None:
            return f"<code>{esc(nid)}</code>, which is not on the graph at this commit"
        name = self.r.node_label(nv)
        shown = words(name) if name else esc(nid)
        link = f'<a href="{esc(self.r.node_path(self.tv.target_id, nid))}">{shown}</a>'
        return f"{link} {self.r.status_mark(nv.status)}"

    # -- the two boxes --

    def lead(self) -> dict[str, Any] | None:
        """The group that holds the leading statement: the first with it as a member."""
        member = {"node": self.doc["leads"]}
        return next((g for g in self.doc["groups"] if member in g["members"]), None)

    def headline(self) -> str:
        """The leading statement in words: the drafter's sentence for its group, else the node's
        label, else its id. A line beneath always says whose words these are."""
        group = self.lead()
        if group is not None:
            return words(prose.first_sentence(str(group["summary"])))
        nv = self.node(str(self.doc["leads"]))
        return words((self.r.node_label(nv) if nv else None) or str(self.doc["leads"]))

    def import_facts(self) -> str:
        """What a program established about vendored Lean: its modules, toolchain and axioms."""
        parts = []
        for name, imp in self.view.imports.items():
            a = imp.attestation
            if a is None:
                parts.append(
                    f"<li>Import <code>{esc(name)}</code>: no attestation is on the record.</li>"
                )
                continue
            n = len(a["modules"])
            entries = "; ".join(
                f"<code>{esc(e['name'])}</code> (axioms: "
                f"{', '.join(f'<code>{esc(x)}</code>' for x in e['axioms']) or 'none'})"
                for e in a["entry_theorems"]
            )
            parts.append(
                f"<li>Import <code>{esc(name)}</code>: {n} module{'' if n == 1 else 's'} built and "
                f"replayed on <code>{esc(a['lean_toolchain'])}</code>. Entry theorems: {entries}. "
                f"{self.r.file_link(str(imp.attestation_path), label='The attestation')}.</li>"
            )
        return f'<ul class="check-facts">{"".join(parts)}</ul>' if parts else ""

    def checked(self) -> str:
        """The box that holds nothing but the network's own Lean and what a program checked."""
        return checked_box(self.r, self.tv, str(self.doc["leads"]), facts=self.import_facts())

    def signed(self) -> str:
        named = []
        for s in self.entry["signers"]:
            path = self.view.signature_paths.get(
                (str(self.entry["hash"]), str(s["signer"]), str(s["date"]))
            )
            who = self.r.file_link(path, label=str(s["signer"])) if path else esc(s["signer"])
            named.append(f"{who} ({esc(s['date'])})")
        return f"signed by {', '.join(named)}" if named else "not signed by anyone"

    def notice(self) -> str:
        model = (
            f", drafted with {esc(self.doc['drafted_with'])}" if self.doc["drafted_with"] else ""
        )
        return (
            f'<p class="notice" data-provenance="grouping"><strong>{COMMENTARY}.</strong> Written '
            f"by {esc(self.doc['author'])}{model}, {esc(self.doc['date'])}; {self.signed()}. "
            "No program checked any of it.</p>"
        )

    def counts(self) -> str:
        """The page's one count sentence; only "as the paper has it" counts as such."""
        t = self.reading.results
        if not t.total:
            return ""
        noun = "numbered result" if self.reading.names else "result"
        return (
            f'<p class="count-line">{t.as_paper} of {t.total} {noun}{"" if t.total == 1 else "s"} '
            f"as the paper has {'it' if t.total == 1 else 'them'}"
            + ("" if t.as_paper == t.total else f"; {t.words(skip=AS_PAPER)}")
            + ".</p>"
        )

    def drafter(self) -> str:
        rows = ""
        for g in self.reading.numbered:
            gid = str(g["id"])
            name = self.reading.names.get(gid)
            title = esc(name) if name else words(str(g["title"]))
            short = f'<span class="res-short">{words(str(g["short"]))}</span>' if g["short"] else ""
            why = (
                f'<span class="res-why">{words(str(g["why"]))}</span>'
                if g["why"] and self.reading.labels[gid] in {"none", "part"}
                else ""
            )
            rows += (
                f'<li><a class="res-name" href="#group-{esc(gid)}">{title}</a> {self.label(gid)}'
                f"{short}{why}</li>"
            )
        return (
            '<section class="drafted" aria-labelledby="drafted-head">'
            '<h2 class="col-label" id="drafted-head">Read by the drafter. Not checked</h2>'
            f'{self.notice()}<p class="verdict">{words(str(self.doc["summary"]))}</p>'
            f"{self.counts()}" + (f'<ul class="results">{rows}</ul>' if rows else "") + "</section>"
        )

    def root_line(self) -> str:
        root = self.tv.root
        leads = str(self.doc["leads"])
        same = "The statement above is the problem&rsquo;s root statement"
        other = f"The problem&rsquo;s root statement is {self.node_words(root)}"
        tail = "" if root == leads else ", which this page does not lead with"
        return (
            f'<p class="root-line">{same if root == leads else other}{tail}. See '
            f'<a href="{esc(self.r.target_path(self.tv.target_id))}">the problem page</a>.</p>'
        )

    def import_line(self) -> str:
        """Said of imported Lean only: where it came from and who wrote it."""
        if not self.view.imports:
            return ""
        credits_ = []
        for imp in self.view.imports.values():
            if imp.record is None:
                continue
            lean = ", ".join(
                esc(a["name"]) + (" (an AI system)" if a["kind"] == "model" else "")
                for a in imp.record["formal_authors"]
            )
            maths = ", ".join(esc(a) for a in imp.record["informal_authors"])
            n = len(imp.record["patches"])
            patched = f", with {n} patch{'' if n == 1 else 'es'}" if n else ""
            link = self.r.file_link(str(imp.record_path), label="import record")
            credits_.append(f"Mathematics: {maths}. Lean: {lean}{patched} ({link}).")
        head = (
            "This proof was imported. The network did not find it."
            if self.tv.imported
            else "This target holds imported Lean."
        )
        return f'<p class="import-line"><strong>{head}</strong> {" ".join(credits_)}</p>'

    # -- one group --

    def comparison(self, c: dict[str, Any]) -> str:
        relation = RELATION_WORDS.get(str(c["relation"]), str(c["relation"]))
        weight = (
            ""
            if c["relation"] == "equal"
            else ", material"
            if c["material"]
            else ", not material in the drafter&rsquo;s judgment"
        )
        of = f" ({self.member_name(c['member'])})" if c["member"] else ""
        cost = (
            f"<dt>What it costs</dt><dd>{words(str(c['cost']))}</dd>"
            if c["cost"] is not None
            else ""
        )
        return (
            f'<div class="cmp"><p class="cmp-head"><strong>{esc(relation)}</strong>{weight}{of}'
            f"</p><dl><dt>The paper says</dt><dd>{words(str(c['document_says']))}</dd>"
            f"<dt>The Lean says</dt><dd>{words(str(c['lean_says']))}</dd>{cost}</dl></div>"
        )

    def member_name(self, m: dict[str, Any]) -> str:
        if "node" in m:
            return self.node_words(str(m["node"]))
        if "external" in m:
            return f"<code>{esc(m['external'])}</code>"
        if "declaration" in m:
            return f"<code>{esc(m['declaration'])}</code>"
        return ", ".join(f"<code>{esc(x)}</code>" for x in m["modules"])

    def member(self, m: dict[str, Any]) -> str:
        if "node" in m:
            nv = self.node(str(m["node"]))
            lean = lean_block(statement_lean(nv.statement, header=False)) if nv else ""
            return f"<li>{self.member_name(m)}{lean}</li>"
        if "external" in m:
            return f"<li>{self.member_name(m)}, a theorem outside this problem, named only</li>"
        name = str(m["import"])
        if "declaration" in m:
            d = self.view.declared.get((name, str(m["declaration"])))
            if d is None:
                return f"<li>{self.member_name(m)}, of <code>{esc(name)}</code></li>"
            first, last = d["lines"]
            file = f"{str(d['module']).replace('.', '/')}.lean"
            path = f"targets/{self.tv.target_id}/imports/{name}/src/{file}"
            here = f"lines {first}&ndash;{last}"
            url = f"{self.r.repo_url}/blob/{self.r.site.commit}/{path}#L{first}-L{last}"
            where = (
                f'<a class="file" href="{esc(url)}">{esc(file)}, {here}</a>'
                if (self.r.site.root / path).is_file()
                else f"{esc(file)}, {here}"
            )
            return (
                f"<li>{self.member_name(m)}, {esc(d['kind'])} of <code>{esc(name)}</code>, {where}"
                f"{lean_block(str(d['statement']))}</li>"
            )
        n = self.view.under.get((name, tuple(str(x) for x in m["modules"])))
        count = f": {n} declaration{'' if n == 1 else 's'}" if n is not None else ""
        return f"<li>Everything under {self.member_name(m)}{count}</li>"

    def anchor_words(self, g: dict[str, Any]) -> str:
        a = g["anchor"]
        if a is None:
            return ""
        did = str(a["document"])
        parts: list[str] = []
        if len(self.doc["documents"]) > 1:
            parts.append(
                next((esc(d["title"]) for d in self.doc["documents"] if d["id"] == did), esc(did))
            )
        if "section" in a:
            parts.append(f"section {esc(a['section'])}")
        if "page" in a:
            parts.append(f"page {esc(a['page'])}")
        if "label" in a:
            parts.append(f"label <code>{esc(a['label'])}</code>")
        for key, what in (("lines", "source"), ("proof_lines", "proof in the source")):
            if key in a:
                first, last = a[key]
                said = f"line {first}" if first == last else f"lines {first}&ndash;{last}"
                main = self.view.held.get(did)
                if main is not None:
                    url = f"{self.r.repo_url}/blob/{self.r.site.commit}/{main}#L{first}-L{last}"
                    said = f'<a class="file" href="{esc(url)}">{said}</a>'
                parts.append(f"{what} {said}")
        quote = f' <q class="g-quote">{quoted(str(a["quote"]))}</q>' if "quote" in a else ""
        return f'<p class="mk-line">In the paper: {" · ".join(parts)}{quote}</p>'

    def group_body(self, g: dict[str, Any]) -> str:
        gid = str(g["id"])
        out = [f'<p class="mk-sum">{words(str(g["summary"]))}</p>']
        if g["why"]:
            out.append(f'<p class="mk-how">{words(str(g["why"]))}</p>')
        if g["route"]:
            out.append(f'<p class="mk-how"><strong>Another way:</strong> {words(g["route"])}</p>')
        if g["covered_by"]:
            carrier = str(g["covered_by"])
            out.append(
                f'<p class="mk-how">Carried by {self.group_link(carrier)}: '
                f"{self.label(carrier) or 'a heading'}</p>"
            )
        out += [self.comparison(c) for c in self.doc["comparisons"] if c["group"] == gid]
        if g["members"]:
            listed = "".join(self.member(m) for m in g["members"])
            out.append(f'<p class="col-label">The Lean</p><ul class="decls">{listed}</ul>')
        else:
            out.append('<p class="no-lean">This group holds no Lean of its own.</p>')
        steps = [str(c["id"]) for c in self.doc["groups"] if c["parent"] == gid]
        if steps:
            listed = "".join(f"<li>{self.group_link(s)} {self.label(s)}</li>" for s in steps)
            out.append(f'<p class="col-label">Within it</p><ul class="steps">{listed}</ul>')
        if g["parent"]:
            out.append(f'<p class="mk-line">Part of {self.group_link(str(g["parent"]))}</p>')
        kind = KIND_WORDS.get(str(g["kind"]), str(g["kind"]))
        out.append(self.anchor_words(g))
        basis = f" {BASIS_WORDS[str(g['basis'])]}" if g["members"] else ""
        out.append(f'<p class="mk-line">{esc(kind[0].upper() + kind[1:])}.{basis}</p>')
        return "".join(out)

    def group(self, gid: str) -> str:
        """One label, opening to what stands behind it. Each group is on the page once."""
        self.placed.add(gid)
        g = self.groups[gid]
        guessed = (
            ' <span class="mk-n">guessed from names</span>' if g["basis"] == "names-only" else ""
        )
        another = (
            ' <span class="mk-n">proved another way</span>'
            if g["route"] and self.reading.labels[gid] != "route"
            else ""
        )
        return (
            f'<div class="mk-wrap"><details class="mk" id="group-{esc(gid)}"><summary>'
            f'{self.label(gid)} <span class="mk-t">{words(str(g["title"]))}</span>{another}'
            f"{guessed}</summary>"
            f'<div class="mk-body">{self.group_body(g)}</div></details>{self.time(gid)}</div>'
        )

    def name(self, gid: str) -> str:
        """A passage as the paper calls it: its number, or the step inside the numbered result."""
        g = self.groups[gid]
        own = esc(self.reading.names[gid]) if gid in self.reading.names else ""
        parent = str(g["parent"]) if g["parent"] else ""
        inside = f"{esc(self.reading.names[parent])}, " if parent in self.reading.names else ""
        return own or f"{inside}{words(str(g['title']))}"

    def time(self, gid: str) -> str:
        """F36-T8: the way from a label to the part of the video on its passage. The time itself is
        the manifest's, so ``watch.js`` writes it in once the manifest's hash is checked. A label
        is a place holder here: which part a label with none of its own borrows depends on where
        it falls in the paper, which ``times`` reads once the whole paper is written (F36-T13)."""
        if self.told is None:
            return ""
        return f"<!--mk-time:{gid}-->"

    def link(self, gid: str, part: str, hidden: str, *, near: str | None = None) -> str:
        cls, data, title = "mk-time", "", ""
        if near is not None:
            cls += " near"
            data = f' data-from="{esc(near)}"'
            plain = re.sub(r"<[^>]+>", "", self.name(near))
            title = f' title="The video does not reach this passage. Its part on {plain}"'
        return (
            f'<a class="{cls}" href="#part-{esc(part)}"{data}{title}><span class="mk-play" '
            f'aria-hidden="true">▶</span> <span class="mk-at">video</span><span '
            f'class="visually-hidden"> {hidden}</span></a>'
        )

    def times(self, html: str) -> str:
        """F36-Q10 as the owner ruled it: every label has a time. One whose passage no part names,
        and nothing carries, takes the part of the nearest label before it in the paper that has
        one (after it, if none is before), and says the time is that passage's."""
        if self.told is None:
            return html
        order = re.findall(r"<!--mk-time:([\w-]+)-->", html)
        own = [g for g in order if g in self.told.part_of]
        filled: dict[str, str] = {}
        for i, gid in enumerate(order):
            part = self.told.part_of.get(gid)
            if part is not None:
                via = self.told.via.get(gid)
                about = f" ({self.name(via)})" if via else ""
                filled[gid] = self.link(gid, part, f"on this passage{about}")
                continue
            before = [g for g in own if order.index(g) < i]
            after = [g for g in own if order.index(g) > i]
            src = before[-1] if before else after[0] if after else None
            if src is None:
                filled[gid] = ""
                continue
            filled[gid] = self.link(
                gid,
                self.told.part_of[src],
                f"near this passage: the video does not reach it; this is its part on "
                f"{self.name(src)}",
                near=src,
            )
        return re.sub(r"<!--mk-time:([\w-]+)-->", lambda m: filled[m.group(1)], html)

    # -- a document --

    def licence(self, did: str) -> str:
        """Under what terms the paper's text is shown, and who granted them, off its record."""
        source = self.view.sources.get(did)
        held = self.view.held.get(did)
        if source is None or held is None:
            return ""
        grant = source["permission"]
        name = str(source["licence"] or (grant or {}).get("licence") or "")
        if not name:
            return ""
        at = f" ({esc(LICENCE_URLS[name])})" if name in LICENCE_URLS else ""
        by = f", granted by {esc(grant['grantor'])} on {esc(grant['date'])}" if grant else ""
        path = f"{PurePosixPath(held).parts[0]}/{self.tv.target_id}/sources/{source['sha256']}"
        link = self.r.file_link(f"{path}/source.yaml", label="the source record")
        return f"Licensed to the network under {esc(name)}{at}{by}: {link}."

    def credit(self, *, state: bool = True) -> str:
        """The paper, its authors and its terms, at the top, and (unless the page says it beside
        its fence) the state of the matching."""
        out = ""
        for d in self.doc["documents"]:
            authors = esc(", ".join(str(a) for a in d["authors"]))
            out += (
                f'<p class="credit">The paper: <a href="{esc(d["url"])}">{esc(d["title"])}</a>, by '
                f"<strong>{authors}</strong>. {self.licence(str(d['id']))}</p>"
            )
        if not state:
            return out
        said = (
            f"The matching of the Lean to the paper is {self.signed()}."
            if self.entry["signers"]
            else "The matching of the Lean to the paper is unsigned."
        )
        return f'{out}<p class="credit">{said}</p>' if out else ""

    def row(self, block: tex.Block) -> str:
        marks = [m for m in block.marks if m in self.groups and m not in self.placed]
        notes = "".join(self.group(m) for m in marks)
        aside = f'<aside class="note-col">{notes}</aside>' if notes else ""
        cont = " cont" if block.continues else ""
        return (
            f'<div class="p-row{cont}{" has-note" if notes else ""}">{aside}'
            f'<div class="paper-col p-{block.kind}">{block.html}</div></div>'
        )

    def body(self, text: Text, paper: tex.Paper) -> str:
        folded = folds(self.reading, text)
        out = []
        k = 0
        while k < len(paper.blocks):
            if k not in folded:
                out.append(self.row(paper.blocks[k]))
                k += 1
                continue
            end, owners = folded[k]
            run = paper.blocks[k:end]
            n = run[-1].last - run[0].first + 1
            named = ", ".join(words(str(self.groups[g]["title"])) for g in owners)
            out.append(
                f'<details class="fold"><summary>{self.st("none")} <span class="fold-t">{named}'
                f'</span> <span class="mk-n">{n} lines of the paper&rsquo;s source, folded</span>'
                f"</summary>{''.join(self.row(b) for b in run)}</details>"
            )
            k = end
        return "".join(out)

    def document(self, text: Text) -> str:
        d = text.doc
        did = str(d["id"])
        mine = [
            str(g["id"])
            for g in self.doc["groups"]
            if g["anchor"] and str(g["anchor"]["document"]) == did
        ]
        link = f'<a href="{esc(d["url"])}">{esc(d["title"])}</a>'
        who = esc(", ".join(str(a) for a in d["authors"]))
        held = self.view.held.get(did)
        source = (
            f" The source is held: {self.r.file_link(held, label=PurePosixPath(held).name)}."
            if held
            else ""
        )
        head = (
            f'<section class="paper-doc" id="document-{esc(did)}">'
            f'<h2 class="paper-head">The paper</h2><p class="cue">{link}, {who}.{source}'
        )
        if text.paper is not None:
            front = (
                f'<div class="p-row"><div class="paper-col p-front">{text.paper.front}</div></div>'
            )
            body = self.body(text, text.paper)
            rest = [g for g in mine if g not in self.placed]
            return (
                f"{head} The words are the authors&rsquo;, complete. What this page "
                "changed: it is typeset for the web, a paragraph is cut where a labelled passage "
                "starts (those breaks are not the authors&rsquo;), and passages of "
                f"{FOLD_LINES} source lines or more with no Lean are folded.</p>"
                f'<div class="paper-text">{front}{body}</div>'
                + self.listed("Groups whose place in the text was not found", rest)
                + "</section>"
            )
        if text.refused is not None:
            at = f" at line {text.refused.line}" if text.refused.line else ""
            why = (
                "The paper&rsquo;s text is held but not shown: this site&rsquo;s converter "
                f"does not know <code>{esc(text.refused.construct)}</code>{at}, and it drops "
                "nothing silently."
            )
        elif d["source"] is None:
            why = (
                "The paper&rsquo;s text is not held here, so it cannot be shown. When it is, it "
                "stands in this place, with each label beside its passage."
            )
        else:
            why = (
                "The paper&rsquo;s text is named by the record but cannot be shown from this graph."
            )
        return (
            f'{head}</p><div class="paper-empty"><p class="col-label">The paper&rsquo;s text</p>'
            f"<p>{why}</p></div>{self.listed('The groups, in order', mine)}</section>"
        )

    def listed(self, heading: str, gids: list[str]) -> str:
        if not gids:
            return ""
        return (
            f'<div class="unplaced"><p class="col-label">{esc(heading)}</p>'
            f"{''.join(self.group(g) for g in gids)}</div>"
        )

    # -- after the paper --

    def coverage(self) -> str:
        coverage = self.view.product["coverage"]
        if not coverage:
            return ""
        rows = []
        for imp in coverage["imports"]:
            name = f"<code>{esc(imp['import'])}</code>"
            if imp["unassigned"] is None:
                rows.append(f"<li>{name} has no declaration index yet.</li>")
                continue
            n, total = len(imp["unassigned"]), imp["declarations"]
            text = (
                f"{n} of {total} declaration{'' if total == 1 else 's'} of {name} "
                f"{'is' if n == 1 else 'are'} in no group"
            )
            names = ", ".join(f"<code>{esc(x)}</code>" for x in imp["unassigned"])
            rows.append(
                f"<li><details><summary>{text}</summary><p>{names}</p></details></li>"
                if n
                else f"<li>{text}.</li>"
            )
        return f'<h3>Lean in no group</h3><ul class="coverage">{"".join(rows)}</ul>'

    def record(self) -> str:
        path = f"targets/{self.tv.target_id}/groupings.json"
        key = "".join(
            f"<div><dt>{self.st(k)}</dt><dd>{esc(means)}</dd></div>"
            for k, (_, means) in LABELS.items()
            if self.reading.passages.by_label.get(k)
        )
        t = self.reading.passages
        total = (
            f"<p>All {t.total} labelled groups, remarks and proof steps included: {t.words()}.</p>"
            if t.total
            else ""
        )
        return (
            '<section class="paper-record" id="reading-record"><h2>About this reading</h2>'
            + (f'<h3>The labels used</h3><dl class="label-key">{key}</dl>{total}' if key else "")
            + self.coverage()
            + f"<h3>The record</h3>{self.notice()}<p>{words(str(self.doc['title']))}: "
            f"{self.r.file_link(str(self.view.shown_path), label='the grouping')}, listed in "
            f"{self.r.file_link(path)}.</p>"
            + others(self.r, self.tv, self.view, heading="Other readings on the record")
            + "</section>"
        )

    def after_fence(self) -> str:
        """The paper, the Lean with no passage of it, and what this reading is."""
        documents = "".join(self.document(t) for t in self.reading.texts)
        rest = [g for g in self.groups if g not in self.placed]
        heading = (
            "Lean with no passage of the paper" if self.doc["documents"] else "The Lean, in groups"
        )
        after = (
            f'<section class="lean-only"><h2>{heading}</h2>{self.listed("Groups", rest)}</section>'
            if rest
            else ""
        )
        return self.times(f"{documents}{after}") + self.record()

    def html(self) -> str:
        lead = self.lead()
        kicker = self.reading.names.get(str(lead["id"])) if lead else None
        kicker = esc(kicker) if kicker else words(str(lead["title"])) if lead else ""
        return (
            f'<section class="paper-top">{crumbs(self.r, self.tv)}'
            f'<p class="kicker">{kicker}</p><h1 class="informal-big">{self.headline()}</h1>'
            '<p class="head-note">In the drafter&rsquo;s words, which nothing checked. The Lean '
            f"below is what was checked.</p>{self.credit()}{self.root_line()}{self.import_line()}"
            f'<div class="two-boxes">{self.checked()}{self.drafter()}</div></section>'
            '<p class="fence">Everything below this line is the paper and the drafter&rsquo;s '
            f"reading of it against the Lean.</p>{self.after_fence()}"
        )


def crumbs(r: Renderer, tv: TargetView) -> str:
    return (
        '<p class="crumbs"><a href="/problems/">Problems</a> / '
        f'<a href="{esc(r.target_path(tv.target_id))}">{esc(tv.target_id)}</a> / paper</p>'
    )


def others(r: Renderer, tv: TargetView, view: GroupingsView, *, heading: str) -> str:
    """Every grouping on the record beside the one shown."""
    shown = view.product["shown"] if view.shown is not None else None
    rows = ""
    for g in view.product["groupings"]:
        if g["hash"] == shown:
            continue
        signers = ", ".join(str(s["signer"]) for s in g["signers"])
        path = f"targets/{tv.target_id}/{g['path']}"
        rows += (
            f"<li>{r.file_link(path, label=str(g['title']))}, {esc(g['author'])}, "
            f"{esc(g['date'])}; {esc(f'signed by {signers}' if signers else 'not signed')}"
            f"{'; superseded' if g['superseded'] else ''}</li>"
        )
    return f'<h3>{esc(heading)}</h3><ul class="g-others">{rows}</ul>' if rows else ""


def page_body(r: Renderer, tv: TargetView, view: GroupingsView, reading: Reading | None) -> str:
    """The page, or, with no grouping to show, the sentence saying so and the list of them."""
    if reading is not None:
        return Page(r, tv, view, reading).html()
    why = (
        "Every grouping on the record has been superseded"
        if view.product["shown"] is None
        else "The grouping the record shows could not be read"
    )
    path = f"targets/{tv.target_id}/groupings.json"
    return (
        f'<section class="paper-top">{crumbs(r, tv)}<h1>The Lean against the paper</h1>'
        f'<p class="cue">{why}; none is shown.</p>'
        f"{others(r, tv, view, heading='On the record')}<p>Listed in {r.file_link(path)}.</p>"
        "</section>"
    )


def problem_line(r: Renderer, tv: TargetView, view: GroupingsView, reading: Reading | None) -> str:
    """The problem page's one line: the page's address, whose reading it is, and its count."""
    href = esc(f"{r.target_path(tv.target_id)}paper/")
    if reading is None:
        n = len(view.product["groupings"])
        tail = f"{n} reading{'' if n == 1 else 's'} on the record, none shown."
    else:
        entry = next(g for g in view.product["groupings"] if g["hash"] == view.product["shown"])
        signers = ", ".join(str(s["signer"]) for s in entry["signers"])
        t = reading.results
        count = f"; {t.as_paper} of {t.total} results as the paper has them" if t.total else ""
        state = f"signed by {esc(signers)}" if signers else "not signed"
        tail = f"{COMMENTARY.lower()}; {state}{count}."
    return (
        f'<p class="grouping" id="grouping"><a href="{href}">How the Lean maps to the paper</a>: '
        f"{tail}</p>"
    )
