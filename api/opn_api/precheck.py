"""Precheck jobs (F06-R1, R2, R3, R5, R8, R9, R10; D-19, D-28, D-35).

``POST /precheck`` validates a bundle against the node at the graph's ``main``, records a job,
and hands it to the scratch repo through the ``GitHost`` seam. ``GET /precheck/<id>`` reports
the job, advancing its state by looking at the run when it is not yet terminal (Q3: polling on
read, so the service stays stateless and holds no inbound webhook secret).

The tutorial node is the one route a caller may use without a token, because proving it is the
account-free identity proof of D-19 and requiring a token first would be circular (Q2). Such a
job carries a single-use nonce, which F06-T4 exchanges for a write token.

Job state: ``queued`` -> ``running`` -> ``done`` | ``error``, and ``expired`` once the result is
older than the retention window (R5). Terminal states never change again.
"""

from __future__ import annotations

import io
import json
import logging
import secrets
import time
import zipfile
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, Literal

import yaml
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from opn_api import auth, bundles, frontier, pending, ratelimit, sshsig
from opn_api import clock as clockmod
from opn_api import identity as identitymod
from opn_api.app import ApiError, host_budget_refusal
from opn_api.githost import GitHostError, RateLimitError, WorkflowRun
from opn_gate import attestation, closing, context, layout, postmerge, schemas, signer
from opn_gate import graph as graphmod
from opn_gate.paths import ALTERNATE_SUFFIX, Claim

if TYPE_CHECKING:
    from opn_api.app import Context
    from opn_api.bundles import Bundle
    from opn_api.store import Submission

log = logging.getLogger(__name__)

State = Literal["queued", "running", "done", "error", "expired"]
TERMINAL: frozenset[str] = frozenset({"done", "error", "expired"})
RESULT_RETENTION_DAYS = 30  # R5
NONCE_BYTES = 24
KEY_JOB = "job#"
JOB_FILE = "job.json"
BUNDLE_DIR = "bundle"
RESULT_FILE = "result.json"
MAX_RESULT_BYTES = 1024 * 1024  # §6: a result is capped at 1 MiB
SERVICE_KIND = "service"
EXPECTED_RUNNER = "hosted"  # R6: the job runs on a hosted runner and says so


@dataclass(frozen=True)
class Job:
    """A precheck job record (R3). ``identity_id`` is None exactly for anonymous tutorial jobs."""

    id: str
    node_id: str
    target_id: str
    statement_hash: str
    graph_commit: str
    bundle_digest: str
    created: str
    state: State = "queued"
    identity_id: str | None = None
    nonce: str | None = None
    nonce_consumed: bool = False
    run_id: str | None = None
    run_url: str | None = None
    result: dict[str, Any] | None = None
    error: str | None = None
    #: F06-T10: ``{pr_number, pr_url, head_sha}`` when the node exists only in an open proposal
    #: whose gate is green and the job runs at that proposal's head; ``None`` for a node on main.
    proposal: dict[str, Any] | None = None
    #: F07-T53: ``[{path, sha256}]`` for each witness the bundle carried for a partial's holes
    #: (path under the node), so the served result can say which of them the pinned gate did
    #: not check; ``None`` for a bundle that carried none, and for a job stored before this.
    carried: list[dict[str, str]] | None = None
    #: F32-R9: ``[{path, sha256}]`` for each proof the bundle carried for a partial's holes, as
    #: ``carried`` is for witnesses; ``None`` for a bundle that carried none, and for an older job.
    carried_proofs: list[dict[str, str]] | None = None
    #: F25-R3 (D-23 v3.37): the ``automation`` block offered with the request, validated, or
    #: ``None`` — not required here (F25-Q14), required of the submission (F25-R2).
    automation: dict[str, Any] | None = None

    @property
    def anonymous(self) -> bool:
        return self.identity_id is None

    @property
    def claim(self) -> Claim:
        return Claim(self.target_id, self.node_id)

    def expired_at(self, now: datetime) -> bool:
        """R5: results are served for the retention window, then the body is dropped."""
        if self.state != "done":
            return False
        return clockmod.parse(self.created) + timedelta(days=RESULT_RETENTION_DAYS) <= now

    def as_dict(self, now: datetime, *, include_nonce: bool = False) -> dict[str, Any]:
        """The response body. The nonce is returned once, at creation, and never again (R2)."""
        state: State = "expired" if self.expired_at(now) else self.state
        out: dict[str, Any] = {
            "id": self.id,
            "node_id": self.node_id,
            "target_id": self.target_id,
            "state": state,
            "created": self.created,
            "graph_commit": self.graph_commit,
            "bundle_digest": self.bundle_digest,
            "authenticated": not self.anonymous,
            "automation": self.automation,
        }
        if state == "done":
            out["result"] = self.result
            note = carried_note(self.result, self.carried)
            if note is not None:
                out["carried_witnesses"] = note
            proofs_note = carried_proofs_note(self.result, self.carried_proofs)
            if proofs_note is not None:
                out["carried_proofs"] = proofs_note
        if state == "error":
            out["error"] = self.error
            out["run_url"] = self.run_url
        if state == "expired":
            out["message"] = f"results are served for {RESULT_RETENTION_DAYS} days"
        if include_nonce and self.nonce:
            out["nonce"] = self.nonce
        if self.proposal:
            out["proposal"] = {**self.proposal, "message": proposal_message(self.proposal)}
        # The scratch repo is public, so a submitter learns that before they submit again (§7).
        out["public"] = True
        return out


def unchecked_witnesses(result: Any, carried: list[dict[str, str]] | None) -> list[str]:
    """F07-R23: of the witnesses a bundle carried (``[{path, sha256}]``), the paths the job's
    result does not name as checked, byte for byte, on a hole (``holes[].witness``). A gate
    pinned before R23 names none: it does not read the files."""
    return _unchecked_on_holes(result, carried, "witness")


def unchecked_proofs(result: Any, carried: list[dict[str, str]] | None) -> list[str]:
    """F32-R9: of the proofs a bundle carried (``[{path, sha256}]``), the paths the job's result
    does not name as checked, byte for byte, on a hole (``holes[].proof``, which the gate writes
    once steps 4 to 8 passed on the proof). A gate pinned before F32 names none."""
    return _unchecked_on_holes(result, carried, "proof")


def _unchecked_on_holes(result: Any, carried: list[dict[str, str]] | None, key: str) -> list[str]:
    holes = result.get("holes") if isinstance(result, dict) else None
    checked = {
        str(found.get("path")): str(found.get("sha256"))
        for found in (
            hole.get(key)
            for hole in (holes if isinstance(holes, list) else [])
            if isinstance(hole, dict)
        )
        if isinstance(found, dict) and found.get("checked") is True
    }
    return [w["path"] for w in carried or [] if checked.get(w["path"]) != w["sha256"]]


def carried_note(result: Any, carried: list[dict[str, str]] | None) -> dict[str, Any] | None:
    """F07-T53: what a passing precheck says of carried witnesses its gate did not check, or
    ``None`` when there is nothing to say (none carried, all checked, or the verdict is not a
    pass, whose diagnostic is the news). A target reaches R23 at its re-pin; until then its
    gate passes the bundle without reading those files, and a ``pass`` with no word about them
    would read as a pass of them."""
    if not carried or not isinstance(result, dict) or result.get("verdict") != "pass":
        return None
    unchecked = unchecked_witnesses(result, carried)
    if not unchecked:
        return None
    return {
        "unchecked": unchecked,
        "checked": [w["path"] for w in carried if w["path"] not in unchecked],
        "message": (
            "this precheck passed without checking the carried witness "
            + ", ".join(unchecked)
            + ": the gate this target pins does not read a partial's carried witnesses yet "
            "(F07-R23 reaches a target at its re-pin). POST /submissions refuses this bundle "
            "(400 hole-witness-unchecked); submit the partial without the witness files and "
            "send each hole's witness through POST /proposals/witness once the hole exists"
        ),
    }


def carried_proofs_note(result: Any, carried: list[dict[str, str]] | None) -> dict[str, Any] | None:
    """F32-R9 (as F07-T53's ``carried_witnesses``): what a passing precheck says of carried proofs
    its gate did not check, or ``None`` when there is nothing to say (none carried, all checked,
    or the verdict is not a pass, whose diagnostic is the news)."""
    if not carried or not isinstance(result, dict) or result.get("verdict") != "pass":
        return None
    unchecked = unchecked_proofs(result, carried)
    if not unchecked:
        return None
    return {
        "unchecked": unchecked,
        "checked": [p["path"] for p in carried if p["path"] not in unchecked],
        "message": (
            "this precheck passed without checking the carried proof "
            + ", ".join(unchecked)
            + ": the gate this target pins does not check a partial's carried proofs yet "
            "(F32 reaches a target at its re-pin). POST /submissions refuses this bundle "
            "(400 hole-proof-unchecked); submit the partial without the .proof files and prove "
            "each hole once it exists"
        ),
    }


def proposal_message(proposal: dict[str, Any]) -> str:
    """F06-T10: what a job run at a proposal's head tells the contributor."""
    return (
        f"this precheck ran against pull request #{proposal.get('pr_number')}, which proposes "
        f"the node, at its head commit {str(proposal.get('head_sha'))[:12]}; the node is not "
        "on main yet, so submit with this job once that pull request has merged (the attestation "
        "stays valid while the statement is unchanged and it is within the graph's age limit)"
    )


def new_nonce() -> str:
    return secrets.token_urlsafe(NONCE_BYTES)


def store_key(job_id: str) -> str:
    return KEY_JOB + job_id


# --- the node this job is about ------------------------------------------------------------------


def facts_of(target_id: str, node: dict[str, Any]) -> dict[str, Any]:
    """One ``graph.json`` row as the facts the routes act on (F05-T9): where it lives, what it
    states, and where it stands — status, cause and dependencies, and whether a proof landed."""
    cause = node.get("cause")
    return {
        "target_id": target_id,
        "statement_hash": str(node["statement_hash"]),
        "tutorial": bool(node["tutorial"]),
        "status": str(node["status"]) if node.get("status") is not None else None,
        "cause": str(cause) if cause is not None else None,
        "deps": [str(d) for d in node.get("deps") or []],
        "proof_commit": node.get("proof_commit"),
        # F31-R3, R5 (D-14 v3.47): the shelving the products derived onto the row, or None; a
        # row rendered before graph/v15 has no key and reads as unshelved.
        "shelved": dict(node["shelved"]) if isinstance(node.get("shelved"), dict) else None,
    }


def node_facts(ctx: Context, node_id: str) -> dict[str, Any]:
    """The node as the graph's ``main`` has it: its target, statement hash, whether it is the
    tutorial node, and its status, cause, dependencies and proof commit. Read from the committed
    ``graph.json`` files rather than a checkout, because the service holds no copy of the graph
    (D-35).

    The graph comes first because it is the only product that says where a node *stands*: the
    frontier lists open nodes alone, so a proved node (the tutorial node, normally — D-19) and a
    blocked one are both simply absent from it. A node the frontier lists but no ``graph.json``
    row carries is still served from its frontier entry, with no status to act on.
    """
    for target_id, nodes in graph_doc(ctx).items():
        for node in nodes:
            if node["node_id"] == node_id:
                return facts_of(target_id, node)
    for entry in frontier.committed_frontier(ctx)["entries"]:
        if entry["node_id"] == node_id:
            return {
                "target_id": str(entry["target_id"]),
                "statement_hash": str(entry["statement_hash"]),
                "tutorial": bool(entry["tutorial"]),
                "status": None,
                "cause": None,
                "deps": [],
                "proof_commit": None,
                "shelved": None,
            }
    raise pending.unknown_node(ctx, node_id)


def facts_or_proposal(
    ctx: Context, node_id: str
) -> tuple[dict[str, Any], pending.GreenProposal | None]:
    """F06-T10: ``node_facts``, or — for a node that exists only in an open proposal whose gate
    is green — the facts of the node as that proposal's head commit has it, with the proposal.
    Every other answer ``node_facts`` gives stands, ``409 node-pending`` included."""
    try:
        return node_facts(ctx, node_id), None
    except ApiError as exc:
        if exc.code != "node-pending":
            raise
        found = pending.green_proposal(ctx, node_id)
        if found is None:
            raise
    return proposal_facts(ctx, found), found


def proposal_facts(ctx: Context, found: pending.GreenProposal) -> dict[str, Any]:
    """A proposed node's facts, in ``facts_of``'s shape. It has no status yet; when a dependency
    its ``META.yaml`` declares is not proved, it would merge ``blocked``, and says so, so the
    precheck is refused as ``check_open`` refuses a blocked node on main (F06-T6)."""
    try:
        meta = yaml.safe_load(found.meta or "") or {}
    except yaml.YAMLError:
        meta = {}
    deps = meta.get("deps") if isinstance(meta, dict) else None
    facts: dict[str, Any] = {
        "target_id": found.submission.target_id,
        "statement_hash": found.statement_hash,
        "tutorial": False,
        "status": None,
        "cause": None,
        "deps": [str(d) for d in deps] if isinstance(deps, list) else [],
        "proof_commit": None,
    }
    if facts["deps"] and unproved_deps(facts, graph_doc(ctx)):
        facts["status"] = "blocked"
    return facts


TARGETS_INDEX = "targets/index.json"


def index_doc(ctx: Context) -> dict[str, Any]:
    """``targets/index.json`` at ``main``, through the same committed-file cache as every other
    product: absent or unreachable with no good copy is the cache's ``503 graph-unreachable``."""
    doc = json.loads(frontier.committed(ctx, TARGETS_INDEX))
    return doc if isinstance(doc, dict) else {}


def graph_doc(ctx: Context) -> dict[str, list[dict[str, Any]]]:
    """Every target's nodes, from the committed ``targets/<id>/graph.json`` files, read
    concurrently first (graph-doc-serial: 443 targets in series outran the Lambda's 29 s)."""
    out: dict[str, list[dict[str, Any]]] = {}
    targets = index_doc(ctx).get("targets", [])
    frontier.prefetch(ctx, [f"targets/{t['target_id']}/graph.json" for t in targets])
    for target in targets:
        target_id = str(target["target_id"])
        doc = json.loads(frontier.committed(ctx, f"targets/{target_id}/graph.json"))
        out[target_id] = list(doc.get("nodes", []))
    return out


def tutorial_nodes(ctx: Context) -> list[str]:
    """The tutorial node of every graph as ``<target>/<node>`` (D-27), read from the committed
    ``graph.json`` rows marked ``tutorial: true``. The frontier cannot say: it lists open nodes
    only, and the tutorial node is normally proved."""
    return sorted(
        f"{target_id}/{node['node_id']}"
        for target_id, nodes in graph_doc(ctx).items()
        for node in nodes
        if node.get("tutorial")
    )


#: F14-T39: the target whose graph is asked first for the tutorial node's name.
TUTORIAL_TARGET = "tutorial"


def named_tutorial_nodes(ctx: Context) -> list[str]:
    """F14-T39: what the MCP's words call the tutorial node, for naming alone. The target called
    ``tutorial`` is read first and is enough when its graph marks a node; otherwise every graph is
    read (``tutorial_nodes``). A cold handshake read 826 files for one name. It can name fewer
    nodes than ``tutorial_nodes`` when another target marks one as well, so it decides nothing:
    whether a node is the tutorial is its own row's flag (``facts_of``)."""
    if any(t.get("target_id") == TUTORIAL_TARGET for t in index_doc(ctx).get("targets", [])):
        doc = json.loads(frontier.committed(ctx, f"targets/{TUTORIAL_TARGET}/graph.json"))
        found = [n["node_id"] for n in doc.get("nodes", []) if n.get("tutorial")]
        if found:
            return sorted(f"{TUTORIAL_TARGET}/{node_id}" for node_id in found)
    return tutorial_nodes(ctx)


def unproved_deps(facts: dict[str, Any], graph: dict[str, list[dict[str, Any]]]) -> list[str]:
    """The node's dependencies that are not ``proved`` in its target's graph — the ones that
    block it, as the gate derives ``blocked`` (a refuted dependency is one of them; a dependency
    the graph does not carry cannot be taken as proved)."""
    statuses = {str(n["node_id"]): n.get("status") for n in graph.get(facts["target_id"], [])}
    return [dep for dep in facts.get("deps") or [] if statuses.get(dep) != "proved"]


def open_witness(ctx: Context, node_id: str) -> dict[str, Any] | None:
    """F06-T13 (testers 2026-10-01, A14): the open witness pull request the service opened for
    ``node_id``, as ``details.pending`` names it, or ``None``. Found as ``annex-pending`` finds an
    open annex (F06-T8): the service's own open records, no host call."""
    for found in ctx.store.list_open_submissions():
        if found.kind == "witness" and found.node_id == node_id:
            return {
                "kind": found.kind,
                "id": found.id,
                "pr_number": found.pr_number,
                "pr_url": found.pr_url,
            }
    return None


def merged_witness(ctx: Context, node_id: str) -> dict[str, Any] | None:
    """mcpfix (verifier VC, item 2): a witness for ``node_id`` that merged and is not in the
    products yet, as ``{pr_number, merged_at, retry_after_s}``; ``None`` when there is none or the
    products already carry it. Read from the service's own records of recent merges."""
    from opn_api import pending  # noqa: PLC0415 — pending imports this module

    for found in reversed(pending.recent_merges(ctx)):
        if (
            found.kind == "witness"
            and found.node_id == node_id
            and pending.awaits_render(ctx, found)
        ):
            return {
                "pr_number": found.pr_number,
                "merged_at": found.closed,
                "retry_after_s": pending.products_retry_after_s(ctx, found.closed),
            }
    return None


def blocked_error(
    node_id: str,
    facts: dict[str, Any],
    graph: dict[str, list[dict[str, Any]]],
    *,
    pending_witness: dict[str, Any] | None = None,
    merged: dict[str, Any] | None = None,
) -> ApiError:
    """The one ``409 node-blocked`` every route gives a blocked node (F05-T9, F06-T6): the cause
    and the unproved dependencies, in the message and as ``details``, and the way out where the
    service offers one — a hole blocked ``witness-missing`` takes ``POST /proposals/witness``,
    unless a witness for it is already open (``pending_witness``, F06-T13), which is named
    instead, in the message and as ``details.pending``."""
    cause = facts.get("cause")
    unproved = unproved_deps(facts, graph)
    if unproved:
        why = "it waits on unproved dependencies: " + ", ".join(unproved)
        if cause == graphmod.CAUSE_DEP_REFUTED:
            why += (
                f" (cause {cause}: a refuted dependency cannot be proved as it stands; "
                "a curator has to act, D-12)"
            )
        elif cause:
            why += f" (cause {cause})"
    elif cause == graphmod.CAUSE_WITNESS_MISSING and merged is not None:
        why = (
            f"cause {cause}: its witness merged as pull request #{merged['pr_number']} at "
            f"{merged['merged_at']} and the products do not show it yet (they usually land about "
            f"fourteen minutes after a merge); retry in about {merged['retry_after_s']} s"
        )
    elif cause == graphmod.CAUSE_WITNESS_MISSING and pending_witness is not None:
        why = (
            f"cause {cause}: its witness slot is empty, and a witness for it is open as pull "
            f"request #{pending_witness['pr_number']}; precheck again once it has merged and "
            "the products are rendered"
        )
    elif cause == graphmod.CAUSE_WITNESS_MISSING:
        why = (
            f"cause {cause}: its witness slot is empty, and a witness goes in through "
            "POST /proposals/witness (F08-R5) before the node opens"
        )
    elif cause:
        why = f"cause {cause}"
    else:
        why = "the graph names no cause and no unproved dependency"
    return ApiError(
        409,
        "node-blocked",
        f"{node_id} is blocked: {why}",
        details={
            "status": "blocked",
            "cause": cause,
            "unproved_deps": unproved,
            # F06-T13: only when there is one, so every other refusal keeps its shape
            **(
                {"pending": pending_witness} if pending_witness is not None and not unproved else {}
            ),
            **(
                {"merged_witness": merged, "retry_after_s": merged["retry_after_s"]}
                if merged is not None and not unproved
                else {}
            ),
        },
    )


class _GraphAtMain:
    """``context.Reader`` over the graph at ``main``, for the one listing ``replacement_of``
    needs; a host error propagates, and ``replacement_of`` turns it into ``None``."""

    def __init__(self, ctx: Context) -> None:
        self.ctx = ctx

    def read(self, path: str) -> bytes | None:
        return frontier.committed(self.ctx, path)

    def listdir(self, path: str) -> list[str]:
        settings = self.ctx.settings
        return list(
            self.ctx.githost.list_dir(settings.graph_repo, settings.graph_branch, path) or []
        )


def replacement_of(ctx: Context, target_id: str, node_id: str) -> str | None:
    """F05-T11: the node a superseded one was replaced by, or ``None`` when the graph does not
    say. ``opn-gate revise`` writes it as ``reference`` on the old node's ``superseded`` status
    record (D-8), and no product carries it, so the service reads the newest such record at
    ``main``. Best effort by design: this only ever decorates a refusal that stands without it,
    so a host that cannot list or serve the record yields ``None``, never an error.

    F08-T33 (D-18 v3.27): a status record a curator has withdrawn is absent, as the gate reads it
    (``records.load_node_status``), by the bundle's own rule (``context.withdrawn_names``)."""
    path = f"targets/{target_id}/nodes/{node_id}/status"
    try:
        gone = context.withdrawn_names(_GraphAtMain(ctx), target_id, node_id, "status")
        names = ctx.githost.list_dir(ctx.settings.graph_repo, ctx.settings.graph_branch, path)
        for name in sorted((n for n in names or [] if n.endswith(".yaml")), reverse=True):
            if name in gone:
                continue
            doc = yaml.safe_load(frontier.committed(ctx, f"{path}/{name}"))
            if isinstance(doc, dict) and doc.get("status") == "superseded":
                reference = doc.get("reference")
                return str(reference) if reference else None
    except (GitHostError, ApiError, yaml.YAMLError) as exc:
        log.warning("%s: no replacement read for %s: %s", path, node_id, exc)
    return None


def standing(ctx: Context, node_id: str, facts: dict[str, Any]) -> dict[str, Any]:
    """The ``details`` of a refusal on a node that is not open: its status, and for a superseded
    node the one that replaced it (null otherwise, and when the graph does not say)."""
    status = facts.get("status")
    replacement = (
        replacement_of(ctx, str(facts["target_id"]), node_id) if status == "superseded" else None
    )
    return {"status": status, "replacement": replacement}


def superseded_error(ctx: Context, node_id: str, facts: dict[str, Any]) -> ApiError:
    details = standing(ctx, node_id, facts)
    successor = details["replacement"]
    where = (
        f"; {successor} replaced it, and work continues there"
        if successor
        else "; its status record names the node that replaced it"
    )
    return ApiError(
        409,
        "node-superseded",
        f"{node_id} is superseded by a D-8 revision{where}. A proof of a replaced statement "
        "closes nothing.",
        details=details,
    )


def witness_awaits_render(ctx: Context, node_id: str, facts: dict[str, Any]) -> bool:
    """F06-T8: the products say ``witness-missing`` and ``main`` already carries a filled slot,
    so the witness merged and the post-merge job has not rendered yet. Read from the tree, not
    from a record: any merged witness counts, whoever opened its pull request. A host that
    cannot be read changes nothing (C7)."""
    if facts.get("cause") != graphmod.CAUSE_WITNESS_MISSING:
        return False
    path = f"targets/{facts['target_id']}/nodes/{node_id}/Witness.lean"
    try:
        raw = pending.optional_committed(ctx, path)
    except ApiError:
        return False
    return raw is not None and not layout.mentions_sorry(raw.decode("utf-8", "replace"))


def awaits_render(
    ctx: Context, node_id: str, what: str, details: dict[str, Any] | None = None
) -> ApiError:
    """The ``409 products-pending`` of F05-T13, for something merged that the products a job is
    pinned to do not carry yet."""
    return pending.products_pending(
        ctx,
        f"{what}; {pending.NOT_RENDERED}. Retry shortly.",
        {"node_id": node_id, **(details or {})},
    )


def shelved_error(node_id: str, facts: dict[str, Any]) -> ApiError:
    """F31-R5 (D-14 v3.47): the shared ``409 node-shelved`` for work on a statement a steward of
    the target or a curator has shelved, as the row says: the cause, who signed it, when, the
    record and the node whose record reaches it, in ``details.shelved`` exactly as the row and
    the bundle carry them (R3), so an agent reads one shape everywhere."""
    shelved = dict(facts.get("shelved") or {})
    where = (
        f" through {shelved.get('via')}'s record"
        if shelved.get("via") not in (None, node_id)
        else ""
    )
    return ApiError(
        409,
        "node-shelved",
        f"{node_id} is shelved{where} by {shelved.get('by')} on {shelved.get('date')}: "
        f"{shelved.get('cause')} — a steward's or curator's judgment that the statement does "
        "not serve the root (D-14 v3.47); nothing is accepted against it until a later record "
        "lifts the shelving. Its status is unchanged; work elsewhere",
        details={"node_id": node_id, "shelved": shelved},
    )


def check_open(ctx: Context, node_id: str, facts: dict[str, Any]) -> None:
    """F06-T6 (R1 amended): refuse a ``blocked`` node with the shared ``409 node-blocked``, and
    (F05-T11) a ``superseded`` one with ``409 node-superseded`` naming its replacement; F31-R5,
    a shelved one with ``409 node-shelved`` and the cause, before either, since a shelving is a
    person's judgment over whatever the derived status says.

    Nothing else is refused. A proved node stays precheckable — the tutorial node is normally
    proved, and its anonymous precheck is how D-19 mints every identity — and a node the graph
    carries no status for has nothing to refuse it on."""
    if facts.get("shelved"):
        raise shelved_error(node_id, facts)
    if facts.get("status") == "blocked":
        if witness_awaits_render(ctx, node_id, facts):
            raise awaits_render(ctx, node_id, f"{node_id}'s witness has merged")
        waiting = (
            open_witness(ctx, node_id)
            if facts.get("cause") == graphmod.CAUSE_WITNESS_MISSING
            else None
        )
        merged = (
            merged_witness(ctx, node_id)
            if waiting is None and facts.get("cause") == graphmod.CAUSE_WITNESS_MISSING
            else None
        )
        raise blocked_error(node_id, facts, graph_doc(ctx), pending_witness=waiting, merged=merged)
    if facts.get("status") == "superseded":
        raise superseded_error(ctx, node_id, facts)


def rendered_from(ctx: Context, target_id: str | None = None) -> str:
    """The graph commit the products were rendered from: what a job is pinned to (R3).

    F06-T7: with a target, the commit of that target's own ``graph.json`` — the document the node
    was found in — and the frontier's only when it names none. Each product is cached on its own
    entry, so a ``graph.json`` this process had never read is fetched new while ``frontier.json``
    is still inside its window; pinned to the frontier's commit, a job for a freshly merged node
    ran at a commit from before the merge and failed step 2 on the contributor's bundle."""
    if target_id is not None:
        doc = json.loads(frontier.committed(ctx, f"targets/{target_id}/graph.json"))
        own = doc.get("rendered_from")
        if isinstance(own, str) and own:
            return own
    commit = frontier.committed_frontier(ctx).get("rendered_from")
    if not isinstance(commit, str) or not commit:
        raise ApiError(503, "graph-unrendered", "the graph has no rendered_from commit to pin to")
    return commit


#: The file whose presence at a commit says the node exists there (F06-T14): what the node states.
NODE_STATEMENT = "Statement.lean"


def carries_node(ctx: Context, commit: str, target_id: str, node_id: str) -> bool | None:
    """F06-T14: whether the graph's tree at ``commit`` holds the node, read as its
    ``Statement.lean`` at that immutable commit; ``None`` when the host cannot say."""
    path = f"targets/{target_id}/nodes/{node_id}/{NODE_STATEMENT}"
    try:
        got = ctx.githost.fetch_raw(ctx.settings.graph_repo, commit, path, etag=None)
    except GitHostError as exc:
        log.warning("%s at %s: not probed: %s", path, commit[:12], exc)
        return None
    if got.status == 404:
        return False
    return True if got.status == 200 else None


def products_commit(ctx: Context, target_id: str) -> tuple[str, str] | None:
    """F06-T18: the commit at ``main`` that wrote the target's products and the newest commit
    there that touched its nodes, as ``(products, nodes)`` with ``nodes`` replaced by
    ``products`` when it is an ancestor of it; ``None`` when the host cannot say (C7)."""
    head = ctx.head
    if not head:
        return None
    repo = ctx.settings.graph_repo
    try:
        products = ctx.githost.last_commit(repo, head, f"targets/{target_id}/graph.json")
        nodes = ctx.githost.last_commit(repo, head, f"targets/{target_id}/nodes")
        if products is None:
            return None
        if nodes is None or nodes == products or ctx.githost.is_ancestor(repo, nodes, products):
            return products, products
    except GitHostError as exc:
        log.warning("%s's products commit at %s: not found: %s", target_id, head[:12], exc)
        return None
    if words_only(ctx, target_id, products, nodes):
        return products, products
    return products, nodes


#: The directories under a node whose files no hole plan reads (F06-T18, F-D6 of 2026-10-27): a
#: statement gloss and an explainer, with their signatures beneath them, and a literature record,
#: which says what is known about a statement and derives no node's status (F14-T29: one held
#: Reed's skeleton for 75 minutes, testers 2026-11-24); and, on the owner's ruling of 2026-11-25
#: ("an annex is just text", testers 2026-11-25 t883), an annex. A skeleton that *cites* an annex
#: the products commit lacks is still held, by ``check_cited_annex``, which names the merge it
#: waits on; one that cites none, or an older one, is not. Everything else under a node counts as
#: a change to it: the statement, ``META.yaml``, ``Proof.lean``, ``attempts/`` (a partial's holes
#: are coming) and the records that derive statuses (status, shelving, withdrawals, defects).
WORDS_DIRS = frozenset({"gloss", "explainer", "literature", "annex"})


def is_words(target_id: str, path: str) -> bool:
    """Whether ``path`` cannot change a hole plan on ``target_id``: outside its nodes, or a file
    inside a node's words directory (``nodes/<id>/gloss/...``, ``nodes/<id>/explainer/...``)."""
    prefix = f"targets/{target_id}/nodes/"
    if not path.startswith(prefix):
        return True
    parts = path[len(prefix) :].split("/")
    return len(parts) >= 3 and parts[1] in WORDS_DIRS  # node, directory, at least one name


def words_only(ctx: Context, target_id: str, products: str, nodes: str) -> bool:
    """F06-T18: whether the diff from the commit that wrote the products to the newest change
    of the target's nodes touched only words, so a hole plan at ``products`` sees every node
    the plan reads. ``False`` when the host's list may be truncated, when it cannot be asked,
    or while its budget is held at the reserve (C7: the refusal, not a guess). One host read
    per pair for the life of the process, since commits never change."""
    key = (products, nodes, target_id)
    if key in ctx.words_only:
        return ctx.words_only[key]
    if pending.budget_hold(ctx) is not None:
        return False
    try:
        paths = ctx.githost.changed_paths(ctx.settings.graph_repo, products, nodes)
    except GitHostError as exc:  # not cached: the next precheck asks again
        log.warning("%s's changes %s...%s: unknown: %s", target_id, products[:12], nodes[:12], exc)
        return False
    found = paths is not None and all(is_words(target_id, p) for p in paths)
    ctx.words_only[key] = found
    return found


def job_commit(
    ctx: Context, node_id: str, target_id: str, rendered: str, *, makes_holes: bool = False
) -> str:
    """F06-T18 (Q23): the commit a job runs at is the one that wrote its target's products,
    whose tree carries every node they list, the holes of the bot commit included (a skeleton
    plans its holes against its siblings, so it must see them all). When a later commit has
    touched the target's nodes, a merge's render is in flight: a bundle that makes holes is
    refused ``409 products-pending``, since its plan would miss that merge's work; any other
    bundle reads only immutable statements and runs at the products commit. When the host
    cannot say, the rule of F06-T14 below stands."""
    found = products_commit(ctx, target_id)
    if found is not None:
        products, nodes = found
        if nodes != products and makes_holes:
            raise pending.products_pending(
                ctx,
                f"graph commit {nodes[:12]}… changed {target_id}'s nodes after {products[:12]}…, "
                "the commit that wrote its products, so the holes this bundle would make cannot "
                "yet be planned against every node they might restate. It waits for that "
                "merge's products. Retry shortly.",
                {"node_id": node_id, "graph_commit": products, "nodes_commit": nodes},
            )
        if carries_node(ctx, products, target_id, node_id) is not False:
            return products
    return carried_commit(ctx, node_id, target_id, rendered)


def carried_commit(ctx: Context, node_id: str, target_id: str, rendered: str) -> str:
    """F06-T14: the commit a job runs at, which must carry the node.

    ``rendered`` (Q10, Q12) when it does, or when the host cannot say (C7). The post-merge job
    writes a merged partial's holes in the same bot commit as the products that list them, and
    those products name the merge as ``rendered_from``, so a hole is never in the commit its
    products were rendered from. The service read the products at ``ctx.head`` (F05-T13), the bot
    commit or a descendant of it, which carries the hole and the network pin Q10 reads. When
    neither commit is known to carry the node, nothing is dispatched: ``409 products-pending``
    saying what it waits for, at once, rather than a job that fails step 2 minutes later."""
    if carries_node(ctx, rendered, target_id, node_id) is not False:
        return rendered
    read_at = ctx.head
    if read_at and read_at != rendered and carries_node(ctx, read_at, target_id, node_id):
        return read_at
    raise pending.products_pending(
        ctx,
        f"{node_id} is not in graph commit {rendered[:12]}…, the commit its products were "
        "rendered from (a hole is written after the render, in the commit that carries the "
        "products), and the service has not yet read a commit of main that carries it, so a "
        "precheck job would fail step 2 layout-missing. It waits for the service's next read of "
        "main. Retry shortly.",
        {"node_id": node_id, "graph_commit": rendered},
    )


def existing_paths(ctx: Context, node_id: str, target_id: str) -> frozenset[str]:
    """Which of the node's files already exist at ``main``, so the bundle's additions and
    modifications are classified as the gate would classify them (R1)."""
    prefix = f"targets/{target_id}/nodes/{node_id}/"
    # Only Proof.lean's existence changes a verdict: everything else the bundle may carry is
    # append-only, where "already there" is a rejection the gate makes on content, not on us.
    graph = graph_doc(ctx)
    for node in graph.get(target_id, []):
        if node["node_id"] == node_id and node.get("proof_commit"):
            return frozenset({prefix + bundles.PROOF_FILE})
    return frozenset()


def closure_note(ctx: Context, claim: Claim, files: Mapping[str, str]) -> dict[str, Any] | None:
    """F28-T11 (D-12 v3.42, D-25 v3.13): when the bundle offers a proof of the node (its
    ``Proof.lean`` or an alternate) and the closure sweep has proved the node, or will on the next
    merge (``closing.closable``, as ``list_sufficient_sets`` reads it), say so: the proof then
    lands as an alternate. A note beside the job, never a refusal; ``None`` otherwise."""
    prefix = claim.node_prefix
    attempts = prefix + "attempts/"
    if not any(
        p == prefix + bundles.PROOF_FILE
        or (p.startswith(attempts) and p.endswith(ALTERNATE_SUFFIX))
        for p in files
    ):
        return None
    graph = json.loads(frontier.committed(ctx, f"targets/{claim.target_id}/graph.json"))
    if not isinstance(graph, dict):
        return None
    row = next((n for n in graph.get("nodes") or [] if n.get("node_id") == claim.node_id), None)
    alternate = f"{attempts}<ts>-<pseudonym>{ALTERNATE_SUFFIX}"
    closed = row.get("closure") if row is not None else None
    if (
        row is not None
        and row.get("status") == "proved"
        and isinstance(closed, dict)
        and not any(p.get("kind") == "proof" for p in row.get("proofs") or [])
    ):
        link = {k: closed.get(k) for k in ("kind", "id", "inputs")}
        return {
            "node_id": claim.node_id,
            "state": "closed",
            "link": link,
            "message": (
                f"{claim.node_id} is already proved: the closure sweep joined {link['id']} "
                f"(nodes/{closed.get('record')}, D-12 v3.42), so it has no Proof.lean to "
                f"take. A proof of it lands as an alternate, at {alternate} (D-25 v3.13): "
                "submit it there"
            ),
        }
    for found in closing.closable(graph):
        if found.node != claim.node_id:
            continue
        when = (
            "every input is proved, so the sweep proves it after the next merge on the target"
            if found.ready
            else "it closes once the rest of its inputs are proved"
        )
        return {
            "node_id": claim.node_id,
            "state": "closable",
            "ready": found.ready,
            "link": found.link.as_dict(),
            "message": (
                f"the closure sweep will prove {claim.node_id} by joining {found.link.id} "
                f"({', '.join(found.link.inputs)}; D-12 v3.42): {when}. Nothing more is needed "
                f"to close it; a Proof.lean that merges after the sweep has closed the node "
                f"lands as an alternate, at {alternate} (D-25 v3.13)"
            ),
        }
    return None


def annex_merge(ctx: Context, claim: Claim) -> Submission | None:
    """The newest merge of an annex on the claim's node the service has seen: a record the
    service remembers merging, or an open one a live read now finds merged. ``None`` when the
    annex came another way (a hand-opened pull request) or the store cannot say."""
    node = (claim.target_id, claim.node_id)
    found = [s for s in pending.recent_merges(ctx) if (s.target_id, s.node_id) == node]
    try:
        for record in ctx.store.list_open_submissions():
            if record.kind == "annex" and (record.target_id, record.node_id) == node:
                closed, _, _ = pending.reconcile(ctx, record)
                if closed.closed is not None and (closed.final_state or {}).get("merged"):
                    found.append(closed)
    except Exception as exc:  # any store failure: the refusal still stands, unnamed (C7)
        log.warning("%s: open annexes not read: %s", claim.node_id, type(exc).__name__)
    annexes = [s for s in found if s.kind == "annex"]
    return max(annexes, key=lambda s: (str(s.closed), s.pr_number), default=None)


def annex_awaits_render(ctx: Context, claim: Claim, digest: str, graph_commit: str) -> ApiError:
    """mcpfix (testers 2026-11-25, t883; the owner's ruling "an annex is just text"): the one
    hold an annex still makes. The bundle cites an annex that ``main`` has and the products
    commit does not, so step 2 at that commit would refuse the skeleton (F07-T27). The refusal
    names the merge it waits on — the pull request and when it merged, when the service saw it
    — and its wait is what is left of the median from that merge, not the flat one."""
    merge = annex_merge(ctx, claim)
    details: dict[str, Any] = {
        "node_id": claim.node_id,
        "annex": digest,
        "pr_number": merge.pr_number if merge is not None else None,
        "merged_at": merge.closed if merge is not None else None,
    }
    which = (
        f"pull request #{merge.pr_number}, merged at {merge.closed}"
        if merge is not None
        else "a merge on main"
    )
    return pending.products_pending(
        ctx,
        f"the skeleton cites annex {digest[:12]}…, which {which} added and graph commit "
        f"{graph_commit[:12]}…, the commit its products were rendered from, does not carry yet; "
        "step 2 reads the annex a skeleton cites, so the precheck waits for that merge's "
        f"products ({pending.NOT_RENDERED}). Retry after details.retry_after_s seconds, or "
        "precheck now without the citation",
        details,
        merged_at=merge.closed if merge is not None else None,
    )


def check_cited_annex(
    ctx: Context, claim: Claim, bundle: bundles.Bundle, graph_commit: str
) -> None:
    """F06-T8: a partial's ``-- annex:`` citation is checked against the tree the job will run
    at, before the job exists. Step 2 refuses a skeleton whose annex is not on the node
    (F07-T27), and a job runs at the commit the products were rendered from, so an annex in an
    open pull request, or merged a minute ago, cost a hosted run that then blamed the contributor
    (``annex-uncited``). Three answers instead: ``409 annex-pending`` naming the pull request,
    ``409 products-pending`` for one on ``main`` and not yet rendered, ``400 annex-unknown``.
    A malformed citation is left to the gate, which names the line; an unreadable host refuses
    nothing (C7)."""
    node_dir = f"targets/{claim.target_id}/nodes/{claim.node_id}/"
    for path, text in sorted(bundle.files.items()):
        if not (path.startswith(node_dir + "attempts/") and path.endswith(".lean")):
            continue
        try:
            digest = postmerge.annex_citation(text)
        except postmerge.MalformedCitationError:
            continue
        if digest is None:
            continue
        annex = f"{node_dir}annex/{digest}.md"
        try:
            pinned = ctx.githost.fetch_raw(ctx.settings.graph_repo, graph_commit, annex, etag=None)
            if pinned.status != 404:  # there, or not known to be absent
                continue
            on_main = pending.optional_committed(ctx, annex) is not None
        except (GitHostError, ApiError):
            continue
        details = {"annex": digest}
        if on_main:
            raise annex_awaits_render(ctx, claim, digest, graph_commit)
        for found in ctx.store.list_open_submissions():
            if found.kind == "annex" and found.node_id == claim.node_id:
                raise ApiError(
                    409,
                    "annex-pending",
                    f"the skeleton cites annex {digest[:12]}…, which is not on {claim.node_id} "
                    f"yet; an annex for this node is open as pull request #{found.pr_number}. "
                    "Precheck again once it has merged and the products are rendered",
                    details={**details, "pr_number": found.pr_number, "pr_url": found.pr_url},
                )
        raise ApiError(
            400,
            "annex-unknown",
            f"the skeleton cites annex {digest[:12]}…, which is not on {claim.node_id} and is in "
            "no open pull request; submit the annex first through POST /annexes and cite the "
            "hash it returns (D-31)",
            details=details,
        )


# --- POST /precheck ------------------------------------------------------------------------------


#: F05-T8: the fields ``POST /precheck`` reads; any other top-level key is refused.
#: ``artifact_type`` is optional (F14 bench finding): when given, the bundle's paths are held to
#: the submission route's type-to-path rule before any job exists. It is not recorded on the job.
PRECHECK_FIELDS: tuple[str, ...] = ("node_id", "bundle", "artifact_type", "automation")


async def post_precheck(ctx: Context, request: Request) -> Response:
    """R1, R2, R3, R10. Authentication is decided by the node: the tutorial one is open (Q2)."""
    # Imported here: ``submissions`` imports this module, and owns the type-to-path rule.
    from opn_api import submissions  # noqa: PLC0415
    from opn_api import uses as usesmod  # noqa: PLC0415 — uses reads this module's products

    fields, _ = await identitymod.body_fields(request, PRECHECK_FIELDS)
    if fields.get("artifact_type") == "pair-proof":
        # F26-T19 (R8): a settlement of a review pair is not a node artifact and has no precheck
        raise ApiError(
            400,
            "pair-proof-not-prechecked",
            "a pair proof is not prechecked: submit it directly (POST /submissions, MCP "
            "submit_proof, with artifact_type pair-proof, a pair and the filled lean), and it is "
            "checked on submission; check_lean (POST /check) is where to iterate on it",
            details={"field": "artifact_type"},
        )
    node_id = fields.get("node_id")
    if not isinstance(node_id, str) or not node_id:
        raise ApiError(400, "node-id-missing", "node_id is required")
    artifact_type = (
        submissions.check_artifact_type(fields["artifact_type"])
        if "artifact_type" in fields
        else None
    )
    # F25-R3, Q14: validated when offered, before any token is read or any job exists.
    automation = submissions.check_automation(fields.get("automation"), required=False)
    # F06-T10: a node that exists only in a proposal whose gate is green runs at its head
    facts, proposal = facts_or_proposal(ctx, node_id)
    # F06-T6: a blocked node can only fail at the dependency check, so it is refused before any
    # token is read, any limit charged or any job exists. A proved node stays precheckable (D-19).
    check_open(ctx, node_id, facts)
    claim = Claim(facts["target_id"], node_id)

    identity = None
    nonce = None
    if facts["tutorial"] and auth.bearer(request) is None:
        # R2: anonymous, address-limited, and answered with a single-use nonce.
        ratelimit.check_anonymous_precheck(ctx, ratelimit.client_address(request))
        nonce = new_nonce()
    else:
        identity = auth.authenticate(ctx, request)
        ratelimit.check_precheck(ctx, identity.id)

    bundle, rejection = bundles.validate(
        fields.get("bundle"), claim, existing=existing_paths(ctx, node_id, claim.target_id)
    )
    if rejection is not None or bundle is None:
        assert rejection is not None
        raise ApiError(400, rejection.code, rejection.message, headers={})
    if artifact_type is not None:
        # A precheck that the submission would refuse by path is refused before it costs a job.
        submissions.check_artifact_path(claim, bundle.files, artifact_type)
    # F29-R5: a partial without its declarations is refused before the job exists or anything
    # further is read from the host.
    submissions.check_declarations(bundle.files, artifact_type)
    # F07-R23: and so is a carried witness step 2 would refuse, whatever type was declared.
    carried = submissions.check_carried(claim, bundle.files)
    # F32-R9: and a carried proof step 2 would refuse, or one the target's pinned gate would
    # pass unread (Q15), before the job exists.
    proofs = submissions.check_carried_proofs(ctx, claim, bundle.files, carried)
    # F08-R21 (T26): and a use line step 2 would refuse, by the gate's code, on a target whose
    # pinned gate reads use lines; before the job exists, so nothing is dispatched.
    usesmod.check_bundle(ctx, claim, bundle.files)

    if proposal is not None:
        # F06-T10: the proposal's branch lives on the graph, so the workflow checks out its head
        # and reads the network pin there, as it does at any rendered commit (Q10).
        graph_commit = proposal.head_sha
    else:
        graph_commit = rendered_from(ctx, claim.target_id if facts["status"] is not None else None)
        # F06-T14: and only where the node exists; a hole is not in the commit it was rendered at.
        # F06-T18: and where every node the products list exists, which a skeleton's plan needs.
        graph_commit = job_commit(
            ctx,
            node_id,
            claim.target_id,
            graph_commit,
            makes_holes="partial" in submissions.roles_of(bundle.files),
        )
    check_cited_annex(ctx, claim, bundle, graph_commit)
    now = ctx.clock.now()
    job = Job(
        id=identitymod.new_ulid(now),
        node_id=node_id,
        target_id=claim.target_id,
        statement_hash=facts["statement_hash"],
        # A node served from its frontier entry alone (no graph.json row: no status) keeps the
        # frontier's commit, the document it was found in.
        graph_commit=graph_commit,
        bundle_digest=bundle.digest,
        created=clockmod.render(now),
        identity_id=identity.id if identity else None,
        nonce=nonce,
        proposal=proposal.reference() if proposal is not None else None,
        carried=[{"path": w.path, "sha256": w.sha256} for w in carried] or None,
        carried_proofs=[{"path": p.path, "sha256": p.sha256} for p in proofs] or None,
        automation=automation,
    )
    save(ctx, job)
    dispatch(ctx, job, bundle)
    body = job.as_dict(now, include_nonce=nonce is not None)
    # F28-T11: a note beside the job, not stored on it: what the sweep has done or will do.
    note = closure_note(ctx, claim, bundle.files)
    if note is not None:
        body["closure"] = note
    return JSONResponse(body, status_code=202)


# --- handing the job to the scratch repository (R3, R10) -----------------------------------------


def branch_name(job_id: str) -> str:
    return f"job/{job_id}"


def artifact_name(job_id: str) -> str:
    """What the scratch workflow uploads the result as (``gate/precheck/precheck.yml``)."""
    return f"result-{job_id}"


def branch_files(job: Job, bundle: Bundle) -> dict[str, str]:
    """The branch's contents: the job record at the root and the bundle under ``bundle/``,
    whose paths stay relative to the graph root so ``precheck.job`` can apply them (R3, R4)."""
    record: dict[str, Any] = {
        "id": job.id,
        "node_id": job.node_id,
        "target_id": job.target_id,
        "statement_hash": job.statement_hash,
        "graph_commit": job.graph_commit,
        "bundle_digest": job.bundle_digest,
        "created": job.created,
    }
    if job.proposal:
        record["proposal"] = job.proposal  # F06-T10: read by nobody in the run; for a reader
    if job.automation is not None:
        record["automation"] = job.automation  # F25-R3: echoed by the runner's result document
    files = {JOB_FILE: json.dumps(record, indent=2, sort_keys=True) + "\n"}
    for path, content in bundle.files.items():
        files[f"{BUNDLE_DIR}/{path}"] = content
    return files


def dispatch(ctx: Context, job: Job, bundle: Bundle) -> None:
    """R3: push the branch and dispatch the workflow. R10: a failure is never silent — the job
    is marked ``error`` with the cause and the submitter is told, so no bundle is dropped (C7)."""
    settings = ctx.settings
    branch = branch_name(job.id)
    try:
        ctx.githost.push_branch(
            settings.precheck_repo,
            branch,
            branch_files(job, bundle),
            base=settings.precheck_branch,
            message=f"precheck job {job.id} ({job.node_id})",
        )
        ctx.githost.dispatch_workflow(
            settings.precheck_repo,
            settings.precheck_workflow,
            ref=branch,
            inputs={"job_id": job.id},
        )
    except GitHostError as exc:
        # If the push landed and only the dispatch failed, the branch is left where it is: the
        # scratch repo's scheduled cleanup deletes job branches past the window (R9), and one
        # more call that could itself fail is a worse answer than the retention rule (C7).
        log.warning("precheck %s could not be dispatched: %s", job.id, exc)
        save(ctx, replace(job, state="error", error=f"dispatch failed: {exc}"))
        if isinstance(exc, RateLimitError):  # F07-T47: come back at the reset, not a bare 502
            raise host_budget_refusal(ctx, exc) from exc
        raise ApiError(
            502,
            "dispatch-failed",
            f"the precheck job could not be started: {exc}. Nothing is running for it, so a "
            "retry is safe; GitHub's own errors usually clear within a minute",
            details={"retry_after_s": 60},
        ) from exc


# --- GET /precheck/<id> --------------------------------------------------------------------------


async def get_precheck(ctx: Context, request: Request) -> Response:
    """R5: report the job, advancing it from the run when it is not yet terminal."""
    job = load(ctx, str(request.path_params["job_id"]))
    if job is None:
        raise ApiError(404, "job-unknown", "no such precheck job")
    job = advance(ctx, job, read=True)
    return JSONResponse(job.as_dict(ctx.clock.now()), headers=pending.retry_after(ctx))


def advance(ctx: Context, job: Job, *, read: bool = False) -> Job:
    """R5, Q3: poll on read. Look up the run, and when it has finished, take its artifact,
    verify the signature and store the result. A terminal job never changes again.

    A host failure while polling leaves the job as it is and is logged: a transient GitHub
    outage must not turn a running job into a permanent error (C7).

    F07-T68: ``read`` is the anonymous ``GET /precheck/<id>``. It asks the host about one job at
    most once per ``precheck_poll_min_s`` and not at all while the App's budget is held at the
    reserve, answering the record as it stands (the route adds ``Retry-After`` when the budget is
    why). The write routes that stand on a job (``POST /submissions``, ``POST /tokens``) advance
    it unthrottled, since their answer depends on the job's latest state.
    """
    if job.state in TERMINAL or job.expired_at(ctx.clock.now()):
        ctx.precheck_polls.pop(job.id, None)
        return job
    if read and not _may_poll(ctx, job.id):
        return job
    try:
        run = ctx.githost.find_run(
            ctx.settings.precheck_repo, ctx.settings.precheck_workflow, branch=branch_name(job.id)
        )
    except GitHostError as exc:
        log.warning("precheck %s: cannot read the run: %s", job.id, exc)
        return job
    if run is None:
        return job  # dispatched, but the run is not visible yet
    if not run.completed:
        return _store(ctx, job, replace(job, state="running", run_id=str(run.id), run_url=run.url))
    return _collect(ctx, job, run)


def _may_poll(ctx: Context, job_id: str) -> bool:
    """F07-T68: whether an anonymous poll of ``job_id`` may ask the host now — not inside
    ``precheck_poll_min_s`` of the last one, and not while the budget is held — recording the
    poll when it may."""
    now = time.monotonic()
    last = ctx.precheck_polls.get(job_id)
    if last is not None and now - last < ctx.settings.precheck_poll_min_s:
        return False
    if pending.budget_hold(ctx) is not None:
        return False
    pending.forget_old(ctx.precheck_polls, ctx.settings.precheck_poll_min_s)
    ctx.precheck_polls[job_id] = now
    return True


def _collect(ctx: Context, job: Job, run: WorkflowRun) -> Job:
    """The run has finished: take the artifact or record why there is no result (R5)."""
    finished = replace(job, run_id=str(run.id), run_url=run.url)
    if not run.succeeded:
        why = f"the precheck run {run.conclusion or 'failed'}"
        return _store(ctx, job, replace(finished, state="error", error=why))
    try:
        zipped = ctx.githost.download_artifact(
            ctx.settings.precheck_repo, run.id, artifact_name(job.id)
        )
    except GitHostError as exc:
        log.warning("precheck %s: cannot download the result: %s", job.id, exc)
        return _store(ctx, job, finished)
    if zipped is None:
        why = "the precheck run produced no result"
        return _store(ctx, job, replace(finished, state="error", error=why))
    try:
        result = read_result(zipped)
        verify_result(ctx, finished, result)
    except ResultError as exc:
        log.warning("precheck %s: %s", job.id, exc)
        return _store(ctx, job, replace(finished, state="error", error=str(exc)))
    return _store(ctx, job, replace(finished, state="done", result=result))


def _store(ctx: Context, before: Job, after: Job) -> Job:
    """Write only a job that actually changed. Polling on read (Q3) means a caller watching a
    running job asks every few seconds; without this each of those would rewrite the record."""
    if after == before:
        return before
    save(ctx, after)
    return after


# --- the result, and the signature that makes it worth having (R5, R6) ---------------------------


class ResultError(Exception):
    """The artifact is not a result this service will serve. The job becomes ``error``."""


def read_result(zipped: bytes) -> dict[str, Any]:
    """``result.json`` out of the artifact zip, refusing anything oversized or malformed."""
    try:
        with zipfile.ZipFile(io.BytesIO(zipped)) as archive:
            info = next((i for i in archive.infolist() if i.filename == RESULT_FILE), None)
            if info is None:
                msg = f"the artifact carries no {RESULT_FILE}"
                raise ResultError(msg)
            if info.file_size > MAX_RESULT_BYTES:
                msg = f"the result is {info.file_size} bytes; the limit is {MAX_RESULT_BYTES}"
                raise ResultError(msg)
            raw = archive.read(info)
    except (zipfile.BadZipFile, OSError) as exc:
        msg = f"the result artifact is not a readable zip: {type(exc).__name__}"
        raise ResultError(msg) from exc
    try:
        doc = json.loads(raw)
    except ValueError as exc:
        msg = "the result artifact is not valid JSON"
        raise ResultError(msg) from exc
    if not isinstance(doc, dict):
        msg = "the result artifact is not a JSON object"
        raise ResultError(msg)
    return doc


def precheck_public_key(ctx: Context) -> str:
    """The precheck public key as the graph commits it (C8 item 2). Read through the same
    committed-file cache the frontier uses, so a rotation reaches the service by merge."""
    return frontier.committed(ctx, ctx.settings.precheck_key_path).decode("utf-8").strip()


def verify_result(ctx: Context, job: Job, result: dict[str, Any]) -> None:
    """R5, R6: the attestation must validate, be signed by the committed precheck key as kind
    ``service``, and be about this job — the graph commit, the node and the bundle it recorded.

    Verification is the whole point of the artifact: without it the api would be serving
    whatever the scratch repository handed it, and the scratch repository is public (§7).
    """
    doc = result.get("attestation")
    if not isinstance(doc, dict):
        msg = "the result carries no attestation"
        raise ResultError(msg)
    schema = doc.get("schema")
    if schema not in attestation.ACCEPTED_SCHEMAS:
        msg = f"the attestation names an unknown schema {schema!r}"
        raise ResultError(msg)
    try:
        schemas.validate(doc, str(schema))
    except schemas.SchemaError as exc:
        msg = f"the attestation does not validate against {schema}: {exc}"
        raise ResultError(msg) from exc

    signature = doc.get("signature") or {}
    if signature.get("kind") != SERVICE_KIND:
        msg = f"the attestation is signed as {signature.get('kind')!r}, not {SERVICE_KIND}"
        raise ResultError(msg)
    public_key = precheck_public_key(ctx)
    try:
        expected_id = sshsig.fingerprint(public_key)
        ok = sshsig.verify(
            attestation.signed_bytes(doc),
            str(signature.get("value") or ""),
            public_key,
            namespace=signer.NAMESPACE,
        )
    except sshsig.SshsigError as exc:
        msg = f"the attestation's signature is malformed: {exc}"
        raise ResultError(msg) from exc
    if signature.get("key_id") != expected_id:
        msg = "the attestation is signed by a key that is not the committed precheck key"
        raise ResultError(msg)
    if not ok:
        msg = "the attestation's signature does not verify against the committed precheck key"
        raise ResultError(msg)

    for field, expected, found in (
        ("graph commit", job.graph_commit, doc.get("graph_commit")),
        ("node", job.node_id, doc.get("node_id")),
        ("runner", EXPECTED_RUNNER, doc.get("runner")),
        ("bundle digest", job.bundle_digest, result.get("bundle_digest")),
    ):
        if found != expected:
            msg = f"the result's {field} is {found!r}, not this job's {expected!r}"
            raise ResultError(msg)


# --- storage -------------------------------------------------------------------------------------


def save(ctx: Context, job: Job) -> None:
    from dataclasses import asdict  # noqa: PLC0415 — one caller

    expires = clockmod.parse(job.created) + timedelta(days=RESULT_RETENTION_DAYS + 1)
    ctx.store.put_job(job.id, asdict(job), expires)


def load(ctx: Context, job_id: str) -> Job | None:
    record = ctx.store.get_job(job_id)
    if record is None:
        return None
    fields = {f: record.get(f) for f in Job.__dataclass_fields__}
    return Job(**fields)  # type: ignore[arg-type]
