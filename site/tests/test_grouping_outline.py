"""F36-T5 (D-37, D-6 v3.53): the page for a proof beside its paper, its one line on the problem
page, and the imported mark.

A target with a ``groupings.json`` has ``/problems/<id>/paper/``: the box the network vouches for,
with no reading in it; the drafter's box; then the paper, complete, with a label beside each
passage. The problem page carries one line to it.

* A document's url is an outbound link, so it reaches a page only through the allowlist built
  from validated records (F11-Q11): the shown grouping's documents, and nothing invented.
* A target with no ``groupings.json`` renders exactly as before (the golden page, byte for byte).
* An imported target (``origin: imported``, ``target/v4``) carries a visible "imported" mark where
  the problem page and the problems list say it is proved, and nowhere else.
"""

from __future__ import annotations

import copy
import json
import re
import shutil
from html import escape, unescape
from pathlib import Path
from typing import Any

import fixture
import pytest
import samples
import yaml
from grouping_support import (
    DATE,
    IMPORT,
    NODE,
    PAPER_NAME,
    SIGNER,
    STEWARD,
    grouping_doc,
    make_keys,
    source_record,
    target_dir,
    write_declarations,
    write_grouping,
    write_source,
)
from harness import TARGET, take_in
from test_modes import CURATOR, write_curators

from opn_gate import groupings, products, schemas, steward
from opn_site import links, model, paper_view, render

REPO = "https://github.com/example/graph"
GOLDEN = Path(__file__).resolve().parent / "golden"
PROBLEM = f"problems/{TARGET}/index.html"
PAGE = f"problems/{TARGET}/paper/index.html"
PAPER_URL = "https://web.math.princeton.edu/~nalon/PDFS/choice.pdf"
CITED_URL = "https://example.org/papers/a-cited-result"
RIVAL_URL = "https://example.org/papers/only-the-rival-names-this"
INJECTION = "<script>alert('grouping')</script>"
IMPORTED_TARGET = "imported-target"
PLAIN_TARGET = "plain-resolved-target"
UNPROVED_IMPORT = "imported-unproved-target"


#: A synthetic paper: two numbered results, and a nine-line proof of the one with no Lean.
PAPER = "\n".join(
    [
        "\\documentclass{amsart}",
        "\\newtheorem{proposition}{Proposition}[section]",
        "\\title{Choice numbers of graphs}",
        "\\author{Noga Alon}",
        "\\begin{document}",
        "\\maketitle",
        "\\section{The upper bound}\\label{sec:upper}",
        "\\begin{proposition}\\label{p21}",
        "The upper bound holds: the choice number of a complete",
        "$r$-partite graph is at most $c r \\log m$.",
        "\\end{proposition}",
        "\\section{The lower bound}\\label{sec:lower}",
        "\\begin{proposition}\\label{p31}",
        "The matching lower bound holds for all large $m$.",
        "\\end{proposition}",
        "",
        *(f"Synthetic line {k} of a proof with no Lean beside it." for k in range(1, 10)),
        "",
        "A last remark, $1 < 2$, and nothing more.",
        "\\end{document}",
        "",
    ]
)
PAPER_SHA = schemas.content_hash(PAPER.encode("utf-8"))


def paper_doc(**over: Any) -> dict[str, Any]:
    """The support fixture's record, read against this file's paper."""
    doc = grouping_doc(**over)
    if doc["documents"]:
        doc["documents"][0]["source"] = PAPER_SHA
    groups = {g["id"]: g for g in doc["groups"]}
    groups["lower-bound"]["anchor"] = {
        "document": "alon", "label": "p31", "lines": [13, 15], "proof_lines": [17, 25],
        "quote": "matching lower bound",
    }  # fmt: skip
    groups["lower-bound"]["why"] = "Nobody has formalized it."
    groups["upper-bound"]["short"] = "at most $c r \\log m$"
    return doc


def shown_doc(supersedes: str) -> dict[str, Any]:
    """The grouping the page shows: with a cited document, a definitions group anchored by section
    and page, a theorem from outside, TeX in a summary and an injection string in another."""
    doc = paper_doc(title="Alon's paper against the Lean, corrected", supersedes=supersedes)
    doc["documents"].append(
        {
            "id": "cited",
            "title": "A result the paper cites",
            "authors": ["P. Erdős", "A. L. Rubin", "H. Taylor"],
            "url": CITED_URL,
            "source": None,
        }
    )
    doc["groups"][0]["summary"] = "The upper bound $ch(K_{m*r}) \\le c r \\log m$. Then more."
    doc["groups"][0]["members"].append({"external": "Finset.sum_comm"})
    doc["groups"][2]["summary"] = f"Finite-sum bookkeeping. {INJECTION}"
    doc["groups"].append(
        {
            "id": "defs",
            "title": "The choice number",
            "short": None,
            "summary": "What the paper calls the choice number of a graph.",
            "kind": "definitions",
            "parent": None,
            "members": [{"import": IMPORT, "declaration": "Erdos753.choiceNumber"}],
            "anchor": {"document": "cited", "section": "1.2", "page": 4},
            "coverage": "full",
            "covered_by": "upper-bound",
            "why": None,
            "route": "by another definition of the same number",
            "basis": "names-only",
        }
    )
    return doc


def add_resolved(root: Path, tmp_path: Path, target_id: str, n: int, **record: Any) -> None:
    """A formalization-track target whose root is proved and attested (as ``fixture``'s
    resolved target is built), with ``record`` laid over its ``target.yaml``."""
    node_id = f"{target_id}-lemma"
    staged = fixture._staged_root(root, tmp_path, node_id, proved=n > 0)
    take_in(root, target_id=target_id, root_dir=staged, track="formalization", **record)
    if n <= 0:
        return
    node = root / "targets" / target_id / "nodes" / node_id
    doc = samples.attestation(
        node_id=node_id,
        statement_hash=schemas.content_hash((node / "Statement.lean").read_bytes()),
        merge_commit=fixture.MERGE,
        graph_commit=fixture.MERGE,
        runner="hosted",
        review={"kind": "pr-approval", "reviewer": "reviewer-one", "reference": None},
        graph_id=target_id,
    )
    (root / "attestations" / f"{n:06d}.json").write_bytes(schemas.canonical_json(doc))


def base(tmp_path: Path, keys: dict[str, Path]) -> Path:
    """The site's curated fixture with what a grouping resolves against (as the gate tests'
    ``prepared`` adds it): a curator, a steward, one import's declaration index, the paper held."""
    root = fixture.curated(tmp_path)
    write_curators(root, CURATOR)
    steward.write(
        target_dir(root), action=steward.COMMIT, login=STEWARD, name="Alice",
        link="https://orcid.org/0000-0002-1825-0097", date=DATE, key_path=keys[STEWARD],
        signer=SIGNER,
    )  # fmt: skip
    write_declarations(root)
    write_source(root, source_record(sha256=PAPER_SHA), files={PAPER_NAME: PAPER.encode("utf-8")})
    return root


def publish(root: Path) -> None:
    products.generate(root, rendered_from=fixture.COMMIT, commit_time=fixture.NOW).write(root)


class Built:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.site = model.load_site(root, fixture.COMMIT)
        self.r = render.Renderer(self.site, repo_url=REPO)
        self.files = render.render_site(self.site, repo_url=REPO)

    @property
    def page(self) -> str:
        return self.files[PAGE]

    @property
    def problem(self) -> str:
        return self.files[PROBLEM]

    def box(self, name: str) -> str:
        m = re.search(rf'<section class="{name}".*?</section>', self.page, re.S)
        assert m is not None, f"the paper page has no {name} box"
        return m.group(0)


@pytest.fixture(scope="module")
def keys(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    return make_keys(tmp_path_factory.mktemp("grouping-outline-keys"))


@pytest.fixture(scope="module")
def hashes() -> dict[str, str]:
    return {}


@pytest.fixture(scope="module")
def built(
    tmp_path_factory: pytest.TempPathFactory, keys: dict[str, Path], hashes: dict[str, str]
) -> Built:
    """A signed grouping that supersedes a first one, an unsigned rival beside it, and three
    further targets: imported and proved, proved and not imported, imported and not proved."""
    tmp = tmp_path_factory.mktemp("grouping-outline")
    root = base(tmp, keys)
    hashes["first"], _ = write_grouping(root, paper_doc(title="A first reading"))
    hashes["shown"], _ = write_grouping(root, shown_doc(hashes["first"]))
    rival = paper_doc(title="A rival reading", author="someone-else", drafted_with=None)
    rival["documents"][0]["url"] = RIVAL_URL
    hashes["rival"], _ = write_grouping(root, rival)
    groupings.sign(
        target_dir(root), hashes["shown"], target_id=TARGET, signer_login=STEWARD, date=DATE,
        key_path=keys[STEWARD], signer=SIGNER,
    )  # fmt: skip
    add_resolved(root, tmp, IMPORTED_TARGET, 11, schema="target/v4", origin="imported")
    add_resolved(root, tmp, PLAIN_TARGET, 12)
    add_resolved(root, tmp, UNPROVED_IMPORT, 0, schema="target/v4", origin="imported")
    publish(root)
    return Built(root)


@pytest.fixture(scope="module")
def unsigned(tmp_path_factory: pytest.TempPathFactory, keys: dict[str, Path]) -> Built:
    """One grouping, signed by nobody, over nodes alone: no import, so no coverage."""
    tmp = tmp_path_factory.mktemp("grouping-outline-unsigned")
    root = base(tmp, keys)
    shutil.rmtree(target_dir(root) / "imports")
    doc = paper_doc(documents=[])
    doc["groups"] = [{**doc["groups"][0], "members": [{"node": NODE}], "anchor": None}]
    doc["comparisons"] = [c for c in doc["comparisons"] if c["member"] == {"node": NODE}]
    write_grouping(root, doc)
    publish(root)
    return Built(root)


def esc(text: str) -> str:
    return escape(text, quote=True)


def blob(rel: str) -> str:
    return f'href="{REPO}/blob/{fixture.COMMIT}/{rel}"'


def plain(html: str) -> str:
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", html)))


def group_of(page: str, gid: str) -> str:
    m = re.search(rf'<details class="mk" id="group-{gid}">.*?</details>', page, re.S)
    assert m is not None, gid
    return m.group(0)


# --- the problem page's line ----------------------------------------------------------------------


def test_the_problem_page_has_one_line_and_no_outline(built: Built) -> None:
    m = re.search(r'<p class="grouping" id="grouping">.*?</p>', built.problem)
    assert m is not None
    line = plain(m.group(0))
    assert f'href="/problems/{TARGET}/paper/"' in m.group(0)
    assert "unverified" in line and f"signed by {STEWARD}" in line
    assert "0 of 2 results as the paper has them" in line
    assert 'id="group-' not in built.problem


# --- the two boxes --------------------------------------------------------------------------------


def test_the_checked_box_holds_the_network_s_lean_and_no_reading(built: Built) -> None:
    box = built.box("checked")
    nv = built.site.targets[TARGET].nodes[NODE]
    said = "\n".join(unescape(x) for x in re.findall(r'<span class="ll i\d+">(.*?)</span>', box))
    # F36-T7: the claim is shown and what stands before it is folded; together, the statement
    for part in paper_view.statement_parts(nv.statement):
        for line in part.splitlines():
            assert line.strip() in said
    assert "sorry" not in said and "/-" not in said
    assert blob(nv.statement_path) in box
    assert nv.attestation_path is not None and blob(nv.attestation_path) in box
    # not one word the drafter wrote
    text = plain(box)
    shown = built.site.targets[TARGET].groupings
    assert shown is not None and shown.shown is not None
    doc = shown.shown
    theirs = [doc["summary"], doc["title"], *(g["title"] for g in doc["groups"])]
    theirs += [g["summary"] for g in doc["groups"]] + [c["lean_says"] for c in doc["comparisons"]]
    for words in theirs:
        assert str(words) not in text, words
    assert 'class="st ' not in box


def test_the_drafter_s_box_opens_with_the_notice(built: Built, hashes: dict[str, str]) -> None:
    box = built.box("drafted")
    text = plain(box)
    assert paper_view.COMMENTARY in text
    assert text.index(paper_view.COMMENTARY) < text.index("The upper bound is proved for")
    assert (
        "fable-1129-map" in text and "claude-fable-5-2" in text and f"signed by {STEWARD}" in text
    )
    assert blob(f"targets/{TARGET}/groupings/signed/{hashes['shown']}-1.yaml") in box
    results = re.findall(r"<li>.*?</li>", box, re.S)
    assert [plain(r).split("$")[0].split()[:2] for r in results] == [
        ["Proposition", "1.1"], ["Proposition", "2.1"],
    ]  # fmt: skip
    assert "Weaker than the paper" in results[0] and "Not in the Lean" in results[1]
    assert "Nobody has formalized it." in results[1]
    assert "0 of 2 numbered results as the paper has them" in text


def test_the_boxes_come_before_the_paper_and_a_line_says_where_checking_ends(built: Built) -> None:
    order = ['class="checked"', 'class="drafted"', 'class="fence"', 'class="paper-doc"']
    at = [built.page.index(x) for x in order]
    assert at == sorted(at)


def test_the_leading_statement_s_relation_to_the_root_is_said(built: Built) -> None:
    root = built.site.targets[TARGET].root
    assert root != NODE
    m = re.search(r'<p class="root-line">.*?</p>', built.page)
    assert m is not None and f'href="/nodes/{TARGET}/{root}/"' in m.group(0)


def test_the_paper_is_credited_with_its_licence_and_the_matching_s_state(
    built: Built, unsigned: Built
) -> None:
    [first, *_] = re.findall(r'<p class="credit">.*?</p>', built.page)
    assert f'<a href="{PAPER_URL}">' in first and "<strong>Noga Alon</strong>" in first
    assert "CC-BY-4.0" in first and "https://creativecommons.org/licenses/by/4.0/" in first
    assert f"granted by Noga Alon on {DATE}" in first
    assert blob(f"targets/{TARGET}/sources/{PAPER_SHA}/source.yaml") in first
    assert f"to the paper is signed by {STEWARD}" in plain(built.page)
    assert "not signed by anyone" in plain(unsigned.box("drafted"))


def test_a_result_s_short_line_is_handed_to_the_maths_renderer(built: Built) -> None:
    line = '<span class="res-short"><span class="math">at most $c r \\log m$</span></span>'
    assert line in built.box("drafted")


def test_the_footer_does_not_say_every_sentence_was_checked(built: Built) -> None:
    assert "Every result checked by Lean" not in built.page
    assert esc(paper_view.MOTTO) in built.page
    assert "Every result checked by Lean" in built.problem


# --- the paper ------------------------------------------------------------------------------------


def test_the_paper_is_complete_with_each_label_beside_its_passage(built: Built) -> None:
    text = plain(built.page)
    for words in ("Synthetic line 1 of", "Synthetic line 9 of", "A last remark"):
        assert words in text
    upper = built.page.index('id="group-upper-bound"')
    assert (
        upper
        < built.page.index("the choice number of a complete")
        < built.page.index('id="group-lower-bound"')
    )
    assert "those breaks are not the authors" in text


def test_a_long_passage_with_no_lean_is_folded_and_its_statement_is_not(built: Built) -> None:
    m = re.search(r'<details class="fold">.*?</details>', built.page, re.S)
    assert m is not None
    assert "Synthetic line 1 of" in m.group(0) and "Synthetic line 9 of" in m.group(0)
    assert "Not in the Lean" in m.group(0) and "9 lines" in plain(m.group(0))
    assert "The matching lower bound holds" not in m.group(0)
    assert "A last remark" not in m.group(0)


def test_every_group_is_on_the_page_once(built: Built) -> None:
    ids = re.findall(r'id="group-([a-z0-9-]+)"', built.page)
    assert sorted(ids) == ["counting", "defs", "lower-bound", "upper-bound"]
    for gid in re.findall(r'href="#group-([a-z0-9-]+)"', built.page):
        assert gid in ids


def test_an_opened_label_holds_the_whole_of_its_group(built: Built) -> None:
    upper = group_of(built.page, "upper-bound")
    text = plain(upper)
    assert f'href="/nodes/{TARGET}/{NODE}/"' in upper and "Finset.sum_comm" in text
    assert "Erdos753.alon_prop_2_1" in text and "label p21" in text
    assert "holds for all m and r with an absolute constant" in text and "r ≤ m, constant 6" in text
    assert "The Lean is weaker , material" in text
    assert "the case r > m is not covered" in text  # what the change costs
    assert 'href="#group-counting"' in upper
    main = f"{REPO}/blob/{fixture.COMMIT}/targets/{TARGET}/sources/{PAPER_SHA}/{PAPER_NAME}"
    assert f'href="{main}#L17-L25"' in group_of(built.page, "lower-bound")
    counting = plain(group_of(built.page, "counting"))
    assert "ErdosProblems.Erdos753.Counting : 2 declarations" in counting
    assert "Only in the Lean" in counting
    defs = plain(group_of(built.page, "defs"))
    assert "Proved another way" in defs and "by another definition of the same number" in defs
    assert "guessed from names" in defs and "section 1.2" in defs and "page 4" in defs
    assert "Carried by" in defs


def test_a_document_whose_text_is_not_held_is_a_labelled_empty_slot(built: Built) -> None:
    m = re.search(r'<section class="paper-doc" id="document-cited">.*?</section>', built.page, re.S)
    assert m is not None
    slot = m.group(0)
    assert slot.index("paper-empty") < slot.index('id="group-defs"')
    assert "not held here" in plain(slot) and "P. Erdős, A. L. Rubin, H. Taylor" in slot


def test_the_rest_of_the_record_stays_reachable(built: Built, hashes: dict[str, str]) -> None:
    text = plain(built.page)
    assert "1 of 5 declarations of" in text and "Erdos753.unused_helper" in text
    assert blob(f"targets/{TARGET}/groupings/{hashes['shown']}.yaml") in built.page
    assert blob(f"targets/{TARGET}/groupings.json") in built.page
    m = re.search(r'<ul class="g-others">.*?</ul>', built.page, re.S)
    assert m is not None
    rows = re.findall(r"<li>.*?</li>", m.group(0), re.S)
    assert len(rows) == 2  # the shown one is not listed beside itself
    first = next(r for r in rows if "A first reading" in r)
    rival = next(r for r in rows if "A rival reading" in r)
    assert blob(f"targets/{TARGET}/groupings/{hashes['first']}.yaml") in first
    assert "superseded" in first and "not signed" in first
    assert "someone-else" in rival and "not signed" in rival and "superseded" not in rival


def test_a_record_that_names_no_paper_wears_no_label(unsigned: Built) -> None:
    page = unsigned.page
    assert 'class="paper-doc"' not in page and "The Lean, in groups" in page
    assert 'class="st ' not in page
    assert "in no group" not in page and "Other readings" not in page
    assert "imported" not in plain(page).lower()  # no import, nothing said of one


def test_prose_is_escaped_and_math_is_marked(built: Built) -> None:
    assert INJECTION not in built.page and INJECTION not in built.problem
    assert "&lt;script&gt;alert(&#x27;grouping&#x27;)&lt;/script&gt;" in built.page
    # TeX is left for the same-origin renderer, inside an element marked .math and nowhere else
    assert re.search(r'<[a-z]+ class="[^"]*\bmath\b[^"]*">[^<]*\$ch\(K_\{m\*r\}\)', built.page)


def test_the_page_is_static(built: Built, unsigned: Built) -> None:
    """Nothing interactive of its own: only the frame's scripts and the formula renderer."""
    for b in (built, unsigned):
        main = b.page[b.page.index("<main>") : b.page.index("</main>")]
        for tag in ("<script", "<button", "<form", "<input", "<select", "onclick", " style="):
            assert tag not in main, tag
    allowed = set(re.findall(r'<script src="([^"]+)"', render.MATH_SCRIPTS))
    assert set(re.findall(r'<script src="([^"]+)"', built.page)) <= allowed


def test_a_construct_the_converter_does_not_know_is_named_and_the_record_still_shown(
    keys: dict[str, Path], tmp_path_factory: pytest.TempPathFactory
) -> None:
    root = base(tmp_path_factory.mktemp("grouping-outline-refused"), keys)
    text = PAPER.replace("A last remark", "A \\zzz{last} remark").encode("utf-8")
    sha = schemas.content_hash(text)
    write_source(root, source_record(sha256=sha), files={PAPER_NAME: text})
    doc = paper_doc()
    doc["documents"][0]["source"] = sha
    write_grouping(root, doc)
    publish(root)
    page = Built(root).page
    m = re.search(r'<div class="paper-empty">.*?</div>', page, re.S)
    assert m is not None and "zzz" in m.group(0) and "line 27" in m.group(0)
    assert "Synthetic line 1" not in page  # never part of a text
    for gid in ("upper-bound", "lower-bound", "counting"):
        assert f'id="group-{gid}"' in page
    assert blob(f"targets/{TARGET}/sources/{sha}/{PAPER_NAME}") in page


def test_a_source_that_may_not_be_shown_is_not(
    keys: dict[str, Path], tmp_path_factory: pytest.TempPathFactory
) -> None:
    """No listed licence and no permission: the record is read and the text is not (R11)."""
    root = base(tmp_path_factory.mktemp("grouping-outline-no-licence"), keys)
    write_source(
        root,
        source_record(sha256=PAPER_SHA, licence=None, permission=None),
        files={PAPER_NAME: PAPER.encode("utf-8")},
    )
    write_grouping(root, paper_doc())
    publish(root)
    assert "Synthetic line" not in Built(root).page


# --- the outbound links ---------------------------------------------------------------------------


def test_a_document_s_url_passes_the_link_checker_through_the_allowlist(built: Built) -> None:
    cited = render.cited_urls(built.site)
    assert {PAPER_URL, CITED_URL} <= cited
    # ``render_site`` ran the checker over every page and would have refused to build (R13)
    allowed = links.check({PAGE: built.page}, repo_url=REPO, cited=cited)
    assert [p for p in allowed if "external link" in p] == []
    # without the allowlist the same page is a build failure: the link is not the renderer's
    bare = links.check({PAGE: built.page}, repo_url=REPO, cited=cited - {PAPER_URL, CITED_URL})
    assert any(f"external link {PAPER_URL}" in p for p in bare)
    assert any(f"external link {CITED_URL}" in p for p in bare)


def test_an_invented_link_is_refused(built: Built) -> None:
    """Only the shown grouping's documents are on the allowlist: a url another grouping names,
    or one nothing names, fails the build if a page carries it."""
    cited = render.cited_urls(built.site)
    assert RIVAL_URL not in cited
    for url in (RIVAL_URL, "https://example.org/invented"):
        page = built.page.replace(PAPER_URL, url)
        assert url in page
        problems = links.check({PAGE: page}, repo_url=REPO, cited=cited)
        assert any(f"external link {url}" in p for p in problems), url


# --- a target without groupings -------------------------------------------------------------------


def test_a_target_with_no_groupings_renders_exactly_as_before(
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    root = fixture.build(tmp_path_factory.mktemp("grouping-outline-none"))
    assert not (target_dir(root) / "groupings.json").exists()
    site = model.load_site(root, fixture.COMMIT)
    assert site.targets[TARGET].groupings is None
    files = render.render_site(site, repo_url=REPO)
    golden = (GOLDEN / "problems" / TARGET / "index.html").read_text(encoding="utf-8")
    assert files[PROBLEM] == golden
    assert 'class="grouping"' not in golden and "imported-mark" not in golden
    assert PAGE not in files


def test_the_other_targets_of_a_grouped_graph_have_no_section(built: Built) -> None:
    for tid in (IMPORTED_TARGET, PLAIN_TARGET):
        assert 'class="grouping"' not in built.files[f"problems/{tid}/index.html"]
        assert f"problems/{tid}/paper/index.html" not in built.files


def test_a_product_of_an_unknown_version_shows_no_section(
    built: Built, tmp_path_factory: pytest.TempPathFactory
) -> None:
    """A display aid's defect never decides whether the graph has a site (C7): the section is
    left out, the page renders, and no document url is allowed on its strength."""
    root = tmp_path_factory.mktemp("grouping-outline-v9") / "graph"
    shutil.copytree(built.root, root)
    path = target_dir(root) / "groupings.json"
    doc = json.loads(path.read_text())
    path.write_text(json.dumps({**doc, "schema": "groupings/v9"}))
    site = model.load_site(root, fixture.COMMIT)
    assert site.targets[TARGET].groupings is None
    assert CITED_URL not in render.cited_urls(site)
    files = render.render_site(site, repo_url=REPO)
    assert 'class="grouping"' not in files[PROBLEM] and PAGE not in files


def test_a_shown_grouping_that_is_not_its_hash_is_not_rendered(
    built: Built, hashes: dict[str, str], tmp_path_factory: pytest.TempPathFactory
) -> None:
    """The record is read from the tree and held to its name: bytes that are not the grouping
    the product shows are not shown as it."""
    root = tmp_path_factory.mktemp("grouping-outline-edited") / "graph"
    shutil.copytree(built.root, root)
    path = target_dir(root) / "groupings" / f"{hashes['shown']}.yaml"
    doc = copy.deepcopy(yaml.safe_load(path.read_text()))
    doc["documents"][0]["url"] = "https://example.org/edited-after-the-merge"
    path.write_text(yaml.safe_dump(doc, sort_keys=False, allow_unicode=True))
    site = model.load_site(root, fixture.COMMIT)
    view = site.targets[TARGET].groupings
    assert view is not None and view.shown is None
    assert "https://example.org/edited-after-the-merge" not in render.cited_urls(site)
    page = render.render_site(site, repo_url=REPO)[PAGE]
    assert "edited-after-the-merge" not in page
    assert 'id="group-' not in page  # no outline; the list of groupings still stands
    assert "could not be read" in page and "A rival reading" in page


# --- the imported mark (D-6 v3.53) ----------------------------------------------------------------


def row(files: dict[str, str], tid: str) -> str:
    m = re.search(
        rf'<article class="prow"[^>]*>(?:(?!</article>).)*?href="/problems/{tid}/".*?</article>',
        files["problems/index.html"],
        re.S,
    )
    assert m is not None, tid
    return m.group(0)


def id_row(files: dict[str, str], tid: str) -> str:
    m = re.search(
        r'<div class="problem-id-row">.*?</div>', files[f"problems/{tid}/index.html"], re.S
    )
    assert m is not None
    return m.group(0)


def test_an_imported_proved_target_is_marked_where_it_is_shown_proved(built: Built) -> None:
    tv = built.site.targets[IMPORTED_TARGET]
    assert tv.imported and tv.index_entry["status"] == "resolved"
    for where in (id_row(built.files, IMPORTED_TARGET), row(built.files, IMPORTED_TARGET)):
        assert where.count('class="term tag tag-outline imported-mark"') == 1
        text = re.sub(r"<[^>]+>", " ", where)
        assert "proved" in text and "imported" in text
        assert "not a result of the network" in text  # what the word means, on hover or focus


def test_no_other_target_wears_the_mark(built: Built) -> None:
    assert built.site.targets[UNPROVED_IMPORT].imported  # imported, and nothing shows it proved
    for tid in (PLAIN_TARGET, TARGET, UNPROVED_IMPORT):
        assert "imported-mark" not in built.files[f"problems/{tid}/index.html"], tid
    listing = built.files["problems/index.html"]
    assert listing.count("imported-mark") == 1
    assert "imported-mark" not in row(built.files, PLAIN_TARGET)
