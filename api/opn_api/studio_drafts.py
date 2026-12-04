"""The Steward Studio's routes (F40; D-35 v3.57): draft answers to viewers' questions.

Registered with the decisions amendment (F40-T0) so the route table and D-35 agree from the
first commit; each answers ``501 not-configured`` until F40-T3 and T4 build it. The contract of
every route is ``engineering/specs/features/F40.html`` §5. A write reads its body first, as every
route does (F05-T8), so a key the contract does not define is refused before the stub answers.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from starlette.requests import Request
from starlette.responses import Response

from opn_api import identity as identitymod
from opn_api.app import ApiError

if TYPE_CHECKING:
    from opn_api.app import Context


#: The fields each write accepts (§5). A key outside its tuple is ``400 unknown-field``.
START_FIELDS: tuple[str, ...] = ("target_id", "question")
WORDS_FIELDS: tuple[str, ...] = ("target_id", "id", "question", "text")
REVISE_FIELDS: tuple[str, ...] = ("target_id", "id", "ask", "rows")
KEEP_FIELDS: tuple[str, ...] = ("target_id", "id", "warning", "why")
RESTORE_FIELDS: tuple[str, ...] = ("target_id", "id", "version")
DRAFT_FIELDS: tuple[str, ...] = ("target_id", "id")
PUBLISH_FIELDS: tuple[str, ...] = ("target_id", "id", "also")


def _unbuilt(what: str) -> ApiError:
    return ApiError(501, "not-configured", f"The Studio cannot {what} yet: the route is not built.")


async def get_studio(ctx: Context, request: Request) -> Response:
    raise _unbuilt("list a problem's questions and drafts")


async def get_draft(ctx: Context, request: Request) -> Response:
    raise _unbuilt("show a draft")


async def post_draft(ctx: Context, request: Request) -> Response:
    await identitymod.body_fields(request, START_FIELDS)
    raise _unbuilt("start a draft")


async def post_words(ctx: Context, request: Request) -> Response:
    await identitymod.body_fields(request, WORDS_FIELDS)
    raise _unbuilt("change a draft's words")


async def post_revise(ctx: Context, request: Request) -> Response:
    await identitymod.body_fields(request, REVISE_FIELDS)
    raise _unbuilt("ask for a change to a draft")


async def post_keep(ctx: Context, request: Request) -> Response:
    await identitymod.body_fields(request, KEEP_FIELDS)
    raise _unbuilt("keep a warning")


async def post_restore(ctx: Context, request: Request) -> Response:
    await identitymod.body_fields(request, RESTORE_FIELDS)
    raise _unbuilt("restore a version")


async def post_discard(ctx: Context, request: Request) -> Response:
    await identitymod.body_fields(request, DRAFT_FIELDS)
    raise _unbuilt("discard a draft")


async def post_publish(ctx: Context, request: Request) -> Response:
    await identitymod.body_fields(request, PUBLISH_FIELDS)
    raise _unbuilt("publish a draft")
