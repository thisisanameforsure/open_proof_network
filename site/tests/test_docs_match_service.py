"""docs-e2e (the owner, 2026-12-01): two agents tested the Docs against the live service and the
code, and found the pages promising what the service does not do. Each test here holds one
class of those findings to the thing the service actually is, so the next drift fails the build:

* the Quick start's tutorial proof is the statement the gate holds it to, and passes step 2;
* every route a Docs page or an error code's remedy names is a route the service has (AGENTS.md's
  are held by ``gate/tests/test_finding_guide_names_exist.py``);
* every ``opn-gate`` command they or AGENTS.md name is one of the CLI's, subcommands and flags;
* the Submit page's artifact types are the ones ``POST /submissions`` accepts;
* the Connect page names every read that needs a token;
* AGENTS.md's MCP appendix gives each operation the arguments its schema takes;
* nothing promises what D-19 describes and the service has not built (a recovery route, a
  GitHub rate tier, linking GitHub to an identity).
"""

from __future__ import annotations

import argparse
import html
import re
from pathlib import Path

import fixture
import pytest
from docs_pages import docs_page, docs_rels

from opn_api import routes
from opn_api.mcp.server import TOOLS
from opn_api.submissions import ARTIFACT_TYPES
from opn_gate import cli, codes, layout, paths
from opn_site import model, render

API = "https://api.test.invalid"
REPO = "https://github.com/example/graph"
ROOT = Path(__file__).resolve().parents[2]
GUIDE = (ROOT / "gate" / "agents" / "AGENTS.md").read_text(encoding="utf-8")
#: The tutorial statement as the gate's fixture graph holds it, which is the live one byte for byte.
TUTORIAL = (
    ROOT
    / "gate/tests/fixtures/graphs/propositional/targets/propositional/nodes/tutorial-and-swap"
    / "Statement.lean"
).read_text(encoding="utf-8")
BY_NAME = {t.name: t for t in TOOLS}


@pytest.fixture(scope="module")
def pages(tmp_path_factory: pytest.TempPathFactory) -> dict[str, str]:
    root = fixture.build(tmp_path_factory.mktemp("site"))
    site = model.load_site(root, fixture.COMMIT)
    return render.render_site(site, repo_url=REPO, api_url=API)


def main_text(page: str) -> str:
    """The page's main column, tags kept, entities decoded."""
    main = page[page.index('<article class="docs-main">') : page.index('<nav class="prevnext"')]
    return html.unescape(main)


def plain(page: str) -> str:
    """The main column as words: tags become spaces before entities decode, so ``&lt;id&gt;``
    survives as ``<id>``."""
    main = page[page.index('<article class="docs-main">') : page.index('<nav class="prevnext"')]
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", main)))


# --- the tutorial proof --------------------------------------------------------------------------


def test_the_quick_start_proof_passes_step_two(pages: dict[str, str]) -> None:
    body = main_text(docs_page(pages, "quick-start"))
    blocks = re.findall(r"<pre><code>(.*?)</code></pre>", body, flags=re.S)
    statement = next(b for b in blocks if "sorry" in b)
    proof = next(b for b in blocks if "exact" in b)
    assert statement + "\n" == TUTORIAL, "the page's statement is not the tutorial's file"
    parsed = layout.parse_statement(TUTORIAL)
    assert isinstance(parsed, layout.Statement)
    assert paths.check_proof_is_statement(parsed, proof + "\n") is None


def test_agents_md_shows_the_tutorial_statement_whole() -> None:
    at = GUIDE.index('cat "$NODE_DIR/Statement.lean"')
    shown = GUIDE[at:].split("```output\n", 1)[1].split("```", 1)[0]
    assert shown == TUTORIAL


# --- routes, commands, artifact types ------------------------------------------------------------

ROUTE_RE = re.compile(r"\b(GET|POST|DELETE) \"?(?:\$OPN_API)?(/[A-Za-z0-9_./<>{}\-]*)")


def normal(path: str) -> str:
    path = re.sub(r"<[^>]*>|\{[^}]*\}|…", "{}", path).rstrip("/.")
    return path or "/"


SERVED = {(r.method, normal(r.path)) for r in routes.ROUTES}


def unserved(text: str) -> list[str]:
    found = []
    for method, path in ROUTE_RE.findall(text):
        if path.endswith(".json") and method == "GET" and path.count("/") > 1:
            continue  # a graph file read on the raw host, not a service route
        if (method, normal(path)) not in SERVED:
            found.append(f"{method} {path}")
    return found


def test_every_route_a_docs_page_names_is_served(pages: dict[str, str]) -> None:
    missing = {rel: unserved(plain(pages[rel])) for rel in docs_rels()}
    assert not {k: v for k, v in missing.items() if v}


def test_every_route_an_error_remedy_names_is_served() -> None:
    missing = {
        code: unserved(entry.meaning + " " + entry.remedy) for code, entry in codes.CATALOG.items()
    }
    assert not {k: v for k, v in missing.items() if v}


def command_problem(words: list[str]) -> str | None:
    """What is wrong with the words after ``opn-gate``, read against the CLI's own parser: each
    subcommand, then each flag. A placeholder (``<node>``) or a value ends the subcommands."""
    parser = cli.build_parser()
    rest = list(words)
    while rest:
        nested = [a for a in parser._actions if isinstance(a, argparse._SubParsersAction)]
        if not nested or not re.fullmatch(r"[a-z][a-z-]*", rest[0]):
            break
        word = rest.pop(0)
        if word not in nested[0].choices:
            return f"no command {word!r}"
        parser = nested[0].choices[word]
    flags = {f for a in parser._actions for f in a.option_strings}
    unknown = [w for w in rest if w.startswith("--") and w.split("=")[0] not in flags]
    return f"no flag {unknown}" if unknown else None


def commands(text: str) -> list[list[str]]:
    """The words after each ``opn-gate`` written in backticks, a line break inside one included."""
    prose = re.sub(r"^```.*?^```[ \t]*$", "", text, flags=re.S | re.M)  # run by the walkthrough
    spans = re.findall(r"`(opn-gate [^`]+)`", prose)
    return [span.split()[1:] for span in spans]


def test_every_opn_gate_command_named_exists(pages: dict[str, str]) -> None:
    assert command_problem(["curator", "status"]) is not None  # the finding itself
    assert command_problem(["status", "<node>", "--no-such-flag"]) is not None
    texts = {"AGENTS.md": GUIDE} | {code: entry.remedy for code, entry in codes.CATALOG.items()}
    for rel in docs_rels():
        texts[rel] = re.sub(r"</?code[^>]*>", "`", main_text(pages[rel]))
    assert len(commands(GUIDE)) >= 8, "the guide's commands are not being read"
    wrong = {
        (where, " ".join(words)): problem
        for where, text in texts.items()
        for words in commands(text)
        if (problem := command_problem(words)) is not None
    }
    assert not wrong, wrong


def test_the_submit_page_lists_the_artifact_types_the_service_takes(
    pages: dict[str, str],
) -> None:
    body = plain(docs_page(pages, "submit"))
    sentence = body[body.index("the kind of artifact") :].split(":", 1)[0]
    for kind in ARTIFACT_TYPES:
        word = {"partial": "partial proof"}.get(kind, kind)
        assert word in sentence, kind
    assert "postmortem" not in sentence  # a postmortem is POST /postmortems, not an artifact type
    assert "POST $OPN_API/postmortems" in body


# --- MCP -----------------------------------------------------------------------------------------


def test_connect_names_every_read_that_needs_a_token(pages: dict[str, str]) -> None:
    body = main_text(docs_page(pages, "connect"))
    section = body[body.index('id="tools"') : body.index('id="harnesses"')]
    bearer_reads = sorted(t.name for t in TOOLS if not t.write and t.access == "bearer")
    assert bearer_reads, "the test's premise: some reads need a token"
    assert "Reads need no token." not in section
    for name in bearer_reads:
        assert f"<code>{name}</code>" in section, name


def test_quick_start_does_not_say_every_route_is_an_operation(pages: dict[str, str]) -> None:
    # Eighteen routes (sign-in, the site's session, the panel's) have no operation (D-35 v3.33).
    assert "Every route on these pages is one operation" not in plain(
        docs_page(pages, "quick-start")
    )


def appendix_signatures() -> list[tuple[str, str | None]]:
    """Every operation in the appendix's first column, with the argument list written after it."""
    rows = [
        line.split("|")[1]
        for line in GUIDE[GUIDE.index("## Appendix: the MCP tools") :].splitlines()
        if line.startswith("| `") and "](" not in line
    ]
    found = [m.groups() for row in rows for m in re.finditer(r"`([a-z_]+)(?:\(([^)]*)\))?`", row)]
    return [(name, args) for name, args in found if name in BY_NAME]


def test_agents_md_appendix_gives_each_operation_its_arguments() -> None:
    """The arguments of an operation are its ``input_schema``'s, all of them, ``?`` on exactly
    the optional ones. An operation with arguments and none written is wrong too: that is where
    ``accept_dco`` said ``version`` and ``accepted`` for ``dco``, unseen."""
    found = appendix_signatures()
    assert {name for name, _ in found} == set(BY_NAME), "the test must read every operation"
    wrong = {}
    for name, args in found:
        schema = BY_NAME[name].input_schema
        required = set(schema.get("required", []))
        want = {p if p in required else f"{p}?" for p in schema.get("properties", {})}
        got = {a.strip() for a in (args or "").split(",") if a.strip()}
        if got != want:
            wrong[name] = {"not in the schema": got - want, "missing": want - got}
    assert not wrong, wrong


# --- what D-19 describes and the service has not built -------------------------------------------


def test_the_docs_promise_no_unbuilt_identity_feature(pages: dict[str, str]) -> None:
    token = plain(docs_page(pages, "token"))
    assert "Higher" not in token  # one rate limit for every identity (ratelimit.py)
    assert "Link GitHub" not in token  # no route attaches a second proof to an identity
    assert "If the token is ever lost, sign in again" not in token  # refused while it is live
    assert "lapsed or been lost" not in GUIDE
    assert "raises rate limits" not in GUIDE
    # POST /tokens/recover is not built (F05-T34)
    assert "recover" not in codes.CATALOG["token-expired"].remedy


def test_the_aristotle_preset_is_marked_out_of_service(pages: dict[str, str]) -> None:
    """aristotlelib 3.5.0's own description: Aristotle "doesn't verify pure mathematics or Lean
    you write" (checked 2026-12-02), so the preset cannot reach a proof."""
    connect = plain(docs_page(pages, "connect"))
    assert "out of service" in connect[connect.index("aristotle") :]
    assert "The `aristotle` preset is out of service" in GUIDE
