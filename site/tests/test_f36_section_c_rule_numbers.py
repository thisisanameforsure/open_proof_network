"""F36-T12 (the owner's feedback of 2026-12-03, item 22): no rule numbers in a reader's text.

The problem page's own sentences named the decision each rests on ("(D-9 v3.12)", "(Stages v3.17)",
"(v3.20)"). They leave the sentences and stand together in the footer's "Source of this page", so
nothing is lost. A contributor's words, Lean and a hover card are left as they were written; the
other pages keep their sentences. "Imported from erdos (none-stated)" says the same in words.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from html.parser import HTMLParser
from pathlib import Path

import fixture
import pytest

from opn_site import model, render, rule_numbers

REPO = "https://github.com/example/graph"
FOLD = re.compile(r'<details class="page-source">.*?</details>', re.S)
RULE = re.compile(r"\bD-\d+\b|\bv3\.\d+\b|\bF\d\d-[TRQ]\d+\b")


class _Text(HTMLParser):
    """Every word on the page, folded or not, but a record's prose, Lean and the hover cards."""

    VOID = frozenset({"br", "hr", "img", "input", "link", "meta", "source", "track", "wbr"})
    LEAVE = frozenset({"prose", "untrusted-title", "math", "term-card", "proto"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[tuple[str, bool]] = []
        self.out: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self.VOID:
            return
        classes = set((dict(attrs).get("class") or "").split())
        left = tag in ("pre", "code", "script", "style") or bool(classes & self.LEAVE)
        self.stack.append((tag, left or (bool(self.stack) and self.stack[-1][1])))

    def handle_endtag(self, tag: str) -> None:
        while self.stack and self.stack.pop()[0] != tag:
            pass

    def handle_data(self, data: str) -> None:
        if not (self.stack and self.stack[-1][1]):
            self.out.append(data)


def words(html: str) -> str:
    p = _Text()
    p.feed(html)
    return " ".join("".join(p.out).split())


def rules_in(text: str) -> list[str]:
    return [text[max(0, m.start() - 40) : m.end() + 5] for m in RULE.finditer(text)]


@pytest.fixture(scope="module")
def listed(tmp_path_factory: pytest.TempPathFactory) -> tuple[model.Site, dict[str, str]]:
    root = fixture.build_with_listed_target(tmp_path_factory.mktemp("rules"))
    site = model.load_site(root, fixture.COMMIT)
    return site, render.render_site(site, repo_url=REPO)


def problem_pages(pages: dict[str, str], site: model.Site) -> dict[str, str]:
    return {t: pages[f"problems/{t}/index.html"] for t in site.targets}


@pytest.mark.parametrize(
    "build",
    [
        fixture.build_with_listed_target,
        fixture.build_with_qa_target,
        fixture.build_with_stewards,
        fixture.build_with_resolutions,
        fixture.build_with_evidenced_target,
        fixture.build_with_review,
    ],
    ids=lambda b: b.__name__,
)
def test_a_problem_page_names_no_rule_outside_its_source_fold(
    tmp_path: Path, build: Callable[[Path], Path]
) -> None:
    site = model.load_site(build(tmp_path), fixture.COMMIT)
    r = render.Renderer(site, repo_url=REPO, api_url="https://api.example.org")
    for tid, tv in site.targets.items():
        assert rules_in(words(FOLD.sub("", r.target(tv)))) == [], tid


def test_the_source_fold_names_the_rules_that_left(
    listed: tuple[model.Site, dict[str, str]],
) -> None:
    site, pages = listed
    for tid, page in problem_pages(pages, site).items():
        fold = FOLD.search(page)
        assert fold is not None
        said = words(fold.group(0))
        assert "Protocol rules" in said, tid
        assert "D-32" in said and ("D-9 v3.12" in said or tid != fixture.LISTED_TARGET), said
        assert 'href="/docs/architecture-decisions.html"' in fold.group(0)


def test_the_sentences_are_whole_without_them(
    listed: tuple[model.Site, dict[str, str]],
) -> None:
    site, pages = listed
    for page in problem_pages(pages, site).values():
        said = words(FOLD.sub("", page))
        assert "()" not in said and "( " not in said
        assert "Documented external attempts" in said


def test_another_page_keeps_its_sentences_and_its_fold(
    listed: tuple[model.Site, dict[str, str]],
) -> None:
    _site, pages = listed
    others = {p: h for p, h in pages.items() if p.startswith("nodes/") and p.endswith(".html")}
    assert others
    assert all("Protocol rules this page" not in h for h in others.values())


def test_the_source_is_said_in_words(listed: tuple[model.Site, dict[str, str]]) -> None:
    site, pages = listed
    page = pages[f"problems/{fixture.LISTED_TARGET}/index.html"]
    said = words(page)
    assert "none-stated" not in said
    assert "Imported from erdos" not in said
    assert "the Erdős problems site" in said
    assert "the source states no licence" in said
    r = render.Renderer(site, repo_url=REPO)
    assert fixture.UNLICENSED["url"] in r.source_line(site.targets[fixture.LISTED_TARGET])


@pytest.mark.parametrize(
    ("html", "out", "found"),
    [
        ("<p>None yet (D-32).</p>", "<p>None yet.</p>", ["D-32"]),
        ("<p>QA (D-9 v3.12): ok</p>", "<p>QA: ok</p>", ["D-9 v3.12"]),
        ("<p>a (Stages v3.17; D-3) b (v3.20)</p>", "<p>a b</p>", ["Stages v3.17", "D-3", "v3.20"]),
        ("<p>a (with words; D-8)</p>", "<p>a (with words)</p>", ["D-8"]),
        ("<p>a (D-8) b (D-8)</p>", "<p>a b</p>", ["D-8"]),
        ("<p>a (D-3; <a>how</a>)</p>", "<p>a (<a>how</a>)</p>", ["D-3"]),
        ("<p>a (<a>how</a>, D-3) b</p>", "<p>a (<a>how</a>) b</p>", ["D-3"]),
        ("<p>(see D-8 for it)</p>", "<p>(see D-8 for it)</p>", []),
        ('<a title="x (D-8)">y</a>', '<a title="x (D-8)">y</a>', []),
        ("<pre>x (D-8)</pre><code>(D-8)</code>", "<pre>x (D-8)</pre><code>(D-8)</code>", []),
        ('<div class="prose"><p>as I said (D-8)</p></div>',) * 2 + ([],),
        ('<span class="untrusted-title">the argument (annex text, D-31)</span>',) * 2 + ([],),
        ('<span class="math">$x$ is read (D-9)</span>',) * 2 + ([],),
        ('<span class="proto">rule (D-8)</span>',) * 2 + ([],),
        (
            '<div class="prose-block untrusted"><p class="label">note (D-32), by a</p>'
            '<div class="prose">b (D-8)<br>c (D-8)</div></div><p>d (D-9)</p>',
            '<div class="prose-block untrusted"><p class="label">note, by a</p>'
            '<div class="prose">b (D-8)<br>c (D-8)</div></div><p>d</p>',
            ["D-32", "D-9"],
        ),
    ],
)
def test_only_the_sites_own_words_lose_a_number(html: str, out: str, found: list[str]) -> None:
    assert rule_numbers.take_out(html) == (out, found)


def test_a_contributors_note_is_left_as_written(tmp_path: Path) -> None:
    root = fixture.build_with_listed_target(tmp_path / "g")
    note = root / "targets" / fixture.LISTED_TARGET / "note.md"
    note.write_text("The state of it (D-6 v3.17), as I read it.\n", encoding="utf-8")
    site = model.load_site(root, fixture.COMMIT)
    page = render.render_site(site, repo_url=REPO)[f"problems/{fixture.LISTED_TARGET}/index.html"]
    assert "The state of it (D-6 v3.17), as I read it." in page
