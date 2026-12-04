"""F36-T12 (the owner's feedback of 2026-12-03, item 22): rule numbers out of a reader's text.

The problem page's own sentences name the decision they rest on — ``(D-9 v3.12)``, ``(Stages
v3.17)``, ``(v3.20)`` — which tells a mathematician nothing. ``take_out`` removes them from a
rendered body and returns them, for the page's "Source of this page". The shared sentences keep
their numbers in the source, so the other pages that use them are unchanged.

Only the site's own words are touched. A record's words stay as they were written: the elements that
hold them are named in ``RECORD`` (a class is enough, whatever the tag), and Lean, code, links' own
text of file names, scripts and attributes are never read. A hover card keeps its protocol line,
where F34-R6 lets a code stay.
"""

from __future__ import annotations

import re

#: One rule's number as the site writes it: a decision with its version, step, layer or item, a
#: stage of the plan, a version alone, or a build note.
_ITEM = re.compile(
    r"(?:(?:D-\d+|Stages)(?:\s+(?:v\d+\.\d+|steps?\s+\d+|layer\s+\d+|intake|#\d+))*"
    r"|v\d+\.\d+|F\d\d(?:-[A-Z]+\d+)?)"
)
_PAREN = re.compile(r"\s*\(([^()]*)\)")
#: A parenthesis with a link inside it is two text nodes: "(D-3; " before the link, "; D-3)" after.
_OPENS = re.compile(rf"\(\s*({_ITEM.pattern})\s*[,;]\s*(?=[^()]*\Z)")
_CLOSES = re.compile(rf"\A([^()]*?)\s*[,;]\s*({_ITEM.pattern})\s*\)")
_SPLIT = re.compile(r"\s*(?:[,;]|\band\b)\s*")
_TOKEN = re.compile(r"(<!--.*?-->|<[^>]+>)", re.S)
_TAG = re.compile(r"<(/?)([a-zA-Z][\w-]*)([^>]*)>", re.S)
_CLASS = re.compile(r'\bclass="([^"]*)"')
_VOID = frozenset({"br", "hr", "img", "input", "link", "meta", "source", "track", "wbr"})
_OPAQUE_TAGS = frozenset({"pre", "code", "script", "style", "svg"})

#: The classes of the elements whose text a contributor, a curator's record or another site wrote.
RECORD = frozenset({"prose", "untrusted", "untrusted-title", "math", "paper-col"})
#: The site's own line over a record's block ("note (D-32), author not recorded"), inside it.
_LABEL = frozenset({"block-label", "label"})
#: Where F34-R6 lets a code stay: a hover card.
_HOVER = frozenset({"term-card", "proto"})


def is_rule(text: str) -> bool:
    return _ITEM.fullmatch(text.strip()) is not None


def _from_text(text: str, found: list[str]) -> str:
    """One text node without its parentheses' rule numbers; words beside them stay."""

    def keep(rule: str) -> None:
        said = " ".join(rule.split())
        if said not in found:
            found.append(said)

    def drop(m: re.Match[str]) -> str:
        items = _SPLIT.split(m.group(1).strip())
        rules = [i for i in items if is_rule(i)]
        if not rules:
            return m.group(0)
        for rule in rules:
            keep(rule)
        kept = [i for i in items if i and not is_rule(i)]
        return f" ({'; '.join(kept)})" if kept else ""

    def opens(m: re.Match[str]) -> str:
        keep(m.group(1))
        return "("

    def closes(m: re.Match[str]) -> str:
        keep(m.group(2))
        return f"{m.group(1)})"

    return _OPENS.sub(opens, _CLOSES.sub(closes, _PAREN.sub(drop, text)))


def take_out(html: str, *, record: frozenset[str] = RECORD) -> tuple[str, list[str]]:
    """``html`` with the rule numbers out of the site's own sentences, and each of them once, in the
    order they stood."""
    found: list[str] = []
    out: list[str] = []
    stack: list[tuple[str, bool]] = []
    for token in _TOKEN.split(html):
        tag = _TAG.fullmatch(token)
        if tag is None:
            closed = bool(stack) and stack[-1][1]
            out.append(token if closed or token.startswith("<!--") else _from_text(token, found))
            continue
        out.append(token)
        closing, name, attrs = tag.group(1), tag.group(2).lower(), tag.group(3)
        if closing:
            while stack and stack.pop()[0] != name:
                pass
        elif name not in _VOID and not attrs.rstrip().endswith("/"):
            m = _CLASS.search(attrs)
            classes = set(m.group(1).split()) if m else set()
            inside = bool(stack) and stack[-1][1]
            closes = name in _OPAQUE_TAGS or bool(classes & (record | _HOVER))
            stack.append((name, closes or (inside and not classes & _LABEL)))
    return "".join(out), found
