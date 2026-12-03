"""``POST /groupings`` and ``POST /groupings/signatures`` (F35-R12; D-28, D-35, D-37 v3.53).

A grouping is one reading of a target's Lean against a paper: commentary on structure, never
evidence, and it earns nothing. It is submitted the way an explainer is. The request carries the
record without the four fields the service writes (``schema``, ``target``, ``author`` from the
token's identity, ``date``); the service renders the file, names it for its own bytes and opens
one ``append/`` pull request — after the gate's own check (``opn_gate.groupings.check_record``,
F35-R9) has passed over a scratch tree of exactly the files that check reads, fetched from the
graph. A refusal is the gate's code in the service's error shape, and nothing opens (F13-T21).

The signature is an approval's twin (``approvals.post_approvals``): a signed-in login, or a
bearer whose identity proved one, that is an active steward of the target or a listed curator
signs one grouping; the service writes ``grouping-signature/v1`` with ``via: approval-key`` under
the network's approval key at the path the gate's own writer would choose. Whether it counts is
the gate's at the merge.
"""

from __future__ import annotations

import logging
import re
import tempfile
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any

import yaml
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from opn_api import appends, pending, precheck, ratelimit, stewards, submissions
from opn_api import glosses as glossroutes
from opn_api import identity as identitymod
from opn_api.app import ApiError
from opn_gate import groupings, modes, paths, schemas, sources
from opn_gate.diagnostic import Diagnostic

if TYPE_CHECKING:
    from opn_api.app import Context
    from opn_api.store import Identity

log = logging.getLogger(__name__)

#: What a submission may carry. ``schema``, ``target``, ``author`` and ``date`` are the
#: service's to write, so naming one is refused as any unknown field is (F05-T8).
FIELDS: tuple[str, ...] = (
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
SIGNATURE_FIELDS: tuple[str, ...] = ("target_id", "grouping")
KIND = "grouping"
SIGNATURE_KIND = "grouping-signature"
HASH_RE = re.compile(r"^[0-9a-f]{64}$")
IDENTIFIER_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
YAML_SUFFIXES = (".yaml", ".yml")


def record_path(target_id: str, digest: str) -> str:
    return f"targets/{target_id}/{groupings.GROUPINGS_DIR}/{digest}.yaml"


def render(doc: dict[str, Any]) -> str:
    return str(yaml.safe_dump(doc, sort_keys=False, allow_unicode=True))


def _members(doc: dict[str, Any]) -> list[dict[str, Any]]:
    """Every member the record names, in its groups and its comparisons, and the one that leads."""
    out = [m for g in doc["groups"] for m in g["members"]]
    out.extend(d["member"] for d in doc["comparisons"] if d["member"] is not None)
    out.append({"node": doc["leads"]})
    return out


def materialise(ctx: Context, root: Path, target_id: str, doc: dict[str, Any]) -> None:
    """Fill ``root`` with what the gate's grouping check reads for this record, and nothing else
    of the graph: who the stewards and curators are, the target's other groupings (what it may
    supersede), a directory for each node it names that the graph has, the declaration index of
    each import it names, and the record and main file of each held source it anchors to.

    A node the committed ``graph.json`` lists is on the graph; one it does not list (merged since
    the last render) is looked for by its ``META.yaml``. Either way an absent node is simply not
    in the scratch tree, and the gate's check says so by its own code."""
    host = glossroutes._Host(ctx, root)  # the gloss routes' own scratch reader
    target = f"targets/{target_id}"
    host.copy(modes.CURATORS_FILE)
    host.copy_dir(f"{target}/stewards", YAML_SUFFIXES)
    host.copy_dir(f"{target}/{groupings.GROUPINGS_DIR}", YAML_SUFFIXES)
    members = _members(doc)
    known = {str(n.get("node_id")) for n in precheck.graph_doc(ctx).get(target_id, [])}
    for node in sorted({str(m["node"]) for m in members if "node" in m}):
        node_dir = f"{target}/{groupings.NODES_DIR}/{node}"
        if node in known:
            (root / node_dir).mkdir(parents=True, exist_ok=True)
        else:
            host.copy(f"{node_dir}/META.yaml")
    for name in sorted({str(m["import"]) for m in members if "import" in m}):
        host.copy(f"{target}/{paths.IMPORTS_DIR}/{name}/{groupings.DECLARATIONS_FILE}")
    target_dir = root / target
    target_dir.mkdir(parents=True, exist_ok=True)
    for sha in sorted({str(d["source"]) for d in doc["documents"] if d["source"] is not None}):
        held = f"{target}/{sources.SOURCES_DIR}/{sha}"
        if not host.copy(f"{held}/{sources.RECORD_FILE}"):
            continue
        record = sources.load(target_dir, sha)
        main = str(record["main"]) if record is not None else ""
        if main and ".." not in PurePosixPath(main).parts and not main.startswith("/"):
            host.copy(f"{held}/{main}")


def checked_record(fields: dict[str, Any], target_id: str, identity: Identity, date: str) -> bytes:
    """The record's bytes as the pull request will add them. The service writes the four fields
    a contributor may not; everything else is the request's, and the gate's check judges it."""
    doc = {
        "schema": groupings.SCHEMA,
        "target": target_id,
        "title": fields.get("title"),
        "summary": fields.get("summary"),
        "leads": fields.get("leads"),
        "documents": fields.get("documents", []),
        "groups": fields.get("groups"),
        "comparisons": fields.get("comparisons"),
        "author": identity.pseudonym,
        "drafted_with": fields.get("drafted_with"),
        "date": date,
        "supersedes": fields.get("supersedes"),
    }
    return render(doc).encode("utf-8")


def preflight(ctx: Context, identity: Identity, target_id: str, path: str, data: bytes) -> None:
    """F35-R9 before any pull request (F13-T21): the gate's classifier and checks over a scratch
    tree with the record added, as the merge will run them on a pull request the service opened.
    The first problem is the refusal, every problem is in its details."""
    with tempfile.TemporaryDirectory(prefix="opn-grouping-") as tmp:
        root = Path(tmp)
        doc = groupings.parse(path, data, target_id)
        if len(data) > groupings.MAX_BYTES or isinstance(doc, Diagnostic):
            # the check answers both before it reads a file, so the tree may be empty
            glossroutes.refuse(groupings.check_record(root, path, target_id, data))
        assert isinstance(doc, dict)
        materialise(ctx, root, target_id, doc)
        verifier = glossroutes.HostVerifier()
        glossroutes.check_own_name(identity, root, target_id, verifier)
        problems = modes.check_as_service(
            root, path, data, service_login=glossroutes.OPENER, signer=verifier
        )
    if problems:
        glossroutes.refuse(problems)


async def post_groupings(ctx: Context, request: Request) -> Response:
    """One grouping, new or superseding another, in its own pull request."""
    identity: Identity = request.state.identity
    fields, _ = await identitymod.body_fields(request, FIELDS)
    target_id = appends.known_target(ctx, fields.get("target_id"))
    data = checked_record(fields, target_id, identity, ctx.clock.now().strftime("%Y-%m-%d"))
    digest = schemas.content_hash(data)
    path = record_path(target_id, digest)
    preflight(ctx, identity, target_id, path, data)
    kept = {k: fields.get(k) for k in FIELDS if k != "target_id"}
    body = appends.append_pr(
        ctx,
        identity,
        path=path,
        content=data.decode("utf-8"),
        subject=f"grouping: {target_id} {digest[:12]}",
        what=KIND,
        kind=KIND,
        target_id=target_id,
        node_id=None,
        # what the contributor wrote, without the author and the date (F07-T35)
        written=str(yaml.safe_dump(kept, sort_keys=True, allow_unicode=True)),
    )
    return JSONResponse(body | {"hash": digest}, status_code=201)


# --- POST /groupings/signatures -------------------------------------------------------------------


def checked_signature(fields: dict[str, Any]) -> tuple[str, str]:
    """(target, grouping hash), or ``400 arguments-invalid`` naming the field."""
    target = fields.get("target_id")
    if not isinstance(target, str) or not IDENTIFIER_RE.match(target):
        raise stewards.bad("target_id is required: a target id", field="target_id")
    grouping = fields.get("grouping")
    if not isinstance(grouping, str) or not HASH_RE.match(grouping):
        raise stewards.bad("grouping is the grouping's SHA-256, its file name", field="grouping")
    return target, grouping


def signature_path(ctx: Context, target_id: str, digest: str) -> str:
    """The graph path the gate's own writer would choose (``groupings.next_signature_path``)
    over the graph as it stands, after checking the grouping is on the record
    (404 ``grouping-absent``)."""
    if pending.optional_committed(ctx, record_path(target_id, digest)) is None:
        raise ApiError(
            404,
            "grouping-absent",
            f"no grouping {digest[:12]}… is merged on {target_id}; a signature names a grouping "
            "that is on the record, by the SHA-256 that is its file name",
            details={"target_id": target_id, "grouping": digest},
        )
    with tempfile.TemporaryDirectory(prefix="opn-grouping-signature-") as tmp:
        root = Path(tmp)
        host = glossroutes._Host(ctx, root)
        signed_dir = f"targets/{target_id}/{groupings.GROUPINGS_DIR}/{groupings.SIGNED_DIR}"
        host.copy_dir(signed_dir, YAML_SUFFIXES)
        path = groupings.next_signature_path(root / "targets" / target_id, digest)
        return path.relative_to(root).as_posix()


async def post_signatures(ctx: Context, request: Request) -> Response:
    """One signature, by the approval key, in its own pull request."""
    held: Identity = request.state.identity
    login = stewards.github_login(held, "sign a grouping")  # who is asking comes first (F-D2)
    fields, _ = await identitymod.body_fields(request, SIGNATURE_FIELDS)
    target_id, digest = checked_signature(fields)
    private, public = stewards.approval_key(ctx)
    appends.known_target(ctx, target_id)
    ratelimit.enforce(
        ctx,
        "approval",
        login.casefold(),
        limit=ctx.settings.approvals_per_hour,
        seconds=ratelimit.HOUR_S,
    )
    stewards.may_act(ctx, target_id, login, "sign a grouping (D-37 v3.53)")
    path = signature_path(ctx, target_id, digest)
    doc = stewards.sign_record(
        groupings.signature_document(
            target_id=target_id,
            grouping_hash=digest,
            signer_login=login,
            date=ctx.clock.now().strftime("%Y-%m-%d"),
            via=stewards.VIA,
        ),
        private,
        public,
    )
    appends.validated(doc, groupings.SIGNATURE_SCHEMA)
    body = appends.append_pr(
        ctx,
        held,
        path=path,
        content=render(doc),
        subject=f"grouping signature: {target_id} {digest[:12]} by {login}",
        what="grouping signature",
        kind=SIGNATURE_KIND,
        target_id=target_id,
        node_id=None,
        written=f"{target_id} {digest} {login}",
    )
    prefix = submissions.APPEND_BRANCH_PREFIX
    return JSONResponse(stewards.receipt(body, prefix), status_code=201)
