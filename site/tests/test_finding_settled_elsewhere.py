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
