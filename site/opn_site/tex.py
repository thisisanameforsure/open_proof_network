"""A paper's TeX as HTML, without running TeX (F36-T4; D-37).

``convert`` reads a held source (``opn_gate.sources``) and gives back the paper in blocks that
remember their source lines, with every group's passage placed. It knows the constructs of the two
papers it was written for and refuses every other by name and line (``TexError``): a page then says
what it could not read, and no word of a paper is dropped or guessed at. New constructs are added
as papers need them.

Mathematics is never interpreted here. Each formula becomes one ``.math`` element holding its
source, for the same-origin KaTeX of ``static/math.js`` (trust off): preamble macros are expanded,
``\\label`` is taken out, a numbered equation gets ``\\tag``, and a command KaTeX does not know is
refused like any other. Words around a formula are outside every ``.math`` element, so a dollar
sign in them is only a dollar sign.

Everything in the source is untrusted: text and formulas are escaped, ids are made from a prefix
and a fixed alphabet, and no link leaves the page.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
from html import escape
from pathlib import Path

KATEX_JS = Path(__file__).resolve().parent / "static" / "vendor" / "katex" / "katex.min.js"
#: A paragraph is broken where a group's passage starts, but no piece is shorter than this.
MIN_WORDS = 12
#: Macro expansion stops here: a definition that grows without end is refused by name.
MAX_DEPTH = 20
MAX_EXPANDED = 20_000
#: A short formula keeps the comma after it on its line; a long one may break anywhere.
NOWRAP_MAX = 25

_GAP = "\x01"  # a comment's characters: kept so offsets hold, and never shown
_WORD_RE = re.compile(r"\\([A-Za-z]+\*?|[^A-Za-z])", re.S)
_PAR_RE = re.compile(r"\n[ \t]*\n\s*")
_GAP_RE = re.compile(_GAP + r"+(?:\n[ \t]*)?")

FONTS = {"em": "em", "it": "em", "sl": "em", "bf": "strong", "rm": ""}
WRAPS = {"emph": "em", "textit": "em", "textbf": "strong", "mbox": "", "text": ""}
ACCENTS = {
    "'": "\u0301", "`": "\u0300", "^": "\u0302", '"': "\u0308", "~": "\u0303", "=": "\u0304",
    ".": "\u0307", "H": "\u030b", "u": "\u0306", "v": "\u030c", "c": "\u0327", "k": "\u0328",
    "r": "\u030a", "d": "\u0323", "b": "\u0331",
}  # fmt: skip
SYMBOLS = {
    "i": "\u0131", "j": "\u0237", "o": "\u00f8", "O": "\u00d8", "ss": "\u00df", "ae": "\u00e6",
    "AE": "\u00c6", "oe": "\u0153", "OE": "\u0152", "aa": "\u00e5", "AA": "\u00c5", "l": "\u0142",
    "L": "\u0141", "ldots": "\u2026", "dots": "\u2026", "ndash": "\u2013", "mdash": "\u2014",
    "quad": "\u2003", "qquad": "\u2003\u2003", "TeX": "TeX", "LaTeX": "LaTeX",
    "&": "&", "%": "%", "#": "#", "_": "_", "$": "$", "{": "{", "}": "}", " ": " ", "\n": " ",
    ",": "\u2009", ";": " ", ":": " ", "!": "", "/": "", "-": "",
}  # fmt: skip
#: Commands that only move things about on paper, with how many brace groups each takes.
LAYOUT = {
    "noindent": 0, "indent": 0, "par": 0, "maketitle": 0, "newpage": 0, "clearpage": 0,
    "smallskip": 0, "medskip": 0, "bigskip": 0, "null": 0, "vspace": 1, "vspace*": 1, "hspace": 1,
    "hspace*": 1, "pagestyle": 1, "thispagestyle": 1, "bibliographystyle": 1,
}  # fmt: skip
#: Those of ``LAYOUT`` that end a paragraph.
BREAKS = frozenset(LAYOUT) - {"noindent", "indent", "hspace", "hspace*"}
FRONT = ("title", "author", "address", "email", "thanks", "date", "keywords", "subjclass")
SECTIONS = {"section": 1, "subsection": 2, "subsubsection": 3}
#: KaTeX has these, and with trust off draws them as errors: links, images and raw HTML.
UNTRUSTED = frozenset(
    ("href", "url", "includegraphics", "htmlClass", "htmlId", "htmlStyle", "htmlData")
)
_ABBREVIATIONS = frozenset(
    ("e.g", "i.e", "cf", "resp", "al", "etc", "vs", "no", "pp", "p", "fig", "eq", "sec", "thm")
)


class TexError(ValueError):
    """The source uses something the converter does not know: what, and on which line."""

    def __init__(self, construct: str, line: int) -> None:
        super().__init__(f"{construct} (line {line})")
        self.construct = construct
        self.line = line


@dataclass(frozen=True)
class Place:
    """Where a group's anchor puts it: a ``\\label``, a range of lines, a quoted phrase."""

    group: str
    label: str | None = None
    lines: tuple[int, int] | None = None
    quote: str | None = None


@dataclass(frozen=True)
class Block:
    """One piece of the paper. ``marks`` are the groups whose passage starts in it, in the
    paper's order; ``continues`` says the break before it is the page's and not the author's."""

    kind: str  # abstract, section, statement, para, bibliography
    first: int
    last: int
    html: str
    marks: tuple[str, ...] = ()
    continues: bool = False
    label: str | None = None
    name: str | None = None  # "Theorem 1.1", as TeX prints it


@dataclass(frozen=True)
class Paper:
    front: str
    blocks: tuple[Block, ...]
    names: dict[str, str]  # label -> what \Cref prints for it
    unplaced: tuple[str, ...] = ()


@dataclass(frozen=True)
class _Macro:
    args: int
    body: str
    default: str | None = None


@dataclass(frozen=True)
class _Env:
    """A statement environment declared by ``\\newtheorem``."""

    title: str
    counter: str | None  # None for a starred one
    within: str | None


@dataclass(frozen=True)
class _Raw:
    """A block before its words are rendered: where it and its inside sit in the text."""

    kind: str
    lo: int
    hi: int
    inner: tuple[int, int]
    env: str | None = None
    attribution: tuple[int, int] | None = None
    level: int = 0


@dataclass(frozen=True)
class _Run:
    """The text being read: where it sits in the source, how deeply nested, and its HTML so far."""

    s: str
    base: int
    depth: int
    out: list[str]


@lru_cache(maxsize=1)
def katex_commands() -> frozenset[str]:
    """Every command name the vendored KaTeX carries, read from its own file."""
    return frozenset(re.findall(r"\\\\([A-Za-z]+)", KATEX_JS.read_text(encoding="utf-8")))


def slug(text: str) -> str:
    """``text`` in the alphabet an id may use; distinct texts stay distinct."""
    return re.sub(r"[^A-Za-z0-9-]", lambda m: f"_{ord(m.group(0)):x}_", text)


def _blank_comments(text: str) -> str:
    out: list[str] = []
    i, n = 0, len(text)
    while i < n:
        if text[i] == "\\" and i + 1 < n:
            out.append(text[i : i + 2])
            i += 2
        elif text[i] == "%":
            end = text.find("\n", i)
            end = n if end == -1 else end
            out.append(_GAP * (end - i))
            i = end
        else:
            out.append(text[i])
            i += 1
    return "".join(out)


def _control(text: str) -> str:
    """Line ends as one character, and no control character a source could forge a mark with."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return "".join(c if c in "\n\t" or (c >= " " and c != "\x7f") else "\ufffd" for c in text)


class _Converter:
    def __init__(self, text: str, *, bbl: str | None, prefix: str) -> None:
        self.source = _control(text)
        self.text = _blank_comments(self.source)
        self.prefix = prefix
        self.bbl = _blank_comments(_control(bbl)) if bbl is not None else None
        self.macros: dict[str, _Macro] = {"ensuremath": _Macro(1, "#1")}
        self.unsupported: set[str] = set()  # macros defined in a way that is not read
        self.envs: dict[str, _Env] = {}
        self.numbered_within: str | None = None  # \numberwithin{equation}{section}
        self.front: dict[str, list[tuple[int, int]]] = {}
        self.names: dict[str, str] = {}
        self.numbers: dict[str, str] = {}
        self.targets: dict[str, str] = {}  # label -> the id its element carries
        self.tags: dict[int, str] = {}  # offset of a \begin{equation} or \section -> its number
        self.printed: dict[int, str] = {}  # offset of a statement's \begin -> its printed name
        self.cites: dict[str, str] = {}
        self.ids: set[str] = set()
        self.live = True  # False while text that is not at its own offset is rendered
        found = re.search(r"\\begin\s*\{document\}", self.text)
        if found is None:
            raise TexError("no \\begin{document}", 1)
        self.start = found.end()
        end = re.compile(r"\\end\s*\{document\}").search(self.text, self.start)
        self.end = end.start() if end else len(self.text)
        self.preamble(self.text[: found.start()])

    # -- reading ---------------------------------------------------------------------------------

    def line(self, at: int) -> int:
        return self.source.count("\n", 0, at) + 1

    def refuse(self, construct: str, at: int) -> TexError:
        return TexError(construct, self.line(at))

    @staticmethod
    def space(s: str, i: int) -> int:
        while i < len(s) and (s[i].isspace() or s[i] == _GAP):
            i += 1
        return i

    def group(self, s: str, i: int, at: int) -> tuple[int, int, int]:
        """The brace group opening at ``s[i]``: its inside, and the offset after it."""
        depth, k = 0, i
        while k < len(s):
            if s[k] == "\\":
                k += 2
                continue
            if s[k] == "{":
                depth += 1
            elif s[k] == "}":
                depth -= 1
                if depth == 0:
                    return i + 1, k, k + 1
            k += 1
        raise self.refuse("{ that is never closed", at)

    def argument(self, s: str, i: int, at: int, what: str) -> tuple[int, int, int]:
        """A command's argument: a brace group, or the next single token."""
        i = self.space(s, i)
        if i >= len(s):
            raise self.refuse(f"{what} with no argument", at)
        if s[i] == "{":
            return self.group(s, i, at)
        m = _WORD_RE.match(s, i)
        end = m.end() if m else i + 1
        return i, end, end

    def option(self, s: str, i: int) -> tuple[int, int, int] | None:
        """A bracketed option opening at or after ``i``, brackets inside braces aside."""
        i = self.space(s, i)
        if i >= len(s) or s[i] != "[":
            return None
        depth, k = 0, i + 1
        while k < len(s):
            if s[k] == "\\":
                k += 2
                continue
            if s[k] == "{":
                depth += 1
            elif s[k] == "}":
                depth -= 1
            elif s[k] == "]" and depth == 0:
                return i + 1, k, k + 1
            k += 1
        return None

    def math_end(self, s: str, i: int, at: int) -> int:
        """The offset after the formula opening at ``s[i]`` (``$``, ``$$`` or ``\\[``)."""
        if s.startswith("\\[", i):
            k = s.find("\\]", i + 2)
            if k == -1:
                raise self.refuse("\\[ that is never closed", at)
            return k + 2
        mark = "$$" if s.startswith("$$", i) else "$"
        depth, k = 0, i + len(mark)
        while k < len(s):
            if s[k] == "\\":
                k += 2
                continue
            if depth == 0 and s.startswith(mark, k):
                return k + len(mark)
            depth += {"{": 1, "}": -1}.get(s[k], 0)
            k += 1
        raise self.refuse(f"{mark} that is never closed", at)

    def environment(self, s: str, i: int, at: int) -> tuple[str, int, int, int]:
        """``\\begin{name}`` at ``s[i]``: its name, its inside, and the offset after its end."""
        lo, hi, after = self.argument(s, i + len("\\begin"), at, "\\begin")
        name = s[lo:hi].strip()
        depth = 1
        for m in re.compile(r"\\(begin|end)\s*\{\s*" + re.escape(name) + r"\s*\}").finditer(
            s, after
        ):
            depth += 1 if m.group(1) == "begin" else -1
            if depth == 0:
                return name, after, m.start(), m.end()
        raise self.refuse(f"\\begin{{{name}}} that is never closed", at)

    # -- the preamble ----------------------------------------------------------------------------

    def preamble(self, s: str) -> None:
        """What the preamble says of the text: statements, macros, the title block. The rest of
        it sets type or loads packages; a command that only a package defines is refused where
        the text uses it."""
        i = 0
        while (m := _WORD_RE.search(s, i)) is not None:
            name, i = m.group(1), m.end()
            if name in FRONT:
                i = self.take_front(s, name, i, m.start())
            elif name in ("newtheorem", "newtheorem*"):
                i = self.new_theorem(s, name, i, m.start())
            elif name == "numberwithin":
                lo, hi, i = self.argument(s, i, m.start(), "\\numberwithin")
                lo2, hi2, i = self.argument(s, i, m.start(), "\\numberwithin")
                if s[lo:hi].strip() == "equation":
                    self.numbered_within = s[lo2:hi2].strip()
            else:
                i = self.define(s, name, i, m.start())

    def take_front(self, s: str, name: str, i: int, at: int) -> int:
        option = self.option(s, i)
        lo, hi, after = self.argument(s, option[2] if option else i, at, f"\\{name}")
        if s[lo:hi].strip():
            self.front.setdefault(name, []).append((lo, hi))
        return after

    def new_theorem(self, s: str, name: str, i: int, at: int) -> int:
        lo, hi, i = self.argument(s, i, at, "\\newtheorem")
        env = s[lo:hi].strip()
        shared = self.option(s, i) if name == "newtheorem" else None
        lo, hi, i = self.argument(s, shared[2] if shared else i, at, "\\newtheorem")
        title, within = s[lo:hi].strip(), None
        if name == "newtheorem*":
            self.envs[env] = _Env(title, None, None)
            return i
        if shared is None:
            option = self.option(s, i)
            # "\newtheorem{x}{X}%[section]": the comment is blanked, so no option is read
            if option is not None and "\n" not in s[i : option[0]]:
                within, i = s[option[0] : option[1]].strip(), option[2]
        counter = s[shared[0] : shared[1]].strip() if shared else env
        self.envs[env] = _Env(title, counter, within)
        return i

    def define(self, s: str, name: str, i: int, at: int) -> int:
        """A macro definition, when ``name`` is one; a form that is not read is remembered, so a
        use of the macro is refused by name."""
        if name in ("newcommand", "renewcommand", "providecommand", "newcommand*", "renewcommand*"):
            lo, hi, i = self.argument(s, i, at, f"\\{name}")
            macro = s[lo:hi].strip().removeprefix("\\")
            count = self.option(s, i)
            default = self.option(s, count[2]) if count else None
            i = (default or count or (0, 0, i))[2]
            lo, hi, i = self.argument(s, i, at, f"\\{name}")
            args = s[count[0] : count[1]].strip() if count else "0"
            if name == "providecommand" and (macro in self.macros or macro in SYMBOLS):
                return i
            self.macros[macro] = _Macro(
                int(args) if args.isdigit() else 0,
                s[lo:hi],
                s[default[0] : default[1]] if default else None,
            )
        elif name in ("def", "gdef"):
            m = _WORD_RE.match(s, self.space(s, i))
            if m is None:
                return i
            macro, brace = m.group(1), s.find("{", m.end())
            if brace == -1:
                return m.end()
            params = s[m.end() : brace].replace(_GAP, "").strip()
            lo, hi, i = self.group(s, brace, at)
            if params == "".join(f"#{k + 1}" for k in range(params.count("#"))):
                self.macros[macro] = _Macro(params.count("#"), s[lo:hi])
            else:
                self.macros.pop(macro, None)
                self.unsupported.add(macro)
        elif name in ("DeclareMathOperator", "DeclareMathOperator*"):
            lo, hi, i = self.argument(s, i, at, f"\\{name}")
            macro = s[lo:hi].strip().removeprefix("\\")
            lo, hi, i = self.argument(s, i, at, f"\\{name}")
            star = "*" if name.endswith("*") else ""
            self.macros[macro] = _Macro(0, f"\\operatorname{star}{{{s[lo:hi]}}}")
        return i

    # -- counters --------------------------------------------------------------------------------

    def number(self) -> None:  # noqa: PLR0912, PLR0915 — one branch per counter
        """Every number TeX would print, read off the text in order: sections, statements with
        their shared counters, equations, and the bibliography's order."""
        section = [0, 0, 0]
        counts: dict[str, int] = {}
        equation = 0
        # what a \label names: (printed, its number, the id of its element)
        current: list[tuple[str, str, str]] = [("", "", "")]
        resets: dict[str, str] = {e.counter: e.within for e in self.envs.values()
                                  if e.counter and e.within}  # fmt: skip
        pattern = re.compile(
            r"\\(?P<sec>section|subsection|subsubsection)(?P<star>\*?)\s*(?=[\[{])"
            r"|\\(?P<be>begin|end)\s*\{(?P<env>[^{}]*)\}|\\label\s*\{(?P<label>[^{}]*)\}"
        )
        for m in pattern.finditer(self.text, self.start, self.end):
            if m.group("sec"):
                if m.group("star"):
                    continue
                level = SECTIONS[m.group("sec")]
                section[level - 1] += 1
                section[level:] = [0] * (3 - level)
                if level == 1:
                    for counter, within in resets.items():
                        if within == "section":
                            counts[counter] = 0
                    if self.numbered_within == "section":
                        equation = 0
                number = ".".join(str(n) for n in section[:level])
                self.tags[m.start()] = number
                current[0] = (f"Section {number}", number, f"{self.prefix}sec-{slug(number)}")
            elif m.group("be") == "begin":
                env, spec = m.group("env").strip(), self.envs.get(m.group("env").strip())
                if spec is not None:
                    number = ""
                    if spec.counter:
                        counts[spec.counter] = counts.get(spec.counter, 0) + 1
                        number = str(counts[spec.counter])
                        if resets.get(spec.counter) == "section":
                            number = f"{section[0]}.{number}"
                    name = f"{spec.title} {number}".strip()
                    self.printed[m.start()] = name
                    current.append((name, number, f"{self.prefix}at-{m.start()}"))
                elif env == "equation":
                    equation += 1
                    number = (
                        f"{section[0]}.{equation}"
                        if self.numbered_within == "section"
                        else str(equation)
                    )
                    self.tags[m.start()] = number
                    current.append((f"({number})", number, f"{self.prefix}eq-{slug(number)}"))
            elif m.group("be") == "end":
                env = m.group("env").strip()
                if (env in self.envs or env == "equation") and len(current) > 1:
                    current.pop()
            else:
                label = m.group("label").strip()
                printed, number, target = current[-1]
                if target and label not in self.names:
                    self.names[label], self.numbers[label] = printed, number
                    self.targets[label] = target
        for m in re.finditer(r"\\bibitem\b|\\bib\s*\{([^{}]*)\}", self.bibliography_text()):
            if m.group(1) is not None:
                key = m.group(1).strip()
            else:
                s = self.bibliography_text()
                option = self.option(s, m.end())
                lo, hi, _ = self.argument(s, option[2] if option else m.end(), 0, "\\bibitem")
                key = s[lo:hi].strip()
            self.cites.setdefault(key, str(len(self.cites) + 1))

    def bibliography_text(self) -> str:
        """Where the references are: the ``.bbl`` a ``\\bibliography`` reads, else the text."""
        body = self.text[self.start : self.end]
        if re.search(r"\\bibliography\s*\{", body):
            return self.bbl or ""
        return body

    # -- blocks ----------------------------------------------------------------------------------

    def blocks(self) -> list[_Raw]:  # noqa: PLR0912, PLR0915 — one branch per construct
        s, i, out = self.text, self.start, []
        opened: int | None = None

        def flush(end: int) -> None:
            nonlocal opened
            if opened is not None and s[opened:end].replace(_GAP, "").strip():
                hi = opened + len(s[opened:end].rstrip())
                out.append(_Raw("para", opened, hi, (opened, hi)))
            opened = None

        while i < self.end:
            par = _PAR_RE.match(s, i, self.end)
            if par:
                flush(i)
                i = par.end()
                continue
            c = s[i]
            if c.isspace() or c == _GAP:
                i += 1
                continue
            if c == "\\" and not s.startswith("\\[", i):
                m = _WORD_RE.match(s, i)
                name = m.group(1) if m else ""
                after = m.end() if m else i + 1
                if name.rstrip("*") in SECTIONS:
                    flush(i)
                    option = self.option(s, after)
                    lo, hi, end = self.argument(s, option[2] if option else after, i, f"\\{name}")
                    out.append(_Raw("section", i, end, (lo, hi), level=SECTIONS[name.rstrip("*")]))
                    i = end
                    continue
                if name == "begin":
                    env, lo, hi, end = self.environment(s, i, i)
                    if env in self.envs:
                        flush(i)
                        option = self.option(s, lo)
                        attribution = (option[0], option[1]) if option else None
                        inner = (option[2] if option else lo, hi)
                        out.append(_Raw("statement", i, end, inner, env, attribution))
                    elif env in ("abstract", "thebibliography"):
                        flush(i)
                        kind = "abstract" if env == "abstract" else "bibliography"
                        out.append(_Raw(kind, i, end, (lo, hi), env))
                    elif env in ("equation", "align*"):
                        opened = i if opened is None else opened
                    else:
                        raise self.refuse(f"\\begin{{{env}}}", i)
                    i = end
                    continue
                if name == "bibliography":
                    flush(i)
                    lo, hi, end = self.argument(s, after, i, "\\bibliography")
                    if self.bbl is None:
                        raise self.refuse("\\bibliography with no .bbl file held beside it", i)
                    out.append(_Raw("bibliography", i, end, (lo, hi), "bbl"))
                    i = end
                    continue
                if name in FRONT:
                    flush(i)
                    i = self.take_front(s, name, after, i)
                    continue
                if name == "setcounter":
                    flush(i)
                    lo, hi, end = self.argument(s, after, i, "\\setcounter")
                    if s[lo:hi].strip() != "page":  # it would change the numbers TeX prints
                        raise self.refuse(f"\\setcounter{{{s[lo:hi].strip()}}}", i)
                    i = self.argument(s, end, i, "\\setcounter")[2]
                    continue
                if name in BREAKS:
                    flush(i)
                    i = after
                    for _ in range(LAYOUT[name]):
                        i = self.argument(s, i, i, f"\\{name}")[2]
                    continue
                opened = i if opened is None else opened
                i = after
                continue
            opened = i if opened is None else opened
            i = self.skip(s, i)
        flush(self.end)
        return out

    def skip(self, s: str, i: int) -> int:
        """The offset after the formula, group, command or character at ``s[i]``."""
        if s[i] == "$" or s.startswith("\\[", i):
            return self.math_end(s, i, i)
        if s[i] == "{":
            return self.group(s, i, i)[2]
        if s[i] == "}":
            raise self.refuse("} that closes nothing", i)
        m = _WORD_RE.match(s, i)
        if m and m.group(1) == "begin":
            return self.environment(s, i, i)[3]
        return m.end() if m else i + 1

    # -- where the groups sit --------------------------------------------------------------------

    def locate(self, place: Place) -> int | None:
        """The offset a group's passage starts at, or ``None`` when its anchor says none here."""
        lo, hi = self.start, self.end
        starts = [0, *(m.end() for m in re.finditer("\n", self.source)), len(self.source)]
        at: int | None = None
        if place.lines is not None:
            first, last = place.lines
            if not 1 <= first <= last < len(starts):
                return None
            lo, hi = starts[first - 1], starts[last]
            at = self.space(self.text, lo)
        if place.label is not None:
            m = re.search(r"\\label\s*\{\s*" + re.escape(place.label) + r"\s*\}", self.text)
            if m is not None and at is None:
                at = m.start()
        if place.quote is not None:
            pattern = re.compile(r"\s+".join(re.escape(w) for w in place.quote.split()))
            near = at if place.lines is None and at is not None else lo
            found = pattern.search(self.source, near, hi) or pattern.search(self.source, lo, hi)
            if found is not None:
                at = found.start()
        return at if at is not None and self.start <= at < self.end else None

    def cuts(self, lo: int, hi: int, marks: list[int]) -> list[int]:
        """Where a paragraph is broken: at the sentence a passage starts in, outside every
        formula and group, never between a display and the clause that completes it, and never
        leaving a piece of fewer than ``MIN_WORDS`` words."""
        s, i, sentences = self.text, lo, []
        while i < hi:
            was_display = s.startswith(("$$", "\\[", "\\begin"), i)
            j = self.skip(s, i)
            k = self.space(s, j)
            if k > j and k < hi and not s[k].islower():
                after_display = was_display and s[k].isupper()
                stop = s[i] in ".!?" and self.ends_sentence(s[lo:i])
                closed = s[i] in "}')" and s[i - 1 : i] in (".", "!", "?")
                if after_display or stop or closed:
                    sentences.append(k)
            i = j
        chosen = [lo]
        for n, mark in enumerate(marks):
            before = marks[n - 1] if n else -1
            at = max((c for c in sentences if c <= mark), default=lo)
            if at > chosen[-1] and at > before:
                chosen.append(at)
        while len(chosen) > 1:
            ends = [*chosen[1:], hi]
            short = next(
                (n for n, (a, b) in enumerate(zip(chosen, ends, strict=True))
                 if len(s[a:b].split()) < MIN_WORDS),
                None,
            )  # fmt: skip
            if short is None:
                break
            del chosen[short if short else 1]
        return chosen

    @staticmethod
    def ends_sentence(before: str) -> bool:
        """Whether a full stop after ``before`` ends a sentence: not after an initial or one of
        the usual abbreviations."""
        word = re.split(r"[\s~(\[]", before)[-1]
        return not (
            word.lower() in _ABBREVIATIONS or re.fullmatch(r"(?:[A-Z]\.?)+", word) is not None
        )

    # -- words -----------------------------------------------------------------------------------

    def own_id(self, wanted: str) -> str:
        """``wanted`` as an id attribute, once; a repeat carries none."""
        if not self.live or wanted in self.ids:
            return ""
        self.ids.add(wanted)
        return f' id="{escape(wanted, quote=True)}"'

    def paragraphs(self, lo: int, hi: int) -> str:
        """The inside of an environment: its paragraphs, with no environment among them but a
        display."""
        out, i = [], lo
        while i < hi:
            par = _PAR_RE.search(self.text, i, hi)
            end = par.start() if par else hi
            html = self.words(self.text[i:end], i)
            if html.strip():
                out.append(f"<p>{html.strip()}</p>")
            i = par.end() if par else hi
        return "".join(out)

    def elsewhere(self, s: str, at: int, depth: int) -> str:
        """Text that does not sit at its own offset (a macro's, a ``.bbl``'s), rendered with no
        ids and every refusal named at ``at``."""
        live, self.live = self.live, False
        try:
            return self.words(s, at, depth)
        finally:
            self.live = live

    def words(self, s: str, base: int, depth: int = 0) -> str:  # noqa: PLR0912
        """Running text as HTML. ``base`` is where ``s`` sits in the source while ``live``."""
        if depth > MAX_DEPTH:
            raise self.refuse("groups or macros nested too deeply", base)
        out: list[str] = []
        run = _Run(s, base, depth, out)
        i = 0
        while i < len(s):
            at = base + i if self.live else base
            c = s[i]
            if c == _GAP:
                m = _GAP_RE.match(s, i)
                i = m.end() if m else i + 1
                continue
            if c == "$" or s.startswith("\\[", i):
                end = self.math_end(s, i, at)
                i = self.emit_math(run, i, end, at)
                continue
            if c == "{":
                lo, hi, end = self.group(s, i, at)
                if _PAR_RE.search(s, lo, hi):
                    raise self.refuse("a paragraph that ends inside braces", at)
                out.append(self.words(s[lo:hi], at + 1 if self.live else base, depth + 1))
                i = end
                continue
            if c == "}":
                raise self.refuse("} that closes nothing", at)
            if c == "\\":
                m = _WORD_RE.match(s, i)
                if m is None:
                    raise self.refuse("\\ at the end of the text", at)
                i = self.command(run, m, at)
                if i < 0:  # a font switch took the rest of its group
                    break
                continue
            for quote, shown in (("``", "\u201c"), ("''", "\u201d"), ("---", "\u2014"),
                                 ("--", "\u2013"), ("`", "\u2018"), ("'", "\u2019"),
                                 ("~", "&nbsp;")):  # fmt: skip
                if s.startswith(quote, i):
                    out.append(shown)
                    i += len(quote)
                    break
            else:
                out.append(escape(c, quote=True))
                i += 1
        return "".join(out)

    def emit_math(self, run: _Run, i: int, end: int, at: int) -> int:
        """The formula ``s[i:end]``, and what follows it on the same line."""
        s, out = run.s, run.out
        raw = s[i:end]
        if raw.startswith(("$$", "\\[")):
            out.append(self.display(raw[2:-2], at))
            return end
        body = escape("$" + self.math(raw[1:-1], at) + "$", quote=True)
        html = f'<span class="math">{body}</span>'
        tail = re.compile(r"[,.;:!?)\]]+").match(s, end)
        if tail and len(raw) <= NOWRAP_MAX:
            html = f'<span class="nw">{html}{escape(tail.group(0))}</span>'
            end = tail.end()
        out.append(html)
        return end

    def display(self, inner: str, at: int, *, attr: str = "") -> str:
        body = escape("$$" + self.math(inner, at) + "$$", quote=True)
        return f'<span class="math tex-display"{attr}>{body}</span>'

    def command(  # noqa: PLR0911, PLR0912, PLR0915 — one branch per command
        self, run: _Run, m: re.Match[str], at: int
    ) -> int:
        """The command at ``m`` as HTML; the offset after it, or -1 when it took the rest."""
        s, base, depth, out = run.s, run.base, run.depth, run.out
        name, i = m.group(1), m.end()
        if name.endswith("*") and name.rstrip("*") not in self.macros and name not in LAYOUT:
            name, i = name[:-1], i - 1

        def inside(lo: int, hi: int) -> str:
            return self.words(s[lo:hi], base + lo if self.live else base, depth + 1)

        if name.isalpha():  # TeX skips the space after a command's name
            after = self.space(s, i)
            i = after if not _PAR_RE.match(s, i) else i
        if name in self.unsupported:
            raise self.refuse(f"\\{name} (its definition is not read)", at)
        if name in self.macros:
            body, i = self.expand_one(s, name, i, at)
            out.append(self.elsewhere(body, at, depth + 1))
            return i
        if name in FONTS:
            if depth == 0:  # it would run to the end of the paper
                raise self.refuse(f"\\{name} outside braces", at)
            tag, rest = FONTS[name], inside(i, len(s))
            out.append(f"<{tag}>{rest}</{tag}>" if tag else rest)
            return -1
        if name in WRAPS:
            lo, hi, i = self.argument(s, i, at, f"\\{name}")
            tag = WRAPS[name]
            out.append(f"<{tag}>{inside(lo, hi)}</{tag}>" if tag else inside(lo, hi))
            return i
        if name == "parbox":
            option = self.option(s, i)
            i = self.argument(s, option[2] if option else i, at, "\\parbox")[2]
            lo, hi, i = self.argument(s, i, at, "\\parbox")
            out.append(inside(lo, hi))
            return i
        if name == "thanks":
            lo, hi, i = self.argument(s, i, at, "\\thanks")
            out.append(f' <span class="tex-thanks">({inside(lo, hi).strip()})</span>')
            return i
        if name in ACCENTS:
            lo, hi, i = self.argument(s, i, at, f"\\{name}")
            letter = re.sub(r"^\\([ij])\s*$", r"\1", s[lo:hi].strip())
            if len(letter) != 1:
                raise self.refuse(f"\\{name} on {s[lo:hi]!r}", at)
            out.append(escape(unicodedata.normalize("NFC", letter + ACCENTS[name]), quote=True))
            return i
        if name in SYMBOLS:
            out.append(escape(SYMBOLS[name], quote=True))
            return i
        if name == "\\":
            option = self.option(s, i)
            out.append("<br>")
            return option[2] if option and "\n" not in s[i : option[0]] else i
        if name in LAYOUT:
            for _ in range(LAYOUT[name]):
                i = self.argument(s, i, at, f"\\{name}")[2]
            return i
        if name == "label":
            return self.argument(s, i, at, "\\label")[2]  # read by ``number``
        if name in ("ref", "Cref", "cref"):
            lo, hi, i = self.argument(s, i, at, f"\\{name}")
            out.append(self.reference(name, s[lo:hi]))
            return i
        if name == "cite":
            return self.cite(run, i, at)
        if name == "begin":
            env, lo, hi, end = self.environment(s, m.start(), at)
            if env == "equation":
                number = self.tags.get(at, "") if self.live else ""
                attr = self.own_id(f"{self.prefix}eq-{slug(number)}") if number else ""
                tag = f"\\tag{{{number}}}" if number else ""
                out.append(self.display(s[lo:hi] + tag, at, attr=attr))
            elif env == "align*":
                inner = f"\\begin{{aligned}}{s[lo:hi]}\\end{{aligned}}"
                out.append(self.display(inner, at))
            else:
                raise self.refuse(f"\\begin{{{env}}}", at)
            return end
        raise self.refuse(f"\\{name}", at)

    def reference(self, command: str, labels: str) -> str:
        """``\\ref``'s number or ``\\Cref``'s name, linked; ``??`` for a label the paper never
        sets, which is what TeX prints."""
        shown = []
        for label in (x.strip() for x in labels.split(",")):
            said = (self.numbers if command == "ref" else self.names).get(label, "??")
            target = self.targets.get(label)
            words = escape(said, quote=True)
            shown.append(
                f'<a class="xref" href="#{escape(target, quote=True)}">{words}</a>'
                if target
                else words
            )
        return ", ".join(shown)

    def cite(self, run: _Run, i: int, at: int) -> int:
        """``\\cite[extra]{a,b}`` and amsrefs's ``\\cite{a}*{extra}``: the numbers of the
        bibliography's order (a style may compute other labels; the site does not)."""
        s, base = run.s, run.base
        option = self.option(s, i)
        lo, hi, i = self.argument(s, option[2] if option else i, at, "\\cite")
        keys = [k.strip() for k in s[lo:hi].replace(_GAP, "").split(",")]
        extra = (option[0], option[1]) if option else None
        if s[i : i + 1] == "*":
            a, b, i = self.argument(s, i + 1, at, "\\cite*")
            extra = (a, b)
        shown = []
        for key in keys:
            number = self.cites.get(key)
            shown.append(
                f'<a class="cite" href="#{self.prefix}bib-{escape(slug(key), quote=True)}">'
                f"{number}</a>"
                if number
                else "?"
            )
        more = ""
        if extra is not None:
            a, b = extra
            more = ", " + self.words(s[a:b], base + a if self.live else base, run.depth + 1)
        run.out.append(f"[{', '.join(shown)}{more}]")
        return i

    # -- mathematics -----------------------------------------------------------------------------

    def expand_one(self, s: str, name: str, i: int, at: int) -> tuple[str, int]:
        """The macro ``name`` with its arguments, read from ``s[i:]``."""
        macro, args = self.macros[name], []
        for n in range(macro.args):
            if n == 0 and macro.default is not None:
                option = self.option(s, i)
                if option is None:
                    args.append(macro.default)
                else:
                    args.append(s[option[0] : option[1]])
                    i = option[2]
                continue
            lo, hi, i = self.argument(s, i, at, f"\\{name}")
            args.append(s[lo:hi])
        return re.sub(
            r"#([1-9])",
            lambda m: args[int(m.group(1)) - 1] if int(m.group(1)) <= len(args) else m.group(0),
            macro.body,
        ), i

    def math(self, s: str, at: int, depth: int = 0) -> str:  # noqa: PLR0912
        """A formula's source as KaTeX is given it: comments and labels out, references as their
        numbers, the paper's macros expanded, and every command one KaTeX knows."""
        if depth > MAX_DEPTH or len(s) > MAX_EXPANDED:
            raise self.refuse("a macro that expands without end", at)
        s = _GAP_RE.sub("", s)
        out: list[str] = []
        i, level = 0, 0
        while i < len(s):
            m = _WORD_RE.match(s, i)
            if m is None:
                level += {"{": 1, "}": -1}.get(s[i], 0)
                if level < 0:
                    raise self.refuse("} that closes nothing in a formula", at)
                out.append(s[i])
                i += 1
                continue
            name, i = m.group(1), m.end()
            if name.endswith("*"):
                name, i = name[:-1], i - 1
            if name in self.unsupported:
                raise self.refuse(f"\\{name} (its definition is not read)", at)
            if name in self.macros:
                body, end = self.expand_one(s, name, i, at)
                try:
                    out.append(self.math(body, at, depth + 1))
                except TexError as exc:
                    if "without end" in exc.construct:
                        raise self.refuse(
                            f"\\{name} (a macro that expands without end)", at
                        ) from None
                    raise
                if sum(map(len, out)) > MAX_EXPANDED:
                    raise self.refuse(f"\\{name} (a macro that expands without end)", at)
                i = end
            elif name == "mbox":  # KaTeX has \text and no \mbox
                out.append("\\text")
            elif name == "label":
                i = self.argument(s, i, at, "\\label")[2]
            elif name == "ref":
                lo, hi, i = self.argument(s, i, at, "\\ref")
                out.append("\\text{" + self.numbers.get(s[lo:hi].strip(), "??") + "}")
            elif name.isalpha() and (name not in katex_commands() or name in UNTRUSTED):
                raise self.refuse(f"\\{name}", at)
            else:
                out.append("\\" + name)
        if level:
            raise self.refuse("{ that is never closed in a formula", at)
        return "".join(out)

    # -- the bibliography and the title block ----------------------------------------------------

    def bibliography(self, raw: _Raw) -> str:
        if raw.env == "bbl":
            text = self.bbl or ""
            items = self.amsrefs(text, raw.lo) or self.bibitems(text, raw.lo, live=False)
        else:
            items = self.bibitems(self.text[raw.inner[0] : raw.inner[1]], raw.inner[0], live=True)
        rows = "".join(
            f"<li{self.own_id(f'{self.prefix}bib-{slug(key)}')}>"
            f'<span class="bn">[{self.cites.get(key, "?")}]</span> {html}</li>'
            for key, html in items
        )
        return f'<h4 class="p-sec">References</h4><ol class="bib">{rows}</ol>'

    def bibitems(self, s: str, base: int, *, live: bool) -> list[tuple[str, str]]:
        if not live:  # a .bbl: its own definitions, then what is inside its environment
            m = re.search(r"\\begin\s*\{thebibliography\}", s)
            if m is None:
                raise self.refuse("a .bbl file with no bibliography in it", base)
            i = 0
            while (w := _WORD_RE.search(s, i, m.start())) is not None:
                i = self.define(s, w.group(1), w.end(), base)
            _, lo, hi, _ = self.environment(s, m.start(), base)
            s = s[lo:hi]
        found, marks = [], [m.start() for m in re.finditer(r"\\bibitem\b", s)]
        for a, b in zip(marks, [*marks[1:], len(s)], strict=True):
            option = self.option(s, a + len("\\bibitem"))
            at = base + a if live else base
            lo, hi, i = self.argument(
                s, option[2] if option else a + len("\\bibitem"), at, "\\bibitem"
            )
            text = _PAR_RE.sub(lambda m: " " * len(m.group(0)), s[i:b])
            html = self.words(text, base + i) if live else self.elsewhere(text, base, 0)
            found.append((s[lo:hi].strip(), html.replace("\\newblock", "").strip()))
        return found

    def amsrefs(self, s: str, at: int) -> list[tuple[str, str]]:
        """``\\bib{key}{type}{field={…}, …}`` entries, each as authors, title, where and when.
        What amsrefs does not print (a review number, an ISSN, a url) is not printed here."""
        found = []
        for m in re.finditer(r"\\bib\s*(?=\{)", s):
            lo, hi, i = self.argument(s, m.end(), at, "\\bib")
            key = s[lo:hi].strip()
            i = self.argument(s, i, at, "\\bib")[2]
            lo, hi, i = self.argument(s, i, at, "\\bib")
            fields: dict[str, list[str]] = {}
            k = lo
            while (f := re.compile(r"[\s,]*([A-Za-z]+)\s*=\s*(?=\{)").match(s, k, hi)) is not None:
                a, b, k = self.group(s, f.end(), at)
                fields.setdefault(f.group(1).lower(), []).append(
                    self.elsewhere(" ".join(s[a:b].split()), at, 1)
                    if f.group(1).lower() not in ("review", "issn", "isbn", "url", "doi", "label")
                    else ""
                )
            if s[k:hi].strip(" \n\t,"):
                raise self.refuse(f"\\bib{{{key}}} with a field that is not read", at)
            people = [
                " ".join(reversed([p.strip() for p in a.split(",", 1)]))
                for a in fields.pop("author", [])
            ]
            who = " and ".join(filter(None, [", ".join(people[:-1]), *people[-1:]]))
            title = ", ".join(fields.pop("title", []))
            said = [who, f"<em>{title}</em>" if title else ""]
            for name, shape in (("journal", "{}"), ("booktitle", "{}"), ("volume", "vol. {}"),
                                ("number", "no. {}"), ("pages", "{}"), ("date", "{}")):  # fmt: skip
                said += [shape.format(v) for v in fields.pop(name, [])]
            said += [v for values in fields.values() for v in values if v]
            found.append((key, ", ".join(x for x in said if x) + "."))
        return found

    def title_block(self) -> str:
        shape = {"title": '<p class="tex-title">{}</p>', "author": '<p class="tex-author">{}</p>'}
        out = []
        for name in FRONT:
            for lo, hi in self.front.get(name, []):
                flat = _PAR_RE.sub(lambda m: " " * len(m.group(0)), self.text[lo:hi])
                html = self.words(flat, lo)
                if html.strip():
                    out.append(shape.get(name, '<p class="tex-front">{}</p>').format(html.strip()))
        return "".join(out)

    # -- the paper -------------------------------------------------------------------------------

    def paper(self, places: Sequence[Place]) -> Paper:
        raws = self.blocks()
        self.number()
        marks: list[tuple[int, int, str]] = []
        unplaced = []
        for n, place in enumerate(places):
            at = self.locate(place)
            if at is None or not raws:
                unplaced.append(place.group)
            else:
                marks.append((at, n, place.group))
        marks.sort()
        blocks: list[Block] = []
        taken = 0
        for k, raw in enumerate(raws):
            mine = []
            while taken < len(marks) and (marks[taken][0] < raw.hi or k == len(raws) - 1):
                mine.append(marks[taken])
                taken += 1
            if raw.kind == "para":
                cuts = self.cuts(raw.lo, raw.hi, [at for at, _, _ in mine])
                for a, b in zip(cuts, [*cuts[1:], raw.hi], strict=True):
                    names = tuple(
                        g for at, _, g in mine
                        if (at >= a or a == raw.lo) and (at < b or b == raw.hi)
                    )  # fmt: skip
                    html = self.words(self.text[a:b], a).strip()
                    if not html and not names:
                        continue
                    end = a + len(self.text[a:b].rstrip())
                    blocks.append(
                        Block("para", self.line(a), self.line(max(a, end - 1)), f"<p>{html}</p>",
                              names, continues=a > raw.lo)
                    )  # fmt: skip
                continue
            blocks.append(self.other(raw, tuple(g for _, _, g in mine)))
        front = self.title_block()
        return Paper(front, tuple(blocks), dict(self.names), tuple(unplaced))

    def other(self, raw: _Raw, marks: tuple[str, ...]) -> Block:
        """A section heading, a statement, the abstract or the references."""
        first, last = self.line(raw.lo), self.line(raw.hi - 1)
        lo, hi = raw.inner
        if raw.kind == "section":
            number = self.tags.get(raw.lo, "")
            attr = self.own_id(f"{self.prefix}sec-{slug(number)}") if number else ""
            level = min(raw.level + 3, 6)
            shown = f'<span class="sec">{number}</span> ' if number else ""
            title = self.words(self.text[lo:hi], lo).strip()
            html = f'<h{level} class="p-sec"{attr}>{shown}{title}</h{level}>'
            return Block("section", first, last, html, marks, name=number or None)
        if raw.kind == "abstract":
            html = f'<p class="abs-label">Abstract</p>{self.paragraphs(lo, hi)}'
            return Block("abstract", first, last, html, marks)
        if raw.kind == "bibliography":
            return Block("bibliography", first, last, self.bibliography(raw), marks)
        name = self.printed[raw.lo]
        label = re.compile(r"\\label\s*\{([^{}]*)\}").search(self.text, lo, hi)
        attribution = ""
        if raw.attribution is not None:
            a, b = raw.attribution
            words = self.words(self.text[a:b], a).strip()
            attribution = f' <span class="thm-attr">({words})</span>'
        attr = self.own_id(f"{self.prefix}at-{raw.lo}")
        head = f"<strong>{escape(name, quote=True)}.</strong>{attribution} "
        inside = self.paragraphs(lo, hi) or "<p></p>"
        html = f'<div class="thm"{attr}>{inside.replace("<p>", "<p>" + head, 1)}</div>'
        return Block(
            "statement", first, last, html, marks,
            label=label.group(1).strip() if label else None, name=name,
        )  # fmt: skip


def convert(
    text: str, *, places: Sequence[Place] = (), bbl: str | None = None, prefix: str = "tex-"
) -> Paper:
    """The paper in ``text``, or ``TexError`` naming the first construct that is not known.
    ``bbl`` is the ``.bbl`` file held beside it; ``prefix`` keeps its ids apart from the page's."""
    return _Converter(text, bbl=bbl, prefix=prefix).paper(places)
