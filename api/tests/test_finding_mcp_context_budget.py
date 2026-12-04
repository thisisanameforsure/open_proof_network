"""Finding mcp-context-budget (the owner's review of 2026-10-06): what the MCP costs a model's
context. Measured on the live server that morning: ``tools/list`` was 104 KB, about 29k tokens,
of which 17k were output schemas and 7k descriptions; one ``get_node`` on erdos-1050 answered
121 KB, about 33k tokens. Six fixes, one per task (F09-T18 to T23):

- T18: a result's text block is its structured content as compact JSON, not ``indent=2``;
- T19: ``get_node`` takes ``include`` to leave the node's prose sections out (full by default,
  the owner's ruling; D-28 notation note of 2026-10-06);
- T20: ``tools/list`` declares each output schema without its annotation prose, which stays in
  the file and in ``get_schema``;
- T21: every input parameter says what it is, and ``list_frontier``'s filters name their fields;
- T22: no tool description is longer than ``DESCRIPTION_BUDGET`` characters; the guide holds
  the rest;
- T23: every tool has a title; a tool that needs a token still refuses inside the tool result,
  never with an HTTP 401 (F09-Q22: the token is not OAuth).
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from api_fakes import Harness
from mcp_client import INJECTION, NODE, McpClient, seed_node

from opn_api.mcp import reads, results
from opn_api.mcp.server import MCP_PATH, TOOLS

#: The prose sections of a node's bundle a caller may leave out (T19).
PROSE = ("annexes", "explainers", "outlines", "gloss_chains", "explainer_chains")
#: mcpfix WA2: the context's own sections ``include`` may name, and what leaving them out (and
#: naming fewer than every section) may take from the context.
CONTEXT_SECTIONS = ("attempts", "deps", "witness", "proof")  # mcpfix lead: and the two files
OMITTABLE = {
    "attempts.records",
    "deps[].signature",
    "lemmas[].signature",
    "statement.text",
    "witness.text",
}
#: What get_node always answers, whatever ``include`` says (T19).
ALWAYS = {
    "node_id",
    "target_id",
    "context",
    "context_source",
    "closing",
    "files",
    "claims",
    "submissions",
    "lemmas",  # F09-T72 (D-12 v3.38): what a proof may draw on is never prose
    "label",  # F29-T4 (D-3 v3.44): the statement's name, its source and its claim ride always
    "label_source",
    "claim",
    "proposed_for",  # F22-T9: what it was proposed for and the proofs resting on it, not prose
    "in_closure",
    "untrusted_note",
}
#: The longest a declared description may be, plain path included (T22).
DESCRIPTION_BUDGET = 1000
#: JSON Schema keywords that annotate and never constrain (2020-12, meta-data vocabulary).
PROSE_KEYWORDS = {"description", "title", "$comment", "examples"}
#: Schema keywords whose value is a map from names to subschemas, not a subschema itself.
SCHEMA_MAPS = {"properties", "patternProperties", "$defs", "definitions", "dependentSchemas"}


def compact(doc: Any) -> str:
    return json.dumps(doc, separators=(",", ":"), ensure_ascii=False)


def prose_at(schema: Any, where: str = "$") -> list[str]:
    """Every place a prose keyword sits in schema position, walking maps of names as maps (a
    property called ``description`` is a name, not a keyword)."""
    found: list[str] = []
    if isinstance(schema, dict):
        for key, value in schema.items():
            if key in PROSE_KEYWORDS:
                found.append(f"{where}.{key}")
            elif key in SCHEMA_MAPS and isinstance(value, dict):
                for name, sub in value.items():
                    found += prose_at(sub, f"{where}.{key}.{name}")
            else:
                found += prose_at(value, f"{where}.{key}")
    elif isinstance(schema, list):
        for i, item in enumerate(schema):
            found += prose_at(item, f"{where}[{i}]")
    return found


def without_prose(schema: Any) -> Any:
    if isinstance(schema, dict):
        out: dict[str, Any] = {}
        for key, value in schema.items():
            if key in PROSE_KEYWORDS:
                continue
            if key in SCHEMA_MAPS and isinstance(value, dict):
                out[key] = {name: without_prose(sub) for name, sub in value.items()}
            else:
                out[key] = without_prose(value)
        return out
    if isinstance(schema, list):
        return [without_prose(item) for item in schema]
    return schema


# --- T18: compact text ----------------------------------------------------------------------------


def test_a_result_text_is_its_structured_content_as_compact_json(harness: Harness) -> None:
    seed_node(harness)
    client = McpClient(harness)
    calls: list[tuple[str, dict[str, Any]]] = [
        ("server_info", {}),
        ("list_frontier", {}),
        ("get_node", {"node_id": NODE}),
        ("get_node", {"node_id": NODE, "bogus": 1}),  # the adapter's refusal
        ("claim_node", {"node_id": NODE}),  # a write without a token
    ]
    for name, arguments in calls:
        result = client.call(name, arguments)
        assert result.structuredContent is not None, (name, result.content)
        [block] = result.content
        assert block.type == "text"
        assert block.text == compact(result.structuredContent), name


def test_the_text_keeps_lean_symbols_as_they_are(harness: Harness) -> None:
    """``ensure_ascii`` would spell ``∀`` as six characters; the text carries the character."""
    seed_node(harness)
    harness.githost.files[f"targets/propositional/nodes/{NODE}/Statement.lean"] = (
        "theorem OpnProp.and_reassoc : ∀ p : Prop, p → p := by\n  sorry\n".encode()
    )
    harness.context.files.clear()
    [block] = McpClient(harness).call("get_node", {"node_id": NODE}).content
    assert block.type == "text"
    assert "∀ p : Prop" in block.text and "\\u2200" not in block.text


# --- T19: get_node's include ----------------------------------------------------------------------


def test_get_node_declares_include() -> None:
    """mcpfix WA2 (F09, the compact reads of 2026-11-25): ``include`` also names the context's
    ``attempts`` and ``deps``."""
    [tool] = [t for t in TOOLS if t.name == "get_node"]
    include = tool.input_schema["properties"].get("include")
    assert include is not None, "get_node takes no include"
    assert include["type"] == "array"
    assert sorted(include["items"]["enum"]) == sorted((*PROSE, *CONTEXT_SECTIONS))
    assert tool.input_schema["required"] == ["node_id"]


def test_without_include_get_node_is_the_full_bundle(harness: Harness) -> None:
    """The owner's ruling of 2026-10-06: full by default, so no client changes. mcpfix WA2 (F09,
    the compact reads of 2026-11-25): naming every section, the context's two with the prose, is
    the same answer."""
    seed_node(harness)
    client = McpClient(harness)
    full = client.ok("get_node", {"node_id": NODE})
    assert set(PROSE) <= set(full)
    every = [*PROSE, *CONTEXT_SECTIONS]
    assert client.ok("get_node", {"node_id": NODE, "include": every}) == full


def test_include_nothing_leaves_every_prose_section_out(harness: Harness) -> None:
    """mcpfix WA2 (F09, the compact reads of 2026-11-25): ``include: []`` narrows the context too
    (its attempt records, the dependencies' statements and the Lean ``files`` already carries),
    naming what it left out under ``omitted``; every other key is the full answer's."""
    seed_node(harness)
    client = McpClient(harness)
    full = client.ok("get_node", {"node_id": NODE})
    lean = client.ok("get_node", {"node_id": NODE, "include": []})
    # mcpfix lead (verifier A8): the witness and proof files are sections too, named when left out
    assert set(lean) == ALWAYS | {"files_omitted"}
    assert lean["files_omitted"] == ["Witness.lean", "Proof.lean"]
    same = ALWAYS - {"context", "files"}
    assert {k: lean["files"][k] for k in ("Statement.lean", "Context.lean")} == {
        k: full["files"][k] for k in ("Statement.lean", "Context.lean")
    }
    assert {k: lean[k] for k in same} == {k: full[k] for k in same}
    narrowed = set(lean["context"]["omitted"])
    assert narrowed and narrowed <= OMITTABLE
    kept = set(full["context"]) - {"attempts", "deps", "lemmas", "statement", "witness"}
    assert {k: lean["context"][k] for k in kept} == {k: full["context"][k] for k in kept}
    assert results.violations("get_node", lean) == []
    # the fixture's annex and explainer carry the injection string; neither reaches the answer
    assert "An informal argument" not in compact(lean)
    assert "What the proof does" not in compact(lean)
    assert INJECTION in compact(full)


def test_include_names_the_sections_it_answers(harness: Harness) -> None:
    seed_node(harness)
    client = McpClient(harness)
    full = client.ok("get_node", {"node_id": NODE})
    some = client.ok("get_node", {"node_id": NODE, "include": ["annexes", "gloss_chains"]})
    assert set(some) == ALWAYS | {"annexes", "gloss_chains", "chains_source", "files_omitted"}
    assert some["annexes"] == full["annexes"]
    assert some["gloss_chains"] == full["gloss_chains"]
    assert results.violations("get_node", some) == []


def test_an_unknown_section_is_refused_by_name(harness: Harness) -> None:
    seed_node(harness)
    # mcpfix WA2: ``attempts`` is a section now, so the unknown one is another name
    out = McpClient(harness).failed("get_node", {"node_id": NODE, "include": ["bogus"]})
    assert out["error"] == "arguments-invalid"
    assert "include" in out["message"]


# --- T20: output schemas declared without prose ---------------------------------------------------


def test_a_declared_output_schema_carries_no_prose(harness: Harness) -> None:
    for tool in McpClient(harness).list_tools():
        assert tool.outputSchema is not None, tool.name
        assert prose_at(tool.outputSchema) == [], tool.name


def test_a_declared_output_schema_is_its_file_without_the_prose(harness: Harness) -> None:
    """Annotations never constrain (JSON Schema 2020-12), so the declared schema accepts what
    the file accepts; and a property named ``description`` is a name, kept."""
    listed = {t.name: t for t in McpClient(harness).list_tools()}
    for name, tool in listed.items():
        assert tool.outputSchema == without_prose(results.load(name)), name
    items = listed["list_submissions"].outputSchema
    assert items is not None
    assert '"description":{' in compact(items), "a property called description was stripped"


def test_get_schema_still_serves_the_file(harness: Harness) -> None:
    served = McpClient(harness).ok("get_schema", {"name": results.schema_id("get_node")})
    assert served == results.load("get_node")
    assert prose_at(served) != []


# --- T21: every parameter says what it is ---------------------------------------------------------


def test_every_input_parameter_is_described() -> None:
    missing = [
        f"{tool.name}.{name}"
        for tool in TOOLS
        for name, prop in tool.input_schema["properties"].items()
        if not str(prop.get("description", "")).strip()
    ]
    assert missing == []


def test_the_frontier_filters_name_their_fields() -> None:
    [tool] = [t for t in TOOLS if t.name == "list_frontier"]
    text = tool.input_schema["properties"]["filters"].get("description", "")
    absent = sorted(f for f in reads._entry_fields() if f"`{f}`" not in text)
    assert absent == []


# --- T22: descriptions fit a budget ---------------------------------------------------------------


def test_every_description_fits_the_budget(harness: Harness) -> None:
    over = {
        t.name: len(t.description or "")
        for t in McpClient(harness).list_tools()
        if len(t.description or "") > DESCRIPTION_BUDGET
    }
    assert over == {}


# --- T23: titles; the refusal stays in the tool result --------------------------------------------


def test_every_tool_has_a_title(harness: Harness) -> None:
    listed = McpClient(harness).list_tools()
    titles = [t.title for t in listed]
    assert all(isinstance(t, str) and t.strip() for t in titles), titles
    assert len(set(titles)) == len(titles)


@pytest.mark.parametrize("tool", ["claim_node", "list_my_claims"])
def test_pin_a_tool_that_needs_a_token_refuses_inside_the_result(
    harness: Harness, tool: str
) -> None:
    """**PIN** (F09-Q22). An HTTP 401 on ``/mcp`` would send a standard MCP client into an OAuth
    discovery this server cannot answer, because its tokens come from ``get_token``; the
    refusal is a tool result that says how to get one, and the HTTP status is 200."""
    seed_node(harness)
    arguments = {"node_id": NODE} if tool == "claim_node" else {}
    # F09-T78: the operation travels through read or write; the pin is unchanged.
    kind = "write" if tool == "claim_node" else "read"
    r = harness.client.post(
        MCP_PATH,
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": kind, "arguments": {"operation": tool, "arguments": arguments}},
        },
        headers={"Accept": "application/json, text/event-stream"},
    )
    assert r.status_code == 200, r.text
    assert "www-authenticate" not in {k.lower() for k in r.headers}
    result = r.json()["result"]
    assert result["isError"] is True
    assert "get_token" in compact(result["structuredContent"])


# --- F25-T3: the whole listing has a budget ---------------------------------------------------

#: The most a client may be handed by ``tools/list``, as compact JSON of every listed tool with its
#: input and output schemas. Measured, not planned: 81,583 characters before F25-T3 and 85,280
#: after it (2026-10-11), when `submit_proof` gained the required `automation` block and
#: `precheck_submission` the same block optional (D-23 v3.37; +3,697, 4.5%; the input schemas
#: alone 44,024 → 47,509). A change that crosses the ceiling re-measures and says why.
# F25-T3 measured 85,280 and pinned 86,000; T4 added three tools and get_target's field, and the
# merge of both measured 93,190 (F25-Q26). The pin follows the measurement, never the other way.
# The lemma amendment (D-12 v3.38, merged 2026-10-12) measured 94,385: get_node's output schema
# gained `lemmas` and get_submission's `holes[].became` (structure, not prose; the served output
# schemas carry no descriptions, so shortening one changed nothing). Pinned 95,000.
# F26-T10 (D-28 v3.39) added four tools — get_review, list_review_questions, submit_candidate,
# list_open_pairs — and measured 94,398 before them (the same listing without the four) and
# 105,034 with them (+10,636, 11.3%: get_review's output schema is 2,485 of it, the review's
# fourteen sections declared; submit_candidate's input 745, its three parameters described).
# Pinned 106,000.
# F27-T2 (D-28 v3.40) added list_sufficient_sets and measured 105,255 without it and 109,474 with
# it (+4,219, 4.0%: its output schema is 2,803 of it, a route's holes and summary and a set's
# fields declared as structure; its description 858, its input 354). Pinned 110,000.
# F29-T4 (D-25, D-28 v3.44) added a route's approach, a hole's label and the selector tree to
# list_sufficient_sets and label, label_source and claim to get_node, and measured 109,734
# before them and 110,731 with them (+997, 0.9%: the selector's recursive node declared once
# under $defs; get_node's output grew 5,598 to 5,744; the two descriptions a sentence each).
# Pinned 112,000.
# F23-T13 and F09-T74 (D-25 v3.45) measured 111,005 before and 111,561 after (+556, 0.5%):
# confirm_literature's `disputes` parameter (+168 of input schema) and one clause each on
# confirm_literature, get_node and list_frontier. Pin unchanged.
# F09-T75 (an agent, 2026-10-20) measured 111,879 before and 112,102 after (+223, 0.2%): the
# `automation` property on get_my_submissions' finished entries (+53, the fix itself), where a
# submission_id comes from (+46 each on get_submission and withdraw_submission), and the approach
# record's caps (+78). Pinned 112,500.
# F22-T9 measured 111,879 before and 112,369 after (+490, 0.4%): get_node's output schema at
# v3, proposed_for and in_closure, all structure (the declared schema carries no prose). Merged
# after F09-T75: the two together measure 112,592. Pinned 113,000.
# F26-T19 (R8) measured 112,871 before and 114,654 after (+1,783, 1.6%): submit_proof's `pair` and
# `lean` (+581 of input schema), list_open_pairs and get_review at v2, each open direction's
# templates and refutation declared (+397 of output schema each, structure only), their `n`
# parameter, and a clause each on submit_proof, get_review and list_open_pairs. Pinned 115,000.
# mcpfix WA1 (testers 2026-11-25) measured 114,974 before and 116,413 after (+1,439, 1.3%): the
# new accept_dco operation (+1,418: POST /dco/accept had no tool, so an MCP-only identity could
# not lift dco-reaccept-required) and the partial's comment lines, the reduction note, the
# explainer's sections and relation-proof-required said before the call (+21 net, the
# descriptions trimmed to make room). Pinned 117,000.
# mcpfix WA2 (F09, the compact reads of 2026-11-25) measured 114,974 before and 121,661 after
# (+6,687, 5.8%): `limit`, `cursor` and `full` on six reads, list_targets' `target_id` and
# `fields`, list_error_codes' `code`, list_sufficient_sets' `set_id` and `include_selector`,
# get_hosted_checkers' `target_id` (+2,457 of input schema); the compact branches of seven
# result schemas, structure only (+3,236 of output schema); a sentence or two on each of the
# eight descriptions (+994). The trade: the default answers they buy are 4,777 characters
# for list_frontier where it was 386,475 on the budget fixture, 11,846 for list_targets where
# it was 805,631. Pinned 122,000.
# mcpfix WB1 (testers 2026-11-25) measured 114,974 before and 115,069 after (+95, 0.1%):
# check_lean's `echo` parameter and its description rewritten to say which okay a skeleton
# aims for and that positions are the caller's lines, inside its 1,000. Pinned 115,500.
# Both together, and WB1's check_lean `echo`: re-measured at the merge (below). Pinned 125,000.
# F35-T8 (D-28, D-37 v3.53) measured 124,993 before and 129,556 after (+4,563, 3.7%): two new
# operations, submit_grouping (2,885: a 965-character description, 1,156 of input schema, the
# 562-character pass-through envelope) and sign_grouping (1,680). The pin had 7 characters to
# spare, so any operation at all needed it moved. This is the legacy named-tool list; the
# three-tool surface a client reads (search, read, write) does not grow. Pinned 130,000.
# F38-T3 (D-35 v3.54): submit_explanation, one write tool, measured 124,979 without it and
# 126,658 with it (+1,679: a 505-character description, two parameters and the pass-through
# result envelope every write tool carries). Pinned 127,000.
# Both together (F35 and F38 merged, 2026-12-03): measured 131,235 (124,993 + 4,563 + 1,679).
# Pinned 131,500.
# F39-T2 (D-35 v3.56): submit_explanation_answer, one write tool, measured 131,494 without it
# (6 characters under the pin) and 133,324 with it (+1,830: a 677-character description, two
# parameters and the pass-through result envelope every write tool carries). This is the legacy
# named-tool list; the three-tool surface a client reads does not grow. Pinned 133,500.
TOOLS_LIST_BUDGET = 133_500


def test_the_whole_tools_list_fits_its_budget(harness: Harness) -> None:
    listed = McpClient(harness).list_tools()
    docs = [t.model_dump(mode="json", exclude_none=True) for t in listed]
    size = len(compact(docs))
    assert size <= TOOLS_LIST_BUDGET, (size, TOOLS_LIST_BUDGET)
    # the two tools this task grew carry the block, every property of it described
    by_name = {d["name"]: d for d in docs}
    for tool in ("submit_proof", "precheck_submission"):
        block = by_name[tool]["inputSchema"]["properties"]["automation"]
        assert block["additionalProperties"] is False
        assert sorted(block["required"]) == ["framework", "method", "models"]
        assert all(p.get("description") for p in block["properties"].values()), tool
    assert "automation" in by_name["submit_proof"]["inputSchema"]["required"]
    assert "automation" not in by_name["precheck_submission"]["inputSchema"]["required"]
