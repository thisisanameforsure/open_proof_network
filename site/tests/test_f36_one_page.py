"""F36-T7, T8 (D-37; the owner's feedback of 2026-12-03): a settled problem is one page.

Its paper and its video are two views under one switch, the paper first, both in the HTML; the old
§1-§6 are folded beneath. A label means one thing: the paper's label column and the video's parts
list name the same passages with the same labels, read from one mapping (``explained``), and a
passage the video does not explain says so rather than borrow a time. Synthetic TeX only.
"""

from __future__ import annotations

import copy
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import fixture
import pytest
import test_grouping_outline as outline
from grouping_support import NODE, make_keys, write_grouping
from harness import TARGET
from test_watch import put, record, statement_hashes

from opn_site import explained, model, paper_view, render

ROOT_NODE = "and-swap-reassoc"
LEMMA = "tutorial-and-swap"
PAGE = f"problems/{TARGET}/index.html"
OLD = f"problems/{TARGET}/paper/index.html"


def settled_grouping() -> dict[str, Any]:
    """The shown fixture's record plus a step under Proposition 2.1 that the video explains on its
    own, and one that it does not."""
    doc = outline.shown_doc("f" * 64)
    doc["supersedes"] = None
    step = {
        "id": "the-swap", "title": "The swap", "short": None, "summary": "One step.",
        "kind": "proof-step", "parent": "upper-bound", "members": [{"node": LEMMA}],
        "anchor": {"document": "alon", "lines": [9, 10]}, "coverage": "full", "covered_by": None,
        "why": None, "route": None, "basis": "read",
    }  # fmt: skip
    carried = {**copy.deepcopy(step), "id": "carried", "title": "A carried step", "members": [],
               "covered_by": "the-swap"}  # fmt: skip
    doc["groups"] += [step, carried]
    return doc


def settled_root(tmp: Path, keys: dict[str, Path], *, video: bool, paper: bool = True) -> Path:
    root = outline.base(tmp, keys)
    fixture.attest(root, ROOT_NODE, 3)
    if paper:
        write_grouping(root, settled_grouping())
    outline.publish(root)
    if video:
        put(root, record(statement_hashes(root)))
    return root


class Site:
    def __init__(self, root: Path) -> None:
        self.site = model.load_site(root, fixture.COMMIT)
        self.tv = self.site.targets[TARGET]
        self.files = render.render_site(self.site, repo_url=outline.REPO)
        self.page = self.files[PAGE]


@pytest.fixture(scope="module")
def keys(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    return make_keys(tmp_path_factory.mktemp("one-page-keys"))


@pytest.fixture(scope="module")
def both(tmp_path_factory: pytest.TempPathFactory, keys: dict[str, Path]) -> Iterator[Site]:
    yield Site(settled_root(tmp_path_factory.mktemp("one-page"), keys, video=True))


def words(html: str) -> str:
    return outline.plain(html)


def between(page: str, start: str, end: str) -> str:
    return page[page.index(start) : page.index(end, page.index(start))]


def view(page: str, name: str) -> str:
    """The HTML of one view: from its marker to the next marker, or to the folded sections."""
    m = re.search(rf'<div class="view" id="{name}".*?<!-- /{name} -->', page, re.S)
    assert m is not None, f"the page has no {name} view"
    return m.group(0)


# --- one page (T7) --------------------------------------------------------------------------------


def test_the_paper_and_the_video_are_one_page_paper_first(both: Site) -> None:
    page = both.page
    assert page.index('id="paper"') < page.index('id="video"')
    assert 'class="paper-text"' in view(page, "paper")
    assert "<video" in view(page, "video")
    assert page.count("<h1") == 1


def test_the_switch_names_both_views_and_the_length(both: Site) -> None:
    switch = re.search(r'<div class="view-switch".*?</div>', both.page, re.S)
    assert switch is not None
    said = words(switch.group(0))
    assert "The paper" in said and "The video · 0:03" in said
    tabs = re.findall(r'<button[^>]*role="tab"[^>]*>', switch.group(0))
    assert [re.search(r'aria-controls="(\w+)"', t).group(1) for t in tabs] == ["paper", "video"]  # type: ignore[union-attr]
    assert 'aria-selected="true"' in tabs[0] and 'aria-selected="false"' in tabs[1]
    assert "hidden" in switch.group(0).split(">", 1)[0], "without script there is nothing to switch"


def test_the_old_paper_address_goes_to_the_problem_page(both: Site) -> None:
    old = both.files[OLD]
    assert f'content="0; url=/problems/{TARGET}/"' in old
    assert "paper-text" not in old


def test_nothing_of_the_video_or_the_reading_is_above_the_fence(both: Site) -> None:
    page = both.page
    fence = page.index('class="fence"')
    assert page.index('class="checked"') < page.index('class="drafted"') < fence
    assert fence < page.index('class="view-switch"') < page.index("<video")
    assert "<video" not in page[:fence] and "watch-checked" not in page


def test_the_paper_s_result_leads_and_the_root_is_named_under_it(both: Site) -> None:
    head = between(both.page, '<section class="paper-top', 'class="two-boxes"')
    h1 = re.search(r"<h1.*?</h1>", head, re.S)
    assert h1 is not None and "The upper bound" in h1.group(0)
    assert "statement" in words(head) and f"/nodes/{TARGET}/{ROOT_NODE}/" in head


def test_one_status_line(both: Site) -> None:
    head = between(both.page, '<section class="paper-top', 'class="two-boxes"')
    assert head.count('class="status-line"') == 1
    line = words(between(head, 'class="status-line"', "</p>"))
    assert "proved" in line and "explained" in line and "written up" in line
    for old in ("no longer accepts work", "0 statements open", "The statement is not yet checked"):
        assert old not in words(head)


def test_the_old_sections_are_folded_beneath(both: Site) -> None:
    page = both.page
    after = page[page.index("<!-- /video -->") :]
    folds = re.findall(
        r'<details class="settled-fold" id="([\w-]+)"><summary>(.*?)</summary>', after
    )
    names = [words(s).strip() for _, s in folds]
    assert names[0].startswith("§1 How it was proved, statement by statement")
    assert names[-1].endswith("Record")
    assert [n[:2] for n in names] == [f"§{k}" for k in range(1, len(names) + 1)]
    assert " open" not in "".join(re.findall(r'<details class="settled-fold"[^>]*>', after))
    for anchor in ("proof", "statement", "people", "known", "record"):
        assert page.count(f'id="{anchor}"') == 1, anchor
    proof = between(after, 'id="proof"', 'id="statement"')
    assert "How it was proved (in words, unverified)" not in proof.split("graph-grid")[-1], (
        "the words open §1; they are no third section after the drawing"
    )


def test_the_checked_box_shows_the_statement_and_folds_the_imports(both: Site) -> None:
    box = between(both.page, '<section class="checked"', "</section>")
    shown = re.sub(r"<details.*?</details>", "", box, flags=re.S)
    claim = paper_view.statement_lean(both.tv.nodes[NODE].statement).split(" : ", 1)[1]
    assert claim.split("\n")[0] in words(shown)
    assert "theorem " not in words(shown) and "theorem " in words(box)


def test_a_statement_is_cut_where_its_claim_starts_and_never_through_a_binder() -> None:
    lean = "import Mathlib\nimport Defs.A\n\nopen Nat\n\ntheorem t : ∀ n, n = n := by\n  sorry\n"
    assert paper_view.statement_parts(lean) == (
        "import Mathlib\nimport Defs.A\n\nopen Nat\n\ntheorem t :", "∀ n, n = n",
    )  # fmt: skip
    bound = lean.replace("t : ∀ n, n = n", "t (n : Nat) : n = n")
    assert paper_view.statement_parts(bound) == (
        "import Mathlib\nimport Defs.A\n\nopen Nat", "theorem t (n : Nat) : n = n",
    )  # fmt: skip


def test_the_write_up_says_the_paper_is_here(both: Site) -> None:
    people = both.page[both.page.index('id="people"') :]
    said = words(people)
    assert "The paper is on this page" in said and 'href="#paper"' in people


def test_no_raw_id_in_the_reader_s_text_of_the_top_and_the_video(both: Site) -> None:
    top = both.page[both.page.index('<section class="paper-top') : both.page.index('id="proof"')]
    top = re.sub(
        r'<pre class="lean.*?</pre>|<details class="lean-head.*?</details>', "", top, flags=re.S
    )
    said = words(re.sub(r'<p class="crumbs">.*?</p>', "", top, flags=re.S))
    assert not re.search(r"\((?:D-\d+|Stages|v\d\.\d+)", said), "a rule number"
    video = words(view(both.page, "video"))
    labelled = [n for n, nv in both.tv.nodes.items() if nv.graph_entry.get("label_source") != "id"]
    for nid in labelled:
        assert nid not in video, nid


# --- the same names and labels on both sides (T8) -------------------------------------------------


def paper_marks(page: str) -> dict[str, tuple[str, str | None]]:
    """Group -> its label on the paper's side, and the part its time control names."""
    out: dict[str, tuple[str, str | None]] = {}
    for m in re.finditer(r'<div class="mk-wrap">(.*?)</details>(.*?)</div>', page, re.S):
        gid = re.search(r'id="group-([\w-]+)"', m.group(1))
        assert gid is not None
        summary = m.group(1).split("</summary>")[0]
        st = re.search(r'class="st st-([\w-]+)"', summary)
        part = re.search(r'class="mk-time(?: near)?" href="#part-([\w-]+)"', m.group(2))
        out[gid.group(1)] = (st.group(1) if st else "", part.group(1) if part else None)
    return out


def near_marks(page: str) -> dict[str, str]:
    """Group -> the passage it borrows its time from, for labels whose time is a neighbour's."""
    out: dict[str, str] = {}
    for m in re.finditer(r'<div class="mk-wrap">(.*?)</details>(.*?)</div>', page, re.S):
        gid = re.search(r'id="group-([\w-]+)"', m.group(1))
        near = re.search(r'class="mk-time near".*?data-from="([\w-]+)"', m.group(2), re.S)
        if gid and near:
            out[gid.group(1)] = near.group(1)
    return out


def video_marks(page: str) -> dict[str, list[tuple[str, str]]]:
    """Part -> the passages its row names, each with the label it wears there."""
    out: dict[str, list[tuple[str, str]]] = {}
    for m in re.finditer(r'<li[^>]* data-part="([\w-]+)".*?</li><!-- part -->', page, re.S):
        out[m.group(1)] = [
            (g, s)
            for g, s in re.findall(
                r'<a href="#group-([\w-]+)">.*?</a>(?: <span class="st st-([\w-]+)")?', m.group(0)
            )
        ]
    return out


def test_the_two_lists_agree(both: Site) -> None:
    marks, parts = paper_marks(both.page), video_marks(both.page)
    assert marks and list(parts) == ["p1", "p2"]
    for part, named in parts.items():
        for gid, label in named:
            assert marks[gid][0] == label, f"{part} calls {gid} {label}"
            assert marks[gid][1] is not None, f"{part} explains {gid}, whose label has no time"
    first = {g: p for p, named in reversed(parts.items()) for g, _ in named}
    for gid, part in first.items():
        assert marks[gid][1] == part, gid
    assert marks["upper-bound"][1] == "p2" and marks["the-swap"][1] == "p2"


def test_a_passage_with_no_part_takes_its_carrier_s_or_its_neighbour_s(both: Site) -> None:
    """F36-Q10 as the owner ruled it: every label has a time. One the video does not reach takes
    the part of the nearest label before it in the paper that has one (after it, if none is
    before), and says that the time is a neighbour's."""
    marks = paper_marks(both.page)
    assert marks["carried"][1] == "p2"
    assert "not in the video" not in both.page
    assert all(part is not None for _, part in marks.values()), marks
    near = near_marks(both.page)
    assert "lower-bound" in near and "carried" not in near
    order = list(marks)
    own = [g for g in order if g not in near]
    for gid, src in near.items():
        i = order.index(gid)
        before = [g for g in own if order.index(g) < i]
        after = [g for g in own if order.index(g) > i]
        assert src == (before[-1] if before else after[0]), gid
        assert marks[gid][1] == marks[src][1], gid


def test_every_part_has_a_name_in_the_paper_or_says_there_is_none(both: Site) -> None:
    for m in re.finditer(r'<li[^>]* data-part="([\w-]+)".*?</li><!-- part -->', both.page, re.S):
        said = words(m.group(0))
        assert "in the paper:" in said or "not a passage of the paper" in said, m.group(1)
        assert "About:" not in said


def test_the_mapping_is_the_record_s_own() -> None:
    groups = [
        {"id": "a", "members": [{"node": "n1"}], "parent": None, "covered_by": None},
        {"id": "b", "members": [{"node": "n2"}], "parent": "a", "covered_by": None},
        {"id": "c", "members": [], "parent": "b", "covered_by": None},
        {"id": "d", "members": [], "parent": None, "covered_by": "a"},
        {"id": "e", "members": [], "parent": None, "covered_by": None},
    ]
    parts = [
        {"id": "p1", "statements": [{"id": "n1"}]},
        {"id": "p2", "statements": [{"id": "n2"}]},
        {"id": "p3", "statements": [{"id": "n1"}, {"id": "n2"}]},
    ]
    got = explained.read({"groups": groups}, {"parts": parts})
    assert got.groups_of == {"p1": ["a"], "p2": ["b"], "p3": ["a", "b"]}
    assert got.part_of == {"a": "p1", "b": "p2", "c": "p2", "d": "p1"}
    assert got.via == {"c": "b", "d": "a"}
    assert got.summary == {"p3"}


# --- what is not there ----------------------------------------------------------------------------


def test_a_settled_problem_with_no_video_has_no_switch(
    tmp_path: Path, keys: dict[str, Path]
) -> None:
    page = Site(settled_root(tmp_path, keys, video=False)).page
    assert 'class="paper-text"' in page and "view-switch" not in page and "<video" not in page
    assert "not in the video" not in page and "/watch.js" not in page


def test_a_settled_problem_with_no_paper_shows_the_video_alone(
    tmp_path: Path, keys: dict[str, Path]
) -> None:
    files = Site(settled_root(tmp_path, keys, video=True, paper=False))
    assert "<video" in files.page and "view-switch" not in files.page
    assert 'class="paper-text"' not in files.page and OLD not in files.files
    assert files.page.index('class="fence"') < files.page.index("<video")


def test_an_open_problem_keeps_its_paper_page(tmp_path: Path, keys: dict[str, Path]) -> None:
    root = outline.base(tmp_path, keys)
    write_grouping(root, settled_grouping())
    outline.publish(root)
    s = Site(root)
    assert str(s.tv.index_entry["status"]) != "resolved", "guard"
    assert 'class="paper-text"' in s.files[OLD] and 'class="paper-text"' not in s.page
    assert paper_view.COMMENTARY in s.files[OLD]
