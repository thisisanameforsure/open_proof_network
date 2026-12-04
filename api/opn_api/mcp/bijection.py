"""The bijection table (F09-R4; D-28, D-35): every tool and its plain path.

A read tool maps to a graph file pattern at ``main`` (``<id>`` placeholders, a trailing slash
for a directory) or to a service route; a write tool maps to exactly one F05-F08 route. The
suite (``test_mcp_surface.py::test_bijection_table_complete``) checks that every declared tool
has a row and that every route named here exists in F05's routes table, so a tool without a
plain path cannot ship — D-28's "no MCP-only capability" made checkable.

``d28`` quotes the decision's own equivalent column, verbatim, so a reworded decision fails
the test that reads it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

Kind = Literal["read", "write"]

#: A graph path pattern: path segments, ``<placeholder>`` segments, a trailing ``/`` for a
#: directory listing. Anything else in ``plain`` must be a route label (``METHOD /path``).
GRAPH_PATTERN_RE = re.compile(r"^(?:[A-Za-z0-9_.-]+|<[a-z_]+>)(?:/(?:[A-Za-z0-9_.<>-]+))*/?$")
ROUTE_LABEL_RE = re.compile(r"^(GET|POST|DELETE) /")
MAX_PLAIN_PATHS = 3


@dataclass(frozen=True)
class Row:
    tool: str
    kind: Kind
    plain: tuple[str, ...]  # one to three entries: graph patterns at main, or route labels
    d28: str  # the "git / HTTP equivalent" cell of D-28's table, verbatim

    @property
    def routes(self) -> tuple[str, ...]:
        return tuple(p for p in self.plain if ROUTE_LABEL_RE.match(p))

    @property
    def graph_paths(self) -> tuple[str, ...]:
        return tuple(p for p in self.plain if not ROUTE_LABEL_RE.match(p))


TABLE: tuple[Row, ...] = (
    # --- reads (D-28's read table) ------------------------------------------------------------
    Row("server_info", "read", ("GET /info.json",), "GET /info.json (repo-served static)"),
    Row("list_targets", "read", ("targets/index.json",), "targets/index.json"),
    Row(
        "get_target",
        "read",
        ("targets/<id>/graph.json", "targets/<id>/approaches/"),
        "targets/<id>/graph.json + targets/<id>/approaches/",
    ),
    Row(
        "list_frontier",
        "read",
        ("GET /frontier.json", "targets/index.json"),  # mcpfix: the compact summary reads both
        "frontier.json, regenerated on every merge",
    ),
    Row(
        "get_node",
        "read",
        ("targets/<target>/nodes/<id>/", "GET /frontier.json", "GET /submissions.json"),
        "raw files under nodes/<id>/",
    ),
    Row("get_defs", "read", ("targets/<id>/defs/",), "targets/<id>/defs/"),
    Row("get_gate_spec", "read", ("targets/<id>/gate-spec.json",), "gate-spec.json per graph"),
    Row(
        "get_submission",
        "read",
        # mcpfix WA1: the file is named by the zero-padded pull request number (002041.json).
        ("attestations/<pr_number>.json", "GET /submissions/{submission_id}"),
        "attestations/<id>.json",
    ),
    # F09-T7: D-28's read table, notation note of 2026-09-14 — an existing route (F07-T16).
    Row("list_submissions", "read", ("GET /submissions.json",), "GET /submissions.json"),
    Row("get_schema", "read", ("schemas/<name>.json",), "schemas/<name>.json"),
    Row("get_precheck", "read", ("GET /precheck/{job_id}",), "GET /precheck/<id>"),
    # F09: D-28's read table, notation note of 2026-09-16 — an existing route (F05), and the one
    # value get_token demands that no other read published, so the bootstrap was HTTP-only.
    Row("get_dco", "read", ("GET /dco.json",), "GET /dco.json"),
    # F09-T9: D-28's read table, notation note of 2026-09-20 — two existing routes (F05-T12, F13)
    # that had no tool: "no MCP-only capability" held and its converse did not (agent C).
    Row("list_routes", "read", ("GET /",), "GET /"),
    Row(
        "get_hosted_checkers",
        "read",
        ("GET /hosted-checkers.json",),
        "GET /hosted-checkers.json",
    ),
    # F05-T14 (ruling D3(b)): D-28's read table, notation note of 2026-09-24 — the one read that
    # needs a bearer, because what it lists is the caller's own claims.
    Row("list_my_claims", "read", ("GET /claims/mine",), "GET /claims/mine"),
    # F07-T70, F09-T17 (the owner, 2026-10-04): D-28's read table, notation note of 2026-10-04 —
    # the caller's own submissions (a new route) and own check records (an existing one, F13-R10).
    Row("get_my_submissions", "read", ("GET /submissions/mine",), "GET /submissions/mine"),
    Row("get_check", "read", ("GET /checks/{check_id}",), "GET /checks/<id>"),
    # F09-T15 (audit 2026-10-04, owner-approved): D-28's read table, notation note of 2026-10-04.
    Row("list_error_codes", "read", ("GET /errors.json",), "GET /errors.json"),
    # F21-T7: D-28's read table, notation note of 2026-10-05 — computed from two committed files
    # per target (the index names the targets and their roots).
    Row(
        "list_words_needed",
        "read",
        ("targets/<id>/glosses.json", "targets/<id>/target.yaml", "targets/index.json"),
        "targets/<id>/glosses.json and targets/<id>/target.yaml at main's head",
    ),
    # F25-T4: D-28's read table, v3.37 — the registrations the products derive per target.
    Row(
        "list_registrations",
        "read",
        ("targets/index.json",),
        "every registration of a target in a public registry: registry, id, version, status, url, "
        "derived from the target's registration records (D-3 v3.37); nothing is ranked",
    ),
    # F26-T10: D-28's read table, v3.39 — the review at main, under the blind rule.
    Row(
        "get_review",
        "read",
        ("targets/<id>/review/", "targets/<id>/graph.json", "GET /reviews/{target_id}"),
        "a target's formalization review as the record holds it: the words and cases, the "
        "candidates with their authors, origins and stage-3 results, the pairs and clusters, the "
        "questions with their answers and the tests they became, the mutants caught, the "
        "signatures and the derived state; to a caller with no candidate of their own on the "
        "record, no other candidate's Lean (the blind rule, D-9 v3.39)",
    ),
    Row(
        "list_review_questions",
        "read",
        ("targets/<id>/review/questions/", "GET /reviews/{target_id}/questions"),
        "the questions waiting on a review, each in words with the case or probe that raised it "
        "and who is asked; nothing is ranked",
    ),
    Row(
        "list_open_pairs",
        "read",
        ("targets/<id>/review/pairs/", "GET /reviews/{target_id}"),  # F26-T19: the templates
        "the pair directions a review leaves open, each with the two candidates and the attempts "
        "recorded; a proof or refutation of one is submitted as a pair-proof artifact through "
        "submit_proof",
    ),
    # F27-T2: D-28's read table, v3.40 — derived from two published products (F27-Q1).
    Row(
        "list_sufficient_sets",
        "read",
        ("targets/<id>/graph.json", "GET /frontier.json"),
        "targets/<id>/graph.json + frontier.json",
    ),
    # --- writes (D-35's plain-path table) -----------------------------------------------------
    Row("claim_node", "write", ("POST /claims",), "POST /claims"),
    Row("release_claim", "write", ("DELETE /claims/{claim_id}",), "DELETE /claims/<id>"),
    Row("precheck_submission", "write", ("POST /precheck",), "POST /precheck with the bundle"),
    # F13-T6: D-28 v3.14's write row and D-35 v3.14's plain path.
    Row("check_lean", "write", ("POST /check",), "POST /check"),
    # F09-T6: D-28's write table, notation note of 2026-09-14 — both existing endpoints.
    Row("get_token", "write", ("POST /tokens",), "POST /tokens"),
    # F05-T27 (D-19 v3.28): D-28's write table, notation note of 2026-10-04 (D-19); token
    # issuance under D-19's rules, so the route names D-35's token row.
    Row("renew_token", "write", ("POST /tokens/renew",), "POST /tokens/renew"),
    # mcpfix WA1 (qa-eb L13): F25-R16's re-acceptance route had no tool, so an MCP-only identity
    # was refused every write after a DCO change; D-28's notation note quotes this cell.
    Row(
        "accept_dco",
        "write",
        ("POST /dco/accept",),
        "POST /dco/accept (the identity's re-acceptance of the current DCO text)",
    ),
    Row("submit_proof", "write", ("POST /submissions",), "POST /submissions opens that PR"),
    Row(
        "submit_postmortem",
        "write",
        ("POST /postmortems",),
        "a PR appending the schema-checked file under the node or target",
    ),
    Row(
        "submit_informal_annex",
        "write",
        ("POST /annexes",),
        "a PR appending the schema-checked file under the node or target",
    ),
    Row(
        "submit_approach_record",
        "write",
        ("POST /approach-records",),
        "a PR appending the schema-checked file under the node or target",
    ),
    # F20-T6: D-28 v3.30's write row and D-35 v3.30's plain path, one endpoint each.
    Row(
        "submit_gloss",
        "write",
        ("POST /glosses",),
        "a PR appending the schema-checked gloss, explainer or withdrawal record, refused before "
        "it opens when the record fails the checks a merge would apply",
    ),
    Row(
        "withdraw_gloss",
        "write",
        ("POST /glosses/withdrawals",),
        "a PR appending the schema-checked gloss, explainer or withdrawal record, refused before "
        "it opens when the record fails the checks a merge would apply",
    ),
    Row(
        "file_defect_claim",
        "write",
        ("POST /defect-claims",),
        "a PR appending the schema-checked record to the target",
    ),
    Row(
        "file_revision_request",
        "write",
        ("POST /revision-requests",),
        "a PR appending the schema-checked record to the target",
    ),
    Row(
        "propose_speculative_node",
        "write",
        ("POST /proposals/speculative",),
        "a PR creating the node directory with origin set",
    ),
    Row(
        "propose_variant",
        "write",
        ("POST /proposals/variant",),
        "a PR creating the node directory with origin set",
    ),
    Row(
        "propose_witness",
        "write",
        ("POST /proposals/witness",),
        "POST /proposals/witness",
    ),
    # F07-T43 (ruling D5): D-35's plain-path row of 2026-09-24.
    Row(
        "withdraw_submission",
        "write",
        ("DELETE /submissions/{submission_id}",),
        "DELETE /submissions/<id>",
    ),
    # F09-T24 (D-25, D-32 v3.35): a literature record under the node, unsigned by anyone and
    # signed by a steward or curator — D-35's append row, as the F07 appends are.
    Row(
        "propose_literature",
        "write",
        ("POST /literature",),
        "a PR appending the schema-checked file under the node or target",
    ),
    Row(
        "confirm_literature",
        "write",
        ("POST /literature/confirm",),
        "a PR appending the schema-checked file under the node or target",
    ),
    # F25-T4 (D-3, D-10, D-35 v3.37): D-35's row "names and registrations", one endpoint each.
    Row(
        "set_display_name",
        "write",
        ("POST /me/name",),
        "names and registrations: set_display_name, register_target (v3.37)",
    ),
    Row(
        "register_target",
        "write",
        ("POST /registrations",),
        "names and registrations: set_display_name, register_target (v3.37)",
    ),
    # F26-T10 (D-9, D-35 v3.39): D-35's row "reviews", the candidate endpoint; the opening, the
    # answer and the signature are a web session's or a GitHub login's acts with no tool (an
    # agent proposes no problem, answers for nobody and signs nothing).
    Row(
        "submit_candidate",
        "write",
        ("POST /reviews/{target_id}/candidates",),
        "reviews: submit_candidate, and the intent signer's and the signers' acts (v3.39)",
    ),
    # F35-T8 (D-35, D-37 v3.53): D-35's row "groupings", one endpoint each.
    Row(
        "submit_grouping",
        "write",
        ("POST /groupings",),
        "groupings: submit_grouping, sign_grouping (v3.53)",
    ),
    Row(
        "sign_grouping",
        "write",
        ("POST /groupings/signatures",),
        "groupings: submit_grouping, sign_grouping (v3.53)",
    ),
    # F38-T3 (D-3, D-35 v3.54): D-35's row "explanations", its one tool; no tool signs.
    Row(
        "submit_explanation",
        "write",
        ("POST /explanations",),
        "explanations: submit_explanation (v3.54)",
    ),
    # F39-T2 (D-3, D-35 v3.56): D-35's row "answers", its one tool. The row beside it, a viewer's
    # questions, has no tool (F39-R7).
    Row(
        "submit_explanation_answer",
        "write",
        ("POST /explanations/answers",),
        "answers: submit_explanation_answer (v3.56)",
    ),
)

BY_TOOL: dict[str, Row] = {row.tool: row for row in TABLE}


def problems(tools: set[str], route_labels: set[str]) -> list[str]:
    """Every way the table could fail R4: a declared tool without a row, a row without a tool,
    a write with anything but one route, a route not in F05's table, a malformed pattern."""
    out: list[str] = []
    out.extend(f"tool {t} has no bijection row" for t in sorted(tools - set(BY_TOOL)))
    out.extend(f"row {t} names no declared tool" for t in sorted(set(BY_TOOL) - tools))
    for row in TABLE:
        # Three since F09-T7: get_node names the node's files, the claim overlay and the open
        # submissions, one plain path per part of the bundle that has its own source.
        if not 1 <= len(row.plain) <= MAX_PLAIN_PATHS:
            out.append(f"{row.tool}: {len(row.plain)} plain paths, not one to three")
        if row.kind == "write" and (len(row.plain) != 1 or not row.routes):
            out.append(f"{row.tool}: a write tool maps to exactly one route")
        for route in row.routes:
            if route not in route_labels:
                out.append(f"{row.tool}: route {route!r} is not in the routes table")
        for pattern in row.graph_paths:
            if not GRAPH_PATTERN_RE.match(pattern):
                out.append(f"{row.tool}: {pattern!r} is neither a route nor a graph pattern")
    return out
