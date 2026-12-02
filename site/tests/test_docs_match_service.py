"""docs-e2e (the owner, 2026-12-01): two agents tested the Docs against the live service and the
code, and found the pages promising what the service does not do. Each test here holds one
class of those findings to the thing the service actually is, so the next drift fails the build:

* the Quick start's tutorial proof is the statement the gate holds it to, and passes step 2;
* every route a Docs page, AGENTS.md or an error code's remedy names is a route the service has;
* every ``opn-gate`` command they name is a command of the CLI;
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


def subcommands() -> set[str]:
    parser = cli.build_parser()
    action = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
    return set(action.choices)


def test_every_opn_gate_command_named_exists(pages: dict[str, str]) -> None:
    known = subcommands()
    texts = {"AGENTS.md": GUIDE} | {code: entry.remedy for code, entry in codes.CATALOG.items()}
    texts |= {rel: plain(pages[rel]) for rel in docs_rels()}
    unknown = {
        (where, word)
        for where, text in texts.items()
        for word in re.findall(r"opn-gate ([a-z][a-z-]*)", text)
        if word not in known
    }
    assert not unknown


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


APPENDIX_ROW = re.compile(r"^\| (`[^|]+`) \| [^|]* \| ([^|]*) \|$", re.M)


def test_agents_md_appendix_gives_each_operation_its_arguments() -> None:
    wrong = []
    for names, notes in APPENDIX_ROW.findall(GUIDE):
        sigs = re.findall(r"`([a-z_]+)(?:\(([^)]*)\))?`", names)
        for name, args in sigs:
            if name not in BY_NAME:
                continue
            schema = BY_NAME[name].input_schema
            props = set(schema.get("properties", {}))
            required = set(schema.get("required", []))
            if args:
                listed = {a.strip().rstrip("?"): a.strip().endswith("?") for a in args.split(",")}
                for arg, optional in listed.items():
                    if arg not in props or optional == (arg in required):
                        wrong.append((name, arg))
                wrong += [(name, f"missing {p}") for p in sorted(props - set(listed))]
            # A rename's left side is what the caller passes, so it is one of the schema's
            # arguments; checked where the row names one operation, so the cell is its own.
            if len(sigs) == 1:
                for renamed in re.findall(r"`([a-z_]+)`(?: and `([a-z_]+)`)? →", notes):
                    wrong += [(name, r) for r in renamed if r and r not in props]
    assert not wrong, wrong


# --- what D-19 describes and the service has not built -------------------------------------------


def test_the_docs_promise_no_unbuilt_identity_feature(pages: dict[str, str]) -> None:
    token = plain(docs_page(pages, "token"))
    assert "Higher" not in token  # one rate limit for every identity (ratelimit.py)
    assert "Link GitHub" not in token  # no route attaches a second proof to an identity
    assert "If the token is ever lost, sign in again" not in token  # refused while it is live
    assert "lapsed or been lost" not in GUIDE
    assert "raises rate limits" not in GUIDE
    # POST /tokens/recover is not built (F05-T30)
    assert "recover" not in codes.CATALOG["token-expired"].remedy


def test_the_aristotle_preset_is_marked_out_of_service(pages: dict[str, str]) -> None:
    """aristotlelib 3.5.0's own description: Aristotle "doesn't verify pure mathematics or Lean
    you write" (checked 2026-12-02), so the preset cannot reach a proof."""
    connect = plain(docs_page(pages, "connect"))
    assert "out of service" in connect[connect.index("aristotle") :]
    assert "The `aristotle` preset is out of service" in GUIDE
