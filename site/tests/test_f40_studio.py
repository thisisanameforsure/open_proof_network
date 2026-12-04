"""F40-T6 (R11, R16, R17; AC12): the Steward Studio's page as the generator writes it.

``/problems/<id>/studio/`` is written for a target that plays an explanation and for no other. It
is a static shell: it says who may use it and what a signature stands for, lists the video's parts
to place questions against, and holds nothing of a draft. Everything else is drawn by
``studio.js`` once the service says the viewer may see it (``test_f40_studio_browser.py``). The
page keeps the site's content policy: no inline style, no inline script, no form, nothing from
another origin. Synthetic words only.
"""

from __future__ import annotations

import re
from pathlib import Path

import fixture
import pytest
from harness import TARGET
from test_watch import CONTEXT_NARRATION, REPO, proved_tree, put, record, statement_hashes

from opn_gate import answers
from opn_site import model, render

API = "https://api.example.test"
STUDIO = f"problems/{TARGET}/studio/index.html"
STATIC = Path(render.__file__).parent / "static"


def files_of(root: Path, api: str | None = API) -> dict[str, str]:
    return render.render_site(model.load_site(root, fixture.COMMIT), repo_url=REPO, api_url=api)


@pytest.fixture(scope="module")
def explained(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = proved_tree(tmp_path_factory.mktemp("f40-studio"))
    put(root, record(statement_hashes(root)))
    return root


@pytest.fixture(scope="module")
def studio(explained: Path) -> str:
    return files_of(explained)[STUDIO]


def main_of(page: str) -> str:
    m = re.search(r"<main>(.*?)</main>", page, re.S)
    assert m is not None
    return m.group(1)


# -- where the page is written (R11) ---------------------------------------------------------------


def test_a_target_with_an_explanation_has_a_studio_page(explained: Path) -> None:
    files = files_of(explained)
    assert STUDIO in files
    assert "studio.js" in files, "the page's script ships with the static tree"


def test_a_target_with_no_explanation_has_none(tmp_path: Path) -> None:
    assert STUDIO not in files_of(proved_tree(tmp_path))


def test_an_open_problem_has_none_though_a_record_exists(tmp_path: Path) -> None:
    """The site plays an explanation only once the root is proved; the Studio follows the page."""
    root = fixture.build(tmp_path)
    put(root, record(statement_hashes(root)))
    assert STUDIO not in files_of(root)


# -- the shell (R11, R16, R17) ---------------------------------------------------------------------


def test_the_shell_says_who_may_use_it(studio: str) -> None:
    body = main_of(studio)
    assert f'data-target="{TARGET}"' in body
    who = re.search(r'<p class="lead studio-who">(.*?)</p>', body, re.S)
    assert who is not None
    assert "stewards of this problem" in who.group(1) and "curators" in who.group(1)
    assert "Nobody else is shown a draft" in who.group(1)
    assert f'href="/problems/{TARGET}/"' in body, "a way back to the problem"


def test_the_shell_holds_nothing_of_a_draft_and_is_hidden_until_the_service_answers(
    studio: str,
) -> None:
    body = main_of(studio)
    grid = re.search(r'<div class="studio-grid"([^>]*)>', body)
    assert grid is not None and "hidden" in grid.group(1)
    sign = re.search(r'<div class="studio-sign"([^>]*)>', body)
    assert sign is not None and "hidden" in sign.group(1)
    draft = re.search(r'<div class="studio-draft"([^>]*)>(.*?)</div>', body, re.S)
    assert draft is not None and "hidden" in draft.group(1) and draft.group(2).strip() == ""
    assert '<ul class="studio-questions"></ul>' in body
    assert "/media/" not in body, "no clip is named before the service names one"


def test_the_shell_lists_the_video_s_parts_and_their_lines(studio: str) -> None:
    body = main_of(studio)
    parts = re.findall(r'<li data-part="([^"]+)">', body)
    assert parts == ["p1", "p2"]
    assert "Where it starts" in body and "The two lemmas" in body
    rows = re.findall(r'<li data-row="([^"]+)">', body)
    assert rows == ["p1r1", "p2r1", "p2r2"]
    assert CONTEXT_NARRATION in body and "Swap the halves, then regroup." in body
    assert "<script>alert(" not in body, "record text is escaped"


def test_the_shell_says_what_a_signature_stands_for(studio: str) -> None:
    body = main_of(studio)
    assert answers.AFFIRMATION in body
    assert "It does not make the answer checked by the network" in body
    button = re.search(r"<button[^>]*studio-publish[^>]*>(.*?)</button>", body)
    assert button is not None and button.group(1) == "Sign and publish"
    assert " disabled" in button.group(0), "disabled as written; the script decides when it is not"


def test_the_shell_offers_the_four_one_tap_requests_and_one_box(studio: str) -> None:
    body = main_of(studio)
    taps = re.findall(r'<button type="button" class="chip" data-tap>(.*?)</button>', body)
    assert taps == ["Slow down here", "Add an example", "Cut this", "Explain more"]
    box = re.search(r"<textarea[^>]*studio-ask[^>]*>", body)
    assert box is not None and 'maxlength="500"' in box.group(0)
    assert "Working on it. This takes a few minutes." in body


def test_the_page_keeps_the_content_policy(studio: str) -> None:
    """AC12: no inline style, no form, no inline script, nothing loaded from another origin."""
    assert not re.search(r"\sstyle\s*=", studio)
    assert "<style" not in studio and "<form" not in studio
    assert not re.search(r"\son[a-z]+\s*=", main_of(studio)), "no inline handler"
    scripts = re.findall(r"<script([^>]*)>(.*?)</script>", studio, re.S)
    assert scripts and all('src="/' in attrs and body == "" for attrs, body in scripts)
    assert '<script src="/studio.js"></script>' in studio
    loaded = re.findall(r'(?:src|href)="(https?:[^"]+)"', main_of(studio))
    assert loaded == [], "the shell links nowhere off the site"


def test_with_no_service_the_page_says_so_and_loads_no_script(explained: Path) -> None:
    page = files_of(explained, api=None)[STUDIO]
    assert "/studio.js" not in page and "/session.js" not in page
    assert "built without the network&rsquo;s service" in main_of(page)


def test_no_address_is_written_into_the_script_or_the_page_module() -> None:
    """A hostname is configuration: the script reaches the service through ``window.OPN`` and
    the media store by a path on its own origin."""
    for path in (STATIC / "studio.js", Path(render.__file__).parent / "studio_page.py"):
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"https?://|//[a-z0-9-]+\.[a-z]{2,}", text), path.name


def test_the_script_sets_text_and_never_markup() -> None:
    js = (STATIC / "studio.js").read_text(encoding="utf-8")
    for word in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
        assert word not in js, word
    assert "window.confirm" not in js and "confirm(" not in js
