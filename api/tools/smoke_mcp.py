"""F09-T5 / AC11: a real MCP client against the deployed (or local) service.

    uv run python api/tools/smoke_mcp.py <api-url> [--read-only] [--token TOKEN]

Read-only (what CI runs after a deploy): the SDK's Streamable HTTP client initializes a
session at ``<api-url>/mcp``, the listed tools are search, read and write (F09-T78, D-28 v3.50),
``search`` indexes exactly D-28's rows as operations and ``/mcp?surface=v1`` still lists them
as tools; every operation below travels through ``read`` or ``write``; ``server_info`` equals
``GET /info.json``, ``list_frontier`` with ``full: true`` equals ``GET /frontier.json`` and
validates, and its compact default (mcpfix WA2) is one row per target with open work, each
row's counts agreeing with the full document, ``get_node``
serves the tutorial node's bundle with its prose demarcated, every result validates against
its ``mcp/<tool>/v1`` schema, and a write that needs a token, called without one, is the
unauthorized result: the route's ``{error: unauthenticated, message}``, the message naming
``get_token`` (F09-T6).

With a token (the evidence run) it also claims the first claimable frontier node through
``claim_node``, sees the claim in ``list_frontier``, and releases it through ``release_claim``
— the AC11 round trip. When the frontier has no claimable node (the live graph's only node is
proved, F05-Q6) it says so and exits 2, ``PENDING``, rather than manufacturing content.

The SDK is the client here on purpose: AC11 asks for a real MCP client, and the same SDK is
what Claude Code speaks. The plain-path comparisons use the standard library (C5).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
from pathlib import Path
from typing import Any

import httpx
from mcp import types
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "gate"))
sys.path.insert(
    0, str(Path(__file__).resolve().parents[2] / "site")
)  # opn_api.glosses reads opn_site.prose (F22-T5)
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "api"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from smoke import call  # the guarded caller the F05 smoke tool uses

from opn_api.mcp import demarcate, reads, results
from opn_api.mcp.auth import UNAUTHORIZED, UNAUTHORIZED_STATUS
from opn_api.mcp.server import BY_NAME, MCP_PATH, TOOLS
from opn_gate import schemas

TIMEOUT_S = 60
SURFACE = ("search", "read", "write")
PENDING = 2
#: mcpfix WA2: what a compact default answer may weigh, in characters of compact JSON.
COMPACT_BUDGET = 25_000
#: The tutorial node as the instructions name it (``auth.tutorial_phrase``), the first if several.
TUTORIAL_RE = re.compile(r"the tutorial node `(?P<node>[^`]+)` \(target `(?P<target>[^`]+)`\)")


class Client:
    def __init__(self, base: str, token: str | None) -> None:
        self.url = f"{base}{MCP_PATH}"
        self.legacy_url = f"{self.url}?surface=v1"  # F09-T78
        self.headers = {"Authorization": f"Bearer {token}"} if token else {}
        self.transcript: list[str] = []

    async def _run(self, name: str, arguments: dict[str, Any]) -> types.CallToolResult:
        async with (
            httpx.AsyncClient(headers=self.headers, timeout=TIMEOUT_S) as http,
            streamable_http_client(self.url, http_client=http) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            if name in SURFACE:
                return await session.call_tool(name, arguments)
            kind = "write" if BY_NAME[name].write else "read"  # F09-T78: an operation
            return await session.call_tool(kind, {"operation": name, "arguments": arguments})

    async def _tools(self, url: str) -> tuple[types.InitializeResult, list[types.Tool]]:
        async with (
            httpx.AsyncClient(headers=self.headers, timeout=TIMEOUT_S) as http,
            streamable_http_client(url, http_client=http) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            init = await session.initialize()
            return init, (await session.list_tools()).tools

    def tools(self, *, legacy: bool = False) -> tuple[types.InitializeResult, list[types.Tool]]:
        return asyncio.run(self._tools(self.legacy_url if legacy else self.url))

    def call(self, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        """The structured content, after checking it validates; the transcript keeps a line."""
        result = asyncio.run(self._run(name, arguments or {}))
        doc = result.structuredContent
        if doc is None:
            msg = f"{name}: no structured content: {result.content}"
            raise AssertionError(msg)
        problems = [] if name in SURFACE else results.violations(name, doc)
        if problems:
            msg = f"{name}: result violates mcp/{name}/v1: {problems}"
            raise AssertionError(msg)
        summary = json.dumps(doc)[:160]
        self.transcript.append(
            f"{name}({json.dumps(arguments or {})[:80]}) -> "
            f"{'error' if result.isError else 'ok'} {summary}"
        )
        doc["__is_error__"] = result.isError
        return doc


#: How often an operation is compared with its plain path before a difference is a defect.
COMPARE_TRIES = 4


def both(
    client: Client, base: str, name: str, arguments: dict[str, Any], path: str
) -> tuple[dict[str, Any], int, Any]:
    """An operation's answer and its plain path's, asked again while they differ: on a busy graph
    the two requests read two heads (F09-T84), and only a difference that lasts is a defect."""
    for attempt in range(1, COMPARE_TRIES + 1):
        doc = client.call(name, arguments)
        failed = doc.pop("__is_error__")
        status, plain = call(f"{base}{path}")
        if (not failed and doc == plain) or attempt == COMPARE_TRIES:
            break
    return doc, status, plain


def target_ids(client: Client, problems: list[str]) -> list[str]:
    """Every target, a page at a time: the whole index outgrew one answer (F09-T84)."""
    ids: list[str] = []
    cursor: str | None = None
    while True:
        asked = {"fields": ["track"], "limit": reads.TARGETS_LIMIT[1]}
        doc = client.call("list_targets", asked | ({"cursor": cursor} if cursor else {}))
        if doc.pop("__is_error__"):
            problems.append(f"list_targets is an error: {doc}")
            return ids
        ids += [t["target_id"] for t in doc["targets"]]
        cursor = doc.get("next")
        if not cursor:
            break
    if len(ids) != doc["count"]:
        problems.append(f"list_targets paged to {len(ids)} targets and counts {doc['count']}")
    return ids


def read_only(  # noqa: PLR0915 — a checklist: one branch per thing the run asserts
    base: str, client: Client, problems: list[str]
) -> dict[str, Any]:
    init, tools = client.tools()
    print(f"initialize -> {init.serverInfo.name} {init.serverInfo.version}")
    names = sorted(t.name for t in tools)
    wanted = sorted(t.name for t in TOOLS)
    print(f"tools/list -> {len(names)} tools: {', '.join(names)}")
    if names != sorted(SURFACE):
        problems.append(f"the tool surface is {names}, not {sorted(SURFACE)}")
    _, legacy = client.tools(legacy=True)
    print(f"tools/list at ?surface=v1 -> {len(legacy)} tools")
    if sorted(t.name for t in legacy) != wanted:
        problems.append("the legacy surface does not list D-28's rows")
    index = client.call("search")
    index.pop("__is_error__")
    indexed = sorted(o["name"] for o in index.get("operations", []))
    print(f"search -> {len(indexed)} operations")
    if indexed != wanted:
        problems.append(f"search indexes {indexed}, not D-28's rows")

    info, status, plain = both(client, base, "server_info", {}, "/info.json")
    print(f"server_info -> protocol {info.get('protocol_version')}; GET /info.json {status}")
    if info != plain:
        problems.append("server_info differs from GET /info.json")

    frontier, status, plain = both(client, base, "list_frontier", {"full": True}, "/frontier.json")
    entries = frontier.get("entries", [])
    print(f"list_frontier(full) -> {len(entries)} entries; GET /frontier.json {status}")
    if frontier != plain:
        problems.append("list_frontier with full: true differs from GET /frontier.json")
    if schemas.violations(frontier):  # against the version it declares (D-34)
        problems.append(f"list_frontier does not validate against {frontier.get('schema')}")
    compact_frontier(client, entries, problems)

    ids = target_ids(client, problems)
    print(f"list_targets -> {len(ids)} targets")
    tutorial = find_tutorial(client, str(init.instructions), ids, problems)
    if tutorial is None:
        return {"entries": entries}
    bundle = client.call("get_node", {"node_id": tutorial})
    if bundle.pop("__is_error__"):
        problems.append(f"get_node({tutorial}) is an error: {bundle}")
    else:
        # F20-T6: every gloss and explainer version's prose is served wrapped too.
        prose_keys = ("context", "annexes", "explainers", "gloss_chains", "explainer_chains")
        bare = demarcate.bare_strings({k: v for k, v in bundle.items() if k in prose_keys})
        # F09-AC6 over the F10-R3 bundle shape: contributor *prose* must be wrapped; the node's
        # Lean source (the statement's and witness's ``text``) is code the gate checked, served
        # bare on purpose (F10-Q6), and is the one ``.text`` the rule does not apply to.
        lean_source = {"$.context.statement.text", "$.context.witness.text"}
        prose = [
            p
            for p in bare
            if p.endswith((".detail", ".route", ".text", ".justification")) and p not in lean_source
        ]
        attempts = bundle["context"]["attempts"]
        print(
            f"get_node({tutorial}) -> context {bundle['context_source']}, "
            f"{attempts['count']} attempts ({len(attempts['records'])} records), "
            f"{len(bundle['annexes'])} annexes, {len(bundle['explainers'])} explainers, "
            f"note present: {bundle.get('untrusted_note') == demarcate.UNTRUSTED_NOTE}"
        )
        if prose:
            problems.append(f"bare prose in the bundle: {prose}")
    gate_spec = client.call("get_gate_spec", {"target_id": ids[0]})
    print(f"get_gate_spec({ids[0]}) -> network commit {gate_spec.get('network_commit')}")

    # The unauthorized result is checked from a client that holds no token, whatever this one has.
    anonymous = Client(base, None)
    unauthorized = anonymous.call("claim_node", {"node_id": tutorial})
    client.transcript.extend("(no token) " + line for line in anonymous.transcript)
    if not is_unauthorized(unauthorized, tutorial):
        problems.append(
            f"claim_node without a token is not the unauthorized result: {unauthorized}"
        )
    else:
        print("claim_node (no token) -> 401 unauthenticated, the message naming get_token")
    return {"entries": entries, "tutorial": tutorial}


def find_tutorial(
    client: Client, instructions: str, ids: list[str], problems: list[str]
) -> str | None:
    """The tutorial node, as the service's instructions name it (``auth.tutorial_phrase``), checked
    against that one target's graph (F14-T38). Asking every target took 821 sessions and three
    minutes. Instructions with the generic words mean no graph marks one, or one was unreadable;
    either is a problem to report."""
    named = TUTORIAL_RE.search(instructions)
    if named is None:
        problems.append("the instructions name no tutorial node")
        return None
    node_id, target_id = named["node"], named["target"]
    if target_id not in ids:
        problems.append(f"the instructions name {target_id}, which list_targets does not list")
        return None
    result = client.call("get_target", {"target_id": target_id})
    failed = result.pop("__is_error__")
    print(f"get_target({target_id}) -> {'error' if failed else 'ok'}")
    nodes = result.get("graph", {}).get("nodes", [])
    if not any(n.get("node_id") == node_id and n.get("tutorial") for n in nodes):
        problems.append(f"{target_id}'s graph does not mark {node_id} as the tutorial node")
        return None
    return node_id


def compact_frontier(client: Client, entries: list[dict[str, Any]], problems: list[str]) -> None:
    """mcpfix WA2: the default ``list_frontier`` is one row per target with open work, in pages,
    small, valid against ``mcp/list_frontier/v2``, and each row's counts are the full
    document's."""
    summary = client.call("list_frontier")
    if summary.pop("__is_error__"):
        problems.append(f"list_frontier's default is an error: {summary}")
        return
    rows = summary.get("targets", [])
    size = len(json.dumps(summary, separators=(",", ":"), ensure_ascii=False))
    print(
        f"list_frontier -> {len(rows)} of {summary.get('count')} targets with open work, "
        f"{size} characters, next {summary.get('next')!r}"
    )
    if results.violations("list_frontier", summary):
        problems.append(f"list_frontier's default does not validate: {summary}")
    if size >= COMPACT_BUDGET:
        problems.append(f"list_frontier's default is {size} characters, not compact")
    by_target: dict[str, list[int]] = {}
    for e in entries:
        tally = by_target.setdefault(str(e.get("target_id")), [0, 0])
        tally[0] += 1
        tally[1] += 1 if e.get("claimable") is True else 0
    if summary.get("count") != len(by_target):
        problems.append(
            f"list_frontier counts {summary.get('count')} targets, not {len(by_target)}"
        )
    for row in rows:
        if by_target.get(row["target_id"]) != [row["open"], row["claimable"]]:
            problems.append(f"list_frontier's row for {row['target_id']} disagrees with the file")


def is_unauthorized(result: dict[str, Any], tutorial: str) -> bool:
    """Whether a tool call made with no token answered the unauthorized result: the route's
    status and error, and a message that names the way to a token (``get_token``) and the
    tutorial node found above as the tools take it (```<node>```, F09-T71), or, when no graph could
    be read, the generic words ``auth.UNAUTHORIZED`` carries. Held to the service's own phrase by
    ``api/tests/test_finding_smoke_unauthorized_phrase.py``, since deploy 38223446603 went red on
    a reworded message the service answered correctly."""
    body = result.get("body") or {}
    message = str(body.get("message"))
    names_node = f"`{tutorial}`" in message or message == UNAUTHORIZED["message"]
    return bool(
        result.pop("__is_error__", False)
        and result.get("status") == UNAUTHORIZED_STATUS
        and body.get("error") == UNAUTHORIZED["error"]
        and "get_token" in message
        and names_node
    )


def round_trip(
    base: str, client: Client, entries: list[dict[str, Any]], problems: list[str]
) -> int:
    claimable = [e for e in entries if e.get("claimable")]
    if not claimable:
        print("PENDING: the frontier has no claimable node (F05-Q6); the claim round trip waits")
        return PENDING
    node_id = str(claimable[0]["node_id"])
    receipt = client.call("claim_node", {"node_id": node_id, "ttl": 1})
    if receipt.pop("__is_error__") or receipt["status"] != 201:
        problems.append(f"claim_node({node_id}) failed: {receipt}")
        return 1
    claim_id = receipt["body"]["id"]
    print(f"claim_node({node_id}) -> 201 claim {claim_id} as {receipt['body']['pseudonym']}")
    seen = client.call("list_frontier", {"filters": {"node_id": node_id}, "full": True})
    seen.pop("__is_error__")
    active = seen["entries"][0]["claims"]["active"] if seen["entries"] else []
    if not any(a["pseudonym"] == receipt["body"]["pseudonym"] for a in active):
        problems.append(f"the claim is not in the overlay: {active}")
    else:
        print("list_frontier(filters={node_id}) -> claim visible in the overlay")
    released = client.call("release_claim", {"claim_id": claim_id})
    if released.pop("__is_error__") or released["body"].get("released") is None:
        problems.append(f"release_claim failed: {released}")
    else:
        print(f"release_claim -> 200 released at {released['body']['released']}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("url", help="the service's origin, e.g. https://api.openproofnetwork.org")
    parser.add_argument("--read-only", action="store_true", help="no token, no claim")
    parser.add_argument("--token", help="a write token from POST /tokens (the evidence run)")
    args = parser.parse_args(argv)
    base = args.url.rstrip("/")
    if not base.startswith("https://") and not base.startswith("http://127.0.0.1"):
        parser.error("only https (or a local runner) is smoked")
    problems: list[str] = []
    client = Client(base, None if args.read_only else args.token)
    facts = read_only(base, client, problems)
    code = 0
    if not args.read_only and args.token and not problems:
        code = round_trip(base, client, facts.get("entries", []), problems)
    elif not args.read_only and not args.token:
        print("no --token: the claim round trip was not attempted (pass one for AC11)")
    print("\ntranscript")
    for line in client.transcript:
        print("  " + line)
    for problem in problems:
        print(f"PROBLEM: {problem}", file=sys.stderr)
    print("smoke-mcp: ok" if not problems else f"smoke-mcp: {len(problems)} problem(s)")
    return 1 if problems else code


if __name__ == "__main__":
    sys.exit(main())
