"""``POST /check`` — the fast, non-authoritative Lean check (F13-R3 to R10; D-4 v3.14, D-28, D-35).

The service resolves the target's pinned Mathlib to a hosted environment through
``gate/hosted-checkers.yaml``, lints the text for the ways a checker's pass still fails the gate,
inlines the target's ``Defs`` modules the checker cannot import, and forwards the text to AXLE
through the ``Axle`` seam. The answer is AXLE's body verbatim beside the lint and
``authoritative: false`` (bar one warning on a gate-generated name, listed in
``dropped_warnings``, F13-T18): it never becomes an attestation and nothing reads it back (D-1).

Order of refusals, cheapest first (C7): the body's shape, then the caller's limit, then the
graph (target, node, pin), then the checker. A refusal from the checker itself is
``upstream-unavailable`` naming its status; the network never retries on the caller's behalf.

Every call that passes the body and the limit is logged (R9, Q11): one ``check-log`` record in
the operational store and one structured log line, carrying the content's hash and size and
never its text (C9 v2, Q3). A refusal before that point — a malformed body, a bad token, a spent
limit — is in the access log only, so a flood of bad requests cannot fill the store. A log write
that fails is itself logged and never fails the check (C7).

The concurrency cap is per process (F13-Q8): on Lambda each container serves one request at a
time, so there the effective cap is the function's own concurrency, and this semaphore bounds
the local runner and any multi-threaded host.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import threading
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import asdict, dataclass, replace
from typing import TYPE_CHECKING, Any, Protocol

from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from opn_api import auth, frontier, identity, pending, precheck, ratelimit
from opn_api import clock as clockmod
from opn_api import uses as usesmod
from opn_api.axle import AxleAnswer, AxleError
from opn_api.store import CheckLog
from opn_gate import config as gate_config
from opn_gate import exhibits, hosted, labels, layout, paths, scaffold, schemas

if TYPE_CHECKING:
    from opn_api.app import Context

log = logging.getLogger("opn_api.checks")

SERVICE = hosted.SERVICE
FIELDS = frozenset(
    {"target_id", "node_id", "content", "mode", "statement", "deps", "heartbeats", "echo"}
)
MODES = ("check", "verify", "witness", "hazards")
#: F13-T14: the modes that read the node's own statement, so cannot do without a node.
NODE_MODES = ("verify", "witness", "hazards")
#: F13-T16, T20: the modes that may read a statement that is not a node yet, sent as its text.
STATEMENT_MODES = ("witness", "hazards")
#: The prefix of the one info line the witness program logs; what follows it is JSON.
WITNESS_TAG = "OPN-WITNESS"
#: Step 7's own metaprogram (F01-R3), shipped beside the schemas as ``hosted-checkers.yaml`` is.
#: Read, never restated: the preview and the gate cannot disagree about a type they compute with
#: one file.
WITNESS_SOURCE = schemas.SCHEMAS_DIR.parent / "lean" / "OpnGate" / "WitnessType.lean"
#: F13-T20: the prefix of the one info line the hazard program logs; what follows it is JSON.
HAZARDS_TAG = "OPN-HAZARDS"
#: F13-T23: the relation pre-flight's one tagged info line.
RELATION_TAG = "OPN-RELATION"
#: Step 6's checkers (F02-R1, R2) and the executable that names them, shipped beside the schemas
#: as ``WitnessType.lean`` is. Read, never restated: the checker files are inlined as they are, and
#: the registry is ``HazardsMain.lean``'s own.
LEAN_DIR = schemas.SCHEMAS_DIR.parent / "lean"
HAZARDS_MAIN = LEAN_DIR / "OpnGate" / "HazardsMain.lean"
HAZARDS_PREFIX = "OpnGate.Hazards"
REGISTRY_RE = re.compile(r"^def registry : Array Checker :=\s*(?P<list>#\[[^\]]*\])", re.M)
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
#: A top-level declaration, after comments are blanked: optional attributes and modifiers, the
#: keyword, and the written name (empty for ``example`` and anonymous instances).
DECLARATION_RE = re.compile(
    r"^(?:@\[[^\]\n]*\]\s*)*(?:(?:private|protected|noncomputable|partial|unsafe)\s+)*"
    r"(?P<kind>theorem|lemma|def|abbrev|instance|axiom|structure|inductive|class|opaque|example)"
    r"\b[ \t]*(?P<name>[^\s:({\[]*)",
    re.M,
)
IMPORT_LINE_RE = re.compile(r"^import\s+\S+[ \t]*$", re.M)
#: How the inlined Context of a statement that is not a node yet is labelled (F13-T16).
PROPOSED_CONTEXT = "Context (generated from the declared deps)"
ANSWERED = "answered"


def api_error(status: int, code: str, message: str, **kwargs: Any) -> Exception:
    from opn_api.app import ApiError  # noqa: PLC0415 — app imports the routes that import this

    return ApiError(status, code, message, **kwargs)


def mapping(ctx: Context | None = None) -> hosted.HostedMapping:
    """The shared mapping (``opn_gate.hosted``), or a 503 naming the file: a package without it
    must not look like a pin with no checker (F13-T4)."""
    try:
        return hosted.load()
    except hosted.MappingError as exc:
        raise api_error(503, "hosted-checkers-unreadable", str(exc)) from exc


# --- the body and the caller ---------------------------------------------------------------------


#: A request's ``target_id`` until ``resolve_target`` reads it off the node: the caller sent a
#: ``node_id`` and no ``target_id``, and a node belongs to one target, which the products name.
TARGET_FROM_NODE = ""


@dataclass(frozen=True)
class CheckRequest:
    target_id: str
    node_id: str | None
    content: str
    mode: str
    #: F13-T16: in witness mode, a statement that is not a node yet — its text, as a proposal
    #: would carry it — and the deps that proposal would declare (unchecked until the graph is).
    statement: str | None = None
    deps: Any = None
    #: F13-T27: also measure each theorem's heartbeats, on a copy of the text.
    heartbeats: bool = False
    #: mcpfix WB1: return the checker's echo of the text it compiled (``result.content``) and its
    #: positions as it gave them; by default both are left out or mapped to the caller's lines.
    echo: bool = False


@dataclass(frozen=True)
class Caller:
    """Who the log names (R9): an identity id, or a keyed hash of the source address (Q4)."""

    kind: str  # "identity" or "address"
    id: str


def parse_body(ctx: Context, fields: dict[str, Any]) -> CheckRequest:
    # A key outside FIELDS was already refused by identity.body_fields (F05-T8, Q10).
    target_id = fields.get("target_id")
    if target_id is not None and (not isinstance(target_id, str) or not ID_RE.match(target_id)):
        raise api_error(400, "target-id-invalid", "target_id must match ^[a-z0-9][a-z0-9-]*$")
    node_id = fields.get("node_id")
    if node_id is not None and (not isinstance(node_id, str) or not ID_RE.match(node_id)):
        raise api_error(400, "node-id-invalid", "node_id must match ^[a-z0-9][a-z0-9-]*$")
    if target_id is None and node_id is None:
        # Missing, not malformed (lead's probe, 2026-09-27): say both ways to name the target.
        msg = (
            "name the target: send target_id, or a node_id and the node's own target is used; "
            "a statement that is not a node yet needs target_id"
        )
        raise api_error(400, "target-id-required", msg)
    mode = fields.get("mode", "check")
    if mode not in MODES:
        raise api_error(400, "mode-invalid", f"mode must be one of {', '.join(MODES)}")
    statement = proposed_statement_field(ctx, fields, mode, node_id)
    if mode in NODE_MODES and node_id is None and statement is None:
        msg = f"{mode} reads a node's statement: node_id is required" + (
            ", or the statement's text as statement (F13-T16)" if mode in STATEMENT_MODES else ""
        )
        raise api_error(400, "node-id-required", msg)
    content = fields.get("content")
    if mode == "hazards":
        # F13-T20: the checkers read a statement; there is nothing else for content to be.
        if content not in (None, ""):
            msg = "mode hazards reads the statement (node_id or statement); send no content"
            raise api_error(400, "content-not-used", msg)
        content = ""
    if mode == "witness" and content is None:
        content = ""  # F13-T14: no witness yet; the answer is the expected type alone
    if not isinstance(content, str) or (mode not in STATEMENT_MODES and not content.strip()):
        raise api_error(400, "content-missing", "content must be the Lean text to check")
    size = len(content.encode("utf-8"))
    if size > ctx.settings.check_max_bytes:
        raise too_large(ctx, "content", size)
    return CheckRequest(
        target_id or TARGET_FROM_NODE,
        node_id,
        content,
        mode,
        statement,
        fields.get("deps"),
        heartbeats_field(fields, mode),
        echo_field(fields),
    )


def echo_field(fields: dict[str, Any]) -> bool:
    """mcpfix WB1 (testers 2026-11-25, t883 item 4): ``echo`` is true or false. The checker's
    echo is the whole composed program, every inlined definition included (61,728 characters on
    erdos-883), which overflows an MCP client's tool-result limit; it is returned only on
    request."""
    raw = fields.get("echo")
    if raw is None:
        return False
    if not isinstance(raw, bool):
        raise api_error(400, "echo-invalid", "echo must be true or false")
    return raw


def heartbeats_field(fields: dict[str, Any], mode: str) -> bool:
    """F13-T27: ``heartbeats`` is true or false, and is for a proof text: the statement modes
    send a program of the network's own after the statement, and there is no proof to count."""
    raw = fields.get("heartbeats")
    if raw is None:
        return False
    if not isinstance(raw, bool):
        raise api_error(400, "heartbeats-invalid", "heartbeats must be true or false")
    if raw and mode in STATEMENT_MODES:
        msg = f"heartbeats measures a proof's theorems (modes check and verify), not mode {mode}"
        raise api_error(400, "heartbeats-not-used", msg)
    return raw


def too_large(ctx: Context, what: str, size: int) -> Exception:
    """F13-T19: the size refusal says what to do, since a text this long rarely fits the gate
    either (testers 2026-09-24: a 657 kB case tree). A ``set_option`` inside the proof does not
    raise the gate's heartbeat cap; private helper lemmas each get their own (F00-T11)."""
    limit = ctx.settings.check_max_bytes
    return api_error(
        413,
        "content-too-large",
        f"{what} is {size} bytes; the limit is {limit}. A proof this long rarely fits the gate "
        f"either: the gate's heartbeat cap ({gate_config.MAX_HEARTBEATS}) counts per "
        "declaration and a set_option does not lift it. Split the work into private helper "
        "lemmas before the theorem (F00-T11), make the proof cheaper (named lemmas instead of "
        "search tactics), or decompose the node with a skeleton",
        details={"bytes": size, "limit_bytes": limit},
    )


def proposed_statement_field(
    ctx: Context, fields: dict[str, Any], mode: str, node_id: str | None
) -> str | None:
    """F13-T16: ``statement`` and ``deps``, which let witness mode (and hazards mode, F13-T20) read
    a statement that is not a node yet (a variant's or a crux's, before its proposal merges). Only
    there: a node's statement is its own, and the other modes check content against nothing or
    against a node."""
    statement, deps = fields.get("statement"), fields.get("deps")
    if statement is None:
        if deps is not None:
            msg = "deps are the dependencies a statement's proposal would declare; send statement"
            raise api_error(400, "deps-without-statement", msg)
        return None
    if mode not in STATEMENT_MODES:
        msg = (
            "statement is read in modes witness and hazards only; "
            "check a statement's text as content"
        )
        raise api_error(400, "statement-not-used", msg)
    if node_id is not None:
        msg = "a node's statement is its own: send node_id or statement, not both"
        raise api_error(400, "statement-with-node", msg)
    if not isinstance(statement, str):
        raise api_error(400, "statement-invalid", "statement must be the text of a Lean file")
    size = len(statement.encode("utf-8"))
    if size > ctx.settings.check_max_bytes:
        raise too_large(ctx, "statement", size)
    parsed = layout.parse_statement(statement)
    if not isinstance(parsed, layout.Statement):
        raise api_error(400, "statement-invalid", parsed.message)
    return statement


def without_node_imports(text: str) -> str:
    """A proposed statement without its ``import Nodes.…`` lines: the only one a statement may
    carry is its own Context, which the network generates and inlines itself (F13-T16), and the
    checker has no such module to import."""
    return "".join(
        line
        for line in text.splitlines(keepends=True)
        if not (line.startswith("import ") and layout.module_origin(line.split()[1])[0] == "node")
    )


def proposed_context(ctx: Context, target_id: str, raw_deps: Any) -> str | None:
    """The ``Context.lean`` a proposal declaring ``raw_deps`` would carry, built the way the
    proposal routes build it (``scaffold.context_from`` over the deps' committed statements), or
    ``None`` when it declares none."""
    from opn_api import proposals  # noqa: PLC0415 — proposals imports this module

    deps, statements = proposals.dep_statements(ctx, target_id, raw_deps)
    return scaffold.context_from(deps, statements) if deps else None


def charge(ctx: Context, request: Request) -> Caller:
    """R8: a presented token is authenticated and charged per identity; otherwise the source
    address is charged, and the log names it only by a keyed hash (Q4)."""
    if auth.bearer(request) is not None:
        who = auth.authenticate(ctx, request)
        request.state.identity_id = who.id  # the access log line names it, as on other routes
        ratelimit.check_check(ctx, who.id)
        return Caller("identity", who.id)
    address = ratelimit.client_address(request)
    ratelimit.check_anonymous_check(ctx, address)
    return Caller("address", auth.token_hash(ctx.settings.token_secret or "", "address:" + address))


# --- the graph -----------------------------------------------------------------------------------


def hosted_for(ctx: Context, target_id: str) -> tuple[str | None, hosted.Hosted | None]:
    """The target's pinned Mathlib and its mapping entry (``None`` when the pin has none)."""
    if target_id not in precheck.graph_doc(ctx):
        raise api_error(404, "target-unknown", f"{target_id} is not a target of this graph")
    spec = json.loads(frontier.committed(ctx, f"targets/{target_id}/gate-spec.json"))
    sha = spec.get("mathlib_sha")
    return sha, hosted.lookup(mapping(), sha if isinstance(sha, str) else None)


def resolve_target(ctx: Context, req: CheckRequest) -> CheckRequest:
    """The request with its target read off its node (``precheck.node_facts``, as the precheck
    and ``get_node`` find a node): derived when the caller sent none, and a ``target_id`` the node
    does not belong to refused as the mismatch it is, before anything is looked up under it. An
    unknown or pending node is ``node_facts``' own answer, except that a node in an open proposal
    whose gate is green is read from the proposal (F06-T10, ``precheck.facts_or_proposal``)."""
    if req.node_id is None:
        return req
    actual = str(precheck.facts_or_proposal(ctx, req.node_id)[0]["target_id"])
    if req.target_id == TARGET_FROM_NODE:
        return replace(req, target_id=actual)
    if req.target_id != actual:
        msg = (
            f"{req.node_id} belongs to {actual}, not {req.target_id}; "
            "send the node's own target_id, or omit target_id and it is derived from the node"
        )
        raise api_error(400, "node-target-mismatch", msg, details={"target_id": actual})
    return req


def statement_of(
    ctx: Context, target_id: str, node_id: str
) -> tuple[layout.Statement | None, pending.GreenProposal | None]:
    """The node's statement, from ``main``; or (F06-T10) for a node that exists only in an open
    proposal whose gate is green, from that proposal's head commit, with the proposal."""
    facts, proposal = precheck.facts_or_proposal(ctx, node_id)
    if facts["target_id"] != target_id:
        msg = f"{node_id} belongs to {facts['target_id']}, not {target_id}"
        raise api_error(400, "node-target-mismatch", msg)
    if proposal is not None:
        text = proposal.statement
    else:
        raw = frontier.committed(ctx, f"targets/{target_id}/nodes/{node_id}/Statement.lean")
        text = raw.decode("utf-8")
    parsed = layout.parse_statement(text)
    return (parsed if isinstance(parsed, layout.Statement) else None), proposal


def defs_modules(text: str) -> list[str]:
    return [m for m in layout.imports_of(text) if layout.module_origin(m)[0] == "defs"]


def own_context_module(node_id: str | None, *texts: str) -> str | None:
    """The node's own ``Context`` module, when one of the texts imports it (F13-T12). Only its
    own: a node may import no other node's module (F00's import rule), and the fast check does
    not widen that by fetching a sibling's."""
    if node_id is None:
        return None
    own = layout.node_module(node_id, "Context")
    return own if any(layout.imports_own_context(node_id, text) for text in texts) else None


def inline_defs(  # noqa: PLR0913 — the node's Context may be given rather than fetched
    ctx: Context,
    target_id: str,
    statement: layout.Statement | None,
    content: str,
    node_id: str | None = None,
    *,
    context: str | None = None,
    used: Sequence[tuple[str, str, str]] = (),
    skip: frozenset[str] = frozenset(),
) -> list[tuple[str, str]]:
    """R5: the statement's ``Defs`` modules, then the content's own (F13-T11: a proposer's
    statement is not a node yet, so its header is the only thing that names them), and everything
    they import, dependencies first, as (module, source without its import lines). A module the
    content names and the target does not have is refused by name rather than forwarded to fail
    as an unknown identifier.

    ``context`` is the node's own ``Context.lean`` when it is not on the graph yet (F13-T16: a
    proposal's, generated from the deps it declares); it is inlined in place of a fetched one.

    F08-T26: ``used`` are the nodes a use line names, as ``uses.used_sources`` reads them, each
    inlined last as its statement verbatim with its ``sorry`` body — a signature, as a Context
    carries a dependency's (D-3) — after its own definitions and its own Context; ``skip`` are
    the modules a use line names that the lint refuses, which are not fetched or inlined."""
    from opn_api.app import ApiError  # noqa: PLC0415 — app imports the routes that import this

    named = defs_modules(statement.text) if statement is not None else []
    ordered: list[tuple[str, str]] = []
    seen: set[str] = set()

    def visit(module: str, trail: tuple[str, ...]) -> None:
        if module in seen:
            return
        if module in trail:
            msg = f"the definitions import each other: {' -> '.join((*trail, module))}"
            raise api_error(409, "defs-cycle", msg)
        stem = module.partition(".")[2]
        try:
            raw = frontier.committed(ctx, f"targets/{target_id}/defs/{stem}.lean")
        except ApiError as exc:
            if module in named or trail:
                raise  # the graph's own module: an outage, not the caller's mistake
            msg = f"{target_id} has no {module} (defs/{stem}.lean could not be read)"
            raise api_error(400, "defs-unknown", msg) from exc
        source = raw.decode("utf-8")
        for dep in defs_modules(source):
            visit(dep, (*trail, module))
        seen.add(module)
        ordered.append((module, IMPORT_LINE_RE.sub("", source).strip("\n")))

    for module in (*named, *defs_modules(content)):
        if module not in skip:
            visit(module, ())
    # F13-T12: the node's own Context, last, after the Defs it imports. It is where a declared
    # dependency's theorem lives (and, after a skeleton merges, a node's holes), so without it a
    # proof that uses one reads "Unknown identifier" on a checker that would otherwise pass it.
    own = own_context_module(node_id, content, statement.text if statement is not None else "")
    source: str | None = None
    if context is not None:
        own = layout.node_module(node_id, "Context") if node_id else PROPOSED_CONTEXT
        source = context
    elif own is not None and node_id is not None:
        raw = frontier.committed(ctx, f"targets/{target_id}/nodes/{node_id}/Context.lean")
        source = raw.decode("utf-8")
    if own is not None and source is not None:
        for dep in defs_modules(source):
            visit(dep, (own,))
        ordered.append((own, IMPORT_LINE_RE.sub("", source).strip("\n")))
    inlined = {module for module, _ in ordered}
    for module, text, used_id in used:
        for dep in defs_modules(text):
            visit(dep, (module,))
        theirs = layout.node_module(used_id, "Context")
        if theirs not in inlined and layout.imports_own_context(used_id, text):
            theirs_raw = pending.optional_committed(
                ctx, f"targets/{target_id}/nodes/{used_id}/Context.lean"
            )
            if theirs_raw is not None:
                found = theirs_raw.decode("utf-8")
                for dep in defs_modules(found):
                    visit(dep, (theirs,))
                ordered.append((theirs, IMPORT_LINE_RE.sub("", found).strip("\n")))
                inlined.add(theirs)
        ordered.append((module, IMPORT_LINE_RE.sub("", text).strip("\n")))
    return ordered


#: A command that opens or closes a scope, read on a line of ``lean_mask``'s output (comments and
#: strings blanked): attributes and modifiers, then ``namespace``, ``section``, ``end`` or
#: ``mutual``, and the name it gives (none for an anonymous section, a bare ``end``, ``mutual``).
SCOPE_RE = re.compile(
    r"^[ \t]*(?:@\[[^\]\n]*\][ \t]*)*(?:(?:public|private|protected|noncomputable)[ \t]+)*"
    r"(?P<kw>namespace|section|end|mutual)(?![\w.'!?])[ \t]*(?P<name>[^\s]*)"
)


def scope_closers(source: str) -> str:
    """mcpfix WB1 (testers 2026-11-25, t883 item 3): the ``end`` lines that close every scope
    ``source`` leaves open, innermost first, each closed by the name it was opened with
    (``namespace A.B`` by ``end A.B``, an anonymous or ``noncomputable section`` by ``end``).

    In a module's own file Lean closes them at the end of the file; pasted before another module
    or the caller's text, they would put everything after them inside the namespace, under its
    ``variable``s and ``open``s. Read one line at a time over ``lean_mask``, so a scope word in a
    comment or a string is not a command. ``namespace A.B`` opens two scopes and ``end B`` closes
    one of them, as Lean counts them; a ``variable`` or scoped notation declared inside stays
    local to the scope, as it was in its own file."""
    mask, _ = lean_mask(source)
    stack: list[tuple[str, str, int]] = []  # (kind, name component, the command that opened it)
    for number, line in enumerate(mask.splitlines()):
        found = SCOPE_RE.match(line)
        if found is None:
            continue
        kw, name = found.group("kw"), found.group("name")
        if kw == "end":
            for _ in range(len(name.split(".")) if name else 1):
                if stack:
                    stack.pop()
        elif kw == "mutual":
            stack.append(("mutual", "", number))
        elif kw == "namespace" and name:
            stack += [("namespace", part, number) for part in name.split(".")]
        elif kw == "section":
            stack += (
                [("section", part, number) for part in name.split(".")]
                if name
                else [("section", "", number)]
            )
    closers: list[str] = []
    while stack:
        _, _, opened = stack[-1]
        parts: list[str] = []
        while stack and stack[-1][2] == opened:
            parts.insert(0, stack.pop()[1])
        name = ".".join(p for p in parts if p)
        closers.append(f"end {name}\n" if name else "end\n")
    return "".join(closers)


@dataclass(frozen=True)
class Origin:
    """mcpfix WB1 (testers 2026-11-25, L4): where one line of the text sent to the checker came
    from. ``label`` names the text a position is reported in (``-`` for the caller's ``content``,
    ``statement`` for the node's or the sent statement); ``line`` is the line in that text, or
    ``None`` for text the network wrote (``what`` says which). An inlined module's line carries
    its ``module`` and ``module_line``, and ``line`` is then the import line in ``label`` that
    pulled it in (``None`` when none of the text's own imports did)."""

    label: str
    line: int | None
    module: str | None = None
    module_line: int | None = None
    what: str | None = None

    def at(self, k: int) -> Origin:
        """The origin of the ``k``-th line after this one (0 is this one) in the same text."""
        if self.module is not None and self.module_line is not None:
            return replace(self, module_line=self.module_line + k)
        if self.module is None and self.line is not None:
            return replace(self, line=self.line + k)
        return self


@dataclass(frozen=True)
class Composed:
    """A text sent to the checker and each of its lines' ``Origin``."""

    text: str
    origins: tuple[Origin, ...]

    def origin(self, line: int) -> Origin | None:
        return self.origins[line - 1] if 1 <= line <= len(self.origins) else None


class _Builder:
    """Concatenates pieces of text, recording each new line's origin: one ``Origin`` for every
    line of a piece, or ``Origin.at(k)``'s for its ``k``-th line when ``numbered``. A piece that
    continues an unterminated line keeps that line's origin."""

    def __init__(self) -> None:
        self.parts: list[str] = []
        self.origins: list[Origin] = []
        self.mid = False

    def add(self, piece: str, origin: Origin, *, numbered: bool = False) -> None:
        if not piece:
            return
        segments = piece.split("\n")
        for k, segment in enumerate(segments):
            if k == len(segments) - 1 and segment == "":
                break
            if not (k == 0 and self.mid):
                self.origins.append(origin.at(k) if numbered else origin)
        self.mid = not piece.endswith("\n")
        self.parts.append(piece)

    def extend(self, composed: Composed) -> None:
        for k, line in enumerate(composed.text.splitlines(keepends=True)):
            self.add(line, composed.origin(k + 1) or network("composed text"))

    def build(self) -> Composed:
        return Composed("".join(self.parts), tuple(self.origins))


def network(what: str) -> Origin:
    return Origin("network", None, what=what)


def plain(text: str, label: str = "-", first: int = 1) -> Composed:
    """``text`` as one label's own lines, ``first`` being the number of its first line."""
    count = len(text.splitlines())
    return Composed(text, tuple(Origin(label, first + k) for k in range(count)))


def _is_inlined_import(line: str, inlined: set[str]) -> bool:
    return line.startswith("import ") and (
        layout.module_origin(line.split()[1])[0] == "defs" or line.split()[1] in inlined
    )


def forward(
    content: str | Composed,
    defs: list[tuple[str, str]],
    *,
    label: str = "-",
    anchors: dict[str, int] | None = None,
) -> Composed:
    """The content with its ``import Defs.*`` lines removed and the definitions' sources placed
    after its remaining header, where a module's own declarations would begin, each followed by
    the ``end`` lines that close the scopes it left open (``scope_closers``); with each line's
    origin (mcpfix WB1). ``anchors`` are the import lines that pulled each module in, when the
    content's own import lines were already blanked (an exhibit); otherwise they are read off
    the import lines removed here, and a module no import of the content names is anchored to
    the first of them."""
    base = plain(content, label) if isinstance(content, str) else content
    if not defs:
        return base
    inlined = {module for module, _ in defs}
    lines = base.text.splitlines(keepends=True)
    kept: list[tuple[str, Origin]] = []
    removed: dict[str, int] = dict(anchors or {})
    for k, line in enumerate(lines):
        origin = base.origin(k + 1) or network("composed text")
        if _is_inlined_import(line, inlined):
            if origin.line is not None:
                removed.setdefault(line.split()[1], origin.line)
            continue
        kept.append((line, origin))
    first_anchor = min(removed.values(), default=None)
    last_import = max(
        (i for i, (line, _) in enumerate(kept) if line.startswith("import ")), default=-1
    )
    b = _Builder()
    for line, origin in kept[: last_import + 1]:
        b.add(line, origin)
    for module, src in defs:
        anchor = removed.get(module, first_anchor)
        b.add("\n", network("a blank line before an inlined module"))
        # A section of its own (inlined-scopes-leak, F13-T38): closing the scopes a module left
        # open (scope_closers) cannot reach a `variable` or `open` written outside every scope,
        # which its own file ends and one pasted text would carry over everything after it.
        b.add("section\n", network(f"the section {module} is inlined in"))
        b.add(f"-- inlined by the network from {module} (F13-R5)\n", Origin(label, anchor, module))
        b.add(src + "\n", Origin(label, anchor, module, 1), numbered=True)
        b.add(scope_closers(src), network(f"the end lines closing the scopes {module} left open"))
        b.add("end\n", network(f"the end of the section {module} is inlined in"))
    b.add("\n", network("a blank line after the inlined modules"))
    for line, origin in kept[last_import + 1 :]:
        b.add(line, origin)
    return b.build()


#: A Lean message's position as the checker prints it, ``<file>:<line>:<col>`` and an optional
#: ``-<line>:<col>`` end, before the ``: error:`` (``: info:``, ``: warning:``) that follows.
POSITION_RE = re.compile(
    r"^(?P<file>[^:\n]*):(?P<l1>[0-9]+):(?P<c1>[0-9]+)(?:-(?P<l2>[0-9]+):(?P<c2>[0-9]+))?(?=:)"
)
#: How a note names each label's text.
LABEL_TEXT = {"-": "your text", "statement": "the statement"}


def echo_shift(sent: str, echo: Any) -> int | None:
    """How many lines the checker's echo of ``sent`` has more than ``sent`` above the same body:
    AXLE puts ``import Mathlib`` and a blank line in place of the text's header (its imports,
    blank lines and ``--`` comments before the first command; probed 2026-11-25), and the rest
    is the text as sent. ``None`` when there is no echo, or its last line is not the sent
    text's, so the two cannot be lined up and nothing is mapped."""
    if not isinstance(echo, str):
        return None
    sent_lines, echo_lines = sent.splitlines(), echo.splitlines()
    while sent_lines and not sent_lines[-1].strip():
        sent_lines.pop()
    while echo_lines and not echo_lines[-1].strip():
        echo_lines.pop()
    if not sent_lines or not echo_lines or sent_lines[-1] != echo_lines[-1]:
        return None
    return len(echo_lines) - len(sent_lines)


def _with_note(text: str, note: str) -> str:
    body = text.rstrip("\n")
    return f"{body}\n[{note}]" + ("\n" if text.endswith("\n") else "")


def relocate(message: str, composed: Composed, shift: int) -> str:
    """mcpfix WB1 (testers 2026-11-25, L4): a Lean message with its position moved from the
    checker's echo (``shift`` lines below the text sent, ``echo_shift``) to the text it came
    from. A line of the caller's text, or of the statement, keeps its column and is labelled
    with that text (``-``, ``statement``); a line of an inlined module is reported at the import
    line that pulled it in, column 0, with a note naming the module and its own line; a line the
    network wrote is labelled ``network`` with a note saying what it is. Untrusted text: only
    the leading position is read, and a message with none is returned as it is."""
    found = POSITION_RE.match(message)
    if found is None:
        return message
    sent_line = int(found.group("l1")) - shift
    origin = composed.origin(sent_line)
    if origin is None:
        return message
    col, rest = found.group("c1"), message[found.end() :]
    if origin.module is None and origin.line is not None:
        end = ""
        if found.group("l2") is not None:
            last = composed.origin(int(found.group("l2")) - shift)
            if (
                last is not None
                and last.module is None
                and last.line is not None
                and last.label == origin.label
            ):
                end = f"-{last.line}:{found.group('c2')}"
        return f"{origin.label}:{origin.line}:{col}{end}{rest}"
    if origin.module is not None:
        where = (
            f"line {origin.module_line} of {origin.module} as inlined, column {col}"
            if origin.module_line is not None
            else f"the network's header line for {origin.module}"
        )
        if origin.line is not None:
            text = LABEL_TEXT.get(origin.label, origin.label)
            note = (
                f"position: {where}; inlined by the network for the import on line "
                f"{origin.line} of {text}"
            )
            return _with_note(f"{origin.label}:{origin.line}:0{rest}", note)
        note = f"position: {where}; inlined by the network"
        return _with_note(f"{origin.module}:{origin.module_line or 0}:{col}{rest}", note)
    note = f"position: in text the network added ({origin.what}), line {sent_line} of the text sent"
    return _with_note(f"network:{sent_line}:{col}{rest}", note)


#: The blocks of the checker's answer whose messages carry positions.
MESSAGE_BLOCKS = ("lean_messages", "tool_messages")


def remap_body(body: dict[str, Any], composed: Composed) -> dict[str, Any]:
    """The checker's body with every positioned message ``relocate``d to the caller's text: a
    copy, the body the log reads stays the checker's (R9). Unchanged when the echo cannot be
    lined up with the text sent (``echo_shift``)."""
    shift = echo_shift(composed.text, body.get("content"))
    if shift is None:
        return body
    out = dict(body)
    for key in MESSAGE_BLOCKS:
        block = body.get(key)
        if not isinstance(block, dict):
            continue
        out[key] = {
            kind: [relocate(m, composed, shift) if isinstance(m, str) else m for m in found]
            if isinstance(found, list)
            else found
            for kind, found in block.items()
        }
    return out


def forwarded_text(content: str, defs: list[tuple[str, str]]) -> str:
    """``forward``'s text: the content with the definitions inlined in place of its imports."""
    return forward(content, defs).text


# --- the lint ------------------------------------------------------------------------------------


#: F13-T25: the lint codes that name a refusal the gate makes of a proof — step 2's
#: proof-is-statement rule (its imports, a helper declaration, the header, the signature, an
#: empty body), step 5's axiom check (``sorry``, ``admit``, and the checker's own report of
#: either) and a module the gate could not build — so a verify verdict is false with any of
#: them, whatever the checker said. The other lints (a restated Context, a superseded node) say
#: something true without the gate refusing on it.
GATE_REFUSALS: frozenset[str] = frozenset(
    {
        "imports-differ",
        "helper-declarations",
        # F00-T11 / F13-T36: what a helper block may not hold, by the gate's own rule
        "helper-forbidden",
        "header-diverges",
        "signature-diverges",
        "proof-empty",
        "sorry-present",
        "admit-present",
        "sorry-reported",
        "import-unknown-node",
        # F08-T26: a use line step 2 refuses, by the gate's own code (``opn_gate.uses``)
        *usesmod.CODES,
    }
)
#: F13-T30 (testers 2026-10-01, A15): the findings that are the caller's own text resting on
#: ``sorryAx`` — read from the text, never from the checker's warning, which in check mode is as
#: often a Context's restated dependency. They make ``okay`` false in check mode too.
TEXT_SORRY: frozenset[str] = frozenset({"sorry-present", "admit-present"})
#: ``admit`` as a token in code, the way ``layout.mentions_sorry`` reads ``sorry``: Lean's
#: ``admit`` is the ``sorry`` tactic by another name (it elaborates to ``sorryAx``).
ADMIT_TOKEN_RE = re.compile(r"(?<![\w'.!?])admit(?![\w'.!?])")
#: Lean's warning on a declaration whose term rests on ``sorryAx`` — what ``admit``, ``sorry``
#: and a search tactic that found nothing (``apply?`` admits the goal) leave behind.
SORRY_REPORTED_RE = re.compile(r"declaration uses `?sorry`?")


def lint(
    content: str,
    statement: layout.Statement | None,
    node_id: str | None = None,
    *,
    unknown_nodes: Sequence[str] = (),
    reading: UseReading | None = None,
) -> list[dict[str, Any]]:
    """R4: where the gate would refuse what the checker accepts. Findings; in verify mode the
    ones in ``GATE_REFUSALS`` decide ``okay`` (F13-T25). ``unknown_nodes`` are the content's
    node imports the graph cannot satisfy (``unknown_node_imports``).

    F08-T26: ``reading`` is what ``read_uses`` made of the content's use lines. Where the
    target's pinned gate reads them, the header is compared as step 2 compares it, with the use
    lines taken out by the gate's own reading, and the first use step 2 would refuse is reported
    by its code. Without it, a use line is ``imports-differ``, as before."""
    warnings: list[dict[str, Any]] = []
    if reading is not None and reading.problem is not None:
        warnings.append(usesmod.finding(reading.problem))
    if statement is not None:
        compared = reading.rest if reading is not None and reading.understood else content
        expected, got = layout.imports_of(statement.text), layout.imports_of(compared)
        # F00-T10: the one header the gate takes besides the statement's own — its imports with
        # the node's own Context placed where ``layout.with_own_context`` puts it.
        allowed = (
            layout.imports_of(layout.with_own_context(statement.text, node_id))
            if node_id is not None
            else expected
        )
        if got not in (expected, allowed):
            warnings.append(
                {
                    "code": "imports-differ",
                    "message": "the gate requires the statement's imports exactly (F00-R19); "
                    "the checker substitutes its own header and would not notice",
                    "expected": expected,
                    "got": got,
                }
            )
        written = _written_name(statement.text)
        extra = [
            f"{m.group('kind')} {m.group('name')}".strip()
            for m in DECLARATION_RE.finditer(layout.strip_comments(content))
            if not (m.group("kind") in ("theorem", "lemma") and m.group("name") == written)
            # F13-T36: a private helper is the gate's to judge (F00-T11), by its own rule below
            and "private" not in m.group(0).split()
        ]
        if extra:
            warnings.append(
                {
                    "code": "helper-declarations",
                    "message": "a proof is the statement with its sorry replaced (F00-R19); "
                    "move helpers inside the proof as `have`, or submit a skeleton",
                    "declarations": extra,
                }
            )
        # F13-T25: the gate's own step-2 rule, not a re-reading of it: a header the checker
        # would substitute away (set_option … in, an extra open) or a binder renamed in the
        # signature both diverge from the statement and are refused as proof-not-statement.
        divergence = proof_divergence(
            paths.check_proof_is_statement(statement, content, node_id=node_id),
            statement,
            content,
            named={w["code"] for w in warnings},
            written=written,
        )
        if divergence is not None:
            warnings.append(divergence)
    if layout.mentions_sorry(content):
        warnings.append(
            {
                "code": "sorry-present",
                "message": "the text still uses sorry; a proof with sorry fails the axiom step, "
                "and a skeleton is submitted as a partial",
            }
        )
        # mcpfix WB1 (testers 2026-11-25, t257b item 1): a text with sorry is a skeleton, and a
        # partial names its approach, licence and each hole's label and claim (D-12 v3.44). The
        # precheck refuses one that does not; say so here, by the same rule and the same words.
        # Only a text with a `have … := sorry` hole is a skeleton; a bare sorry proof is not.
        missing = labels.problems(content) if labels.declarations(content).holes else []
        if missing:
            warnings.append(
                {
                    "code": "partial-unlabelled",
                    "message": "submitted as a partial, this text would be refused: a partial "
                    "names its approach, a licence and each hole's label and claim in its "
                    "comments (D-12 v3.44; the guide's Skeletonization section): "
                    + "; ".join(p.message for p in missing),
                    "missing": [p.as_dict() for p in missing],
                }
            )
    if ADMIT_TOKEN_RE.search(layout.strip_comments(content)):
        warnings.append(
            {
                "code": "admit-present",
                "message": "the text uses admit, which is sorry by another name (Lean elaborates "
                "it to sorryAx); a proof with it fails the axiom step (D-4 step 5)",
            }
        )
    if unknown_nodes:
        warnings.append(
            {
                "code": "import-unknown-node",
                "message": "the text imports a node the graph does not have; the checker "
                "substitutes its own header and would not notice, and the gate cannot build "
                "the module (F00's import rule: a node imports only its own Context)",
                "modules": list(unknown_nodes),
            }
        )
    return warnings


def proof_divergence(  # noqa: PLR0911 — one return per kind of divergence
    diagnostic: Any,
    statement: layout.Statement,
    content: str,
    *,
    named: set[str],
    written: str | None,
) -> dict[str, Any] | None:
    """The gate's ``proof-not-statement`` diagnostic as a lint finding (F13-T25): ``proof-empty``
    as it is; a divergence inside the theorem's own signature as ``signature-diverges``; any
    other as ``header-diverges`` — unless an earlier finding (``imports-differ``,
    ``helper-declarations``) already names the very line, in which case nothing is repeated."""
    if diagnostic is None:
        return None
    details = dict(diagnostic.details)
    if diagnostic.code == "proof-empty":
        return {"code": "proof-empty", "message": f"{diagnostic.message} (F00-R19)"}
    if diagnostic.code == "helper-forbidden":
        # F13-T36: a public declaration is already named as helper-declarations
        if "helper-declarations" in named and details.get("token") in (
            "theorem",
            "lemma",
            "def",
            "abbrev",
        ):
            return None
        return {
            "code": "helper-forbidden",
            "message": f"{diagnostic.message} (F00-T11); the gate refuses this at step 2",
            "line": int(details.get("line") or 0),
            "token": str(details.get("token") or ""),
            "got": str(details.get("got") or ""),
        }
    line = int(details.get("line") or 0)
    expected, got = str(details.get("expected") or ""), str(details.get("got") or "")
    if "imports-differ" in named and (expected.startswith("import ") or got.startswith("import ")):
        return None
    got_decl = DECLARATION_RE.match(got)
    if "helper-declarations" in named and got_decl and got_decl.group("name") != written:
        return None
    decl = _declaration_line(statement.prefix)
    inside = decl is not None and line >= decl and _declaration_line(content) == decl
    return {
        "code": "signature-diverges" if inside and "got" in details else "header-diverges",
        "message": f"{diagnostic.message}: the gate takes a proof as the statement with its "
        "sorry replaced (F00-R19) and refuses this at step 2",
        "line": line,
        "expected": expected,
        "got": got,
    }


def _declaration_line(text: str) -> int | None:
    """The line the first top-level declaration starts on, comments blanked. Counted in the
    blanked text: blanking shortens it, and its newlines are the source's (``strip_comments``)."""
    stripped = layout.strip_comments(text)
    m = DECLARATION_RE.search(stripped)
    return stripped.count("\n", 0, m.start()) + 1 if m else None


def unknown_node_imports(ctx: Context, content: str, node_id: str | None) -> list[str]:
    """F13-T25: the content's ``import Nodes.…`` modules naming a node the graph does not have
    (the node named itself excepted: it may be a green proposal, F06-T10). Read from the
    products only when the content names another node at all."""
    foreign: list[tuple[str, str]] = []
    for module in layout.imports_of(content):
        kind, imported = layout.module_origin(module)
        if kind == "node" and imported is not None and imported != node_id:
            foreign.append((module, imported))
    if not foreign:
        return []
    known = {
        str(node.get("node_id")) for nodes in precheck.graph_doc(ctx).values() for node in nodes
    }
    return [module for module, imported in foreign if imported not in known]


def lean_warnings(body: dict[str, Any]) -> list[str]:
    """Lean's warnings as the checker gave them (untrusted text, read for one pattern)."""
    block = body.get("lean_messages")
    found = block.get("warnings") if isinstance(block, dict) else None
    return [str(w) for w in found] if isinstance(found, list) else []


def sorry_reported(body: dict[str, Any]) -> dict[str, Any] | None:
    """F13-T25: the checker's own word that the declaration rests on ``sorryAx`` — what text
    cannot see of a search tactic that found nothing — as a finding, or ``None``."""
    if not any(SORRY_REPORTED_RE.search(w) for w in lean_warnings(body)):
        return None
    return {
        "code": "sorry-reported",
        "message": "the checker reports that the declaration uses sorry (an admit, a sorry, or "
        "a search tactic such as apply? that found nothing and admitted the goal); the gate's "
        "axiom step refuses sorryAx (D-4 step 5)",
    }


def gate_verdict(mode: str, checker: bool | None, warnings: list[dict[str, Any]]) -> bool | None:
    """F13-T25: ``okay`` as the caller reads it — would the gate accept this? In verify mode a
    finding the gate refuses on makes it false whatever the checker said; an import of a node
    the graph lacks makes it false in every mode, because the checker never saw the import. The
    checker's own ``okay`` stays verbatim in ``result`` and in the call log."""
    found = {str(w.get("code")) for w in warnings}
    if "import-unknown-node" in found:
        return False
    if mode == "verify" and found & GATE_REFUSALS:
        return False
    if mode == "check" and found & TEXT_SORRY:  # F13-T30, A15
        return False
    return checker


def context_failure_only(body: dict[str, Any], own: str | None) -> bool:
    """F13-T30 (testers 2026-10-01, A6): whether a verify ``okay: false`` is the restated
    Context's and not the proof's — Lean reported no error, and every declaration the checker
    names as failed is one other than the proof's own theorem (``own``, the statement's written
    name; matched with or without a namespace). Asked only where ``context-restated`` fired: a
    Context restates each dependency with a ``sorry`` body, which a verifier refuses whether or
    not the proof uses it, while the gate builds against the real proofs."""
    if body.get("okay") is not False or own is None:
        return False
    failed = body.get("failed_declarations")
    block = body.get("lean_messages")
    errors = block.get("errors") if isinstance(block, dict) else None
    if not isinstance(failed, list) or not failed or errors:
        return False

    def is_own(name: str) -> bool:
        return name == own or name.endswith("." + own) or own.endswith("." + name)

    return not any(is_own(str(name)) for name in failed)


def verify_findings(
    mode: str,
    body: dict[str, Any],
    statement: layout.Statement | None,
    warnings: list[dict[str, Any]],
) -> bool:
    """Verify mode's findings from the checker's answer, added to ``warnings``: its own word on
    ``sorryAx`` (``sorry-reported``, F13-T25) — unless the failure is the restated Context's
    alone (F13-T30, A6), which is returned as true, so the caller reads the verdict as true."""
    if mode != "verify":
        return False
    restated_only = any(w["code"] == "context-restated" for w in warnings) and (
        context_failure_only(body, _written_name(statement.text) if statement else None)
    )
    if not restated_only:
        reported = sorry_reported(body)
        if reported is not None:
            warnings.append(reported)
    return restated_only


def _written_name(statement_text: str) -> str | None:
    for m in DECLARATION_RE.finditer(layout.strip_comments(statement_text)):
        if m.group("kind") in ("theorem", "lemma"):
            return m.group("name")
    return None


#: Mathlib's style linter for a ``__`` in a declaration's name (F13-T18), and the name it quotes.
NAME_CHECK = "linter.style.nameCheck"
NAME_CHECK_RE = re.compile(r"The declaration '(?P<name>[^']+)' contains '__'")


def flagged_names(body: dict[str, Any]) -> set[str]:
    """The declarations Mathlib's naming linter flags in the checker's answer."""
    return {
        m.group("name")
        for w in lean_warnings(body)
        if NAME_CHECK in w and (m := NAME_CHECK_RE.search(w)) is not None
    }


def inlined_hole_names(
    ctx: Context, target_id: str | None, defs: Sequence[tuple[str, str]], flagged: set[str]
) -> frozenset[str]:
    """F13-T32: the flagged names that are gate-generated holes the service inlined. A name
    qualifies when a node module the service inlined declares it (the node's Context, a used
    node's statement; never the caller's own text) and it is a hole of the target's graph with
    ``-`` made ``_``, as ``postmerge.child_statement`` writes it (a D-8 revision of a hole keeps
    the superseded hole's name, and that hole stays on the graph). The graph is read only when an
    inlined declaration is flagged; a graph that cannot be read drops nothing (C7)."""
    from opn_api.app import ApiError  # noqa: PLC0415 — app imports the routes that import this
    from opn_gate import graph as graphmod  # noqa: PLC0415 — as in preflight_relation

    declared = {
        m.group("name")
        for module, source in defs
        if module == PROPOSED_CONTEXT or layout.module_origin(module)[0] == "node"
        for m in DECLARATION_RE.finditer(layout.strip_comments(source))
    }
    candidates = flagged & declared
    if target_id is None or not candidates:
        return frozenset()
    try:
        doc = json.loads(frontier.committed(ctx, f"targets/{target_id}/graph.json"))
    except (ApiError, ValueError):
        return frozenset()
    holes = {
        str(node.get("node_id", "")).replace("-", "_")
        for node in doc.get("nodes", [])
        if isinstance(node, dict) and node.get("origin") in graphmod.HOLE_ORIGINS
    }
    return frozenset(candidates & holes)


def without_generated_name_warning(
    body: dict[str, Any],
    statement: layout.Statement | None,
    node_id: str | None,
    inlined: frozenset[str] = frozenset(),
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    """F13-T18 (D6): the checker's body with Mathlib's naming-linter warning dropped when, and
    only when, the name it flags is the node's own gate-generated declaration: its id with ``-``
    made ``_``, declared by its statement, as ``postmerge.child_statement`` writes every hole. A
    contributor cannot rename that theorem, so the warning was noise on every check of a hole.
    F13-T32: and when it is one of ``inlined``, the gate-generated hole names the service
    inlined (``inlined_hole_names``), which the contributor cannot rename either. Every other
    warning passes through verbatim. A copy: the body the log reads is the checker's (R9)."""
    generated = set(inlined)
    if node_id is not None and statement is not None:
        own = node_id.replace("-", "_")
        if statement.decl_name == own:
            generated.add(own)
    if not generated:
        return body, []
    messages = body.get("lean_messages")
    warnings = messages.get("warnings") if isinstance(messages, dict) else None
    if not isinstance(warnings, list):
        return body, []
    kept: list[Any] = []
    dropped: list[dict[str, str]] = []
    for w in warnings:
        m = NAME_CHECK_RE.search(w) if isinstance(w, str) and NAME_CHECK in w else None
        if m is not None and m.group("name") in generated:
            dropped.append({"linter": NAME_CHECK, "declaration": m.group("name")})
        else:
            kept.append(w)
    if not dropped:
        return body, []
    assert isinstance(messages, dict)
    return {**body, "lean_messages": {**messages, "warnings": kept}}, dropped


def superseded_warning(ctx: Context, node_id: str | None) -> list[dict[str, Any]]:
    """T15: a check against a node that has been replaced says so and names the replacement, as
    a claim on it does (F05-T11). A warning, not a refusal: checking a superseded statement is
    how a defect in it is shown. A graph that cannot say is no reason to fail a check (C7)."""
    from opn_api.app import ApiError  # noqa: PLC0415 — app imports the routes that import this

    if node_id is None:
        return []
    try:
        facts = precheck.node_facts(ctx, node_id)
        if facts.get("status") != "superseded":
            return []
        replacement = precheck.standing(ctx, node_id, facts)["replacement"]
    except ApiError:
        return []
    successor = f" by {replacement}; work continues there" if replacement else ""
    return [
        {
            "code": "node-superseded",
            "message": f"{node_id} has been superseded{successor} (D-8). Nothing can be "
            "submitted against it; its statement is kept for its history",
            "replacement": replacement,
        }
    ]


def shelved_warning(ctx: Context, node_id: str | None) -> list[dict[str, Any]]:
    """F31-R5 (D-14 v3.47): a check against a shelved statement says so, with the cause, as a
    claim on it is refused. A warning, not a refusal, as for a superseded node: checking a
    statement is how a defect in it is shown. A graph that cannot say is no reason to fail (C7)."""
    from opn_api.app import ApiError  # noqa: PLC0415 — app imports the routes that import this

    if node_id is None:
        return []
    try:
        shelved = precheck.node_facts(ctx, node_id).get("shelved")
    except ApiError:
        return []
    if not shelved:
        return []
    return [
        {
            "code": "node-shelved",
            "message": f"{node_id} is shelved by {shelved.get('by')} on {shelved.get('date')}: "
            f"{shelved.get('cause')} (D-14 v3.47). A precheck, a submission, a claim or a "
            "witness against it is refused node-shelved until a later record lifts it",
            "shelved": dict(shelved),
        }
    ]


# --- the witness preview (F13-T14) ---------------------------------------------------------------


def proved_binders_of(meta_text: str | bytes | None) -> tuple[int, ...]:
    """F07-T44 (D-29 v3.22): a hole's record of the binders its assembly proved, read from its
    ``META.yaml`` the way step 7 reads it (``proved_indices``): anything that is not a list of
    indices, or no ``META.yaml`` at all, is no record, and the expected type is the full one."""
    import yaml  # noqa: PLC0415 — only the witness paths read a META.yaml

    from opn_gate.steps.artifact import proved_indices  # noqa: PLC0415

    if not meta_text:
        return ()
    try:
        doc = yaml.safe_load(meta_text)
    except yaml.YAMLError:
        return ()
    return proved_indices(doc.get("proved_binders")) if isinstance(doc, dict) else ()


def witness_program(decl_name: str, has_witness: bool, proved: Sequence[int] = ()) -> str:
    """The gate's ``WitnessType.lean`` and the few lines that ask it one question: the type step
    7 will hold a witness of ``decl_name`` to, the given witness's type, and whether they are the
    same. Printed under the options the hole writer prints under (F07-R19, T30), so the text can
    be pasted back as a witness's type. F13-T23: and the witness's axioms, which step 7 holds to
    the target's allowlist (``witness-sorry``, ``witness-axiom``).

    ``proved`` is a hole's record of the binders its assembly proved (F07-T44, D-29 v3.22): the
    type asked for is then the narrowed one, and a witness of the full type matches too, exactly
    as ``opn-witness-type --proved`` decides at step 7."""
    try:
        source = WITNESS_SOURCE.read_text(encoding="utf-8")
    except OSError as exc:
        msg = f"the witness metaprogram is not in this package: {WITNESS_SOURCE.name}"
        raise api_error(503, "witness-program-unreadable", msg) from exc
    body = IMPORT_LINE_RE.sub("", source).strip("\n")
    marked = ", ".join(str(int(i)) for i in proved)
    expected = (
        f"  let expected ← OpnGate.expectedWitnessTypeNarrowed s.type #[{marked}]\n"
        "  let full ← OpnGate.expectedWitnessType s.type\n"
        if proved
        else "  let expected ← OpnGate.expectedWitnessType s.type\n"
    )
    either = (
        "  let same ← pure same <||> withReducible (isDefEq full w.type) <||> isDefEq full w.type\n"
        if proved
        else ""
    )
    given = (
        "  let w ← getConstInfo `witness\n"
        "  let same ← withReducible (isDefEq expected w.type) <||> isDefEq expected w.type\n"
        f"{either}"
        "  let given := Json.str (← pp w.type)\n"
        "  let verdict := Json.bool same\n"
        # F13-T23: step 7's axiom set, as `opn-witness-type` reads it (`witness_axioms`).
        "  let axioms := toJson ((← collectAxioms `witness).map toString)\n"
        if has_witness
        else "  let given := Json.null\n  let verdict := Json.null\n  let axioms := Json.null\n"
    )
    return (
        "\n-- the network's witness preview (F13-T14): gate/lean/OpnGate/WitnessType.lean\n"
        f"{body}\n\n"
        "open Lean Meta in\n"
        "run_meta do\n"
        f"  let s ← getConstInfo `{decl_name}\n"
        f"{expected}"
        "  let pp (e : Expr) : MetaM String :=\n"
        "    withOptions (fun o => ((o.setBool `pp.coercions.types true).setBool\n"
        "        `pp.numericTypes true).setBool `pp.funBinderTypes true) do\n"
        "      return toString (← ppExpr e)\n"
        f"{given}"
        "  let wanted ← pp expected\n"
        '  let answer := Json.mkObj [("expected", Json.str wanted), ("given", given), '
        '("matches", verdict), ("axioms", axioms)]\n'
        f'  logInfo m!"{WITNESS_TAG} {{Json.compress answer}}"\n'
    )


def witness_text(formal: str, content: str, decl_name: str, proved: Sequence[int] = ()) -> str:
    """What the checker is sent in witness mode: the node's statement under its own header (the
    definitions already inlined), ``import Lean`` for the metaprogram, the witness without its
    import lines, then the program; ``proved`` is the hole's record, if it has one (F07-T44)."""
    return witness_composed(plain(formal, "statement"), content, decl_name, proved).text


def _with_import_lean(formal: Composed, what: str) -> _Builder:
    """``formal`` with ``import Lean`` placed after its imports when it has none, as the
    statement modes send it; the builder, so the mode's own text can follow."""
    lines = formal.text.splitlines(keepends=True)
    imports = [i for i, line in enumerate(lines) if line.startswith("import ")]
    at = imports[-1] + 1 if imports else 0
    need_lean = "Lean" not in layout.imports_of(formal.text)
    b = _Builder()

    def head() -> None:
        if need_lean:
            b.add("import Lean\n", network(f"import Lean for {what}"))
        b.add(STATEMENT_SCOPE, network(f"a scope for the statement's opens, closed before {what}"))

    for k, line in enumerate(lines):
        if k == at:
            head()
        b.add(line, formal.origin(k + 1) or network("composed text"))
    if at == len(lines):
        head()
    return b


#: F13-T39: the statement (and a witness after it) sit in a section of their own, closed before
#: the network's program, so the statement's `open` lines do not reach the gate's source: pasted
#: after `open Matrix`, WitnessType.lean's ``` ``Exists ``` was ambiguous with `Matrix.Exists`. The
#: program stays the gate's file byte for byte (F13-T23); only the statement's scope ends.
STATEMENT_SCOPE = "section\n"


def statement_scope_end(text: str) -> str:
    """The lines that close the statement's scope: whatever scopes ``text`` left open (WB1's
    closers), then the section ``STATEMENT_SCOPE`` opened."""
    return f"\n{scope_closers(text)}end\n"


def witness_composed(
    formal: Composed, content: str, decl_name: str, proved: Sequence[int] = ()
) -> Composed:
    """``witness_text`` with each line's origin (mcpfix WB1): the witness's lines are the
    caller's own, numbered as in ``content``."""
    b = _with_import_lean(formal, "the witness preview")
    stripped = IMPORT_LINE_RE.sub("", content)
    witness = stripped.strip()
    if witness:
        lead = stripped[: len(stripped) - len(stripped.lstrip())]
        b.add("\n", network("a blank line before the witness"))
        b.add(witness + "\n", Origin("-", lead.count("\n") + 1), numbered=True)
    b.add(
        statement_scope_end(IMPORT_LINE_RE.sub("", formal.text) + "\n" + witness),
        network("the end of the statement's scope (F13-T39)"),
    )
    b.add(
        witness_program(decl_name, bool(witness), proved),
        network("the network's witness preview program (WitnessType.lean)"),
    )
    return b.build()


def axiom_names(raw: Any) -> list[str] | None:
    """F13-T23: an axiom list the program printed, or ``None`` when it printed none (an older
    answer, or no witness): only a list of strings is read."""
    if not isinstance(raw, list) or not all(isinstance(a, str) for a in raw):
        return None
    return sorted(raw)


def tagged_line(body: dict[str, Any], tag: str) -> dict[str, Any] | None:
    """The first info message carrying ``tag`` and a JSON object after it, parsed; ``None`` when
    there is none. Untrusted text: the caller reads only the keys it knows, each to its type."""
    messages = body.get("lean_messages")
    infos = messages.get("infos") if isinstance(messages, dict) else None
    for info in infos if isinstance(infos, list) else ():
        _, found, rest = str(info).partition(tag + " ")
        if not found:
            continue
        try:
            doc = json.loads(rest.strip())
        except ValueError:
            continue
        if isinstance(doc, dict):
            return doc
    return None


def witness_axioms(body: dict[str, Any]) -> list[str] | None:
    """F13-T23: the witness's axioms as the program printed them, or ``None`` when it printed
    none (no witness, or an answer from before the program asked)."""
    doc = tagged_line(body, WITNESS_TAG)
    return axiom_names(doc.get("axioms")) if doc is not None else None


def witness_verdict(body: dict[str, Any]) -> dict[str, Any] | None:
    """The program's one line, read back out of the checker's info messages; ``None`` when it
    never ran (the witness or the statement did not elaborate). The checker's text is untrusted
    data: only the three keys are read, each held to its type."""
    messages = body.get("lean_messages")
    infos = messages.get("infos") if isinstance(messages, dict) else None
    for info in infos if isinstance(infos, list) else ():
        _, tag, rest = str(info).partition(WITNESS_TAG + " ")
        if not tag:
            continue
        try:
            doc = json.loads(rest.strip())
        except ValueError:
            continue
        if isinstance(doc, dict) and isinstance(doc.get("expected"), str):
            given, same = doc.get("given"), doc.get("matches")
            return {
                "expected": doc["expected"],
                "given": given if isinstance(given, str) else None,
                "matches": same if isinstance(same, bool) else None,
            }
    return None


# --- the hazard checkers (F13-T20) ---------------------------------------------------------------


def _lean_source(module: str) -> str:
    return (LEAN_DIR / (module.replace(".", "/") + ".lean")).read_text(encoding="utf-8")


def hazard_sources() -> tuple[list[tuple[str, str]], str]:
    """Step 6's checker files as ``opn-hazards`` is built from them, dependencies first, each
    without its import lines (they import only ``Lean``, F02), and ``HazardsMain.lean``'s
    registry of checkers, as its text. Walked from ``HazardsMain.lean``'s own imports, so a
    checker added to the gate is inlined here without an edit."""
    try:
        main = HAZARDS_MAIN.read_text(encoding="utf-8")
        ordered: list[tuple[str, str]] = []
        seen: set[str] = set()

        def visit(module: str) -> None:
            if module in seen:
                return
            seen.add(module)
            source = _lean_source(module)
            for dep in layout.imports_of(source):
                if dep == HAZARDS_PREFIX or dep.startswith(HAZARDS_PREFIX + "."):
                    visit(dep)
            ordered.append((module, IMPORT_LINE_RE.sub("", source).strip("\n")))

        for module in layout.imports_of(main):
            if module == HAZARDS_PREFIX or module.startswith(HAZARDS_PREFIX + "."):
                visit(module)
    except OSError as exc:
        msg = f"the hazard checkers are not in this package: {exc.filename}"
        raise api_error(503, "hazards-program-unreadable", msg) from exc
    registry = REGISTRY_RE.search(main)
    if registry is None or not ordered:
        msg = f"{HAZARDS_MAIN.name} names no registry of checkers"
        raise api_error(503, "hazards-program-unreadable", msg)
    return ordered, registry.group("list")


def lean_string(text: str) -> str:
    """``text`` as one Lean string literal."""
    escaped = (
        text.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\r", "\\r")
        .replace("\n", "\\n")
        .replace("\t", "\\t")
    )
    return f'"{escaped}"'


#: The namespace the probe's copy of the statement is elaborated under, so nothing it declares
#: collides with the declarations the file already elaborated (F02-T9).
PROBE_NAMESPACE = "OpnAutoImplicitProbe"


#: F13-T26: the probe's commands elaborated on the current environment under the options a
#: file-level checker asks for, answered as their log. This is Lean's own frontend loop
#: (``Lean.Elab.Frontend.processCommand``) written out over ``Lean.Parser.parseCommand`` and
#: ``Lean.Elab.Command.elabCommandTopLevel``, because the hosted checker's environment is
#: ``import Mathlib`` and that does not reach ``Lean.Elab.Frontend`` or ``Lean.Language.Lean``
#: (``gate/hosted-checker-modules/``): ``Lean.Elab.IO.processCommands`` is an unknown identifier
#: there. A command's messages arrive in its state and, for a declaration elaborated
#: asynchronously (a theorem's header and body), in the snapshot tasks it logged; both are read,
#: as ``IO.processCommands`` reads the whole snapshot tree, or ``auto-implicit`` finds nothing.
REELABORATE = """\
/-- The probe's commands elaborated on `env` under `opts`, answered as their log (F13-T26). -/
partial def networkReelaborate (env : Lean.Environment) (opts : Lean.Options) :
    IO Lean.MessageLog := do
  let inputCtx := Lean.Parser.mkInputContext networkProbe "<OpnAutoImplicitProbe>"
  let (_, first, msgs) ← Lean.Parser.parseHeader inputCtx
  let rec loop (pstate : Lean.Parser.ModuleParserState) (st : Lean.Elab.Command.State)
      (log : Lean.MessageLog) : IO Lean.MessageLog := do
    let scope := st.scopes.head!
    let pmctx : Lean.Parser.ParserModuleContext := {
      env := st.env, options := scope.opts, currNamespace := scope.currNamespace,
      openDecls := scope.openDecls }
    let (cmd, next, parsed) := Lean.Parser.parseCommand inputCtx pmctx pstate {}
    let cmdCtx : Lean.Elab.Command.Context := {
      cmdPos := pstate.pos, fileName := inputCtx.fileName, fileMap := inputCtx.fileMap,
      snap? := none, cancelTk? := none }
    let ran ← EIO.toIO' <|
      ((Lean.Elab.Command.elabCommandTopLevel cmd #[]).run cmdCtx).run
        { st with messages := parsed, snapshotTasks := #[] }
    match ran with
    | .error e =>
      throw <| IO.userError s!"the probe failed outside its log: {← e.toMessageData.toString}"
    | .ok (_, st') =>
      let mut log := log ++ st'.messages
      for task in st'.snapshotTasks do
        log := task.get.foldM (m := Id) (fun acc snap => acc ++ snap.diagnostics.msgLog) log
      if Lean.Parser.isTerminalCommand cmd then pure log else loop next st' log
  loop first (Lean.Elab.Command.mkState env {} opts) msgs
"""


def hazards_program(decl_name: str, checkers: list[str], probe: str) -> str:
    """The gate's checkers and the few lines that ask them one question: the findings of exactly
    ``checkers``, in that order, over ``decl_name``'s type, printed as ``opn-hazards`` prints
    them. Each file sits in a ``section`` so its ``open`` lines end with it, and the question
    runs under the context ``opn-hazards`` gives it (no open namespaces, no options), because a
    finding's location is pretty-printed and is what an acknowledgment must match (F02-Q4).

    ``probe`` is the statement's own text without its header: the ``Statement`` the file-level
    checkers read (F02-T9, ``auto-implicit``) re-elaborates it on the current environment, under
    ``PROBE_NAMESPACE``, with whatever options the checker asks for, and reads the log — what
    ``opn-hazards`` does with the file on the once-imported environment."""
    sources, registry = hazard_sources()
    probe_text = f"namespace {PROBE_NAMESPACE}\n{probe.strip(chr(10))}\nend {PROBE_NAMESPACE}\n"
    block = "".join(
        f"\nsection\n-- inlined by the network from {module} (F13-T20)\n{src}\n"
        f"{scope_closers(src)}end\n"  # F13-T38: an inner scope left open would swallow this end
        for module, src in sources
    )
    ids = "[" + ", ".join(json.dumps(c) for c in checkers) + "]"
    return (
        "\n-- the network's hazard pre-screen (F13-T20): gate/lean/OpnGate/Hazards*.lean\n"
        f"{block}\n"
        "namespace OpnGate.Hazards\n"
        "-- HazardsMain.lean's registry, inlined by the network\n"
        f"def networkRegistry : Array Checker :=\n  {registry}\n"
        "-- the statement's own text, re-elaborated by the file-level checkers (F02-T9)\n"
        f"def networkProbe : String := {lean_string(probe_text)}\n"
        f"{REELABORATE}"
        "end OpnGate.Hazards\n\n"
        "run_meta do\n"
        f"  let s ← Lean.getConstInfo `{decl_name}\n"
        f"  let ids : List String := {ids}\n"
        "  let selected := ids.toArray.filterMap fun id =>\n"
        "    OpnGate.Hazards.networkRegistry.find? (·.id == id)\n"
        "  let env ← Lean.getEnv\n"
        "  let stmt : OpnGate.Hazards.Statement := {\n"
        "    path := ⟨(← readThe Lean.Core.Context).fileName⟩, module := env.mainModule,\n"
        f"    decl := `{decl_name}, env,\n"
        "    reelaborate := fun opts => OpnGate.Hazards.networkReelaborate env opts }\n"
        "  let mut extra : Array OpnGate.Hazards.Finding := #[]\n"
        "  for c in selected do\n"
        "    if let some check := c.source then\n"
        "      extra := extra ++ (← check stmt)\n"
        "  let (findings, capped) ← withTheReader Lean.Core.Context\n"
        "      (fun c => { c with openDecls := [], currNamespace := Lean.Name.anonymous,\n"
        "                         options := Lean.Options.empty })\n"
        "      (OpnGate.Hazards.run selected s.type extra)\n"
        "  let answer := Lean.Json.mkObj [\n"
        '    ("checkers", Lean.toJson (selected.map (·.id))),\n'
        '    ("findings", Lean.toJson findings), ("capped", Lean.Json.bool capped)]\n'
        f'  Lean.logInfo (Lean.MessageData.ofFormat (Std.Format.text ("{HAZARDS_TAG} " ++ '
        "answer.compress)))\n"
    )


def hazards_text(
    formal: str, decl_name: str, checkers: list[str], *, statement: str | None = None
) -> str:
    """What the checker is sent in hazards mode: the statement under its own header (the
    definitions already inlined), ``import Lean`` for the checkers, then the program.

    F13-T26: the hosted checker does not honour that ``import Lean``. It replaces the header with
    its own, ``import Mathlib``, so what the program may name is what ``import Mathlib`` reaches
    at the pin (``gate/hosted-checker-modules/<environment>.txt``, measured), which is less than
    ``Lean``. The line stays for a reader who elaborates the text locally, and the lean tier
    elaborates it under the measured list instead.

    ``statement`` is the statement's own text when ``formal`` has definitions inlined into it:
    the file-level checkers re-elaborate that, never the definitions' copies, which the gate's
    own second elaboration never sees either (they are imports there). Without it the probe is
    ``formal`` less its header, right when nothing was inlined."""
    lines = formal.splitlines(keepends=True)
    imports = [i for i, line in enumerate(lines) if line.startswith("import ")]
    at = imports[-1] + 1 if imports else 0
    header = "" if "Lean" in layout.imports_of(formal) else "import Lean\n"
    probe = IMPORT_LINE_RE.sub("", formal if statement is None else statement)
    program = hazards_program(decl_name, checkers, probe)
    rest = "".join(lines[at:])
    close = statement_scope_end(IMPORT_LINE_RE.sub("", formal))
    return "".join(lines[:at]) + header + STATEMENT_SCOPE + rest + close + program


def hazards_composed(
    formal: Composed, decl_name: str, checkers: list[str], *, statement: str | None = None
) -> Composed:
    """``hazards_text`` with each line's origin (mcpfix WB1)."""
    b = _with_import_lean(formal, "the hazard checkers")
    probe = IMPORT_LINE_RE.sub("", formal.text if statement is None else statement)
    b.add(
        statement_scope_end(IMPORT_LINE_RE.sub("", formal.text)),
        network("the end of the statement's scope (F13-T39)"),
    )
    b.add(
        hazards_program(decl_name, checkers, probe),
        network("the network's hazard pre-screen (Hazards*.lean)"),
    )
    return b.build()


def hazards_verdict(body: dict[str, Any]) -> dict[str, Any] | None:
    """The program's one line, read back out of the checker's info messages, in the shape
    ``opn-hazards`` prints (``checkers``, ``findings`` of ``{checker, location, message}``,
    ``capped``); ``None`` when it never ran (the statement did not elaborate). Untrusted text:
    only those keys are read, each held to its type."""
    messages = body.get("lean_messages")
    infos = messages.get("infos") if isinstance(messages, dict) else None
    for info in infos if isinstance(infos, list) else ():
        _, tag, rest = str(info).partition(HAZARDS_TAG + " ")
        if not tag:
            continue
        try:
            doc = json.loads(rest.strip())
        except ValueError:
            continue
        if not isinstance(doc, dict):
            continue
        raw, ids = doc.get("findings"), doc.get("checkers")
        if not isinstance(raw, list) or not isinstance(ids, list):
            continue
        findings = [
            {k: f[k] for k in ("checker", "location", "message")}
            for f in raw
            if isinstance(f, dict)
            and all(isinstance(f.get(k), str) for k in ("checker", "location", "message"))
        ]
        return {
            "checkers": [c for c in ids if isinstance(c, str)],
            "findings": findings,
            "capped": doc.get("capped") is True,
        }
    return None


def acknowledged(found: dict[str, Any] | None, meta: dict[str, Any]) -> dict[str, Any] | None:
    """``found`` with each finding that one of ``meta``'s ``acknowledged_hazards`` covers marked
    ``acknowledged: true`` with that entry's justification. The cover is step 6's own rule
    (``steps.hazards.evaluate``: checker and location exactly, a justification that says
    something), asked of one finding at a time; a finding nothing covers is left as it was."""
    from opn_gate.steps import hazards as gate_hazards  # noqa: PLC0415 — only this path needs it

    acks = gate_hazards.acknowledgments_from(meta)
    if found is None or not acks:
        return found
    marked: list[dict[str, Any]] = []
    for raw in found["findings"]:
        ev = gate_hazards.evaluate(gate_hazards.findings_from({"findings": [raw]}), acks)
        if ev.unacknowledged or not ev.used:
            marked.append(raw)
        else:
            marked.append({**raw, "acknowledged": True, "justification": ev.used[0].justification})
    return {**found, "findings": marked}


def node_hazards(
    ctx: Context, req: CheckRequest, body: dict[str, Any], *, proposed: bool = False
) -> dict[str, Any] | None:
    """Hazards mode's answer: the findings as ``opn-hazards`` prints them and, on a node, what the
    node's committed ``META.yaml`` already acknowledges (lead's probe, 2026-09-27: erdos-69's
    div-zero read as work to do). A statement that is not a node yet has acknowledged nothing.
    F06-T10: a node in a green proposal is read at the proposal's head, where its META.yaml is."""
    import yaml  # noqa: PLC0415 — only this path reads a META.yaml

    found = hazards_verdict(body)
    if found is None or req.node_id is None or req.statement is not None:
        return found
    if proposed:
        proposal = pending.green_proposal(ctx, req.node_id)
        raw: str | bytes = (proposal.meta if proposal is not None else None) or ""
    else:
        raw = frontier.committed(ctx, f"targets/{req.target_id}/nodes/{req.node_id}/META.yaml")
    try:
        meta = yaml.safe_load(raw) or {}
    except yaml.YAMLError:
        return found  # C7: the findings still stand; only the marks are lost
    return acknowledged(found, meta if isinstance(meta, dict) else {})


#: F13-T26: what hazards mode says of its own run, beside ``hazards``.
HAZARDS_RAN = "ran"
HAZARDS_STATEMENT_FAILED = "statement-failed"
HAZARDS_UNAVAILABLE = "unavailable"
#: The call log's outcome when the network's own program failed on a statement that compiled.
HAZARDS_RUNNER_FAILED = "hazards-runner-failed"
#: How many of the program's own errors ``hazards_error`` quotes.
HAZARDS_ERRORS_SHOWN = 5


def hazards_status(body: dict[str, Any], lines: int) -> tuple[str, str | None]:
    """How the hazard program's run went, and the program's own errors when it is at fault.
    ``lines`` is how many leading lines of the text sent are the statement's
    (``statement_lines``).

    The program printed its line: ``ran``. It did not and Lean reported an error on a line of the
    statement (the theorem, or the definitions and Context inlined into it): the caller's
    statement does not compile, ``statement-failed``. Anything else is the network's own program
    failing on a statement that compiled, or a body with no verdict at all: ``unavailable``, with
    the errors positioned after the statement as the reason (F13-T26; on 2026-10-01 that was
    every call, and it read ``okay: false`` like a caller's mistake)."""
    if hazards_verdict(body) is not None:
        return HAZARDS_RAN, None
    if errors_on_lines(body, 1, lines):
        return HAZARDS_STATEMENT_FAILED, None
    after = [e for e in lean_errors(body) if (error_line(e) or 0) > lines]
    reason = "\n".join(e.strip() for e in after[:HAZARDS_ERRORS_SHOWN])
    return HAZARDS_UNAVAILABLE, reason or "the hazard program printed no answer"


def runner_gave_no_answer(
    body: dict[str, Any], lines: int, node_id: str, log_id: str | None
) -> str:
    """The pre-flight's word when the program printed nothing, logged with the program's own
    errors so an operator sees a broken runner the day it breaks."""
    _, reason = hazards_status(body, lines)
    log.warning("hazards preflight inconclusive for %s (log %s): %s", node_id, log_id, reason)
    return PREFLIGHT_INCONCLUSIVE


def target_checkers(ctx: Context, target_id: str) -> list[str]:
    """The hazard checkers the target's ``gate-spec.json`` names, which step 6 runs; one this
    gate does not ship is the gate owner's configuration error, refused by the gate's own words
    (``steps.hazards.check_config``, F02-R3)."""
    from opn_gate.steps import hazards as gate_hazards  # noqa: PLC0415 — only this path needs it

    spec = json.loads(frontier.committed(ctx, f"targets/{target_id}/gate-spec.json"))
    problem = gate_hazards.check_config(spec)
    if problem is not None:
        raise api_error(409, problem.code, problem.message, details=problem.details)
    return [str(c) for c in spec.get("hazard_checkers") or []]


# --- heartbeats per declaration (F13-T27) --------------------------------------------------------

#: Mathlib's command, as the hosted checker accepts it (probed 2026-10-01): before the doc
#: comment, with the ``#``; ``count_heartbeats in`` is a parse error.
COUNT_HEARTBEATS = "#count_heartbeats in"
#: The command's own message, at the command's line: ``-:4:0-7:6: info: Used 31 heartbeats, which
#: is less than the current maximum of 200000.`` (``greater`` when it is).
HEARTBEATS_RE = re.compile(
    r"^[^:\n]*:(?P<line>[0-9]+):[0-9]+[^\n]*?: info: Used (?P<used>[0-9]+) heartbeats, which is "
    r"(?:less|greater) than the current maximum of (?P<cap>[0-9]+)"
)
#: The declarations the gate takes a proof to be made of, and so the ones counted.
COUNTED_KINDS = ("theorem", "lemma")
HEARTBEATS_NO_THEOREM = "no-theorem"
HEARTBEATS_RATE_LIMITED = "rate-limited"
HEARTBEATS_FAILED = "measurement-failed"
HEARTBEATS_NOTE = (
    "A measurement, not a verdict. The command elaborates its declaration without the cap, so "
    "a count above the cap is printed here where your text as sent would usually stop with a "
    "heartbeat timeout; over_cap is that count against the cap, and whether your text as sent "
    "passes is okay's to say. A declaration that needs longer than the fast check's budget is "
    "not measured at all. okay, result and lint are those of your text as sent, which this copy "
    "never replaces. The gate elaborates your text as sent, under Lean's own cap"
)


def lean_mask(text: str) -> tuple[str, list[tuple[int, int]]]:
    """``text`` with every comment and string body blanked to spaces, character for character
    (so an offset in the mask is the same offset in the text), and the spans of its doc comments
    (``/-- ... -/``). The rules are ``layout.strip_comments``': ``--`` to the end of the line,
    nested ``/- -/`` blocks, the inside of ``"..."``."""
    out: list[str] = []
    docs: list[tuple[int, int]] = []
    i, n = 0, len(text)

    def blank(upto: int) -> None:
        out.extend(ch if ch == "\n" else " " for ch in text[len(out) : upto])

    while i < n:
        pair = text[i : i + 2]
        if pair == "/-":
            start, depth, i = i, 1, i + 2
            while i < n and depth:
                inner = text[i : i + 2]
                depth += 1 if inner == "/-" else -1 if inner == "-/" else 0
                i += 2 if inner in ("/-", "-/") else 1
            if text.startswith("/--", start):
                docs.append((start, i))
            blank(i)
        elif pair == "--":
            end = text.find("\n", i)
            i = n if end == -1 else end
            blank(i)
        elif text[i] == '"':
            end = i + 1
            while end < n and text[end] != '"':
                end += 2 if text[end] == "\\" else 1
            out.append('"')
            blank(min(end, n))
            if end < n:
                out.append('"')
            i = min(end + 1, n)
        else:
            out.append(text[i])
            i += 1
    return "".join(out), docs


def count_heartbeats_text(content: str) -> tuple[str, list[str]]:
    """A copy of ``content`` with ``#count_heartbeats in`` on a line of its own before each
    top-level theorem and lemma, and those declarations' names in order. The line goes before
    the declaration's doc comment and attributes, where the command must stand, and after
    anything written before those (an ``open ... in``). A declaration that already has the
    command directly above it is counted as it stands. Comments and strings are not read as
    code, so a ``theorem`` in one is not a declaration."""
    mask, docs = lean_mask(content)
    names: list[str] = []
    inserts: list[int] = []
    for match in DECLARATION_RE.finditer(mask):
        if match.group("kind") not in COUNTED_KINDS:
            continue
        at = match.start()
        for start, end in docs:
            if end <= at and not mask[end:at].strip():
                at = content.rfind("\n", 0, start) + 1  # the line the doc comment begins
        names.append(match.group("name"))
        if not mask[:at].rstrip().endswith(COUNT_HEARTBEATS):
            inserts.append(at)
    for at in reversed(inserts):
        content = content[:at] + COUNT_HEARTBEATS + "\n" + content[at:]
    return content, names


def heartbeats_message(message: str) -> tuple[int, int, int] | None:
    """``(line, heartbeats, cap)`` when ``message`` is the command's count, else ``None``."""
    found = HEARTBEATS_RE.match(message)
    if found is None:
        return None
    return int(found.group("line")), int(found.group("used")), int(found.group("cap"))


def heartbeats_of(body: dict[str, Any]) -> list[dict[str, Any]]:
    """The counts in a measuring call's answer, in the text's order: each of the checker's count
    messages, named by the first theorem or lemma at or after the message's own line in the text
    the checker echoes (``content``). Read from the echo and not from where the lines were
    inserted, because the checker substitutes its header and the definitions and Context are
    inlined above the caller's text. Untrusted output: only numbers are taken from it, and a
    name is taken from the text the service itself sent, as echoed."""
    messages = body.get("lean_messages")
    infos = messages.get("infos") if isinstance(messages, dict) else None
    echoed = body.get("content")
    mask = lean_mask(echoed)[0] if isinstance(echoed, str) else ""
    starts = [0]
    starts.extend(i + 1 for i, ch in enumerate(mask) if ch == "\n")
    out: list[tuple[int, dict[str, Any]]] = []
    for info in infos if isinstance(infos, list) else ():
        parsed = heartbeats_message(str(info))
        if parsed is None:
            continue
        line, used, cap = parsed
        name: str | None = None
        if 1 <= line <= len(starts):
            for match in DECLARATION_RE.finditer(mask, starts[line - 1]):
                if match.group("kind") in COUNTED_KINDS:
                    name = match.group("name")
                    break
        out.append(
            (
                line,
                {
                    "declaration": name,
                    "heartbeats": used,
                    "cap": cap,
                    "over_cap": cap > 0 and used > cap,
                },
            )
        )
    return [entry for _, entry in sorted(out, key=lambda pair: pair[0])]


def heartbeats_block(
    environment: str | None,
    names: list[str],
    declarations: list[dict[str, Any]],
    *,
    error: str | None,
    log_id: str | None,
) -> dict[str, Any]:
    """What ``heartbeats: true`` adds to the answer: the counts, how they were made, and what
    they are not."""
    counted = {d["declaration"] for d in declarations}
    return {
        "authoritative": False,
        "measured_by": f"`{COUNT_HEARTBEATS}` (Mathlib) placed before each top-level theorem "
        f"and lemma of your content, in a copy of the text, on the hosted fast checker "
        f"({environment}); not the gate",
        "note": HEARTBEATS_NOTE,
        "declarations": declarations,
        # a theorem the copy named and the checker gave no figure for (it did not get that far)
        "not_measured": [n for n in names if n not in counted] if error is None else list(names),
        "error": error,
        "log_id": log_id,
    }


def charge_again(ctx: Context, request: Request, caller: Caller) -> None:
    """The measuring call is a second hosted check and is charged as one (R8), to the caller
    the first was charged to."""
    if caller.kind == "identity":
        ratelimit.check_check(ctx, caller.id)
    else:
        ratelimit.check_anonymous_check(ctx, ratelimit.client_address(request))


async def measure_heartbeats(  # noqa: PLR0913 — the call, its caller and what is inlined
    ctx: Context,
    request: Request,
    req: CheckRequest,
    caller: Caller,
    *,
    defs: list[tuple[str, str]],
    environment: str,
) -> dict[str, Any]:
    """F13-T27: the counts for ``req.content``'s theorems, from one more hosted call on a copy of
    the text. It never fails the check it rides beside (C7): a spent budget, a busy or absent
    checker and a timeout each become the block's ``error``, with no declarations. Charged and
    logged as a check of its own (R8, R9), under mode ``heartbeats``."""
    from opn_api.app import ApiError  # noqa: PLC0415 — app imports the routes that import this

    measured, names = count_heartbeats_text(req.content)
    if not names:
        return heartbeats_block(environment, names, [], error=HEARTBEATS_NO_THEOREM, log_id=None)
    try:
        charge_again(ctx, request, caller)
    except ApiError:
        return heartbeats_block(environment, names, [], error=HEARTBEATS_RATE_LIMITED, log_id=None)
    copy = replace(req, content=measured, mode="heartbeats")
    started = time.monotonic()
    try:
        answer = await asyncio.to_thread(
            call_checker, ctx, copy, forwarded_text(measured, defs), environment, None
        )
        if answer.body.get("error_type") == LEAN_TIMEOUT:
            raise timed_out(ctx, answer.request_id)
    except (ApiError, AxleError) as exc:
        if isinstance(exc, ApiError):
            code, status = exc.code, None
        else:
            code = "check-timeout" if exc.timed_out else "upstream-unavailable"
            status = exc.status
        log_id = write_log(
            ctx,
            copy,
            caller,
            outcome=code,
            started=started,
            environment=environment,
            upstream_status=status,
        )
        return heartbeats_block(environment, names, [], error=code, log_id=log_id)
    log_id = write_log(
        ctx, copy, caller, outcome=ANSWERED, started=started, environment=environment, answer=answer
    )
    return heartbeats_block(
        environment, names, heartbeats_of(answer.body), error=None, log_id=log_id
    )


# --- the checker ---------------------------------------------------------------------------------

_SLOTS_LOCK = threading.Lock()
#: How long a check waits for a free slot (R8). Its own short budget, not the checker's: the
#: function lives 29 s, and a caller held for the checker's whole budget had none left (T13).
SLOT_WAIT_S = 2.0
#: F13-T16: the checker's budget when a proposal is pre-flighted. Shorter than a check's own
#: (``check_timeout_s``), because the same function must still open the pull request after it.
PREFLIGHT_TIMEOUT_S = 12
#: What the pull request's own calls (a branch, a commit, the pull request) are allowed after the
#: pre-flight, within the function's timeout.
PREFLIGHT_PR_HEADROOM_S = 8
#: The hosted checker's word for its own budget running out, in a 200 body (probed 2026-09-21).
LEAN_TIMEOUT = "LeanTimeout"


def timed_out(ctx: Context, request_id: str | None) -> Exception:
    """F13-T13: the one answer for a check that ran out of time, whether the checker said so or
    the transport did. Named, with the budget, so a contributor learns what does not fit instead
    of reading a gateway's 500."""
    budget = ctx.settings.check_timeout_s
    return api_error(
        504,
        "check-timeout",
        f"the check did not finish within the fast check's {budget} s budget. The first calls "
        "in an environment elaborate its imports and the target's definitions cold, so retry "
        "once before changing anything; if it times out again, search tactics such as exact?, "
        "apply? and rw? rarely fit the budget: find the lemma another way and name it. The "
        "precheck (POST /precheck) has the gate's full budget",
        details={"budget_s": budget, "axle_request_id": request_id},
    )


def slots(ctx: Context) -> threading.BoundedSemaphore:
    """This application's in-flight cap (R8, Q8), created on first use and kept on its Context.

    Not in a table keyed by ``id(ctx)``: CPython reuses a collected object's address, so a new
    application could inherit an old one's semaphore with another cap — which is how the first
    version failed once in a full suite run and never alone (evidence task-4.txt)."""
    with _SLOTS_LOCK:
        if ctx.check_slots is None:
            ctx.check_slots = threading.BoundedSemaphore(ctx.settings.check_concurrency)
        return ctx.check_slots


def call_checker(  # noqa: PLR0913 — the request, and how long it may take
    ctx: Context,
    req: CheckRequest,
    text: str,
    environment: str,
    formal: str | None,
    *,
    timeout_s: float | None = None,
) -> AxleAnswer:
    """``formal`` is the node's statement as the checker must compile it: with the definitions
    inlined exactly as they are into ``text`` (F13-T11), and ``None`` outside verify. The budget
    is the check's own unless the caller sets a shorter one (the pre-flight, F13-T16)."""
    budget = ctx.settings.check_timeout_s if timeout_s is None else timeout_s
    gate = slots(ctx)
    if not gate.acquire(timeout=min(SLOT_WAIT_S, ctx.settings.check_timeout_s)):
        msg = f"{ctx.settings.check_concurrency} checks are already in flight; retry shortly"
        raise api_error(503, "checker-busy", msg, headers={"Retry-After": "5"})
    try:
        if req.mode == "verify":
            assert formal is not None  # parse_body refuses verify without a node
            return ctx.axle.verify_proof(
                text,
                formal_statement=formal,
                environment=environment,
                timeout_s=budget,
            )
        return ctx.axle.check(text, environment=environment, timeout_s=budget)
    finally:
        gate.release()


# --- the log -------------------------------------------------------------------------------------


def verdict(body: dict[str, Any]) -> bool | None:
    """F13-T10: the checker's ``okay`` as the caller and the call log both read it — true, false,
    or ``None`` when the body carries no boolean verdict. AXLE answers a statement that does not
    compile with ``user_error`` and no ``okay`` at all, which is a third answer, not a false."""
    okay = body.get("okay")
    return okay if isinstance(okay, bool) else None


def error_count(body: dict[str, Any]) -> int | None:
    """Lean's errors plus the tool's, when the body has the shape AXLE answers with."""
    total, seen = 0, False
    for key in ("lean_messages", "tool_messages"):
        block = body.get(key)
        if isinstance(block, dict) and isinstance(block.get("errors"), list):
            total += len(block["errors"])
            seen = True
    return total if seen else None


def checker_errors(body: dict[str, Any]) -> list[str]:
    """F13-T17: Lean's error messages, then the tool's, as the checker gave them (untrusted text,
    passed back to the caller who sent it)."""
    out: list[str] = []
    for key in ("lean_messages", "tool_messages"):
        block = body.get(key)
        errors = block.get("errors") if isinstance(block, dict) else None
        out += [str(e) for e in errors] if isinstance(errors, list) else []
    return out


def write_log(  # noqa: PLR0913 — one argument per fact the record keeps
    ctx: Context,
    req: CheckRequest,
    caller: Caller,
    *,
    outcome: str,
    started: float,
    environment: str | None = None,
    lint_codes: list[str] | None = None,
    answer: AxleAnswer | None = None,
    upstream_status: int | None = None,
) -> str | None:
    """R9: one record and one log line; the record's id, or ``None`` when the store refused it."""
    now = ctx.clock.now()
    body = answer.body if answer is not None else {}
    record = CheckLog(
        id=identity.new_ulid(now),
        created=clockmod.render(now),
        caller_kind=caller.kind,
        caller=caller.id,
        target_id=req.target_id,
        node_id=req.node_id,
        mode=req.mode,
        environment=environment,
        content_sha256=hashlib.sha256(req.content.encode("utf-8")).hexdigest(),
        content_bytes=len(req.content.encode("utf-8")),
        outcome=outcome,
        okay=verdict(body),
        error_count=error_count(body) if answer is not None else None,
        lint=list(lint_codes or []),
        axle_request_id=answer.request_id if answer is not None else None,
        upstream_status=upstream_status,
        latency_ms=int((time.monotonic() - started) * 1000),
    )
    log.info(
        "check id=%s caller=%s:%s target=%s node=%s mode=%s env=%s outcome=%s okay=%s errors=%s "
        "bytes=%d ms=%d",
        record.id,
        record.caller_kind,
        record.caller[:12],
        record.target_id,
        record.node_id or "-",
        record.mode,
        record.environment or "-",
        record.outcome,
        record.okay,
        record.error_count,
        record.content_bytes,
        record.latency_ms,
    )
    try:
        ctx.store.put_check(record)
    except Exception as exc:  # C7: a lost log line never costs the caller a check
        log.error("check id=%s was not stored: %s", record.id, type(exc).__name__)
        return None
    return record.id


# --- what an answer's errors are about (F13-T23) -------------------------------------------------

#: A Lean message's position as the checker prints it: ``-:<line>:<col>…`` (the file name is
#: ``-``), 1-based lines of the text as it was sent (probed 2026-09-21, task-14.txt).
ERROR_LINE_RE = re.compile(r"^[^:\n]*:(?P<line>[0-9]+):[0-9]+")
SORRY_AXIOM = "sorryAx"


def error_line(message: str) -> int | None:
    """The line a Lean message is on, or ``None`` when it carries no position."""
    m = ERROR_LINE_RE.match(message)
    return int(m.group("line")) if m else None


def errors_on_lines(body: dict[str, Any], first: int, last: int) -> list[str]:
    """Lean's errors (not the tool's) positioned on lines ``first`` to ``last`` of the text."""
    return [e for e in lean_errors(body) if first <= (error_line(e) or 0) <= last]


def statement_lines(formal: str) -> int:
    """How many of the first lines of a text ``witness_text`` or ``hazards_text`` composed from
    ``formal`` are the statement's: its own (header, inlined Defs and Context, the theorem), plus
    the ``import Lean`` line inserted among its imports when it had none, and the ``section``
    line that scopes its opens (F13-T39)."""
    lean = 0 if "Lean" in layout.imports_of(formal) else 1
    return len(formal.splitlines()) + lean + STATEMENT_SCOPE.count("\n")  # F13-T39


def refuse_failing_statement(
    body: dict[str, Any], lines: int, environment: str | None, log_id: str | None
) -> None:
    """F13-T23 (audit Q-a): the checker answered ``okay: false`` and at least one of Lean's errors
    is on a line of the statement part — the statement, or the definitions and Context inlined
    into it — so admission's ``statement-elaboration`` would refuse the node. Refused ``422
    statement-fails`` with exactly those errors. An error elsewhere is the witness's or the
    program's, and no error named is no verdict: neither is this refusal."""
    if verdict(body) is not False:
        return
    errors = errors_on_lines(body, 1, lines)
    if not errors:
        return
    raise api_error(
        422,
        "statement-fails",
        "the statement does not compile: the checker reported Lean errors in the statement it "
        "was sent (the theorem, or the definitions and Context inlined into it), which "
        "admission refuses as statement-elaboration (D-29), so nothing was opened. Checked on "
        f"the hosted fast checker ({environment}); not authoritative, but admission elaborates "
        "the same statement",
        details={"errors": errors, "log_id": log_id},
    )


def axiom_allowlist(ctx: Context, target_id: str) -> set[str]:
    """The target's ``axiom_allowlist`` (``gate-spec.json``), which step 7 and admission's
    relation check hold every axiom set to."""
    spec = json.loads(frontier.committed(ctx, f"targets/{target_id}/gate-spec.json"))
    return {str(a) for a in spec.get("axiom_allowlist") or []}


def refuse_axioms(  # noqa: PLR0913 — the axioms, the rule, and what to call a breach of it
    axioms: list[str],
    allowed: set[str],
    *,
    sorry_code: str,
    axiom_code: str,
    what: str,
    environment: str | None,
    log_id: str | None,
) -> None:
    """The gate's own rule over an axiom set, in its order: ``sorryAx`` first, then any axiom
    outside the allowlist (``steps.witness``, ``admit.relation_verdict``)."""
    if SORRY_AXIOM in axioms:
        raise api_error(
            422,
            sorry_code,
            f"{what} depends on sorryAx (through a sorry of its own or a Context declaration it "
            "uses, which is restated with sorry), so the gate would refuse it and nothing was "
            f"opened. Checked on the hosted fast checker ({environment}); not authoritative, but "
            "the gate reads the same axiom set",
            details={"axioms": axioms, "log_id": log_id},
        )
    outside = [a for a in axioms if a not in allowed]
    if outside:
        raise api_error(
            422,
            axiom_code,
            f"{what} depends on axioms outside this target's axiom_allowlist: "
            f"{', '.join(outside)}, so the gate would refuse it and nothing was opened. Checked on "
            f"the hosted fast checker ({environment}); not authoritative",
            details={"axioms": outside, "allowlist": sorted(allowed), "log_id": log_id},
        )


# --- the pre-flight on a proposal (F13-T16) ------------------------------------------------------

#: What a proposal's 201 says of its pre-flight: the checker found the witness's type is the one
#: step 7 wants and the text compiles (F13-T17); it answered without a verdict (the statement or
#: the witness did not elaborate there); or it could not be asked (no environment, down, out of
#: time, busy). A spent check budget is no longer a word here: since F13-T28 it is the caller's
#: 429, before anything opens.
PREFLIGHT_MATCHED = "matched"
PREFLIGHT_INCONCLUSIVE = "inconclusive"
PREFLIGHT_UNAVAILABLE = "unavailable"


class Charge(Protocol):
    """Where a pre-flight pays for its one call to the checker (``ratelimit.Reservation``)."""

    def take(self) -> None: ...


class _WouldCharge(Exception):  # noqa: N818 — a signal, not an error
    """A probing run reached the point where it would pay: it needs one check."""


class _Probe:
    def take(self) -> None:
        raise _WouldCharge


Run = Callable[[Charge], Awaitable[str]]


async def reserved(ctx: Context, identity_id: str, runs: Sequence[Run]) -> list[str]:
    """F13-T28 (the owner's ruling amending F13-Q22): the pre-flights a route runs, paid for
    together and up front, failing closed.

    Each run first goes as far as the point where it would be charged, with a probe that stops
    it there, so a run that answers without the checker (nothing to check, no checkers on the
    target, a label that claims nothing) needs nothing and its word is final; the reads before
    that point are the committed graph's, cached, and side-effect free. The rest are reserved in
    one step (``ratelimit.reserve_checks``): a budget that cannot cover them all is the caller's
    429 with ``Retry-After`` before any checker call, branch or pull request, and nothing is
    spent. They then run side by side, each taking its check where it used to be charged, and
    whatever was reserved and not taken is given back. Refusals are raised in the order of
    ``runs`` (the statement before what is of it), as before."""
    words: list[str | BaseException | None] = []
    for run in runs:
        try:
            words.append(await run(_Probe()))
        except _WouldCharge:
            words.append(None)
    needed = [i for i, word in enumerate(words) if word is None]
    reservation = ratelimit.reserve_checks(ctx, identity_id, len(needed))
    try:
        outcomes = await asyncio.gather(
            *(runs[i](reservation) for i in needed), return_exceptions=True
        )
    finally:
        reservation.release()
    for i, outcome in zip(needed, outcomes, strict=True):
        words[i] = outcome
    out: list[str] = []
    for word in words:
        if isinstance(word, BaseException):
            raise word
        out.append(str(word))
    return out


async def preflight_witness(  # noqa: PLR0913 — the caller, the node, its files, its payment
    ctx: Context,
    identity_id: str,
    target_id: str,
    node_id: str,
    files: dict[str, str],
    *,
    reservation: Charge | None = None,
) -> str:
    """Witness mode over exactly the files a proposal is about to push, before its pull request
    exists: the statement as written (own-Context import included), its generated Context
    inlined, and the witness. Two refusals: a mismatch (422 ``witness-type-mismatch`` with both
    types), and a witness of the right type that does not compile (422 ``witness-fails`` with the
    checker's errors, F13-T17); anything else is an outcome word and the proposal proceeds,
    because the hosted checker is a courtesy and step 7 is the authority (D-4 v3.14). Charged to
    the identity's check budget and logged as a check, like every call to the checker (R8, R9)."""
    from opn_api.app import ApiError  # noqa: PLC0415 — app imports the routes that import this

    if reservation is None:  # F13-T28: on its own, it reserves its own check
        (word,) = await reserved(
            ctx,
            identity_id,
            [
                lambda r: preflight_witness(
                    ctx, identity_id, target_id, node_id, files, reservation=r
                )
            ],
        )
        return word
    prefix = f"targets/{target_id}/nodes/{node_id}/"
    parsed = layout.parse_statement(files.get(prefix + "Statement.lean", ""))
    witness = files.get(prefix + "Witness.lean", "")
    if not isinstance(parsed, layout.Statement) or not witness.strip():
        return PREFLIGHT_UNAVAILABLE  # the scaffold refuses both before this is reached
    reservation.take()  # F13-T28: reserved up front, so a spent budget never reaches here
    req = CheckRequest(target_id, node_id, witness, "witness")
    caller = Caller("identity", identity_id)
    started = time.monotonic()
    environment: str | None = None
    try:
        _, entry = hosted_for(ctx, target_id)
        if entry is None or entry.environment is None:
            raise api_error(422, "no-hosted-environment", f"{target_id} has no hosted checker")
        environment = entry.environment
        context = files.get(prefix + "Context.lean")
        defs = inline_defs(ctx, target_id, parsed, witness, node_id, context=context)
        formal = forwarded_text(parsed.text, defs)
        proved = proved_binders_of(files.get(prefix + "META.yaml"))
        text = witness_text(formal, witness, parsed.decl_name, proved)
        allowed = axiom_allowlist(ctx, target_id)
        budget = min(PREFLIGHT_TIMEOUT_S, ctx.settings.check_timeout_s)
        answer = await asyncio.to_thread(
            call_checker, ctx, req, text, environment, None, timeout_s=budget
        )
        if answer.body.get("error_type") == LEAN_TIMEOUT:
            raise timed_out(ctx, answer.request_id)
    except (ApiError, AxleError) as exc:
        code = exc.code if isinstance(exc, ApiError) else "upstream-unavailable"
        status = exc.status if isinstance(exc, AxleError) else None
        write_log(
            ctx,
            req,
            caller,
            outcome=code,
            started=started,
            environment=environment,
            upstream_status=status,
        )
        log.info("preflight %s for %s: %s", PREFLIGHT_UNAVAILABLE, node_id, code)
        return PREFLIGHT_UNAVAILABLE
    log_id = write_log(
        ctx, req, caller, outcome=ANSWERED, started=started, environment=environment, answer=answer
    )
    refuse_failing_statement(answer.body, statement_lines(formal), environment, log_id)
    found = witness_verdict(answer.body)
    if found is None or found["matches"] is None:
        return PREFLIGHT_INCONCLUSIVE
    okay = verdict(answer.body)
    axioms = witness_axioms(answer.body)
    if okay is True and axioms is not None:
        # F13-T23 (audit Q-b): step 7's axiom rule, before its type rule, as step 7 orders them.
        refuse_axioms(
            axioms,
            allowed,
            sorry_code="witness-sorry",
            axiom_code="witness-axiom",
            what="the witness",
            environment=environment,
            log_id=log_id,
        )
    if found["matches"]:
        # F13-T17 (D1): a declaration whose proof fails keeps its stated type, so ``matches``
        # alone passed PR #195's witness, whose ``decide`` proved the statement false. It is
        # matched only when the checker's verdict is true too; a body with no verdict at all
        # (``user_error``) said nothing about the witness.
        if okay is None:
            return PREFLIGHT_INCONCLUSIVE
        if okay:
            return PREFLIGHT_MATCHED
        raise api_error(
            422,
            "witness-fails",
            "the witness has the type step 7 wants but does not compile: the checker reported "
            "errors in the statement and witness it was sent (D-4 step 7), so nothing was "
            f"opened. Checked on the hosted fast checker ({environment}); not authoritative, "
            "but step 7 elaborates the same text",
            details={"errors": checker_errors(answer.body), "log_id": log_id},
        )
    raise api_error(
        422,
        "witness-type-mismatch",
        "the witness's type is not the one step 7 holds a witness of this statement to "
        "(D-4 step 7), so nothing was opened: give the witness the type in `expected`. Checked "
        f"on the hosted fast checker ({environment}); not authoritative, but step 7 computes the "
        "type with the same metaprogram",
        details={"expected": found["expected"], "given": found["given"], "log_id": log_id},
    )


#: What a proposal's 201 says of its hazard pre-flight (F13-T20): the target's checkers ran and
#: found nothing (or the target names none); they found something and the proposal acknowledged
#: every finding; the program did not run (the statement did not elaborate there); or the
#: checker could not be asked.
PREFLIGHT_CLEAR = "clear"
PREFLIGHT_ACKNOWLEDGED = "acknowledged"


async def preflight_hazards(  # noqa: PLR0911, PLR0913 — one return per outcome word
    ctx: Context,
    identity_id: str,
    target_id: str,
    node_id: str,
    files: dict[str, str],
    *,
    reservation: Charge | None = None,
) -> str:
    """F13-T20 (D8): step 6 over exactly the statement a proposal is about to push, before its
    pull request exists, on the hosted checker: the target's checkers, the gate's own matching
    of each finding against the ``acknowledged_hazards`` in the ``META.yaml`` being pushed
    (``steps.hazards.evaluate``), and the gate's own refusal, 422 ``hazard-unacknowledged`` with
    ``findings``, ``acknowledged`` and ``checkers`` as step 6 prints them. Anything else is an
    outcome word and the proposal proceeds: step 6 is the authority. Charged and logged as a
    check (R8, R9)."""
    import yaml  # noqa: PLC0415 — only this path reads a META.yaml

    from opn_api.app import ApiError  # noqa: PLC0415 — app imports the routes that import this
    from opn_gate.steps import hazards as gate_hazards  # noqa: PLC0415

    if reservation is None:  # F13-T28: on its own, it reserves its own check
        (word,) = await reserved(
            ctx,
            identity_id,
            [
                lambda r: preflight_hazards(
                    ctx, identity_id, target_id, node_id, files, reservation=r
                )
            ],
        )
        return word
    prefix = f"targets/{target_id}/nodes/{node_id}/"
    parsed = layout.parse_statement(files.get(prefix + "Statement.lean", ""))
    if not isinstance(parsed, layout.Statement):
        return PREFLIGHT_UNAVAILABLE  # the scaffold refuses it before this is reached
    try:
        checkers = target_checkers(ctx, target_id)
    except ApiError:
        return PREFLIGHT_UNAVAILABLE  # the gate owner's configuration, or the graph unread
    if not checkers:
        return PREFLIGHT_CLEAR  # step 6 runs nothing on this target; nothing to spend
    reservation.take()  # F13-T28: reserved up front, so a spent budget never reaches here
    req = CheckRequest(target_id, node_id, parsed.text, "hazards")
    caller = Caller("identity", identity_id)
    started = time.monotonic()
    environment: str | None = None
    try:
        _, entry = hosted_for(ctx, target_id)
        if entry is None or entry.environment is None:
            raise api_error(422, "no-hosted-environment", f"{target_id} has no hosted checker")
        environment = entry.environment
        context = files.get(prefix + "Context.lean")
        defs = inline_defs(ctx, target_id, parsed, "", node_id, context=context)
        formal = forwarded_text(parsed.text, defs)
        text = hazards_text(formal, parsed.decl_name, checkers, statement=parsed.text)
        budget = min(PREFLIGHT_TIMEOUT_S, ctx.settings.check_timeout_s)
        answer = await asyncio.to_thread(
            call_checker, ctx, req, text, environment, None, timeout_s=budget
        )
        if answer.body.get("error_type") == LEAN_TIMEOUT:
            raise timed_out(ctx, answer.request_id)
    except (ApiError, AxleError) as exc:
        code = exc.code if isinstance(exc, ApiError) else "upstream-unavailable"
        status = exc.status if isinstance(exc, AxleError) else None
        write_log(
            ctx,
            req,
            caller,
            outcome=code,
            started=started,
            environment=environment,
            upstream_status=status,
        )
        log.info("hazards preflight %s for %s: %s", PREFLIGHT_UNAVAILABLE, node_id, code)
        return PREFLIGHT_UNAVAILABLE
    log_id = write_log(
        ctx, req, caller, outcome=ANSWERED, started=started, environment=environment, answer=answer
    )
    refuse_failing_statement(answer.body, statement_lines(formal), environment, log_id)
    found = hazards_verdict(answer.body)
    if found is None:
        # F13-T26: the statement compiled (the refusal above did not fire) and the program gave
        # no answer. That is the network's fault, and an operator must be able to see it.
        return runner_gave_no_answer(answer.body, statement_lines(formal), node_id, log_id)
    try:
        meta = yaml.safe_load(files.get(prefix + "META.yaml", "")) or {}
    except yaml.YAMLError:
        meta = {}
    acks = gate_hazards.acknowledgments_from(meta if isinstance(meta, dict) else {})
    ev = gate_hazards.evaluate(gate_hazards.findings_from(found), acks)
    if not ev.unacknowledged:
        return PREFLIGHT_ACKNOWLEDGED if found["findings"] else PREFLIGHT_CLEAR
    first = ev.unacknowledged[0]
    raise api_error(
        422,
        "hazard-unacknowledged",
        f"{len(ev.unacknowledged)} unacknowledged hazard finding(s); first: {first.checker} at "
        f"{first.location}: {first.message}. Nothing was opened: acknowledge each in "
        "acknowledged_hazards with its checker, its location exactly as printed and a "
        "justification (F02-R4), or change the statement. Checked with step 6's own checkers "
        f"on the hosted fast checker ({environment}); not authoritative, step 6 decides",
        details={
            "findings": [f.as_dict() for f in ev.unacknowledged],
            "acknowledged": [a.as_dict() for a in ev.used],
            "checkers": checkers,
            "log_id": log_id,
        },
    )


async def preflight_proposal(  # noqa: PLR0913 — the caller, the node, its files, its kind
    ctx: Context,
    identity_id: str,
    target_id: str,
    node_id: str,
    files: dict[str, str],
    *,
    variant: bool = False,
) -> dict[str, str]:
    """F13-T20: the pre-flights, side by side, so they fit in the one budget the function has
    before it opens the pull request (F13-T16). A hazard refusal is raised before a witness
    refusal, and both before a relation refusal: the statement is what the others are of.
    F13-T23: a variant's relation proof is the third (``relation_preflight``)."""
    runs: list[Run] = [
        lambda r: preflight_hazards(ctx, identity_id, target_id, node_id, files, reservation=r),
        lambda r: preflight_witness(ctx, identity_id, target_id, node_id, files, reservation=r),
    ]
    if variant:
        runs.append(
            lambda r: preflight_relation(ctx, identity_id, target_id, node_id, files, reservation=r)
        )
    # F13-T28: every check the three need is reserved before any of them asks the checker.
    words = await reserved(ctx, identity_id, runs)
    out = {"hazards_preflight": words[0], "witness_preflight": words[1]}
    if variant:
        out["relation_preflight"] = words[2]
    return out


# --- the pre-flight on a variant's relation proof (F13-T23) --------------------------------------

#: The gate's relation types (``expectedRelationType``) live in ``ArtifactType.lean``, which
#: imports ``WitnessType.lean``; both are inlined, dependencies first, as ``opn-relation-type``
#: is built from them.
ARTIFACT_SOURCE = LEAN_DIR / "OpnGate" / "ArtifactType.lean"
RELATION_DECL = scaffold.RELATION_DECL


def relation_program(variant_decl: str, root_decl: str, label: str) -> str:
    """The gate's ``WitnessType.lean`` and ``ArtifactType.lean`` and the few lines that ask them
    what ``opn-relation-type`` asks: the implication a ``label`` variant must prove, whether
    ``relation``'s type is it (by the same definitional equality), and ``relation``'s axioms."""
    try:
        sources = [
            IMPORT_LINE_RE.sub("", path.read_text(encoding="utf-8")).strip("\n")
            for path in (WITNESS_SOURCE, ARTIFACT_SOURCE)
        ]
    except OSError as exc:
        msg = f"the relation metaprogram is not in this package: {exc.filename}"
        raise api_error(503, "relation-program-unreadable", msg) from exc
    body = "\n\n".join(sources)
    return (
        "\n-- the network's relation pre-flight (F13-T23): gate/lean/OpnGate/WitnessType.lean,\n"
        "-- gate/lean/OpnGate/ArtifactType.lean\n"
        f"{body}\n\n"
        "open Lean Meta in\n"
        "run_meta do\n"
        f"  let v ← getConstInfo `{variant_decl}\n"
        f"  let r ← getConstInfo `{root_decl}\n"
        f"  let rel ← getConstInfo `{RELATION_DECL}\n"
        f'  let some label := OpnGate.RelationLabel.ofString? "{label}"\n'
        '    | throwError "unknown relation label"\n'
        "  let some expected ← OpnGate.expectedRelationType label v.type r.type\n"
        '    | throwError "a labeled variant has an expected relation type"\n'
        "  let same ← withReducible (isDefEq expected rel.type) <||> isDefEq expected rel.type\n"
        f"  let axioms ← collectAxioms `{RELATION_DECL}\n"
        "  let pp (e : Expr) : MetaM String :=\n"
        "    withOptions (fun o => ((o.setBool `pp.coercions.types true).setBool\n"
        "        `pp.numericTypes true).setBool `pp.funBinderTypes true) do\n"
        "      return toString (← ppExpr e)\n"
        '  let answer := Json.mkObj [("expected", Json.str (← pp expected)),\n'
        '    ("declared", Json.str (← pp rel.type)), ("matches", Json.bool same),\n'
        '    ("axioms", toJson (axioms.map toString))]\n'
        f'  logInfo m!"{RELATION_TAG} {{Json.compress answer}}"\n'
    )


@dataclass(frozen=True)
class RelationText:
    """What the checker is sent, and where its parts are: lines 1 to ``statement_end`` are the
    variant's statement (header, Defs and Context inlined), then the root's block to ``root_end``,
    then ``Relation.lean`` to ``relation_end``, then the program."""

    text: str
    statement_end: int
    root_end: int
    relation_end: int


def _lines(text: str) -> str:
    return text if text.endswith("\n") or not text else text + "\n"


def relation_text(  # noqa: PLR0913 — the three files, what is inlined, and the question
    formal: str,
    root: str | None,
    relation: str,
    *,
    variant_decl: str,
    root_decl: str,
    label: str,
) -> RelationText:
    """One file the checker can elaborate: every library import of the three, ``import Lean``,
    then the variant's statement as ``formal`` holds it (definitions already inlined), the root's
    block (``None`` when the variant's Context already declares the root's theorem, as the gate's
    F08-T15 reads it), ``Relation.lean`` without its import lines, and the program."""
    texts = [formal, root or "", relation]
    library = [
        m for t in texts for m in layout.imports_of(t) if layout.module_origin(m)[0] == "library"
    ]
    header = "".join(f"import {m}\n" for m in dict.fromkeys([*library, "Lean"]))
    statement = header + _lines(IMPORT_LINE_RE.sub("", formal).strip("\n"))
    root_part = _lines(IMPORT_LINE_RE.sub("", root).strip("\n")) if root else ""
    proof = _lines(IMPORT_LINE_RE.sub("", relation).strip("\n"))
    statement_end = statement.count("\n")
    root_end = statement_end + root_part.count("\n")
    relation_end = root_end + proof.count("\n")
    program = relation_program(variant_decl, root_decl, label)
    return RelationText(
        statement + root_part + proof + program, statement_end, root_end, relation_end
    )


def relation_verdict(body: dict[str, Any]) -> dict[str, Any] | None:
    """The program's one line: ``expected``, ``declared``, ``matches`` and ``axioms`` as
    ``opn-relation-type`` prints them; ``None`` when it never ran."""
    doc = tagged_line(body, RELATION_TAG)
    if doc is None or not isinstance(doc.get("matches"), bool):
        return None
    axioms = axiom_names(doc.get("axioms"))
    return {
        "expected": doc.get("expected") if isinstance(doc.get("expected"), str) else None,
        "declared": doc.get("declared") if isinstance(doc.get("declared"), str) else None,
        "matches": doc["matches"],
        "axioms": axioms if axioms is not None else [],
    }


def target_root(ctx: Context, target_id: str) -> str | None:
    """The target's root as its products name it (``graph.json``'s ``root``, the first place
    admission's ``root_of`` looks)."""
    doc = json.loads(frontier.committed(ctx, f"targets/{target_id}/graph.json"))
    root = doc.get("root")
    return root if isinstance(root, str) and root else None


def root_block(
    ctx: Context, target_id: str, root_id: str, parsed: layout.Statement, inlined: set[str]
) -> str:
    """The root's committed statement with the Defs and Context it imports inlined (those the
    variant's text has not inlined already)."""
    defs = [
        (m, src) for m, src in inline_defs(ctx, target_id, parsed, "", root_id) if m not in inlined
    ]
    return forwarded_text(parsed.text, defs)


async def preflight_relation(  # noqa: PLR0911, PLR0912, PLR0913, PLR0915 — one return per word
    ctx: Context,
    identity_id: str,
    target_id: str,
    node_id: str,
    files: dict[str, str],
    *,
    reservation: Charge | None = None,
) -> str:
    """F13-T23 (audit Q-c): admission's relation check (``admit.RelationCheck``, D-30) on the
    hosted checker, before a variant's pull request exists. The variant's statement as it will be
    pushed, the root's committed statement and ``Relation.lean`` go in one file with the gate's own
    ``expectedRelationType``; the refusals are admission's own codes, in its order —
    ``relation-elaboration`` (Lean's errors on the relation proof's own lines, and none on the
    statements'), ``relation-sorry``, ``relation-axiom``, ``relation-direction`` — each 422 and
    nothing opened. A ``related`` variant claims nothing and is ``skipped``; a checker that cannot
    answer is ``unavailable``, and an answer that names nothing ``inconclusive``: the gate decides.
    Charged and logged as a check (R8, R9)."""
    import yaml  # noqa: PLC0415 — only this path reads a META.yaml

    from opn_api.app import ApiError  # noqa: PLC0415 — app imports the routes that import this
    from opn_gate import graph as graphmod  # noqa: PLC0415

    if reservation is None:  # F13-T28: on its own, it reserves its own check
        (word,) = await reserved(
            ctx,
            identity_id,
            [
                lambda r: preflight_relation(
                    ctx, identity_id, target_id, node_id, files, reservation=r
                )
            ],
        )
        return word
    prefix = f"targets/{target_id}/nodes/{node_id}/"
    relation = files.get(prefix + scaffold.RELATION_FILE)
    label = graphmod.relation_label(relation, "variant") if relation else None
    parsed = layout.parse_statement(files.get(prefix + "Statement.lean", ""))
    if relation is None or label not in scaffold.LABELS_NEEDING_PROOF:
        return PREFLIGHT_SKIPPED
    if not isinstance(parsed, layout.Statement):
        return PREFLIGHT_UNAVAILABLE  # the scaffold refuses it before this is reached
    try:
        meta = yaml.safe_load(files.get(prefix + "META.yaml", "")) or {}
    except yaml.YAMLError:
        meta = {}
    deps = meta.get("deps") if isinstance(meta, dict) else None
    try:
        root_id = target_root(ctx, target_id)
        if root_id is None or root_id == node_id:
            return PREFLIGHT_SKIPPED  # admission refuses relation-root-unknown: nothing to relate
        path = f"targets/{target_id}/nodes/{root_id}/Statement.lean"
        root_parsed = layout.parse_statement(frontier.committed(ctx, path).decode("utf-8"))
    except ApiError:
        return PREFLIGHT_UNAVAILABLE  # the graph unread: nothing spent, the gate decides
    if not isinstance(root_parsed, layout.Statement):
        return PREFLIGHT_UNAVAILABLE  # the root's own defect, not this proposal's
    reservation.take()  # F13-T28: reserved up front, so a spent budget never reaches here
    req = CheckRequest(target_id, node_id, relation, "check")
    caller = Caller("identity", identity_id)
    started = time.monotonic()
    environment: str | None = None
    try:
        _, entry = hosted_for(ctx, target_id)
        if entry is None or entry.environment is None:
            raise api_error(422, "no-hosted-environment", f"{target_id} has no hosted checker")
        environment = entry.environment
        context = files.get(prefix + "Context.lean")
        defs = inline_defs(ctx, target_id, parsed, relation, node_id, context=context)
        formal = forwarded_text(parsed.text, defs)
        # F08-T15: when the root is a declared dep, the variant's Context restates its theorem,
        # and declaring it again is "already declared": the Context's declaration is related to.
        declared_in_context = isinstance(deps, list) and root_id in deps
        root_text = (
            None
            if declared_in_context
            else root_block(ctx, target_id, root_id, root_parsed, {m for m, _ in defs})
        )
        composed = relation_text(
            formal,
            root_text,
            relation,
            variant_decl=parsed.decl_name,
            root_decl=root_parsed.decl_name,
            label=str(label),
        )
        allowed = axiom_allowlist(ctx, target_id)
        budget = min(PREFLIGHT_TIMEOUT_S, ctx.settings.check_timeout_s)
        answer = await asyncio.to_thread(
            call_checker, ctx, req, composed.text, environment, None, timeout_s=budget
        )
        if answer.body.get("error_type") == LEAN_TIMEOUT:
            raise timed_out(ctx, answer.request_id)
    except (ApiError, AxleError) as exc:
        code = exc.code if isinstance(exc, ApiError) else "upstream-unavailable"
        status = exc.status if isinstance(exc, AxleError) else None
        write_log(
            ctx,
            req,
            caller,
            outcome=code,
            started=started,
            environment=environment,
            upstream_status=status,
        )
        log.info("relation preflight %s for %s: %s", PREFLIGHT_UNAVAILABLE, node_id, code)
        return PREFLIGHT_UNAVAILABLE
    log_id = write_log(
        ctx, req, caller, outcome=ANSWERED, started=started, environment=environment, answer=answer
    )
    body = answer.body
    refuse_failing_statement(body, composed.statement_end, environment, log_id)
    okay = verdict(body)
    if okay is False:
        errors = errors_on_lines(body, composed.root_end + 1, composed.relation_end)
        if errors and not errors_on_lines(body, 1, composed.root_end):
            raise api_error(
                422,
                "relation-elaboration",
                "the relation proof does not compile: the checker reported Lean errors on its own "
                "lines (D-30; admission's relation check), so nothing was opened. Checked on the "
                f"hosted fast checker ({environment}) with the variant's and the root's statements "
                "beside it; not authoritative, but admission elaborates the same files",
                details={"errors": errors, "log_id": log_id},
            )
        return PREFLIGHT_INCONCLUSIVE
    found = relation_verdict(body)
    if okay is None or found is None:
        return PREFLIGHT_INCONCLUSIVE
    refuse_axioms(
        found["axioms"],
        allowed,
        sorry_code="relation-sorry",
        axiom_code="relation-axiom",
        what=scaffold.RELATION_FILE,
        environment=environment,
        log_id=log_id,
    )
    if not found["matches"]:
        raise api_error(
            422,
            "relation-direction",
            f"a variant labeled {label!r} must prove {found['expected']}, but "
            f"{scaffold.RELATION_FILE} proves {found['declared']} (D-30), so nothing was opened: "
            "resolves is variant → root, partial is root → variant. Checked on the hosted fast "
            f"checker ({environment}) with admission's own expectedRelationType; not "
            "authoritative",
            details={
                "label": label,
                "expected": found["expected"],
                "declared": found["declared"],
                "log_id": log_id,
            },
        )
    return PREFLIGHT_MATCHED


# --- the pre-flight on an exhibit (F13-T22) ------------------------------------------------------

#: What a defect claim's or revision request's receipt says of its exhibit (F13-T22): the checker
#: compiled it; it answered without a verdict or with no Lean error to name; it could not be
#: asked; or the exhibit was not sent, because what the gate checks of it is not a compile the
#: service can reproduce (a module only the gate's staging holds).
PREFLIGHT_ELABORATES = "elaborates"
PREFLIGHT_SKIPPED = "skipped"
#: The node modules an exhibit may import: the gate's own tuple, the modules its staging compiles
#: (``exhibits.stage_node``). F13-T31: this said Statement too, which the gate never compiles for
#: an exhibit, so the pre-flight vouched for a text the gate refuses.
EXHIBIT_NODE_MODULES = exhibits.EXHIBIT_NODE_MODULES


def exhibit_imports(exhibit: str, node_id: str | None) -> tuple[list[str], set[str]] | None:
    """The exhibit's library imports and which of its own node's modules it imports, or ``None``
    when it names a module the checker could only be given by the gate's staging — another
    node's, or one that is neither a library, the target's ``Defs`` nor its own node's."""
    library: list[str] = []
    own: set[str] = set()
    for module in layout.imports_of(exhibit):
        origin, of_node = layout.module_origin(module)
        stem = module.rsplit(".", 1)[-1]
        if origin == "library":
            library.append(module)
        elif origin == "node":
            if node_id is None or of_node != node_id or stem not in EXHIBIT_NODE_MODULES:
                return None
            own.add(stem)
        elif origin != "defs":
            return None
    return library, own


def exhibit_check_text(
    ctx: Context,
    target_id: str,
    node_id: str | None,
    exhibit: str,
    found: tuple[list[str], set[str]],
) -> Composed:
    """The exhibit as the gate elaborates it, in one file: the target's committed ``Defs`` and,
    when the exhibit imports it, the node's committed Context, inlined in place of the imports
    the checker cannot resolve, under the union of their library imports. ``found`` is
    ``exhibit_imports``' answer; its node modules are the gate's ``EXHIBIT_NODE_MODULES``, so
    nothing is inlined that the gate's staging would not have compiled (F13-T31)."""
    library, own = found
    headers = [exhibit]
    defs = inline_defs(ctx, target_id, None, exhibit, node_id if own else None)
    for module, _ in defs:
        origin, _node = layout.module_origin(module)
        if origin == "defs":
            path = f"targets/{target_id}/defs/{module.partition('.')[2]}.lean"
        else:
            assert node_id is not None
            path = f"targets/{target_id}/nodes/{node_id}/Context.lean"
        headers.append(frontier.committed(ctx, path).decode("utf-8"))
    imports = [
        m
        for text in headers
        for m in layout.imports_of(text)
        if layout.module_origin(m)[0] == "library"
    ]
    header = "".join(f"import {m}\n" for m in dict.fromkeys([*library, *imports]))
    # mcpfix WB1: the exhibit's own lines keep their numbers (its import lines are blanked, not
    # removed), and each inlined module is anchored to the exhibit's import line that names it.
    anchors = {
        imported.group(1): line
        for line, text in enumerate(exhibit.splitlines(), 1)
        if (imported := re.match(r"^import\s+(\S+)", text)) is not None
    }
    base = _Builder()
    base.add(header, network("the library imports of the exhibit and what it inlines"))
    base.extend(plain(IMPORT_LINE_RE.sub("", exhibit)))
    return forward(base.build(), defs, anchors=anchors)


def lean_errors(body: dict[str, Any]) -> list[str]:
    """Lean's own error messages, and not the tool's: an exhibit is refused only on what the
    elaborator said, since that is what the gate's elaboration would say too."""
    block = body.get("lean_messages")
    errors = block.get("errors") if isinstance(block, dict) else None
    return [str(e) for e in errors] if isinstance(errors, list) else []


async def preflight_exhibit(  # noqa: PLR0913 — the caller, the node, the text, and its class
    ctx: Context,
    identity_id: str,
    target_id: str,
    node_id: str | None,
    exhibit: str,
    *,
    reservation: Charge | None = None,
) -> str:
    """F13-T22: the gate's exhibit check (``opn-gate exhibits``: the exhibit elaborates, against
    the node it is about) on the hosted checker, before the append's pull request exists. One
    refusal, 422 ``exhibit-elaboration`` with Lean's ``errors``, when the checker answers that the
    text does not compile and names why; anything else is an outcome word and the append opens,
    because the gate's sandbox is the authority (C9, D-4 v3.14). Charged and logged as a check
    (R8, R9). (F08-T42: its ``relational`` switch, for the retired circularity claim, is gone.)"""
    from opn_api.app import ApiError  # noqa: PLC0415 — app imports the routes that import this

    if reservation is None:  # F13-T28: on its own, it reserves its own check
        (word,) = await reserved(
            ctx,
            identity_id,
            [
                lambda r: preflight_exhibit(
                    ctx,
                    identity_id,
                    target_id,
                    node_id,
                    exhibit,
                    reservation=r,
                )
            ],
        )
        return word
    found = exhibit_imports(exhibit, node_id)
    if found is None:
        return PREFLIGHT_SKIPPED
    reservation.take()  # F13-T28: reserved up front, so a spent budget never reaches here
    req = CheckRequest(target_id, node_id, exhibit, "check")
    caller = Caller("identity", identity_id)
    started = time.monotonic()
    environment: str | None = None
    try:
        _, entry = hosted_for(ctx, target_id)
        if entry is None or entry.environment is None:
            raise api_error(422, "no-hosted-environment", f"{target_id} has no hosted checker")
        environment = entry.environment
        sent = exhibit_check_text(ctx, target_id, node_id, exhibit, found)
        budget = min(PREFLIGHT_TIMEOUT_S, ctx.settings.check_timeout_s)
        answer = await asyncio.to_thread(
            call_checker, ctx, req, sent.text, environment, None, timeout_s=budget
        )
        if answer.body.get("error_type") == LEAN_TIMEOUT:
            raise timed_out(ctx, answer.request_id)
    except (ApiError, AxleError) as exc:
        code = exc.code if isinstance(exc, ApiError) else "upstream-unavailable"
        status = exc.status if isinstance(exc, AxleError) else None
        write_log(
            ctx,
            req,
            caller,
            outcome=code,
            started=started,
            environment=environment,
            upstream_status=status,
        )
        log.info("exhibit preflight %s for %s: %s", PREFLIGHT_UNAVAILABLE, target_id, code)
        return PREFLIGHT_UNAVAILABLE
    log_id = write_log(
        ctx, req, caller, outcome=ANSWERED, started=started, environment=environment, answer=answer
    )
    okay = verdict(answer.body)
    if okay is True:
        return PREFLIGHT_ELABORATES
    errors = lean_errors(remap_body(answer.body, sent))  # mcpfix WB1: the exhibit's own lines
    if okay is None or not errors:
        return PREFLIGHT_INCONCLUSIVE
    raise api_error(
        422,
        "exhibit-elaboration",
        "the exhibit does not elaborate: the checker reported Lean errors in it (F08-R6, R7), so "
        "nothing was opened. An exhibit is Lean the gate elaborates against the node it is about, "
        "not prose. Checked on the hosted fast checker "
        f"({environment}) with the node's Context and the target's definitions inlined where the "
        "exhibit imports them; not authoritative, but the gate elaborates the same text",
        details={"errors": errors, "log_id": log_id},
    )


# --- the routes ----------------------------------------------------------------------------------


def statement_mode_text(
    ctx: Context,
    req: CheckRequest,
    statement: layout.Statement,
    formal: str | Composed,
    *,
    proposed: bool = False,
) -> Composed:
    """The text sent in a mode that reads the statement: the witness program (F13-T14) or the
    hazard checkers (F13-T20), after ``formal``, the statement with its definitions inlined;
    with each line's origin (mcpfix WB1)."""
    if isinstance(formal, str):
        formal = plain(formal, "statement")
    if req.mode == "hazards":
        return hazards_composed(
            formal,
            statement.decl_name,
            target_checkers(ctx, req.target_id),
            statement=statement.text,
        )
    # The caller's own text, not the forwarded one: the definitions and the Context are already
    # in ``formal``, and inlined into an empty witness they read as one. A merged hole's record of
    # what its assembly proved narrows the question as it narrows step 7's (F07-T44); a statement
    # that is not a node yet has none, and neither does a proposed node (F06-T10: no hole is).
    proved: tuple[int, ...] = ()
    if req.node_id is not None and req.statement is None and not proposed:
        meta = frontier.committed(ctx, f"targets/{req.target_id}/nodes/{req.node_id}/META.yaml")
        proved = proved_binders_of(meta)
    return witness_composed(formal, req.content, statement.decl_name, proved)


def request_statement(
    ctx: Context, req: CheckRequest
) -> tuple[layout.Statement | None, str | None, bool]:
    """The statement a check reads, the node's own Context when it is not fetched from ``main``,
    and whether the node exists only in a proposal (F06-T10)."""
    if req.statement is not None:
        # F13-T16: a statement that is not a node yet, with the Context its proposal would
        # carry. parse_body has already held it to one sorry-bodied theorem.
        parsed = layout.parse_statement(without_node_imports(req.statement))
        statement = parsed if isinstance(parsed, layout.Statement) else None
        return statement, proposed_context(ctx, req.target_id, req.deps), False
    if not req.node_id:
        return None, None, False
    statement, proposal = statement_of(ctx, req.target_id, req.node_id)
    if proposal is None:
        return statement, None, False
    # F06-T10: a green proposal's node, read at its head; its own Context is on that branch
    return statement, proposal.context or "", True


async def checked(  # noqa: PLR0913 — the check, and the measurement that may ride beside it
    ctx: Context,
    request: Request,
    req: CheckRequest,
    caller: Caller,
    *,
    text: str,
    environment: str,
    formal: str | None,
    defs: list[tuple[str, str]],
) -> tuple[AxleAnswer, dict[str, Any] | None]:
    """The checker's answer for ``text`` and, with ``heartbeats``, the counts measured side by
    side on a copy, so both fit the one budget the function has (F13-T27)."""
    check = asyncio.to_thread(call_checker, ctx, req, text, environment, formal)
    if not req.heartbeats:
        return await check, None
    answer, counted = await asyncio.gather(
        check,
        measure_heartbeats(ctx, request, req, caller, defs=defs, environment=environment),
        return_exceptions=True,
    )
    if isinstance(answer, BaseException):
        raise answer
    if isinstance(counted, BaseException):
        # C7: the measurement is a courtesy beside the check and never costs it
        log.error("heartbeats were not measured: %s", type(counted).__name__)
        counted = heartbeats_block(environment, [], [], error=HEARTBEATS_FAILED, log_id=None)
    return answer, counted


@dataclass(frozen=True)
class UseReading:
    """F08-T26: what a check makes of the content's use lines. ``rest`` is the content as step 2
    compares it (the content itself where the target's gate does not read uses)."""

    understood: bool
    rest: str
    problem: Any = None  # the first use step 2 would refuse (a ``Diagnostic``), or None
    used: tuple[tuple[str, str, str], ...] = ()
    skip: frozenset[str] = frozenset()

    @property
    def used_modules(self) -> tuple[str, ...]:
        """The ``Nodes.«<id>».Proof`` modules inlined as signatures."""
        return tuple(module for module, _, _ in self.used)


def read_uses(ctx: Context, req: CheckRequest, statement: layout.Statement | None) -> UseReading:
    """The content's uses as the target's pinned gate reads them (``uses``), in the proof modes
    only: a witness or a statement declares none. No fetch at all for a text with no line of a
    use's shape, or a target whose gate predates uses."""
    plain = UseReading(False, req.content)
    if (
        statement is None
        or req.mode in STATEMENT_MODES
        or not usesmod.has_use_line(req.content)
        or not usesmod.understood(ctx, req.target_id)
    ):
        return plain
    found = usesmod.declared(statement, req.content, req.node_id)
    rest = usesmod.without_uses(statement, req.content, req.node_id)
    if not found:
        return replace(plain, understood=True, rest=rest)
    bad = usesmod.problem(ctx, req.target_id, req.node_id, statement, found)
    skip = frozenset({str(bad.details["module"])}) if bad is not None else frozenset()
    used = usesmod.used_sources(ctx, req.target_id, found, skip)
    return UseReading(True, rest, bad, tuple(used), skip)


def composed(
    ctx: Context, req: CheckRequest, statement: layout.Statement | None, context: str | None
) -> tuple[UseReading, list[tuple[str, str]]]:
    """F08-T26: the content's uses as step 2 reads them, and what is inlined for the checker:
    the definitions, the node's own Context and each used node's signature (``inline_defs``)."""
    reading = read_uses(ctx, req, statement)
    defs = inline_defs(
        ctx,
        req.target_id,
        statement,
        req.content,
        req.node_id,
        context=context,
        used=reading.used,
        skip=reading.skip,
    )
    return reading, defs


def text_or_none(value: Any) -> str | None:
    return value if isinstance(value, str) else None


async def post_check(ctx: Context, request: Request) -> Response:  # noqa: PLR0915 — one per step
    from opn_api.app import ApiError  # noqa: PLC0415 — app imports the routes that import this

    fields, _ = await identity.body_fields(request, FIELDS)
    req = parse_body(ctx, fields)
    caller = charge(ctx, request)
    started = time.monotonic()
    environment: str | None = None
    try:
        req = resolve_target(ctx, req)
        sha, hosted = hosted_for(ctx, req.target_id)
        if hosted is None or hosted.environment is None:
            msg = (
                f"{req.target_id} pins Mathlib {sha}, which no hosted checker serves"
                if sha
                else f"{req.target_id} is Mathlib-free; the hosted checker serves Mathlib pins"
            )
            raise api_error(422, "no-hosted-environment", msg, details={"mathlib_sha": sha})
        environment = hosted.environment
        statement, context, proposed = request_statement(ctx, req)
        if req.mode in NODE_MODES and statement is None:
            msg = f"{req.node_id}'s Statement.lean has no single sorry-bodied theorem to verify"
            raise api_error(409, "statement-unparsable", msg)
        reading, defs = composed(ctx, req, statement, context)
        sent = forward(req.content, defs)
        # F13-T14: a witness is not a proof. It declares ``witness`` and its header is its own,
        # so the gate-gap lints (R4), which are about proofs, say nothing true of it.
        unknown = unknown_node_imports(ctx, reading.rest, req.node_id)
        warnings = (
            []
            if req.mode in STATEMENT_MODES
            else lint(req.content, statement, req.node_id, unknown_nodes=unknown, reading=reading)
        )
        warnings += superseded_warning(ctx, req.node_id)
        warnings += shelved_warning(ctx, req.node_id)  # F31-R5
        if req.mode == "verify" and req.node_id is not None:
            own = layout.node_module(req.node_id, "Context")
            # T15: only a Context that declares something restates anything. Every statement
            # imports its own Context since F08-T13, so an empty one ("dependencies: none")
            # set the warning off on every node, where it said nothing true.
            if any(
                module in {own, *reading.used_modules}
                and DECLARATION_RE.search(layout.strip_comments(source))
                for module, source in defs
            ):
                # F13-T12: a Context restates each dependency with a sorry body (the gate builds
                # against the real proofs instead), and a verifier refuses any proof that leans on
                # one, so its "no" here says nothing about the contributor's proof. F08-T26: a
                # used node's statement is inlined the same way, so the same is true of it.
                warnings.append(
                    {
                        "code": "context-restated",
                        "message": "this node's Context (or a used node's statement, F08-T26) "
                        "restates what the proof uses with sorry bodies, so verify reports a "
                        "proof that uses one as incomplete whatever its merit; use mode check "
                        "for it, and the precheck for the verdict",
                    }
                )
        try:
            # mcpfix WB1: the statement is the caller's own text only in hazards mode with a
            # ``statement`` (there is no content then); otherwise it is labelled apart.
            label = "-" if req.mode == "hazards" and req.statement is not None else "statement"
            formal_c = forward(statement.text, defs, label=label) if statement is not None else None
            formal = formal_c.text if formal_c is not None else None
            if req.mode in STATEMENT_MODES:
                assert statement is not None and formal_c is not None  # NODE_MODES, above
                sent = statement_mode_text(ctx, req, statement, formal_c, proposed=proposed)
            answer, counted = await checked(
                ctx,
                request,
                req,
                caller,
                text=sent.text,
                environment=environment,
                formal=formal,
                defs=defs,
            )
            if answer.body.get("error_type") == LEAN_TIMEOUT:
                raise timed_out(ctx, answer.request_id)
        except AxleError as exc:
            if exc.timed_out:
                raise timed_out(ctx, None) from exc
            raise api_error(
                502, "upstream-unavailable", str(exc), details={"upstream_status": exc.status}
            ) from exc
    except ApiError as refusal:
        upstream = (refusal.details or {}).get("upstream_status")
        log_id = write_log(
            ctx,
            req,
            caller,
            outcome=refusal.code,
            started=started,
            environment=environment,
            upstream_status=upstream if isinstance(upstream, int) else None,
        )
        refusal.details = {**(refusal.details or {}), "log_id": log_id}
        raise
    restated_only = verify_findings(req.mode, answer.body, statement, warnings)
    status, program_error = (
        hazards_status(answer.body, statement_lines(formal or ""))
        if req.mode == "hazards"
        else (None, None)
    )
    log_id = write_log(
        ctx,
        req,
        caller,
        outcome=HAZARDS_RUNNER_FAILED if status == HAZARDS_UNAVAILABLE else ANSWERED,
        started=started,
        environment=environment,
        lint_codes=[w["code"] for w in warnings],
        answer=answer,
    )
    shown, dropped = without_generated_name_warning(
        answer.body,
        statement,
        req.node_id,
        inlined_hole_names(ctx, req.target_id, defs, flagged_names(answer.body)),
    )
    if not req.echo:
        # mcpfix WB1: positions name the caller's lines, and the echo (the composed program,
        # which they no longer refer to) is left out; ``echo: true`` returns both as given
        shown = {k: v for k, v in remap_body(shown, sent).items() if k != "content"}
    return JSONResponse(
        {
            "authoritative": False,
            "service": SERVICE,
            "environment": hosted.environment,
            "exact": hosted.exact,
            "note": hosted.note,
            "mode": req.mode,
            "lint": warnings,
            "inlined_defs": [module for module, _ in defs],
            # T10: the two facts a caller reads first, lifted beside the verbatim body, so a
            # body with no ``okay`` (a statement that does not compile) is still an answer.
            # F13-T25: in verify mode, false too when the lint names a gate refusal.
            "okay": None
            if status == HAZARDS_UNAVAILABLE
            else gate_verdict(req.mode, True if restated_only else verdict(answer.body), warnings),
            "user_error": text_or_none(answer.body.get("user_error")),
            "result": shown,
            # F13-T18: what was left out of ``result`` and why; the log keeps the checker's own.
            "dropped_warnings": dropped,
            "log_id": log_id,
            # F13-T27: each theorem's heartbeats, measured on a copy; only when asked for
            **({"heartbeats": counted} if counted is not None else {}),
            **({"witness": witness_verdict(answer.body)} if req.mode == "witness" else {}),
            # F13-T20: step 6's findings as opn-hazards prints them, ready to acknowledge.
            # Each one the node's META.yaml acknowledges says so, by step 6's own matching.
            **(
                {
                    "hazards": node_hazards(ctx, req, answer.body, proposed=proposed),
                    # F13-T26: whether the program ran, and whose fault it is when it did not.
                    "hazards_status": status,
                    "service_fault": status == HAZARDS_UNAVAILABLE,
                    "hazards_error": program_error,
                }
                if req.mode == "hazards"
                else {}
            ),
        }
    )


async def get_check(ctx: Context, request: Request) -> Response:
    """R10: a record is readable by the identity that made the call and by nobody else; an
    anonymous call's record names no identity, so no token reads it."""
    record = ctx.store.get_check(str(request.path_params["check_id"]))
    who = str(request.state.identity_id)
    if record is None or record.caller_kind != "identity" or record.caller != who:
        raise api_error(404, "check-unknown", "no such check for this identity")
    return JSONResponse(asdict(record))


async def get_hosted_checkers(ctx: Context, request: Request) -> Response:
    """R11 (Q12): the mapping as data, and each listed target's pin and environment, so an agent
    learns before its first check which targets have a hosted checker and how exact it is. A read
    of network configuration, not of the graph; ``info.json`` stays the graph's product."""
    known = mapping()
    targets: dict[str, dict[str, Any]] = {}
    for entry in precheck.index_doc(ctx).get("targets", []):
        sha = entry.get("mathlib_sha")
        found = hosted.lookup(known, sha if isinstance(sha, str) else None)
        targets[str(entry["target_id"])] = {
            "mathlib_sha": sha,
            "environment": found.environment if found is not None else None,
            "exact": found.exact if found is not None else None,
        }
    return JSONResponse(
        {
            "schema": hosted.MAPPING_SCHEMA,
            "service": SERVICE,
            "endpoint": "POST /check",
            "authoritative": False,
            "pins": {sha: asdict(entry) for sha, entry in sorted(known.pins.items())},
            "core": asdict(known.core) if known.core is not None else None,
            "targets": dict(sorted(targets.items())),
        }
    )
