"""F35-T9 (D-37, D-6 v3.53): the site's least for groupings, and the imported mark.

A problem page whose target has a ``groupings.json`` carries one server-rendered section, "How
the Lean maps to the paper": the *shown* grouping as a nested outline in the record's order, under
one fixed label that says it is unverified commentary until signed (as an explainer is labelled,
D-36), with the documents it anchors to, each group's anchor in plain words, the differences, the
coverage and the other groupings on the record. Nothing interactive and no new page.

* A document's url is an outbound link, so it reaches the page only through the allowlist built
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
    PAPER_SHA,
    SIGNER,
    STEWARD,
    grouping_doc,
    leads_comparison,
    make_keys,
    target_dir,
    write_declarations,
    write_grouping,
    write_source,
)
from harness import TARGET, take_in
from test_modes import CURATOR, write_curators

from opn_gate import groupings, products, schemas, steward
from opn_site import links, model, render

REPO = "https://github.com/example/graph"
GOLDEN = Path(__file__).resolve().parent / "golden"
PAGE = f"problems/{TARGET}/index.html"
PAPER_URL = "https://web.math.princeton.edu/~nalon/PDFS/choice.pdf"
CITED_URL = "https://example.org/papers/a-cited-result"
RIVAL_URL = "https://example.org/papers/only-the-rival-names-this"
INJECTION = "<script>alert('grouping')</script>"
IMPORTED_TARGET = "imported-target"
PLAIN_TARGET = "plain-resolved-target"
UNPROVED_IMPORT = "imported-unproved-target"


def shown_doc(supersedes: str) -> dict[str, Any]:
    """The grouping the page shows: the support fixture's, with a cited document, a definitions
    group anchored by section and page, TeX in a summary and an injection string in another."""
    doc = grouping_doc(title="Alon's paper against the Lean, corrected", supersedes=supersedes)
    doc["documents"].append(
        {
            "id": "cited",
            "title": "A result the paper cites",
            "authors": ["P. Erdős", "A. L. Rubin", "H. Taylor"],
            "url": CITED_URL,
            "source": None,
        }
    )
    doc["groups"][0]["summary"] = "The upper bound $ch(K_{m*r}) \\le c r \\log m$."
    doc["groups"][2]["summary"] = f"Finite-sum bookkeeping. {INJECTION}"
    doc["groups"].append(
        {
            "id": "defs",
            "title": "The choice number",
            "summary": "What the paper calls the choice number of a graph.",
            "kind": "definitions",
            "parent": None,
            "members": [{"import": IMPORT, "declaration": "Erdos753.choiceNumber"}],
            "anchor": {"document": "cited", "section": "1.2", "page": 4},
            "coverage": "full",
            "covered_by": None,
            "why": None,
            "route": None,
            "basis": "read",
            "short": None,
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
    write_source(root)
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
    def section(self) -> str:
        m = re.search(r'<section class="grouping".*?</section>', self.page, re.S)
        assert m is not None, "the problem page has no grouping section"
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
    hashes["first"], _ = write_grouping(root, grouping_doc(title="A first reading"))
    hashes["shown"], _ = write_grouping(root, shown_doc(hashes["first"]))
    rival = grouping_doc(title="A rival reading", author="someone-else", drafted_with=None)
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
    doc = grouping_doc(documents=[], comparisons=[leads_comparison("upper-bound")])
    doc["groups"] = [{**doc["groups"][0], "members": [{"node": NODE}], "anchor": None}]
    write_grouping(root, doc)
    publish(root)
    return Built(root)


def blob(rel: str) -> str:
    return f'href="{REPO}/blob/{fixture.COMMIT}/{rel}"'


# --- the section ----------------------------------------------------------------------------------


def test_the_section_names_the_shown_grouping_and_its_label(
    built: Built, hashes: dict[str, str]
) -> None:
    s = built.section
    assert s.count("<h2") == 1 and "How the Lean maps to the paper" in s
    assert render.GROUPING_LABEL in s and "unverified" in render.GROUPING_LABEL
    assert "until" in render.GROUPING_LABEL and "signed" in render.GROUPING_LABEL
    assert "Alon&#x27;s paper against the Lean, corrected" in s
    assert "fable-1129-map" in s and "claude-fable-5-2" in s and DATE in s
    assert f"signed by {STEWARD}" in re.sub(r"<[^>]+>", "", s)
    # each fact linked to the file it renders, at the rendered commit
    assert blob(f"targets/{TARGET}/groupings/{hashes['shown']}.yaml") in s
    assert blob(f"targets/{TARGET}/groupings.json") in s
    assert blob(f"targets/{TARGET}/groupings/signed/{hashes['shown']}-1.yaml") in s


def test_an_unsigned_grouping_wears_the_same_label_and_says_not_signed(unsigned: Built) -> None:
    s = unsigned.section
    assert render.GROUPING_LABEL in s
    assert "not signed" in s and "signed by" not in s
    assert "Coverage" not in s  # no import, no coverage line
    assert "Other readings" not in s  # and nothing beside it


def test_the_documents_are_listed_with_authors_and_links(built: Built) -> None:
    s = built.section
    assert f'<a href="{PAPER_URL}">Choice numbers of graphs; a probabilistic approach</a>' in s
    assert "Noga Alon" in s
    assert f'<a href="{CITED_URL}">A result the paper cites</a>' in s
    assert "P. Erdős, A. L. Rubin, H. Taylor" in s
    # the held source is linked as a file of the graph; the cited-only document has none
    assert blob(f"targets/{TARGET}/sources/{PAPER_SHA}/{PAPER_NAME}") in s
    assert s.count("/sources/") == s.count(f"/sources/{PAPER_SHA}/")


def group_items(section: str) -> dict[str, str]:
    """Each group's own ``<li>`` up to its first nested list or its end."""
    out: dict[str, str] = {}
    for m in re.finditer(r'<li class="g-item[^"]*" id="group-([a-z0-9-]+)">', section):
        rest = section[m.end() :]
        stop = min(i for i in (rest.find("<ol"), rest.find("</li>")) if i >= 0)
        out[m.group(1)] = rest[:stop]
    return out


def test_the_groups_are_a_nested_outline_in_the_record_s_order(built: Built) -> None:
    s = built.section
    order = re.findall(r'id="group-([a-z0-9-]+)"', s)
    # the record's order, a child under its parent
    assert order == ["upper-bound", "counting", "lower-bound", "defs"]
    upper = s[s.index('id="group-upper-bound"') : s.index('id="group-lower-bound"')]
    assert "<ol" in upper and 'id="group-counting"' in upper
    items = group_items(s)
    assert "Proposition 2.1" in items["upper-bound"]
    assert "statement of the paper" in items["upper-bound"]
    assert "plumbing" in items["counting"] and "no counterpart in the paper" in items["counting"]
    assert "definitions" in items["defs"]
    assert "The matching lower bound, which the Lean does not prove." in items["lower-bound"]


def test_an_anchor_is_said_in_plain_words(built: Built) -> None:
    items = group_items(built.section)
    upper = items["upper-bound"]
    assert "label <code>p21</code>" in upper
    assert "the choice number of a complete $r$-partite graph" in upper  # the quoted phrase
    lower = items["lower-bound"]
    assert "lines 11\u201313" in lower and "matching lower bound" in lower
    main = f"{REPO}/blob/{fixture.COMMIT}/targets/{TARGET}/sources/{PAPER_SHA}/{PAPER_NAME}"
    assert f'href="{main}#L11-L13"' in lower
    defs = items["defs"]
    assert "section 1.2" in defs and "page 4" in defs
    assert "A result the paper cites" in defs  # which document, when it is not the first
    assert "anchor" not in items["counting"].lower()  # no anchor, nothing said


def test_not_formalized_is_marked_on_that_group_alone(built: Built) -> None:
    items = group_items(built.section)
    assert "not formalized" in items["lower-bound"]
    for gid in ("upper-bound", "counting", "defs"):
        assert "not formalized" not in items[gid], gid


def test_members_are_counted_nodes_linked_and_declarations_as_code(built: Built) -> None:
    items = group_items(built.section)
    upper = items["upper-bound"]
    assert f'<a href="/nodes/{TARGET}/{NODE}/">{NODE}</a>' in upper
    assert "<code>Erdos753.alon_prop_2_1</code>" in upper
    assert "1 node" in upper and "1 declaration" in upper
    counting = items["counting"]
    assert "<code>ErdosProblems.Erdos753.Counting</code>" in counting
    assert "2 declarations" in counting  # the module prefix, resolved against the index
    assert "no members" in items["lower-bound"]


def test_the_differences_are_a_short_list(built: Built) -> None:
    s = built.section
    m = re.search(r'<ul class="g-diffs">.*?</ul>', s, re.S)
    assert m is not None
    diffs = m.group(0)
    assert diffs.count("<li") == 1
    assert "holds for all m and r with an absolute constant" in diffs
    assert "r ≤ m, constant 6" in diffs
    assert "the Lean is weaker" in diffs
    assert "<code>Erdos753.alon_prop_2_1</code>" in diffs and "Proposition 2.1" in diffs


def test_the_coverage_line_is_the_product_s(built: Built, hashes: dict[str, str]) -> None:
    doc = json.loads((target_dir(built.root) / "groupings.json").read_text())
    assert doc["shown"] == hashes["shown"]
    [cov] = doc["coverage"]["imports"]
    assert (cov["declarations"], cov["unassigned"]) == (5, ["Erdos753.unused_helper"])
    text = re.sub(r"<[^>]+>", "", built.section)
    assert "1 of 5 declarations" in text and "in no group" in text
    assert "1 group not formalized" in text and "Proposition 3.1" in text


def test_the_other_groupings_are_a_plain_list(built: Built, hashes: dict[str, str]) -> None:
    s = built.section
    m = re.search(r'<ul class="g-others">.*?</ul>', s, re.S)
    assert m is not None
    others = m.group(0)
    rows = re.findall(r"<li>.*?</li>", others, re.S)
    assert len(rows) == 2  # the shown one is not listed beside itself
    first = next(r for r in rows if "A first reading" in r)
    rival = next(r for r in rows if "A rival reading" in r)
    assert blob(f"targets/{TARGET}/groupings/{hashes['first']}.yaml") in first
    assert "superseded" in first and "not signed" in first
    assert blob(f"targets/{TARGET}/groupings/{hashes['rival']}.yaml") in rival
    assert "someone-else" in rival and "not signed" in rival and "superseded" not in rival


def test_prose_is_escaped_and_math_is_marked(built: Built) -> None:
    s = built.section
    assert INJECTION not in built.page
    assert "&lt;script&gt;alert(&#x27;grouping&#x27;)&lt;/script&gt;" in s
    # TeX is left for the same-origin renderer, inside an element marked .math and nowhere else
    assert re.search(r'<[a-z]+ class="[^"]*\bmath\b[^"]*">[^<]*\$ch\(K_\{m\*r\}\)', s)


def test_the_section_is_static(built: Built, unsigned: Built) -> None:
    """Nothing interactive and no new script: the page loads what it loaded before."""
    for b in (built, unsigned):
        s = b.section
        for tag in ("<script", "<button", "<form", "<input", "<select", "onclick"):
            assert tag not in s, tag

    def scripts(page: str) -> list[str]:
        return re.findall(r'<script src="([^"]+)"', page)

    plain = render.render_site(
        model.load_site(built.root, fixture.COMMIT), repo_url=REPO
    )[f"problems/{PLAIN_TARGET}/index.html"]  # fmt: skip
    assert scripts(built.page) == scripts(plain)
    assert not any("grouping" in name for name in built.files)  # and no new page or file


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
    assert files[PAGE] == golden
    assert 'class="grouping"' not in files[PAGE] and "imported-mark" not in files[PAGE]


def test_the_other_targets_of_a_grouped_graph_have_no_section(built: Built) -> None:
    for tid in (IMPORTED_TARGET, PLAIN_TARGET):
        assert 'class="grouping"' not in built.files[f"problems/{tid}/index.html"]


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
    assert 'class="grouping"' not in render.render_site(site, repo_url=REPO)[PAGE]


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
