"""``POST /explanations`` and the explanation half of ``POST /approvals`` (F38-R5; D-3, D-35
v3.54).

An explanation is the script of a narrated video of a settled proof: one ``explanation/v1``
record at ``targets/<id>/explanation/<sha256>.yaml``, named for its own bytes like a gloss, which
the studio (or anyone, F38-Q2) files as a contributor files any record. The caller sends the
record; the service writes exactly those bytes, so the hash the studio computed is the file's
name. Two rules hold it, as they hold a gloss:

* **The service supplies the identity.** The record names its ``author``, and the service files
  it only when that is the bearer's own pseudonym (``author-not-bearer``), and never under a
  pseudonym spelled like a steward's or curator's login the bearer did not prove
  (``glosses.check_own_name``: the gate reads a service pull request's author as the person).
* **Refused before anything opens.** Everything the merge would refuse that the service can see:
  the schema, the record's target, a root that is not ``proved``, a part naming a statement the
  target lacks or with a hash other than its ``statement_hash``, and a ``supersedes`` that is not
  the head of the target's chain. The statuses and hashes are read from the published
  ``targets/<id>/graph.json`` (the products), not from a loaded target: the service never holds
  a whole target, and the scratch tree it builds holds only the chain and the roles. The gate
  checks it all again at the merge, against the tree the record merges into (F38-R2, R3).

A signature (``explanation-signature/v1``) is ``POST /approvals`` with ``kind: explanation``: a
signed-in steward of the target or a curator signs the head version with the approval key, and
the record repeats that version's video and manifest hashes (``signature_for``). No MCP tool
signs: a signature says a person watched the video (F38 §7).
"""

from __future__ import annotations

import hashlib
import json
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from opn_api import appends, frontier, pending
from opn_api import glosses as glossroutes
from opn_api import identity as identitymod
from opn_api.app import ApiError
from opn_api.githost import GitHostError
from opn_gate import answers as answersmod
from opn_gate import explanations, modes, schemas

if TYPE_CHECKING:
    from opn_api.app import Context
    from opn_api.store import Identity

#: F05-T8: the fields the route reads; any other top-level key is refused.
FIELDS: tuple[str, ...] = ("target_id", "record")
KIND = "explanation"
PROVED = "proved"
YAML_SUFFIXES = (".yaml", ".yml")


# --- the scratch tree: the chain and the roles, as the host holds them --------------------------


def _copy_dir(ctx: Context, root: Path, directory: str) -> None:
    settings = ctx.settings
    try:
        names = ctx.githost.list_dir(settings.graph_repo, settings.graph_branch, directory)
    except GitHostError as exc:
        raise ApiError(
            503, "graph-unreachable", f"cannot list {directory} in the graph: {exc}"
        ) from exc
    for name in names or []:
        if name.endswith(YAML_SUFFIXES):
            _copy(ctx, root, f"{directory}/{name}")


def _copy(ctx: Context, root: Path, path: str) -> None:
    body = pending.optional_committed(ctx, path)
    if body is None:
        return
    dest = root / path
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(body)


def materialise(
    ctx: Context, root: Path, target_id: str, *, roles: bool, answers: bool = False
) -> Path:
    """Fill ``root`` with the target's explanation chain and its signatures (and, with ``roles``,
    the curators and the target's stewards, which ``check_own_name`` reads; with ``answers``,
    the answers beside the chain, F39-R2); answer the target's directory."""
    target = f"targets/{target_id}"
    if roles:
        _copy(ctx, root, modes.CURATORS_FILE)
        _copy_dir(ctx, root, f"{target}/stewards")
    chain = f"{target}/{explanations.EXPLANATION_DIR}"
    _copy_dir(ctx, root, chain)
    _copy_dir(ctx, root, f"{chain}/{explanations.SIGNED_DIR}")
    if answers:
        _copy_dir(ctx, root, f"{chain}/{answersmod.ANSWERS_DIR}")
    target_dir = root / target
    target_dir.mkdir(parents=True, exist_ok=True)
    return target_dir


# --- the record ---------------------------------------------------------------------------------


def record_text(raw: Any, schema: str = explanations.SCHEMA) -> str:
    """The file as it will land: the YAML text sent, byte for byte, or an object sent as JSON
    written as YAML. Anything else, or nothing, is ``record-invalid``, naming ``schema``."""
    if isinstance(raw, str) and raw.strip():
        return raw
    if isinstance(raw, dict):
        return str(yaml.safe_dump(raw, sort_keys=False, allow_unicode=True))
    raise ApiError(
        400,
        "record-invalid",
        f"record is required: the {schema} record, as its YAML text (written byte for byte, "
        "so its SHA-256 is the file's name) or as an object",
    )


def parsed(content: str) -> dict[str, Any]:
    try:
        return explanations.document(content.encode("utf-8"))
    except schemas.SchemaError as exc:
        raise ApiError(400, "record-invalid", f"the record is not explanation/v1: {exc}") from exc


def check_structure(doc: dict[str, Any]) -> None:
    """F38-R3 with the gate's own rule, so the service refuses what a merge would."""
    problems = explanations.structure_problems("record", doc)
    if problems:
        raise ApiError(
            400,
            "explanation-structure",
            problems[0].message,
            details={"problems": [p.message for p in problems]},
        )


def check_target(doc: dict[str, Any], target_id: str) -> None:
    if doc["target"] != target_id:
        raise ApiError(
            400,
            "explanation-target-differs",
            f"the record names target {doc['target']!r} and is filed under {target_id}; an "
            "explanation lives under the target it explains (F38-R2)",
            details={"target_id": target_id, "record_target": doc["target"]},
        )


def check_author(doc: dict[str, Any], identity: Identity, *, what: str = "an explanation") -> None:
    """The record's ``author`` is the bearer's pseudonym: the service files a record (``what``)
    for the identity that sends it and no other (F07-R11, F20-T6)."""
    if doc["author"] != identity.pseudonym:
        raise ApiError(
            403,
            "author-not-bearer",
            f"the record's author is {doc['author']!r}, and this token is {identity.pseudonym!r}; "
            f"the service files {what} for the identity that sends it. Set author to "
            f"{identity.pseudonym!r}, or send it with the author's own token",
            details={"author": doc["author"], "pseudonym": identity.pseudonym},
        )


def published_graph(ctx: Context, target_id: str) -> dict[str, Any]:
    """The target's ``graph.json`` as the products publish it (graph/v16: ``root``, ``nodes[]``
    with ``node_id``, ``status`` and ``statement_hash``)."""
    doc: dict[str, Any] = json.loads(frontier.committed(ctx, f"targets/{target_id}/graph.json"))
    return doc


#: Why an explanation waits for the root (``check_root``'s default).
SETTLED = "an explanation is of a settled proof, and is filed once the root is proved (F38-R2)"


def check_root(
    graph: dict[str, Any], target_id: str, *, why: str = SETTLED
) -> dict[str, dict[str, Any]]:
    """F38-R2 against the products: the target's root is proved. Answers the published nodes by
    id, which ``check_named`` reads. ``why`` ends the refusal (an answer's is F39-R2's)."""
    nodes = {str(n.get("node_id")): n for n in graph.get("nodes", []) if isinstance(n, dict)}
    root = graph.get("root")
    status = nodes.get(str(root), {}).get("status")
    if status != PROVED:
        raise ApiError(
            409,
            "explanation-root-unproved",
            f"the root of {target_id}, {root}, is {status or 'not on the graph'}, not proved; "
            f"{why}",
            details={"target_id": target_id, "root": root, "status": status},
        )
    return nodes


def check_named(  # noqa: PLR0913 — one named statement, and who names it
    nodes: dict[str, dict[str, Any]],
    named: dict[str, Any],
    target_id: str,
    *,
    subject: str,
    noun: str,
    details: dict[str, Any],
    rule: str = "F38-R2",
) -> None:
    """One statement a record names is the target's, at the hash the products publish for it.
    ``subject`` names what names it ("part p1", "the answer") and ``noun`` what was drafted."""
    node = nodes.get(named["id"])
    details = {**details, "statement": named["id"], "hash": named["hash"]}
    if node is None:
        raise ApiError(
            400,
            "explanation-statement-unknown",
            f"{subject} names {named['id']}, which is not a statement of {target_id} ({rule})",
            details=details,
        )
    published = node.get("statement_hash")
    if named["hash"] != published:
        raise ApiError(
            409,
            "explanation-hash-differs",
            f"{subject} names {named['id']} at {named['hash'][:12]}…, and the "
            f"graph publishes its statement at {str(published)[:12]}…: the {noun} was "
            "drafted against another statement. Redraft it from the graph as it stands "
            f"({rule})",
            details={**details, "published": published},
        )


def check_statements(doc: dict[str, Any], graph: dict[str, Any], target_id: str) -> None:
    """F38-R2 against the products: the root is proved, and every statement a part names is the
    target's, at the hash the products publish for it."""
    nodes = check_root(graph, target_id)
    for part in doc["parts"]:
        for named in part["statements"]:
            check_named(
                nodes,
                named,
                target_id,
                subject=f"part {part['id']}",
                noun="part",
                details={"part": part["id"]},
            )


def check_head(doc: dict[str, Any], target_dir: Path) -> None:
    """F38-R3: ``supersedes`` is the head of the target's chain as the host holds it; null
    exactly when there is none. 409, as a gloss's ``record-not-head`` is: a race the second
    filer loses, naming the head."""
    head = explanations.head_of(target_dir)
    wanted = head.hash if head is not None else None
    if doc["supersedes"] == wanted:
        return
    if wanted is None:
        message = (
            f"the record supersedes {str(doc['supersedes'])[:12]}…, and the target has no "
            "explanation yet: the first version supersedes null"
        )
    else:
        message = (
            f"the head of the target's explanation chain is {wanted[:12]}…, and the record "
            f"supersedes {doc['supersedes'] or 'null'}: a new version supersedes the head"
        )
    raise ApiError(
        409,
        "record-not-head",
        message + " (F38-R3)",
        details={"head": wanted, "supersedes": doc["supersedes"]},
    )


def checked(ctx: Context, identity: Identity, target_id: str, content: str) -> dict[str, Any]:
    """The record ``content`` is, once everything this route refuses of an explanation has been
    looked for: the one set of checks for whoever files a version, the bearer here and a steward
    publishing a video draft (F41-R8), so the two cannot refuse differently."""
    doc = parsed(content)
    check_structure(doc)
    check_target(doc, target_id)
    check_author(doc, identity)
    check_statements(doc, published_graph(ctx, target_id), target_id)
    with tempfile.TemporaryDirectory(prefix="opn-explanation-") as tmp:
        root = Path(tmp)
        target_dir = materialise(ctx, root, target_id, roles=True)
        glossroutes.check_own_name(identity, root, target_id, glossroutes.HostVerifier())
        check_head(doc, target_dir)
    return doc


def digest_of(content: str) -> str:
    """A version's name: the SHA-256 of the file's bytes."""
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def filed(  # noqa: PLR0913 — one pull request, described
    ctx: Context,
    identity: Identity,
    target_id: str,
    content: str,
    *,
    beside: Mapping[str, str] | None = None,
    extra_body: str = "",
) -> dict[str, Any]:
    """One pull request adding the checked version at the path its bytes name, with ``beside``
    in the same commit (F41-R8: its signature); the receipt, with the version's ``hash``."""
    digest = digest_of(content)
    body = appends.append_pr(
        ctx,
        identity,
        path=f"targets/{target_id}/{explanations.EXPLANATION_DIR}/{digest}.yaml",
        content=content,
        subject=f"explanation: {target_id}",
        what=KIND,
        kind=KIND,
        target_id=target_id,
        node_id=None,
        written=content,
        beside=beside,
        extra_body=extra_body,
    )
    return body | {"hash": digest}


async def post_explanations(ctx: Context, request: Request) -> Response:
    """R5: one explanation, appended by pull request for the bearer, or refused with nothing
    opened."""
    identity: Identity = request.state.identity
    fields, _ = await identitymod.body_fields(request, FIELDS)
    target_id = appends.known_target(ctx, fields.get("target_id"))
    content = record_text(fields.get("record"))
    checked(ctx, identity, target_id, content)
    return JSONResponse(filed(ctx, identity, target_id, content), status_code=201)


# --- POST /approvals, kind explanation ----------------------------------------------------------


def signature_for(
    ctx: Context, target_id: str, version: str, login: str
) -> tuple[str, dict[str, Any]]:
    """(graph path, unsigned ``explanation-signature/v1``) for ``login`` signing ``version``:
    a version not merged is 404 ``version-unknown``; one that is not the head of the chain is 409
    ``version-superseded``, naming the head (F38-R4: a signature names the head)."""
    with tempfile.TemporaryDirectory(prefix="opn-explanation-approval-") as tmp:
        root = Path(tmp)
        target_dir = materialise(ctx, root, target_id, roles=False)
        versions = explanations.load_versions(target_dir)
        found = next((v for v in versions if v.hash == version), None)
        if found is None:
            raise ApiError(
                404,
                "version-unknown",
                f"no explanation {version[:12]}… is merged under {target_id}",
            )
        head = explanations.head(versions)
        if head is None or head.hash != version:
            head_hash = head.hash if head is not None else None
            raise ApiError(
                409,
                "version-superseded",
                f"explanation {version[:12]}… has been superseded; the head of the chain is "
                f"{str(head_hash)[:12]}…, and a signature names the head (F38-R4). Watch the "
                "head version and sign that",
                details={"version": version, "head": head_hash},
            )
        doc = explanations.signature_document(
            target_id=target_id,
            version=found,
            signer_login=login,
            date=ctx.clock.now().strftime("%Y-%m-%d"),
        )
        path = explanations.next_signature_path(target_dir, version)
        return path.relative_to(root).as_posix(), doc
