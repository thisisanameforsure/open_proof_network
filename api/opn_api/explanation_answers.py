"""``POST /explanations/answers`` (F39-R4; D-3, D-35 v3.56).

An answer is a short narrated clip that answers one question about one line of a target's
explanation video: one ``explanation-answer/v1`` record at
``targets/<id>/explanation/answers/<sha256>.yaml``, named for its own bytes, which the studio (or
anyone) files as a contributor files any record. The route is ``POST /explanations`` again, for
the record beside it: the caller sends the record, the service writes exactly those bytes, and
the same two rules hold it.

* **The service supplies the identity.** ``author`` is the bearer's own pseudonym
  (``author-not-bearer``), never one spelled like a steward's or curator's login the bearer did
  not prove (``glosses.check_own_name``).
* **Refused before anything opens** (F39-R2). Everything the merge would refuse that the service
  can see: the schema, the record's own structure, its target, a root that is not ``proved``, a
  statement the target lacks or at another hash (both read from the published ``graph.json``),
  a pin to a version of the explanation that is not on the record or to a row that version
  lacks, and a ``supersedes`` that is not an answer nothing else supersedes. The last three are
  the shared reader's own rules (``opn_gate.answers``), run over a scratch tree holding the
  target's explanation chain and its ``answers/`` as the host holds them, so the service and the
  gate cannot disagree about a record. The gate checks it all again at the merge.

An answer sent here carries no signature (F39-Q7), so there is nothing here to sign. A steward
publishing a draft from the Studio (F40-R18, ``studio_drafts.post_publish``) files an answer
through the same checks (``checked``) and the same pull request (``filed``), with their
signature beside it in the same commit. What a viewer asks on the page is not here either: that
is the service's soft state (``opn_api.questions``), and no record carries a viewer's own text.
"""

from __future__ import annotations

import hashlib
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from opn_api import appends
from opn_api import explanations as explanationroutes
from opn_api import glosses as glossroutes
from opn_api import identity as identitymod
from opn_api.app import ApiError
from opn_gate import answers, explanations, schemas

if TYPE_CHECKING:
    from opn_api.app import Context
    from opn_api.store import Identity

#: F05-T8: the fields the route reads; any other top-level key is refused.
FIELDS: tuple[str, ...] = ("target_id", "record")
KIND = "explanation-answer"
WHAT = "explanation answer"
#: How the shared reader's diagnostics name the record before it has a path.
RECORD = "the record"
SETTLED = (
    "an answer is to a question on the explanation of a settled proof, and is filed once the "
    "root is proved (F39-R2)"
)


def parsed(content: str) -> dict[str, Any]:
    try:
        return answers.document(content.encode("utf-8"))
    except schemas.SchemaError as exc:
        raise ApiError(400, "record-invalid", f"the record is not {answers.SCHEMA}: {exc}") from exc


def without_path(details: dict[str, Any]) -> dict[str, Any]:
    """A diagnostic's details without the stand-in path: the file has no path yet."""
    return {k: v for k, v in details.items() if k != "path"}


def check_structure(doc: dict[str, Any]) -> None:
    """F39-R2 with the gate's own rule: row ids are unique, and the pinned row is a row of the
    pinned part."""
    for problem in answers.structure_problems(RECORD, doc):
        raise ApiError(
            400, "answer-structure", problem.message, details=without_path(problem.details)
        )


def check_target(doc: dict[str, Any], target_id: str) -> None:
    if doc["target"] != target_id:
        raise ApiError(
            400,
            "explanation-target-differs",
            f"the record names target {doc['target']!r} and is filed under {target_id}; an "
            "answer lives beside the explanation of the target it is about (F39-R2)",
            details={"target_id": target_id, "record_target": doc["target"]},
        )


def check_statements(doc: dict[str, Any], graph: dict[str, Any], target_id: str) -> None:
    """F39-R2 against the products, by the explanation route's own checks: the root is proved,
    and every statement the answer names is the target's at the hash the products publish."""
    nodes = explanationroutes.check_root(graph, target_id, why=SETTLED)
    for named in doc["statements"]:
        explanationroutes.check_named(
            nodes, named, target_id, subject="the answer", noun="answer", details={}, rule="F39-R2"
        )


def check_pin(doc: dict[str, Any], target_dir: Path) -> None:
    """F39-R2 with the gate's own rule (``answers.pin_problems``): the version of the
    explanation is on the record (409 otherwise: it may be a version not merged yet), and has
    the row in the part named (400: the record is wrong)."""
    for problem in answers.pin_problems(RECORD, doc, target_dir):
        details = without_path(problem.details)
        if problem.code == "answer-explanation-absent":
            raise ApiError(409, "answer-explanation-absent", problem.message, details=details)
        raise ApiError(400, "answer-row-unknown", problem.message, details=details)


def check_chain(doc: dict[str, Any], target_dir: Path) -> None:
    """F39-R2 with the gate's own rule (``answers.chain_problems``): ``supersedes`` is null, or
    an answer on the record that nothing else supersedes. 409 both ways: the first may not be
    merged yet, the second is a race the later filer loses, naming the rival."""
    for problem in answers.chain_problems(RECORD, doc, target_dir):
        details = without_path(problem.details)
        if problem.code == "answer-supersedes-unknown":
            raise ApiError(409, "answer-supersedes-unknown", problem.message, details=details)
        raise ApiError(409, "answer-fork", problem.message, details=details)


def checked(ctx: Context, identity: Identity, target_id: str, content: str) -> dict[str, Any]:
    """The record ``content`` is, once everything this route refuses of an answer has been
    looked for: the one set of checks for whoever files an answer, the bearer here and a steward
    publishing a draft (F40-R18), so the two cannot refuse differently."""
    doc = parsed(content)
    check_structure(doc)
    check_target(doc, target_id)
    explanationroutes.check_author(doc, identity, what="an answer")
    check_statements(doc, explanationroutes.published_graph(ctx, target_id), target_id)
    with tempfile.TemporaryDirectory(prefix="opn-explanation-answer-") as tmp:
        root = Path(tmp)
        target_dir = explanationroutes.materialise(ctx, root, target_id, roles=True, answers=True)
        glossroutes.check_own_name(identity, root, target_id, glossroutes.HostVerifier())
        check_pin(doc, target_dir)
        check_chain(doc, target_dir)
    return doc


def digest_of(content: str) -> str:
    """An answer's name: the SHA-256 of the file's bytes."""
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def directory_of(target_id: str) -> str:
    return f"targets/{target_id}/{explanations.EXPLANATION_DIR}/{answers.ANSWERS_DIR}"


def filed(  # noqa: PLR0913 — one pull request, described
    ctx: Context,
    identity: Identity,
    target_id: str,
    content: str,
    doc: dict[str, Any],
    *,
    beside: Mapping[str, str] | None = None,
    extra_body: str = "",
) -> dict[str, Any]:
    """One pull request adding the checked answer at the path its bytes name, with ``beside``
    in the same commit (F40-Q5: its signature); the receipt, with the answer's ``hash``."""
    digest = digest_of(content)
    body = appends.append_pr(
        ctx,
        identity,
        path=f"{directory_of(target_id)}/{digest}.yaml",
        content=content,
        subject=f"explanation answer: {target_id} at {doc['at']['row']}",
        what=WHAT,
        kind=KIND,
        target_id=target_id,
        node_id=None,
        written=content,
        beside=beside,
        extra_body=extra_body,
    )
    return body | {"hash": digest}


async def post_answers(ctx: Context, request: Request) -> Response:
    """R4: one answer, appended by pull request for the bearer, or refused with nothing opened."""
    identity: Identity = request.state.identity
    fields, _ = await identitymod.body_fields(request, FIELDS)
    target_id = appends.known_target(ctx, fields.get("target_id"))
    content = explanationroutes.record_text(fields.get("record"), answers.SCHEMA)
    doc = checked(ctx, identity, target_id, content)
    return JSONResponse(filed(ctx, identity, target_id, content, doc), status_code=201)
