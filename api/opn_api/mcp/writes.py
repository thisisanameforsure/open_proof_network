"""The write tools (F09-R2, R7, R8; D-19, D-28, D-35).

Each forwards one call to its endpoint with the caller's bearer and passes the endpoint's status
and body through in an envelope ``{status, body}`` (``retry_after`` beside them when the
identity layer sent one), adding nothing: a 201 is the receipt, a 400 is the endpoint's named
refusal, a 429 is the identity layer's limit (R8) — all of them the same answer curl would get.
A refusal is an error result carrying that envelope. Without a verified bearer, a write tool
declared ``bearer`` is refused by the server at 401 with ``auth.UNAUTHORIZED`` — the route's
own shape — and never reaches its endpoint (R2). Two writes are anonymous by declaration
(F09-T6): ``precheck_submission`` forwards whatever bearer there is and lets ``POST /precheck``
decide, which opens the tutorial node (F06-R2); ``get_token`` is ``POST /tokens``, the call that
mints an identity, so it never carries one.

Parameter names follow D-28's rows. Where the endpoint's body spells a field differently
(``ttl`` is ``ttl_hours``, ``stmt`` is ``statement``, ``attestation`` binds through the job id
it carries) the mapping is ``RENAMES`` and nowhere else — every handler builds its body through
``present``, which applies it (F09-T7); ``submit_proof`` also takes that id directly as
``precheck_job_id``, exactly one of the two; the optional fields the endpoints accept
beyond D-28's lists (``tooling``, ``model_and_tooling``, ``deps``, ``model``,
``defect_class``) are offered so the tool is not weaker than its plain path (Q7); ``licence`` is
required of an annex, as the endpoint requires it (F05-T17; D-23).
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

from opn_api import appends, literature, requests, submissions
from opn_api.config import DEFAULT_CLAIM_TTL_MAX_H
from opn_api.mcp import auth
from opn_api.mcp.calls import ID_PARAM, RECORD_PARAM, Answer, Call, Tool, ToolError, error, params
from opn_gate import scaffold, schemas

if TYPE_CHECKING:
    from opn_api.app import Context

LEAN = {"type": "string", "description": "the text of a Lean file"}
BUNDLE = {
    "type": "object",
    "description": "graph-relative path -> file content, the node's files being submitted",
    "additionalProperties": {"type": "string"},
}
POLL = "poll get_precheck with job_id until state is done or error; a precheck takes minutes"

#: D-16's taxonomy as the class parameters describe it (F09-T21), from the list the routes check.
DEFECT_CLASS_TEXT = ", ".join(requests.DEFECT_CLASSES[:-1]) + " or " + requests.DEFECT_CLASSES[-1]

#: F09-T75 (an agent, 2026-10-20): the free-text caps of approach-record/v1, as the schema sets
#: them, so the tool says them before a record is refused for one.
_APPROACH = schemas.load_schema("approach-record/v1")["properties"]
APPROACH_CAPS_TEXT = (
    f"at most `route` {_APPROACH['route']['maxLength']}, "
    f"`blocked_on` {_APPROACH['blocked_on']['maxLength']} and "
    f"`model_and_tooling` {_APPROACH['model_and_tooling']['oneOf'][1]['maxLength']} characters"
)

#: F09-T85 (testers 2026-12-09): the annex's two caps, from where each is enforced, so the tool
#: says them before an 88 kB annex or a long tooling line is refused.
ANNEX_TOOLING_MAX = schemas.load_schema("annex/v2")["properties"]["model_and_tooling"]["oneOf"][1][
    "maxLength"
]


def unauthorized(ctx: Context) -> ToolError:
    return ToolError(Answer(auth.UNAUTHORIZED_STATUS, auth.unauthorized(ctx)).envelope())


async def forward(
    call: Call, method: str, path: str, body: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    """One endpoint call with the caller's bearer, if the server gave the call one; the envelope,
    as a failure when the endpoint refused. Whether a bearer is required is the tool's
    declaration, enforced by the server before the handler runs (``Tool.access``)."""
    answer = await call.endpoint(method, path, json=body)
    if answer.refused:
        raise ToolError(answer.envelope())
    return answer.envelope()


#: The adapter's one machine-readable rename map (F09-T7): per tool, the D-28 argument and the
#: endpoint body field it is sent as, wherever the two are spelled differently. A tool or an
#: argument not named here is sent under its own name. The guide's MCP appendix is checked
#: against this table (F10-T7).
RENAMES: Mapping[str, Mapping[str, str]] = MappingProxyType(
    {
        "claim_node": MappingProxyType({"ttl": "ttl_hours"}),
        "propose_speculative_node": MappingProxyType({"stmt": "statement"}),
        "propose_variant": MappingProxyType({"stmt": "statement"}),
        "submit_proof": MappingProxyType({"attestation": "precheck_job_id"}),
    }
)


def present(tool: str, args: Mapping[str, Any], *names: str) -> dict[str, Any]:
    """The named parameters that were supplied, each under the body field ``RENAMES`` gives it
    for ``tool``, so an omitted optional stays omitted rather than becoming ``null``."""
    renames = RENAMES.get(tool, {})
    return {renames.get(n, n): args[n] for n in names if n in args}


async def claim_node(call: Call, args: dict[str, Any]) -> dict[str, Any]:
    body = present("claim_node", args, "node_id", "target_id", "ttl")
    return await forward(call, "POST", "/claims", body)


async def release_claim(call: Call, args: dict[str, Any]) -> dict[str, Any]:
    return await forward(call, "DELETE", f"/claims/{args['claim_id']}")


async def precheck_submission(call: Call, args: dict[str, Any]) -> dict[str, Any]:
    body = present("precheck_submission", args, "node_id", "bundle", "artifact_type", "automation")
    out = await forward(call, "POST", "/precheck", body)
    body = out["body"] if isinstance(out["body"], dict) else {}
    return {**out, "job_id": body.get("id"), "poll": POLL}


async def accept_dco(call: Call, args: dict[str, Any]) -> dict[str, Any]:
    """mcpfix WA1 (qa-eb L13): ``POST /dco/accept``, body for body; the route records the
    acceptance for the bearer's own identity."""
    return await forward(call, "POST", "/dco/accept", present("accept_dco", args, "dco"))


async def check_lean(call: Call, args: dict[str, Any]) -> dict[str, Any]:
    """F13-R12: ``POST /check``, with whatever bearer there is; the endpoint charges an identity
    or an address and answers in the same response, so there is nothing to poll."""
    body = present(
        "check_lean",
        args,
        "target_id",
        "node_id",
        "content",
        "mode",
        "statement",
        "deps",
        "heartbeats",
        "echo",
    )
    return await forward(call, "POST", "/check", body)


#: The two ways to name the passing precheck a submission binds to; exactly one is given.
PRECHECK_REFS = ("attestation", "precheck_job_id")


#: F26-T19 (R8): every argument, sent as given; the route refuses a node field by name.
PAIR_PROOF_ARGS = (
    "artifact_type",
    "pair",
    "lean",
    "automation",
    "node_id",
    "bundle",
    "tooling",
    *PRECHECK_REFS,
)


async def submit_proof(call: Call, args: dict[str, Any]) -> dict[str, Any]:
    if args.get("artifact_type") == "pair-proof":
        # F26-T19 (R8): no precheck to name; the route refuses any node field by name
        return await forward(
            call, "POST", "/submissions", present("submit_proof", args, *PAIR_PROOF_ARGS)
        )
    given = [n for n in PRECHECK_REFS if n in args]
    if len(given) != 1:
        raise error(
            "arguments-invalid",
            "submit_proof takes exactly one of `attestation` (the get_precheck result) and "
            f"`precheck_job_id` (its id); {'both were' if given else 'neither was'} given",
            "adapter",
        )
    fields = dict(args)
    attestation = fields.get("attestation")
    if isinstance(attestation, dict):
        fields["attestation"] = attestation.get("id")  # the id is what binds (F09-Q2)
    body = present(
        "submit_proof",
        fields,
        "node_id",
        "artifact_type",
        "bundle",
        "tooling",
        "automation",
        "pair",
        "lean",
        *PRECHECK_REFS,
    )
    return await forward(call, "POST", "/submissions", body)


async def submit_postmortem(call: Call, args: dict[str, Any]) -> dict[str, Any]:
    body = present("submit_postmortem", args, "node_id", "yaml")
    return await forward(call, "POST", "/postmortems", body)


async def submit_informal_annex(call: Call, args: dict[str, Any]) -> dict[str, Any]:
    body = present(
        "submit_informal_annex", args, "node_id", "text", "licence", "model_and_tooling", "steps"
    )
    return await forward(call, "POST", "/annexes", body)


async def submit_approach_record(call: Call, args: dict[str, Any]) -> dict[str, Any]:
    body = present("submit_approach_record", args, "target_id", "record")
    return await forward(call, "POST", "/approach-records", body)


async def file_defect_claim(call: Call, args: dict[str, Any]) -> dict[str, Any]:
    body = present("file_defect_claim", args, "stmt_ref", "class", "line", "exhibit")
    return await forward(call, "POST", "/defect-claims", body)


async def file_revision_request(call: Call, args: dict[str, Any]) -> dict[str, Any]:
    body = present("file_revision_request", args, "node_id", "defect_class", "evidence")
    return await forward(call, "POST", "/revision-requests", body)


async def propose_speculative_node(call: Call, args: dict[str, Any]) -> dict[str, Any]:
    body = present(
        "propose_speculative_node",
        args,
        "target_id",
        "stmt",
        "witness",
        "deps",
        "model",
        "acknowledged_hazards",
        "require_hazards_preflight",
        "for",
    )
    return await forward(call, "POST", "/proposals/speculative", body)


async def propose_variant(call: Call, args: dict[str, Any]) -> dict[str, Any]:
    body = present(
        "propose_variant",
        args,
        "target_id",
        "stmt",
        "witness",
        "relation",
        "relation_proof",
        "deps",
        "model",
        "acknowledged_hazards",
        "require_hazards_preflight",
    )
    return await forward(call, "POST", "/proposals/variant", body)


async def get_token(call: Call, args: dict[str, Any]) -> dict[str, Any]:
    body = present("get_token", args, "proof", "pseudonym", "dco")
    return await forward(call, "POST", "/tokens", body)


async def renew_token(call: Call, args: dict[str, Any]) -> dict[str, Any]:
    """F05-T27, T29 (D-19 v3.29): ``POST /tokens/renew``, optional rotation, with the caller's
    bearer and no body."""
    return await forward(call, "POST", "/tokens/renew")


async def propose_witness(call: Call, args: dict[str, Any]) -> dict[str, Any]:
    body = present("propose_witness", args, "node_id", "witness")
    return await forward(call, "POST", "/proposals/witness", body)


async def submit_gloss(call: Call, args: dict[str, Any]) -> dict[str, Any]:
    """F20-R11: ``POST /glosses``, body for body."""
    body = present(
        "submit_gloss",
        args,
        "subject",
        "text",
        "supersedes",
        "licence",
        "drafted_with",
        "dry_run",
        "amends",
        "label",
    )
    return await forward(call, "POST", "/glosses", body)


async def withdraw_gloss(call: Call, args: dict[str, Any]) -> dict[str, Any]:
    """F20-R11: ``POST /glosses/withdrawals``, body for body."""
    body = present("withdraw_gloss", args, "record", "reason")
    return await forward(call, "POST", "/glosses/withdrawals", body)


async def withdraw_submission(call: Call, args: dict[str, Any]) -> dict[str, Any]:
    """F07-T43 (ruling D5): ``DELETE /submissions/{id}``, the id as the input schema admits it."""
    return await forward(call, "DELETE", f"/submissions/{args['submission_id']}")


async def propose_literature(call: Call, args: dict[str, Any]) -> dict[str, Any]:
    """F09-T24 (D-25 v3.35): ``POST /literature``, body for body."""
    body = present(
        "propose_literature",
        args,
        "node_id",
        "status",
        "references",
        "summary",
        "model_and_tooling",
    )
    return await forward(call, "POST", "/literature", body)


async def confirm_literature(call: Call, args: dict[str, Any]) -> dict[str, Any]:
    """F09-T24 (D-25, D-32 v3.35): ``POST /literature/confirm``, body for body; the route signs
    as the bearer's GitHub login, so the identity must be one proved with GitHub."""
    body = present(
        "confirm_literature",
        args,
        "node_id",
        "record",
        "disputes",
        "status",
        "references",
        "summary",
    )
    return await forward(call, "POST", "/literature/confirm", body)


async def set_display_name(call: Call, args: dict[str, Any]) -> dict[str, Any]:
    """F25-T4 (D-3, D-19 v3.37): ``POST /me/name``, body for body; the route writes the record
    for the bearer's own pseudonym, so there is no pseudonym to send."""
    body = present("set_display_name", args, "name", "link", "github")
    return await forward(call, "POST", "/me/name", body)


async def register_target(call: Call, args: dict[str, Any]) -> dict[str, Any]:
    """F25-T4 (D-10 v3.37): ``POST /registrations``, body for body; the route writes
    ``submitted_by`` from the bearer's GitHub login, so the identity must be one proved with
    GitHub."""
    body = present("register_target", args, *REGISTRATION_FIELDS)
    return await forward(call, "POST", "/registrations", body)


async def submit_candidate(call: Call, args: dict[str, Any]) -> dict[str, Any]:
    """F26-T10 (D-9, D-28 v3.39): ``POST /reviews/<id>/candidates``, body for body; the target
    is the path, the author the bearer's identity, and ``read_others`` is the route's to refuse
    when it is not declared (``candidate-not-blind``)."""
    body = present("submit_candidate", args, "lean", "models", "read_others")
    return await forward(call, "POST", f"/reviews/{args['target_id']}/candidates", body)


async def submit_grouping(call: Call, args: dict[str, Any]) -> dict[str, Any]:
    """F35-T8 (D-28, D-37 v3.53): ``POST /groupings``, body for body; the route writes the
    record's author from the bearer's identity, so there is none to send."""
    body = present("submit_grouping", args, *GROUPING_FIELDS)
    return await forward(call, "POST", "/groupings", body)


async def sign_grouping(call: Call, args: dict[str, Any]) -> dict[str, Any]:
    """F35-T8 (D-32, D-37 v3.53): ``POST /groupings/signatures``, body for body; the route signs
    as the bearer's GitHub login, so the identity must be one proved with GitHub."""
    body = present("sign_grouping", args, "target_id", "grouping")
    return await forward(call, "POST", "/groupings/signatures", body)


#: What ``POST /groupings`` reads (``opn_api.groupings.FIELDS``), sent under their names.
GROUPING_FIELDS: tuple[str, ...] = (
    "target_id",
    "title",
    "summary",
    "leads",
    "documents",
    "groups",
    "comparisons",
    "drafted_with",
    "supersedes",
)


async def submit_explanation(call: Call, args: dict[str, Any]) -> dict[str, Any]:
    """F38-R5 (D-35 v3.54): ``POST /explanations``, body for body. There is no signing tool: a
    signature says a person watched the video, so it is ``POST /approvals`` on a web session."""
    body = present("submit_explanation", args, "target_id", "record")
    return await forward(call, "POST", "/explanations", body)


async def submit_explanation_answer(call: Call, args: dict[str, Any]) -> dict[str, Any]:
    """F39-R4 (D-35 v3.56): ``POST /explanations/answers``, body for body. No operation reads or
    writes what a viewer asked on the page (F39-R7): an answer's question is the filer's words."""
    body = present("submit_explanation_answer", args, "target_id", "record")
    return await forward(call, "POST", "/explanations/answers", body)


#: What ``POST /registrations`` reads (``opn_api.registrations.FIELDS``), sent under their names.
REGISTRATION_FIELDS: tuple[str, ...] = (
    "target_id",
    "registry",
    "registry_id",
    "version",
    "wrapper",
    "graph_commit",
    "proof",
    "status",
    "url",
    "challenge_sha256",
    "solution_sha256",
    "note",
)
SHA1 = {"type": "string", "pattern": "^[0-9a-f]{40}$"}
SHA256_OR_NULL = {"type": ["string", "null"], "pattern": "^[0-9a-f]{64}$"}


#: One declared tooling string as ``submissions.check_tooling`` reads it: a string of at most
#: ``MAX_TOOLING_CHARS``, or ``null`` for undeclared (F09-T10: the guide's own example says
#: ``"version": None``, and the adapter refused what the endpoint takes).
DECLARED = {"type": ["string", "null"], "maxLength": submissions.MAX_TOOLING_CHARS}
TOOLING = {
    "type": "object",
    "description": "the D-23 declaration: model, version, harness (each a string or null)",
    "properties": {
        "model": DECLARED,
        "version": DECLARED,
        "harness": DECLARED,
    },
}
#: F25-R1 (D-23 v3.37): the structured disclosure, as submission-meta/v2's block defines it. Every
#: property described (F09-T21); the trio required, since POST /submissions requires it (F25-R2).
_SHORT = {"type": "string", "minLength": 1, "maxLength": 200}
#: F26-T19 (R8): the open direction a pair proof settles, as list_open_pairs names it.
PAIR = {
    "type": "object",
    "description": "pair-proof only: the direction as list_open_pairs names it; n for a refutation",
    "additionalProperties": False,
    "required": ["target", "a", "b", "direction", "kind"],
    "properties": {
        "target": ID_PARAM,
        "a": ID_PARAM,
        "b": ID_PARAM,
        "direction": {"enum": ["forward", "backward"]},
        "kind": {"enum": ["proof", "refutation"]},
        "n": {"type": "integer", "minimum": 0},
    },
}
AUTOMATION = {
    "type": "object",
    "description": "how the artifact was made (D-23): method, models and framework are required "
    "of every submission (missing: 400 automation-missing; malformed: 400 automation-invalid, "
    "nothing opens); the cost fields are optional. One line: "
    '{"method": "agent", "models": ["claude-fable-5-1"], "framework": "Claude Code 2.1"}',
    "additionalProperties": False,
    "required": ["method", "models", "framework"],
    "properties": {
        "method": {
            "enum": ["manual", "copilot", "agent", "autonomous", "other"],
            "description": "manual: a person wrote it; copilot: a person with model suggestions; "
            "agent: an agent under a person's direction; autonomous: unattended; other",
        },
        "models": {
            "type": "array",
            "minItems": 1,
            "maxItems": 20,
            "items": _SHORT,
            "description": "every model that contributed, by its provider's published name",
        },
        "framework": {
            **_SHORT,
            "description": "the harness the models ran in, with its version where known",
        },
        "tool_setup": {
            "type": "string",
            "minLength": 1,
            "maxLength": 2000,
            "description": "tools, plugins, orchestration, in prose (optional)",
        },
        "wall_time": {**_SHORT, "description": "how long the work took, in your words (optional)"},
        "tokens": {
            "type": "object",
            "additionalProperties": False,
            "required": ["input", "output"],
            "description": "total tokens consumed and produced, when the harness reports them "
            "(optional)",
            "properties": {
                "input": {"type": "integer", "minimum": 0, "description": "input tokens"},
                "output": {"type": "integer", "minimum": 0, "description": "output tokens"},
            },
        },
        "hardware": {**_SHORT, "description": "what it ran on (optional)"},
        "spend": {
            **_SHORT,
            "description": "what it cost, in your words: subscription, $12.40, unknown (optional)",
        },
    },
}
#: F08-T26 (R21): one sentence on use lines, shared by the tools that take a proof's text.
USES_NOTE = (
    " A proof may add use lines (`import Defs.<Name>`, `import Nodes.«<id>».Proof`) after the "
    "statement's imports; a refused use answers its use-* code before anything opens."
)
#: mcpfix WA1 (t257b 1, t883 2/5): what a partial's file must say, and what the gate does not
#: check, told before the first precheck rather than learned from a refusal.
PARTIAL_NOTE = (
    " A partial needs `-- approach:`, `-- licence:` and per hole `-- label:`, `-- claim:` lines "
    "(else 400 partial-unlabelled). Holes are not checked for truth: try small cases with "
    "check_lean."
)
#: mcpfix WA1 (t883 9, t257b 12): the gate's ``Artifact.is_reduction`` reads both the same.
ARTIFACT_TYPES_TEXT = "; reduction = partial with one hole"
DEPS = {"type": "array", "items": ID_PARAM, "description": "node ids the statement depends on"}
MODEL = {"type": "string", "description": "the model or tooling that produced the statement"}
#: F18-R8 (D-14 v3.26): the node of the target a crux is proposed for.
FOR = {**ID_PARAM, "description": "the node of the same target this crux is proposed for"}
#: F08-T14: META.yaml's own shape (F02-R4), so a statement that carries an intended step-6 finding
#: can be proposed at all.
HAZARDS = {
    "type": "array",
    "description": "step-6 hazard findings you intend, each as the gate's hazard-unacknowledged "
    "diagnostic prints it: checker, location, and your justification",
    "items": {
        "type": "object",
        "additionalProperties": False,
        "required": ["checker", "location", "justification"],
        "properties": {
            "checker": {"type": "string"},
            "location": {"type": "string"},
            "justification": {"type": "string", "maxLength": 500},
        },
    },
}

REQUIRE_HAZARDS = {
    "type": "boolean",
    "description": "true: open nothing unless the hazard pre-flight answered (clear or "
    "acknowledged); default false",
}

#: F09-T24: the literature record's parameters, as ``opn_api.literature`` checks them.
LITERATURE_STATUS = {
    "type": "string",
    "enum": list(literature.STATUSES),
    "description": "What the literature says: open, known or elementary (D-25 v3.35).",
}
LITERATURE_REFERENCES = {
    "type": "array",
    "minItems": 1,
    "maxItems": literature.MAX_REFERENCES,
    "description": "What supports the status: a paper, a registry entry, a forum page.",
    "items": {
        "type": "object",
        "additionalProperties": False,
        "required": ["title"],
        "properties": {
            "title": {"type": "string", "minLength": 1, "maxLength": 300},
            "url": {"type": ["string", "null"], "pattern": "^https://", "maxLength": 500},
            "note": {"type": ["string", "null"], "maxLength": 500},
        },
    },
}
LITERATURE_SUMMARY = {
    "type": "string",
    "minLength": 1,
    "maxLength": 2000,
    "description": "What is known, in your words; shown demarcated (D-31).",
}

TOOLS: tuple[Tool, ...] = (
    Tool(
        "claim_node",
        "Register an advisory, non-exclusive claim on a frontier node; returns the receipt. "
        "`ttl` is in hours, within the published flat caps; undeclared means the minimum. "
        "Claiming a node you already hold returns that same claim (status 200, same id, TTL "
        "unchanged); after release or expiry a new claim gets a new id. The receipt's `others` "
        "lists who else holds the node (pseudonym, expires), and its `open_submissions` the "
        "pull requests already open on the node (pr_number, pr_url, kind, pseudonym, created), "
        "claimed or not: read both before starting, since racing is allowed and a claim "
        "reserves nothing. list_my_claims finds your claim ids again.",
        params(
            {
                "node_id": ID_PARAM,
                "ttl": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": DEFAULT_CLAIM_TTL_MAX_H,
                    "description": "Hours to hold the claim, within the published caps; the "
                    "minimum when omitted (D-25).",
                },
                "target_id": {
                    **ID_PARAM,
                    "description": "The node's target; needed only when the node id is not "
                    "unique across targets.",
                },
            },
            ("node_id",),
        ),
        claim_node,
        write=True,
    ),
    Tool(
        "release_claim",
        "Release a claim early; only its holder may.",
        params({"claim_id": {"type": "string", "pattern": "^[0-9A-Z]{26}$"}}, ("claim_id",)),
        release_claim,
        write=True,
    ),
    Tool(
        "precheck_submission",
        (
            "Run the gate's steps 1-2 and 4-8 on a bundle server-side; poll get_precheck "
            "with the job id. A pass is the attestation submit_proof needs. On the "
            "tutorial node it needs no token, and a pass's {id, nonce} is get_token's "
            "proof. A node only "
            "in a green open proposal is prechecked at its head. A partial "
            "may carry hole witnesses and proofs, attempts/<assembly stem>.<n>.witness and "
            ".proof with `-- hole: <name>` (a proof: helpers, `-- proof:`, body), named on "
            "`holes[].witness` and `holes[].proof`." + PARTIAL_NOTE + USES_NOTE
        ),
        params(
            {
                "node_id": ID_PARAM,
                "bundle": BUNDLE,
                "artifact_type": {
                    "enum": [
                        "proof",
                        "counterexample",
                        "vacuity",
                        "reduction",
                        "partial",
                        "pair-proof",
                    ],
                    "description": "optional: the type this bundle will be submitted as; a "
                    "bundle at the wrong path for it is refused before any job starts"
                    + ARTIFACT_TYPES_TEXT,
                },
                "automation": {
                    **AUTOMATION,
                    "description": "optional here, required by submit_proof: the same block, "
                    "validated when offered (400 automation-invalid) and echoed on the job",
                },
            },
            ("node_id", "bundle"),
        ),
        precheck_submission,
        keywords=("skeleton", "decomposition", "holes", "lemmas", "partial"),
        write=True,
        access="endpoint",
    ),
    Tool(
        "check_lean",
        (
            "Check Lean in 20 s on the hosted checker (AXLE) at the target's Mathlib: "
            "errors at lines of your text, `okay` (null with `user_error` if no verdict), "
            "`lint` where the gate would refuse it. Defs and Context are inlined; `target_id` "
            "is derived from the node if omitted. Modes: check (default); verify, against the "
            "node's statement; witness (node_id, or `statement` and `deps`): step 7's "
            "`expected` type and whether content `matches`. Mode hazards (node_id or "
            "`statement`) runs step 6's checkers: send no content (400 content-not-used); a "
            "finding META.yaml acknowledges has `acknowledged: true`. A skeleton aims for "
            "`result.okay: true` in check with only sorry-present (`okay` stays false); verify "
            "reports sorry as failure. Never authoritative." + USES_NOTE
        ),
        params(
            {
                "target_id": {
                    **ID_PARAM,
                    "description": "optional with a node_id (derived from the node); required "
                    "without one",
                },
                "node_id": ID_PARAM,
                "content": LEAN,
                "mode": {
                    "enum": ["check", "verify", "witness", "hazards"],
                    "description": "verify needs node_id; witness and hazards need node_id or "
                    "statement; hazards takes no content",
                },
                "statement": {
                    **LEAN,
                    "description": "modes witness and hazards only, instead of node_id: "
                    "the text of a statement that is not a node yet (one sorry-bodied theorem)",
                },
                "deps": {
                    **DEPS,
                    "description": "with statement: the node ids its proposal would declare",
                },
                "heartbeats": {
                    "type": "boolean",
                    "description": "modes check and verify: also measure each theorem's "
                    "heartbeats on a copy of the text (a second hosted check, charged as one)",
                },
                "echo": {
                    "type": "boolean",
                    "description": "also return the composed program and its raw positions",
                },
            },
        ),
        check_lean,
        write=True,
        access="endpoint",
    ),
    Tool(
        "get_token",
        "Mint a write token (D-19); no token needed, since this is how an identity starts. "
        "`proof` is {kind: tutorial, job_id, nonce} from a passing precheck_submission of the "
        "tutorial node made without a token (or a GitHub proof); `pseudonym` is the name your "
        "contributions carry; `dco` is {version, accepted: true} with the version GET /dco.json "
        "publishes. The token is shown once: send it as `Authorization: Bearer <token>`.",
        params(
            {
                "proof": {"type": "object", "description": "{kind: tutorial, job_id, nonce}"},
                "pseudonym": {
                    "type": "string",
                    "description": "The public name your work is credited under (D-19).",
                },
                "dco": {"type": "object", "description": "{version, accepted: true}"},
            },
            ("proof", "pseudonym", "dco"),
        ),
        get_token,
        write=True,
        access="anyone",
    ),
    Tool(
        "renew_token",
        "Rotate your write token (optional, D-19): a token in use never lapses, so you never have "
        "to call this. Returns a new token for the same identity; the token you called with stops "
        "working at once, so save the new one where you kept the old (OPN_TOKEN or "
        "~/.config/opn/token). Use it if you think the token was copied.",
        params({}),
        renew_token,
        write=True,
    ),
    Tool(
        "accept_dco",
        "Accept the current DCO text again with your token (D-23). After the text changes, every "
        "write is refused 403 dco-reaccept-required until you do. `dco` is {version, accepted: "
        "true} with the version get_dco returns; a stale version is 400 dco-version-stale. "
        "Returns your pseudonym and the version recorded.",
        params(
            {
                "dco": {
                    "type": "object",
                    "description": "{version, accepted: true}, the version as get_dco gives it",
                    "required": ["version", "accepted"],
                    "properties": {
                        "version": {"type": "string"},
                        "accepted": {"type": "boolean"},
                    },
                },
            },
            ("dco",),
        ),
        accept_dco,
        write=True,
    ),
    Tool(
        "submit_proof",
        (
            "Open the submission pull request (you author, the service commits). "
            "Send the prechecked bundle with `precheck_job_id` or `attestation` (the "
            "get_precheck result). A proved node's later proof is an alternate, "
            "attempts/<ts>-<pseudonym>-alternate.lean (D-25). Hole witnesses and proofs "
            "(<assembly stem>.<n>.witness, .proof; `-- hole:`, `-- proof:`) unprechecked: "
            "400 hole-witness-unchecked, hole-proof-unchecked; 400 annex-step-missing for a "
            "hole a cited stepped annex omits. Then get_submission. `pair-proof` settles a "
            "review pair: `pair` and the filled `lean`, no node, bundle or precheck."
            + PARTIAL_NOTE
            + USES_NOTE
        ),
        params(
            {
                "node_id": ID_PARAM,
                "artifact_type": {
                    "enum": [
                        "proof",
                        "counterexample",
                        "vacuity",
                        "reduction",
                        "partial",
                        "pair-proof",
                    ],
                    "description": "What the bundle is (D-12); it must be what was prechecked"
                    + ARTIFACT_TYPES_TEXT,
                },
                "pair": PAIR,
                "lean": {
                    **LEAN,
                    "description": "pair-proof only: the template, its two regions filled.",
                },
                "bundle": BUNDLE,
                "attestation": {
                    "type": "object",
                    "description": "the get_precheck result; its `id` binds the submission. "
                    "Give this or precheck_job_id, not both",
                },
                "precheck_job_id": {
                    "type": "string",
                    "description": "the id of a passing precheck of this bundle. Give this or "
                    "attestation, not both",
                },
                "tooling": TOOLING,
                "automation": AUTOMATION,
            },
            ("artifact_type", "automation"),
        ),
        submit_proof,
        keywords=("skeleton", "decomposition", "holes", "lemmas", "partial"),
        write=True,
    ),
    Tool(
        "submit_postmortem",
        "Append a schema-checked postmortem (D-13) under the node; `yaml` is the record as an "
        "object or as its YAML text, as POST /postmortems takes it, validated against "
        "postmortem/v2: give `model_and_tooling` in the record, or null (D-23); a target whose "
        "gate predates v2 is written postmortem/v1, which refuses a declared model. "
        "A second record from you in the same second would share its file name "
        "(<timestamp>-<pseudonym>), so it is refused 409 record-name-taken with "
        "Retry-After: 1 and nothing opens.",
        params(
            {
                "node_id": ID_PARAM,
                "yaml": {
                    **RECORD_PARAM,
                    "description": "The postmortem record, as an object or its YAML text.",
                },
            },
            ("node_id", "yaml"),
        ),
        submit_postmortem,
        write=True,
    ),
    Tool(
        "submit_informal_annex",
        "Attach a content-hashed informal argument to a node (D-31); untrusted data that earns "
        "nothing. The prose is licensed by its author at submission (D-23): `licence` is "
        "required. Returns the hash a skeleton must cite. Optional `steps` names the outline's "
        "steps (annex/v2, D-31 v3.26), each `{id, summary}`: a skeleton citing it must name "
        "every hole after a step id, or the gate refuses it annex-step-missing.",
        params(
            {
                "node_id": ID_PARAM,
                "text": {
                    "type": "string",
                    "description": "The informal argument, as Markdown: at most "
                    f"{appends.ANNEX_MAX_BYTES} bytes of UTF-8 (refused field-too-long above "
                    "it, with no dry run). Split a longer argument into two annexes on the node",
                },
                "licence": {"enum": ["CC-BY-4.0", "CDLA-Permissive-2.0", "Apache-2.0"]},
                "model_and_tooling": {
                    "type": "string",
                    "description": "The model and tooling that drafted it, if any: at most "
                    f"{ANNEX_TOOLING_MAX} characters.",
                },
                "steps": {
                    "type": "array",
                    "description": "1 to 50 steps, each {id, summary}: id is the `have` name a "
                    "skeleton's hole binds for the step (ASCII, ^[A-Za-z_][A-Za-z0-9_']*$, "
                    "unique), summary one line of at most 300 characters",
                    "items": {
                        "type": "object",
                        "properties": {"id": {"type": "string"}, "summary": {"type": "string"}},
                        "required": ["id", "summary"],
                    },
                },
            },
            ("node_id", "text", "licence"),
        ),
        submit_informal_annex,
        write=True,
    ),
    Tool(
        "submit_gloss",
        (
            "Write the words for one Lean file (a gloss: subject.kind statement, witness "
            "or relation with node_id, or definition with target_id and module) or "
            "write one merged proof as a journal would print it (an explainer: kind proof). "
            "A gloss opens with the "
            "statement in LaTeX (see text). `supersedes` replaces a chain's current "
            "version. `licence` is required; `drafted_with` names any model that helped "
            "draft the words. Refused before anything "
            "opens: gloss-subject-mismatch, explainer-proof-unknown, "
            "explainer-step-unknown, section-duplicate, tooling-invalid, record-not-head "
            "(409), locked-by-a-person (409), duplicate-submission (409: one writer per "
            "file). The receipt's `warnings` refuse nothing; `dry_run: true` only "
            "checks; `amends` replaces your open submission's version in place. "
            'More: the guide\'s "Glosses, explainers and outlines".'
        ),
        params(
            {
                "subject": {
                    "type": "object",
                    "description": "what the words describe: {kind, node_id} for a statement, "
                    "witness or relation (optional lean_hash); {kind: definition, target_id, "
                    "module}; {kind: partial, node_id, module} for a merged partial, where "
                    "module is its path under the node (attempts/<stamp>-<pseudonym>-"
                    "partial.lean): the words' first sentence is the route's approach on the "
                    "problem page when the partial declared none (F29-R4); {kind, node_id, "
                    "proof} for an explainer, kind and proof (lean_hash) as list_words_needed's "
                    "row gives them, or attempts.assemblies[].hash in get_node",
                    "properties": {
                        "kind": {
                            "enum": [
                                "statement",
                                "witness",
                                "relation",
                                "definition",
                                "partial",
                                "alternate",
                                "proof",
                            ]
                        },
                        "node_id": ID_PARAM,
                        "target_id": ID_PARAM,
                        "module": {"type": "string"},
                        "proof": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
                        "lean_hash": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
                    },
                    "required": ["kind"],
                },
                "text": {
                    "type": "string",
                    "description": "Markdown. A gloss opens with the statement in LaTeX ($$…$$ "
                    "or $…$), every hypothesis and quantifier as the Lean has them; then a few "
                    "lines on any Lean convention that changes its meaning (floor /, truncated "
                    "-, %, Nat.minFac at 0 and 1); prose last. An explainer is `## ` "
                    "sections (else explainer-invalid)",
                },
                "supersedes": {
                    "type": "string",
                    "pattern": "^[0-9a-f]{64}$",
                    "description": "The hash of the version this replaces, from get_node's "
                    "chains; omitted for a new chain.",
                },
                "licence": {"enum": ["CC-BY-4.0", "CDLA-Permissive-2.0", "Apache-2.0"]},
                "drafted_with": {
                    "type": "string",
                    "description": "the model that drafted the words (D-23); recommended as "
                    "<model name> (<model id>), e.g. Claude Opus 5.5 (claude-opus-5-5); 1-200 "
                    "characters, whitespace normalised; longer or only whitespace is "
                    "tooling-invalid",
                },
                "amends": {
                    "type": "string",
                    "description": "the id (or pull-request number) of your own open gloss or "
                    "explainer submission for the same subject, whose version this replaces",
                },
                "dry_run": {
                    "type": "boolean",
                    "description": "true: check only; the answer is {ok, warnings, sections "
                    "[{key, steps, resolved}], preview_html} and nothing opens",
                },
                "label": {
                    "type": "string",
                    "description": "a statement gloss only: the statement's short name, "
                    "shown on the problem page's drawings and panels (D-3 v3.44); at most 60 "
                    "characters, one line, plain text with no $ (the claim, the gloss's "
                    "opening display, carries the notation); anything else, or a label on a "
                    "witness, relation or definition gloss, is label-invalid",
                },
            },
            ("subject", "text", "licence"),
        ),
        submit_gloss,
        keywords=("dry run",),
        write=True,
    ),
    Tool(
        "withdraw_gloss",
        "Withdraw one version of a gloss or explainer (D-3 v3.30): `record` is its graph path "
        "(targets/<id>/nodes/<node>/gloss/<hash>.md or .../explainer/<hash>.md, or "
        "targets/<id>/gloss/<hash>.md for a definition module's gloss); `reason` is published. "
        "The file stays and every reader reads it as absent, so the version before it is the "
        "chain's current one again. Its author, an active steward of the target or a listed "
        "curator may; anyone else is refused 403 withdrawal-unauthorized before anything opens.",
        params(
            {
                "record": {
                    "type": "string",
                    "description": "The graph path of the version: targets/<id>/nodes/<node>/"
                    "gloss/<hash>.md, .../explainer/<hash>.md, or targets/<id>/gloss/<hash>.md.",
                },
                "reason": {
                    "type": "string",
                    "maxLength": 1000,
                    "description": "Why it is withdrawn, in a sentence or two.",
                },
            },
            ("record", "reason"),
        ),
        withdraw_gloss,
        write=True,
    ),
    Tool(
        "submit_approach_record",
        "Record a target-scoped strategy verdict (D-14); `record` validates against "
        f"approach-record/v1: {APPROACH_CAPS_TEXT}. "
        "A second record from you in the same second would share its file name "
        "(<timestamp>-<pseudonym>), so it is refused 409 record-name-taken with "
        "Retry-After: 1 and nothing opens.",
        params(
            {
                "target_id": ID_PARAM,
                "record": {
                    **RECORD_PARAM,
                    "description": "The approach record, as an object or its YAML text.",
                },
            },
            ("target_id", "record"),
        ),
        submit_approach_record,
        write=True,
    ),
    Tool(
        "file_defect_claim",
        (
            "File a statement-defect claim (D-16): a `class`, a `line` of the referenced "
            f"file and a Lean `exhibit`, written as `{requests.DEFECT_SCHEMA}`. "
            "The exhibit is compiled first: one that does "
            "not compile is refused 422 exhibit-elaboration with Lean's `errors`, and "
            "nothing opens; `exhibit_preflight` in the receipt says elaborates, "
            "inconclusive, unavailable or skipped. A second record from you in the same "
            "second is refused 409 record-name-taken with Retry-After: 1."
        ),
        params(
            {
                "stmt_ref": {
                    "type": "string",
                    "description": "The node id, or <target>/defs/<file>.lean.",
                },
                "class": {
                    "type": "string",
                    "description": f"D-16's class: {DEFECT_CLASS_TEXT}.",
                },
                "line": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "The line of the referenced file the defect is on, from 1.",
                },
                "exhibit": LEAN,
            },
            ("stmt_ref", "class", "line", "exhibit"),
        ),
        file_defect_claim,
        write=True,
    ),
    Tool(
        "file_revision_request",
        "File a D-8 revision request against a node: a defect class and evidence "
        "(`{text, exhibit?}`) for a curator to act on. An exhibit is compiled on the hosted "
        "fast checker first, as a defect claim's is: 422 exhibit-elaboration refuses one that "
        "does not compile, and `exhibit_preflight` says what the checker answered. "
        "A second record from you in the same second would share its file name "
        "(<timestamp>-<pseudonym>), so it is refused 409 record-name-taken with "
        "Retry-After: 1 and nothing opens.",
        params(
            {
                "node_id": ID_PARAM,
                "defect_class": {
                    "type": "string",
                    "description": f"D-16's class: {DEFECT_CLASS_TEXT}.",
                },
                "evidence": {
                    "type": "object",
                    "description": "Why the statement is defective (text), and a Lean "
                    "exhibit if there is one.",
                    "properties": {"text": {"type": "string"}, "exhibit": LEAN},
                    "required": ["text"],
                },
            },
            ("node_id", "defect_class", "evidence"),
        ),
        file_revision_request,
        write=True,
    ),
    Tool(
        "propose_speculative_node",
        (
            "Enter a crux statement as a speculative node (D-14): `stmt` and `witness` "
            "are Lean files; admission is mechanical (D-29). Pre-flights run first, and "
            "each refusal opens nothing: 422 statement-fails; 422 witness-type-mismatch, "
            "422 witness-fails, 422 witness-sorry or 422 witness-axiom; 422 "
            "hazard-unacknowledged for a finding not in `acknowledged_hazards`. The "
            "receipt's `witness_preflight` says matched, inconclusive or unavailable, "
            "and `hazards_preflight` says clear, acknowledged, inconclusive or "
            "unavailable; `require_hazards_preflight: true` refuses an inconclusive one "
            "(503 hazards-preflight-inconclusive). `for` names the node it is proposed "
            "for, a proposed-for pointer, not a dependency: refused 400 "
            "proposed-for-unknown-node, proposed-for-superseded or proposed-for-self. "
            'The guide\'s "Proposals" says more.'
        ),
        params(
            {
                "target_id": ID_PARAM,
                "stmt": LEAN,
                "witness": LEAN,
                "deps": DEPS,
                "model": MODEL,
                "acknowledged_hazards": HAZARDS,
                "require_hazards_preflight": REQUIRE_HAZARDS,
                "for": FOR,
            },
            ("target_id", "stmt", "witness"),
        ),
        propose_speculative_node,
        write=True,
    ),
    Tool(
        "propose_variant",
        (
            "Enter a labeled variant of the root (D-30): `relation` is resolves, partial, "
            "refutes or related (default); above related needs `relation_proof`, a file "
            "declaring `theorem relation` alone (400 relation-proof-required if absent, "
            "400 relation-decl if not alone). Pre-flights "
            "run first, and each refusal opens nothing: 422 relation-elaboration, 422 "
            "relation-sorry, 422 relation-axiom, 422 relation-direction; 422 "
            "statement-fails; 422 witness-type-mismatch, 422 witness-fails, 422 "
            "witness-sorry or 422 witness-axiom; 422 hazard-unacknowledged. The "
            "receipt's `relation_preflight` says matched, inconclusive, unavailable or "
            "skipped, `witness_preflight` matched, inconclusive or unavailable, and "
            "`hazards_preflight` says clear, acknowledged, inconclusive or unavailable; "
            "`require_hazards_preflight: true` refuses an inconclusive one (503 "
            'hazards-preflight-inconclusive). The guide\'s "Proposals" says more.'
        ),
        params(
            {
                "target_id": ID_PARAM,
                "stmt": LEAN,
                "witness": LEAN,
                "relation": {
                    "enum": list(scaffold.RELATION_LABELS),
                    "description": "How the variant relates to the root (D-30); related when "
                    "omitted. The proof's type: resolves `variant → root`, partial "
                    "`root → variant`, refutes `variant → ¬root` (a proved one refutes the "
                    "root, v3.46).",
                },
                "relation_proof": LEAN,
                "deps": DEPS,
                "model": MODEL,
                "acknowledged_hazards": HAZARDS,
                "require_hazards_preflight": REQUIRE_HAZARDS,
            },
            ("target_id", "stmt", "witness"),
        ),
        propose_variant,
        write=True,
    ),
    Tool(
        "propose_witness",
        "Fill the witness slot of a hole blocked `witness-missing` (a node a merged partial "
        "created, F08-R5): opens the pull request adding only its Witness.lean. `witness` is "
        "the Lean file. "
        "The witness is checked against the hole's statement on the hosted fast checker first: "
        "a witness of the wrong type is refused 422 witness-type-mismatch with `expected` and "
        "`given`, one of the right type that does not compile 422 witness-fails with the "
        "checker's `errors`, and nothing opens; `witness_preflight` in the receipt says "
        "matched, inconclusive or unavailable. A witness resting on sorryAx or on an axiom "
        "outside the target's allowlist is refused 422 witness-sorry or 422 witness-axiom, and "
        "a hole statement the checker says does not compile 422 statement-fails.",
        params({"node_id": ID_PARAM, "witness": LEAN}, ("node_id", "witness")),
        propose_witness,
        write=True,
    ),
    Tool(
        "withdraw_submission",
        "Withdraw a pull request you opened through the service (any submission, append or "
        "proposal): it is closed unmerged and its branch deleted, and it leaves "
        "list_submissions. `submission_id` is the id the opening call returned or the "
        "pull-request number. Only the identity that opened it may; a merged one is refused "
        "409 submission-merged; one already closed answers withdrawn again.",
        params(
            {"submission_id": {"type": "string", "pattern": "^[0-9A-Za-z]{1,26}$"}},
            ("submission_id",),
        ),
        withdraw_submission,
        write=True,
    ),
    # F09-T24 (D-25, D-32 v3.35): the literature status, proposed by anyone and confirmed by a
    # steward of the target or a curator.
    Tool(
        "propose_literature",
        "Propose what the literature says of a node's statement (D-25 v3.35), written as "
        "literature/v2: `status` is open (no proof is known), known (a proof is published and "
        "not formalised) or elementary (a routine formalisation of a known fact), a fact about "
        "the literature, never about difficulty; `references` support it (at least one, even "
        "for open); `summary` is what is known, in your words. Unsigned and attributed to you; "
        "it counts for nothing until a steward of the target or a curator confirms it, and the "
        "products show it as proposed meanwhile. Refused 400 arguments-invalid naming the "
        "field, 404 node-unknown; a second record from you in the same second 409 "
        "record-name-taken with Retry-After: 1.",
        params(
            {
                "node_id": ID_PARAM,
                "status": LITERATURE_STATUS,
                "references": LITERATURE_REFERENCES,
                "summary": LITERATURE_SUMMARY,
                "model_and_tooling": {
                    **DECLARED,
                    "description": "The model and tooling behind the record, if any (D-23).",
                },
            },
            ("node_id", "status", "references", "summary"),
        ),
        propose_literature,
        write=True,
    ),
    Tool(
        "confirm_literature",
        "Confirm or dispute a node's proposed literature status, or state it yourself, as an "
        "active steward of its target or a listed curator (D-25, D-32 v3.35, v3.45): the "
        "service writes a literature/v2 record as your GitHub login, signed with the network's "
        "approval key. `record` names the proposal you confirm "
        "(literature/<timestamp>-<contributor>.yaml, from get_node's literature_proposed), "
        "`disputes` the one you reject (never both; a signed record cannot be disputed), or "
        "both null to state the status directly; the status you give is your own reading. Your "
        "token must be one proved with GitHub (403 github-login-required otherwise); anyone "
        "else is 403 not-steward-or-curator; a proposal not on the node is 404 not-found; "
        "nothing opens on a refusal.",
        params(
            {
                "node_id": ID_PARAM,
                "record": {
                    "type": ["string", "null"],
                    "pattern": "^literature/[^/]+\\.ya?ml$",
                    "description": "The proposal confirmed, relative to the node, or null.",
                },
                "disputes": {
                    "type": ["string", "null"],
                    "pattern": "^literature/[^/]+\\.ya?ml$",
                    "description": "The proposal rejected, relative to the node, or null; "
                    "never with `record`.",
                },
                "status": LITERATURE_STATUS,
                "references": LITERATURE_REFERENCES,
                "summary": LITERATURE_SUMMARY,
            },
            ("node_id", "record", "status", "references", "summary"),  # disputes optional
        ),
        confirm_literature,
        write=True,
    ),
    # F25-T4 (D-3, D-10, D-19, D-35 v3.37): a contributor's display name, and a curator's or
    # steward's registration record.
    Tool(
        "set_display_name",
        "Record the display name your pseudonym is shown by — on Contributors and in a Palomar "
        "registration's authors (D-19 v3.37, v3.51) — or withdraw it with `name: null`. Written "
        "at names/<your pseudonym>.yaml for your own pseudonym and no other, signed with the "
        "network's approval key, by pull request. A one-way publication. Refused 400 "
        "arguments-invalid naming the field; 409 display-name-in-review while a pull request of "
        "yours still writes the file (one writer at a time); 503 approval-key-missing; nothing "
        "opens on a refusal.",
        params(
            {
                "name": {
                    "type": ["string", "null"],
                    "maxLength": 200,
                    "description": "The name to be shown by, 1 to 200 characters; null withdraws "
                    "an earlier one.",
                },
                "link": {
                    "type": ["string", "null"],
                    "maxLength": 500,
                    "description": "An https:// link for the name (an ORCID record, an "
                    "institutional page), or null; not with a withdrawal.",
                },
                "github": {
                    "type": "boolean",
                    "description": "True: publish the GitHub login you signed in with (v2).",
                },
            },
            ("name",),
        ),
        set_display_name,
        write=True,
    ),
    Tool(
        "register_target",
        "Record a target's submission to, or registration in, Palomar (D-10 v3.37) as a listed "
        "curator or an active steward of the target: written as registration/v1 under "
        "targets/<id>/registrations/ with `submitted_by` your GitHub login, by pull request. The "
        "registry itself is never called: the submission is your act outside the network, and "
        "this records what it answered. Your token must be one proved with GitHub (403 "
        "github-login-required otherwise); anyone else is 403 not-steward-or-curator; a node "
        "that is not the target's is 404 registration-proof-unknown; an attestation the graph "
        "lacks 404 registration-attestation-unknown, one that is not the node's passing one 400 "
        "registration-attestation-mismatch; a record that fails its schema 400 record-invalid; "
        "nothing opens on a refusal.",
        params(
            {
                "target_id": ID_PARAM,
                "registry": {
                    "enum": ["palomar"],
                    "description": "Which registry; palomar is the one so far.",
                },
                "registry_id": {
                    "type": ["string", "null"],
                    "description": "The registry's id once issued, PALOMAR-YYYY-MM-DD-NNNNNN; "
                    "null while a submission has none.",
                },
                "version": {
                    "type": ["integer", "null"],
                    "minimum": 1,
                    "description": "The registry's version of the record; null before "
                    "registration.",
                },
                "wrapper": {
                    "type": "object",
                    "description": "The wrapper repository the export wrote and you submitted: "
                    "`repository` (owner/name on GitHub) and `commit` (its full sha).",
                    "properties": {"repository": {"type": "string"}, "commit": SHA1},
                    "required": ["repository", "commit"],
                    "additionalProperties": False,
                },
                "graph_commit": {
                    **SHA1,
                    "description": "The graph commit the wrapper was exported from "
                    "(opn-export.json).",
                },
                "proof": {
                    "type": "object",
                    "description": "Which proof: `node` (a node of the target) and "
                    "`attestation` (the six-digit number of the attestation of its merge, "
                    "attestations/<n>.json, as get_submission shows it).",
                    "properties": {
                        "node": ID_PARAM,
                        "attestation": {"type": "string", "pattern": "^[0-9]{6}$"},
                    },
                    "required": ["node", "attestation"],
                    "additionalProperties": False,
                },
                "status": {
                    "enum": [
                        "submitted",
                        "registered",
                        "revision_required",
                        "rejected",
                        "withdrawn",
                    ],
                    "description": "As the registry last answered; withdrawn sets the "
                    "registration aside.",
                },
                "url": {
                    "type": ["string", "null"],
                    "maxLength": 500,
                    "description": "The registry's page for the entry once registered, https://; "
                    "null before.",
                },
                "challenge_sha256": {
                    **SHA256_OR_NULL,
                    "description": "The wrapper's Challenge.lean as the registry recorded it, "
                    "or null before registration.",
                },
                "solution_sha256": {
                    **SHA256_OR_NULL,
                    "description": "Likewise for Solution.lean.",
                },
                "note": {
                    "type": ["string", "null"],
                    "maxLength": 1000,
                    "description": "Your words about the registration, if any.",
                },
            },
            ("target_id", "registry", "wrapper", "graph_commit", "proof", "status"),
        ),
        register_target,
        write=True,
    ),
    # F26-T10 (D-9, D-28, D-35 v3.39): one candidate formalization, blind, as a pull request.
    Tool(
        "submit_candidate",
        "Submit one candidate formalization of a review's words (get_review shows the words, "
        "cases and the concepts each candidate must name as its own predicate), as your "
        "identity: written as candidate/v1 with its Lean under targets/<id>/review/candidates/, "
        "by pull request on an append/ branch the merge actor takes. Submit it blind: "
        "`read_others` must say whether you read another candidate's Lean first, and is recorded "
        "as your claim. Name the models that helped, or none for a person's candidate; the "
        "method is your last automation declaration (D-23). The gate's review job then "
        "compiles, screens and tests it. Refused 400 candidate-not-blind without read_others; "
        "404 review-unknown for a target with no review; 409 candidate-exists for Lean already "
        "on the record; 429 after 3 candidates a day on one review; nothing opens on a refusal.",
        params(
            {
                "target_id": ID_PARAM,
                "lean": {
                    **LEAN,
                    "description": "The candidate's Lean file: the statement of the conjecture "
                    "with each named concept as its own predicate (the format rule, F26-R5).",
                },
                "models": {
                    "type": "array",
                    "items": _SHORT,
                    "description": "The models that helped write it, each named (D-23 v3.31); "
                    "omit or [] for a person's candidate.",
                },
                "read_others": {
                    "type": "boolean",
                    "description": "Whether you read another candidate's Lean before writing "
                    "this one; required (the blind rule), recorded as your claim.",
                },
            },
            ("target_id", "lean", "read_others"),
        ),
        submit_candidate,
        write=True,
    ),
    # F35-T8 (D-28, D-35, D-37 v3.53): a grouping of a target, and a steward's or curator's
    # signature on one.
    Tool(
        "submit_grouping",
        "Submit a grouping of a target: one reading of its Lean against a paper, as ordered "
        "groups (nestable by `parent`) of the target's nodes and of an import's declarations, "
        "each optionally anchored to a place in a document, with the two "
        "compared. Commentary (D-37): never evidence, it earns nothing, "
        "and it is unverified until a steward or curator signs it. The service writes schema, "
        "target, author (you) and date. get_schema grouping/v2 has every field; take member "
        "names from the import's declarations.json (get_node's context.imports). Refused before "
        "anything opens with the gate's grouping-* code (grouping-member-unknown, "
        "grouping-member-twice, grouping-anchor-unresolved, grouping-quote-unresolved and the "
        "rest; grouping-superseded is 409). Groupings coexist; a correction names the old one "
        'in `supersedes`. More: the guide\'s "Groupings and imported proofs".',
        params(
            {
                "target_id": ID_PARAM,
                "title": {
                    "type": "string",
                    "description": "What this reading is, at most 200 characters.",
                },
                "summary": {
                    "type": "string",
                    "description": "The verdict, briefly: what of the document the Lean proves.",
                },
                "leads": {
                    "type": "string",
                    "description": "The node whose statement opens the page; one comparison "
                    "must have it.",
                },
                "documents": {
                    "type": "array",
                    "items": {"type": "object"},
                    "description": "The documents anchored to: {id, title, authors, url, "
                    "source}; source is the held text's sha256, or null (cited only).",
                },
                "groups": {
                    "type": "array",
                    "items": {"type": "object"},
                    "description": "In reading order: {id, title, short, summary, kind, "
                    "parent, members, anchor, coverage (full, part, none), covered_by, why, "
                    "route, basis}. A member is {node}, {import, declaration}, {import, modules: "
                    "[prefix]} or {external}.",
                },
                "comparisons": {
                    "type": "array",
                    "items": {"type": "object"},
                    "description": "{group, member, document_says, lean_says, relation, "
                    "material, cost}: statements compared, equal ones too.",
                },
                "drafted_with": {
                    "type": ["string", "null"],
                    "description": "The model that helped draft it, named; null for none.",
                },
                "supersedes": {
                    "type": ["string", "null"],
                    "description": "The SHA-256 of the grouping this one corrects, or null.",
                },
            },
            ("target_id", "title", "summary", "leads", "groups", "comparisons"),
        ),
        submit_grouping,
        write=True,
        keywords=("paper", "mapping", "correspondence", "groups", "declarations", "outline"),
    ),
    Tool(
        "sign_grouping",
        "Sign a grouping as an active steward of its target or a listed curator (D-32, D-37 "
        "v3.53): you stand behind that reading of the Lean against the paper. The service "
        "writes a grouping-signature/v1 record as your GitHub login, signed with the network's "
        "approval key; a signed grouping is the one shown. Your token must be one proved with "
        "GitHub (403 github-login-required otherwise); anyone else is 403 "
        "not-steward-or-curator; a grouping not on the record is 404 grouping-absent; nothing "
        "opens on a refusal.",
        params(
            {
                "target_id": ID_PARAM,
                "grouping": {
                    "type": "string",
                    "pattern": "^[0-9a-f]{64}$",
                    "description": "The grouping's SHA-256, its file name "
                    "(targets/<id>/groupings.json lists them).",
                },
            },
            ("target_id", "grouping"),
        ),
        sign_grouping,
        write=True,
        keywords=("approve", "confirm", "verify", "steward", "curator"),
    ),
    # F38-T3 (D-3, D-35 v3.54): the script of an explanation video, filed; no tool signs one.
    Tool(
        "submit_explanation",
        "File the script of an explanation video of a settled target (D-3 v3.54) as your "
        "identity: an explanation/v1 record, landing as targets/<id>/explanation/<sha256>.yaml, "
        "named for the bytes you send. `author` must be your pseudonym (403 author-not-bearer). "
        "Refused, nothing opened: 400 record-invalid, 409 explanation-root-unproved, 400 "
        "explanation-statement-unknown, 409 explanation-hash-differs (against graph.json), 409 "
        "record-not-head (supersedes is not the chain's head; null starts one). No tool signs.",
        params(
            {
                "target_id": ID_PARAM,
                "record": {
                    **RECORD_PARAM,
                    "description": "The explanation/v1 record: its YAML text, written byte for "
                    "byte, or an object.",
                },
            },
            ("target_id", "record"),
        ),
        submit_explanation,
        write=True,
    ),
    # F39-T2 (D-3, D-35 v3.56): an answer to one question about one line of an explanation.
    Tool(
        "submit_explanation_answer",
        "File an answer to one question about one line of a settled target's explanation video "
        "(D-3 v3.56) as your identity: an explanation-answer/v1 record, landing as "
        "targets/<id>/explanation/answers/<sha256>.yaml, named for the bytes you send. `author` "
        "must be your pseudonym (403 author-not-bearer). Refused, nothing opened: 400 "
        "record-invalid, 400 answer-structure, 409 explanation-root-unproved, 400 "
        "explanation-statement-unknown, 409 explanation-hash-differs (against graph.json), 409 "
        "answer-explanation-absent, 400 answer-row-unknown (`at` is not a row of a merged "
        "version), 409 answer-supersedes-unknown, 409 answer-fork.",
        params(
            {
                "target_id": ID_PARAM,
                "record": {
                    **RECORD_PARAM,
                    "description": "The explanation-answer/v1 record: its YAML text, written "
                    "byte for byte, or an object.",
                },
            },
            ("target_id", "record"),
        ),
        submit_explanation_answer,
        write=True,
    ),
)
