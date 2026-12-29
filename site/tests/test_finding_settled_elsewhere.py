"""F04-T64 (R14's flag where a reader looks; D-10 v3.12): a problem settled elsewhere says so.

On 2026-12-28, 95 problems the site listed as open had been settled by someone else, 87 of them by
the registry's own mark on our statement. The watcher's notice reached only a paragraph deep in the
record section, so a visitor to erdos-14 read "open" of a problem solved in September.

The mark is the source's word, never the network's: the status stays what the graph derives, the
source is named and linked, and a problem resolved here needs no mark at all.
"""

from __future__ import annotations

from pathlib import Path

import fixture
import pytest

from opn_gate import products, qa, watch
from opn_site import model, render

REPO = "https://github.com/example/graph"
API = "https://api.example.test"
TARGET = fixture.QA_TARGET
VARIANT = "variant-settles"
FC = "https://github.com/google-deepmind/formal-conjectures/blob/" + "d" * 40 + "/F/E/14.lean"
ERDOS = "https://www.erdosproblems.com/14"


def built(
    tmp_path: Path, url: str, status: str, *, stale: bool = False
) -> tuple[model.Site, dict[str, str]]:
    root = fixture.build_with_qa_target(tmp_path)
    target = root / "targets" / TARGET
    for path in (target / "drift").glob("*.yaml"):
        path.unlink()
    watch.write_drift(
        target,
        watch.DriftRecord(
            kind="resolved-elsewhere",
            state="flagged",
            statement_hash="0" * 64 if stale else qa.subject_hash(target, "root"),
            date="2026-12-28T20:00:00Z",
            author="opn-watcher",
            citation={"url": url, "status": status, "text": "<b>erdos_14</b> is marked solved"},
        ),
    )
    products.generate(root, rendered_from=fixture.COMMIT, commit_time=fixture.NOW).write(root)
    site = model.load_site(root, fixture.COMMIT)
    return site, render.render_site(site, repo_url=REPO, api_url=API)


def page(files: dict[str, str]) -> str:
    return files[f"problems/{TARGET}/index.html"]


@pytest.mark.parametrize(
    ("url", "status", "source", "word", "mark"),
    [
        (
            FC,
            "research solved: the answer is no",
            "Formal Conjectures",
            "solved: the answer is no",
            "settled elsewhere",
        ),
        (FC, "research solved", "Formal Conjectures", "solved", "settled elsewhere"),
        (ERDOS, "disproved (Lean)", "The Erdős problems site", "disproved", "settled elsewhere"),
        # Neither a proof nor a counterexample: "settled" says more than is known.
        (ERDOS, "independent", "The Erdős problems site", "independent", "limited by the axioms"),
    ],
)
def test_the_problem_page_and_the_list_say_where_it_was_settled(  # noqa: PLR0917
    tmp_path: Path, url: str, status: str, source: str, word: str, mark: str
) -> None:
    _, files = built(tmp_path, url, status)
    head = page(files).split('<nav class="onpage"')[0]
    assert (
        f'<p class="settled-note"><strong>{mark.capitalize()}.</strong> '
        f'<a href="{url}">{source}</a> '
        f"lists it as &ldquo;{word}&rdquo; (seen 2026-12-28). "
        "Nothing that settles it has merged here yet.</p>"
    ) in head
    assert mark in head.split('class="head-sentence"')[0], "beside the status"
    row = files["problems/index.html"].split(f'href="/problems/{TARGET}/"')[1].split("</p>")[0]
    assert mark in row


def test_a_problem_without_a_notice_carries_no_mark(tmp_path: Path) -> None:
    """A notice on an earlier revision of the statement says nothing of this one (F12-Q16)."""
    _, files = built(tmp_path, FC, "research solved", stale=True)
    assert "settled elsewhere" not in page(files).lower()
    assert "settled-note" not in page(files)


def test_a_problem_resolved_here_needs_no_word_from_elsewhere(tmp_path: Path) -> None:
    site, _ = built(tmp_path, FC, "research solved")
    site.targets[TARGET].index_entry["status"] = "resolved"
    files = render.render_site(site, repo_url=REPO, api_url=API)
    assert "settled elsewhere" not in page(files).split('<nav class="onpage"')[0].lower()


# -- F04-T65: a proof or disproof of it has merged here, and the problem still reads open -------


def with_a_proved_variant(site: model.Site, relation: str, status: str = "proved") -> None:
    """The problem's root still open beside a variant that settles it, as graph.json has them
    between the variant's merge and the root's closure."""
    tv = site.targets[TARGET]
    row = next(iter(tv.graph["nodes"]))
    tv.graph["nodes"].append(
        {**row, "node_id": VARIANT, "origin": "variant", "relation": relation, "status": status}
    )


def note(tmp_path: Path, relation: str, status: str = "proved", **kw: bool) -> str:
    site, _ = built(tmp_path, FC, "research solved", **kw)
    with_a_proved_variant(site, relation, status)
    r = render.Renderer(site, repo_url=REPO, decisions_doc=None)
    return r.settled_note(site.targets[TARGET])


@pytest.mark.parametrize(
    ("relation", "lead", "what"),
    [("refutes", "Disproved here", "a disproof"), ("resolves", "Proved here", "a proof")],
)
def test_a_problem_settled_by_a_merged_variant_says_so_and_why_it_reads_open(
    tmp_path: Path, relation: str, lead: str, what: str
) -> None:
    """Found on 2026-12-28 with eleven disproofs merged: each page said "open" and nothing else,
    and six were about to say that nothing which settles them had merged here."""
    said = note(tmp_path, relation)
    assert f"<strong>{lead}.</strong> Lean has checked {what} of the statement as written" in said
    assert f'href="/nodes/{TARGET}/{VARIANT}/"' in said
    assert "The problem reads as settled once the network has joined the two" in said
    assert "vouch" not in said  # D-12 v3.59: an unchecked statement is a note of its own
    assert "lists it as &ldquo;solved&rdquo;" in said  # the source's word stands beside it
    assert "Nothing that settles it has merged here yet" not in said


def test_the_note_needs_no_notice_from_elsewhere(tmp_path: Path) -> None:
    said = note(tmp_path, "refutes", stale=True)
    assert "Disproved here" in said and "lists it as" not in said


@pytest.mark.parametrize(
    ("relation", "status"), [("refutes", "ready"), ("partial", "proved"), ("related", "proved")]
)
def test_an_open_or_weaker_variant_settles_nothing(
    tmp_path: Path, relation: str, status: str
) -> None:
    said = note(tmp_path, relation, status)
    assert " here.</strong>" not in said
    assert "Nothing that settles it has merged here yet" in said


def test_a_problem_that_reads_resolved_needs_no_such_note(tmp_path: Path) -> None:
    site, _ = built(tmp_path, FC, "research solved")
    with_a_proved_variant(site, "refutes")
    site.targets[TARGET].index_entry["status"] = "resolved"
    r = render.Renderer(site, repo_url=REPO, decisions_doc=None)
    assert r.settled_note(site.targets[TARGET]) == ""
