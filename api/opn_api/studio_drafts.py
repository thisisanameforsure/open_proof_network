"""The Steward Studio's routes (F40; D-35 v3.57): draft answers to viewers' questions.

Nine routes, all the site's own. The contract of each is
``engineering/specs/features/F40.html`` §5; what a draft, its job and its versions are is
``studio``'s.

* ``GET /studio?target_id=`` — a target's questions with their drafts, its merged answers, and
  the day's and the month's drafting so far.
* ``GET /studio/draft?target_id=&id=`` — one draft. This read is what collects a pending job's
  result (R2), at most once in ten seconds for one draft.
* ``POST /studio/drafts`` — start a question's draft by hand. ``/words`` — change the question
  as answered and the written answer. ``/revise`` — ask the drafter for a change (a job).
  ``/keep`` — keep a warning, with a reason. ``/restore`` — make an earlier version the newest.
  ``/discard`` — end a draft. ``/publish`` — file it on the record under the steward's name,
  with their signature, in one pull request (R18; ``post_publish``).

**Who (R4).** Every route needs the web session of F23, read under its cross-site rule
(``auth.web_session``), of a person signed in with GitHub who is an active steward of the
target or a listed curator. No session, or a write token in its place, is ``401
not-signed-in``; a signed-in person who is neither is ``403 not-a-steward``. Nothing of a draft
is in a refusal. A write reads its body first, as every route does (F05-T8), so a key the
contract does not define is refused whoever sends it.

No response here may be cached: each carries ``Cache-Control: no-store``, a refusal included.
The refusals are worded for the page, which may show them as they are.
"""

from __future__ import annotations

import functools
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

import yaml
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from opn_api import appends, auth, questions, ratelimit, session, stewards, studio
from opn_api import clock as clockmod
from opn_api import explanation_answers as answerroutes
from opn_api import explanations as explanationroutes
from opn_api import identity as identitymod
from opn_api.app import ApiError
from opn_api.store import Identity, Question
from opn_gate import answers

if TYPE_CHECKING:
    from opn_api.app import Context


#: The fields each write accepts (§5). A key outside its tuple is ``400 unknown-field``.
START_FIELDS: tuple[str, ...] = ("target_id", "question", "write")
WORDS_FIELDS: tuple[str, ...] = ("target_id", "id", "question", "text")
REVISE_FIELDS: tuple[str, ...] = ("target_id", "id", "ask", "rows")
KEEP_FIELDS: tuple[str, ...] = ("target_id", "id", "warning", "why")
RESTORE_FIELDS: tuple[str, ...] = ("target_id", "id", "version")
DRAFT_FIELDS: tuple[str, ...] = ("target_id", "id")
PUBLISH_FIELDS: tuple[str, ...] = ("target_id", "id", "also")

NO_STORE = {"cache-control": "no-store"}
TEXT_MAX = 4000  # explanation-answer/v1: the written answer
ROW_WORDS_MAX = 2000  # explanation-answer/v1: a row's narration, and what its screen shows
ROW_FIELDS = frozenset({"id", "narration", "screen"})

Handler = Callable[["Context", Request], Awaitable[Response]]


def never_cached(handler: Handler) -> Handler:
    """Every answer of a Studio route says ``no-store``, a refusal included (R4)."""

    @functools.wraps(handler)
    async def wrapped(ctx: Context, request: Request) -> Response:
        try:
            response = await handler(ctx, request)
        except ApiError as exc:
            exc.headers.update(NO_STORE)
            raise
        response.headers.update(NO_STORE)
        return response

    return wrapped


def answered(record: dict[str, Any], ctx: Context, status: int = 200) -> Response:
    return JSONResponse({"draft": studio.document(ctx, record)}, status_code=status)


# --- who is calling (R4) ------------------------------------------------------------------------


def signed_in(ctx: Context, request: Request) -> tuple[Identity, str]:
    """The identity and GitHub login signed in on the site's page that sent this, or 401."""
    found = auth.web_session(ctx, request)
    login = session.login_of(found[1]) if found is not None else None
    if found is None or login is None:
        raise ApiError(
            401,
            "not-signed-in",
            "Sign in with GitHub on the site to open the Studio.",
        )
    return found[1], login


def steward_of(ctx: Context, request: Request, raw_target: Any) -> tuple[str, Identity, str]:
    """(target, identity, login) for a signed-in steward of the target or a curator; anyone
    else is refused before anything of a draft is read."""
    held, login = signed_in(ctx, request)
    target_id = appends.known_target(ctx, raw_target)
    if not questions.may_moderate(ctx, target_id, login):
        raise ApiError(
            403,
            "not-a-steward",
            "The Studio is for the stewards of this problem and for curators.",
        )
    return target_id, held, login


async def writer(
    ctx: Context, request: Request, accepted: tuple[str, ...]
) -> tuple[dict[str, Any], str, Identity, str]:
    """A write's fields, its target, and who sent it: the body first (F05-T8), then the session
    and the role, then the service's write limit for that login."""
    fields, _ = await identitymod.body_fields(request, accepted)
    target_id, held, login = steward_of(ctx, request, fields.get("target_id"))
    ratelimit.enforce(
        ctx,
        "studio",
        login.casefold(),
        limit=ctx.settings.writes_per_hour,
        seconds=ratelimit.HOUR_S,
    )
    return fields, target_id, held, login


# --- reading ------------------------------------------------------------------------------------


@never_cached
async def get_studio(ctx: Context, request: Request) -> Response:
    """A target's questions on the current video, each with its draft, hidden ones left out; the
    merged answers the page shows; the month's drafting spend and the day's count."""
    target_id, _, login = steward_of(ctx, request, request.query_params.get("target_id"))
    head = questions.head_of(ctx, target_id)
    listed = [
        q for q in ctx.store.list_questions(target_id, questions.LIST_MAX) if q.row in head.rows
    ]
    order = {row: n for n, row in enumerate(head.rows)}
    listed.sort(key=lambda q: order[q.row])  # stable: newest first stays within a row
    settings = ctx.settings
    doc = {
        "target_id": target_id,
        "explanation": head.hash,
        "spend": {"month": studio.month_spend(ctx), "ceiling": settings.studio_month_ceiling_usd},
        "drafts_today": studio.starts_in_last_day(ctx, target_id),
        "drafts_per_day": settings.studio_drafts_per_day,
        "questions": [
            questions.view(q, login) | {"draft": q.draft, "draft_state": q.draft_state}
            for q in listed
        ],
        "answers": [
            {
                key: found[key]
                for key in ("hash", "part", "row", "question", "asked_by", "author", "signed_by")
            }
            for found in studio.shown_answers(ctx, target_id)
        ],
    }
    return JSONResponse(doc)


@never_cached
async def get_draft(ctx: Context, request: Request) -> Response:
    """One draft, with its pending job advanced by this read (R2)."""
    target_id, _, _ = steward_of(ctx, request, request.query_params.get("target_id"))
    record = studio.load(ctx, target_id, request.query_params.get("id"))
    return answered(studio.advance(ctx, record), ctx)


# --- starting -----------------------------------------------------------------------------------


def question_of(ctx: Context, target_id: str, raw: Any) -> Question:
    """The question ``raw`` names, when it is one the Studio lists: on this target, not hidden,
    and about a line of the current video."""
    question = questions.found_question(ctx, target_id, raw)
    if question.row not in questions.head_of(ctx, target_id).rows:
        raise ApiError(
            404,
            "question-unknown",
            "That question is about a line that is not in the current video.",
            details={"id": question.id},
        )
    return question


@never_cached
async def post_draft(ctx: Context, request: Request) -> Response:
    """R1: a steward starts a question's draft by hand: one draft at a time for a question,
    and again only once the last was declined, failed or discarded."""
    fields, target_id, _, login = await writer(ctx, request, START_FIELDS)
    written = written_of(fields["write"]) if "write" in fields else None
    question = question_of(ctx, target_id, fields.get("question"))
    last = ctx.store.get_draft(target_id, question.draft) if question.draft else None
    if last is not None and last["state"] not in studio.ENDED:
        raise ApiError(
            409,
            "draft-exists",
            "This question has a draft already. Open it, or discard it to start again.",
            details={"id": last["id"], "state": last["state"]},
        )
    return answered(studio.begin(ctx, question, written=written, by=login), ctx, 202)


def written_of(raw: Any) -> str:
    """R23: the steward's own answer, as it is to be spoken: text of 12 to 240 words."""
    low, high = studio.WRITE_WORDS
    if not isinstance(raw, str):
        raise studio.invalid("Write the answer as text.", "write")
    text = raw.strip()
    n = len(text.split())
    if not low <= n <= high:
        raise studio.invalid(
            f"An answer you write is {low} to {high} words; this one is {n}.", "write"
        )
    return text


# --- changing a draft (R5) ----------------------------------------------------------------------


def changed_words(fields: dict[str, Any], answer: dict[str, Any]) -> tuple[dict[str, Any], str]:
    """The answer with the question and the written answer as sent, and what changed, in
    words; 400 ``draft-invalid`` for words out of bounds, or the words the draft already has."""
    out = dict(answer)
    said: list[str] = []
    if fields.get("question") is not None:
        try:
            question = questions.clean_text(fields["question"])
        except ApiError as exc:
            raise studio.invalid(exc.message, "question") from exc
        if question != answer["question"]:
            out["question"] = question
            said.append("the question")
    if "text" in fields and fields["text"] is not None:
        text = fields["text"]
        if not isinstance(text, str) or not text.strip() or len(text.strip()) > TEXT_MAX:
            raise studio.invalid(
                f"The written answer is 1 to {TEXT_MAX} characters of text.", "text"
            )
        if text.strip() != answer["text"]:
            out["text"] = text.strip()
            said.append("the written answer")
    if fields.get("question") is None and fields.get("text") is None:
        raise studio.invalid("Send the question, the written answer, or both.")
    if not said:
        raise studio.invalid("Those are the words this draft already has.")
    return out, f"Changed {' and '.join(said)}."


@never_cached
async def post_words(ctx: Context, request: Request) -> Response:
    """R5: the question as answered and the written answer, changed by hand: a new version by
    the login that changed them. The clip is not touched, so the version stays rendered."""
    fields, target_id, _, login = await writer(ctx, request, WORDS_FIELDS)
    record = studio.load(ctx, target_id, fields.get("id"))
    current = studio.body_of(ctx, record)
    if current is None:
        studio.check_changeable(record)
        raise studio.not_ready("This draft has no version yet.")
    answer, what = changed_words(fields, current["answer"])
    studio.check_changeable(record)
    studio.check_room(record)
    after = studio.add_version(
        ctx, record, {**current, "answer": answer}, by=login, kind=studio.VERSION_WORDS, what=what
    )
    return answered(after, ctx)


def requested(fields: dict[str, Any], answer: dict[str, Any]) -> dict[str, Any]:
    """``request`` of a revise job (§5): what is asked in words, the edited rows, or both."""
    ask = fields.get("ask")
    if ask is not None:
        if not isinstance(ask, str) or not ask.strip() or len(ask.strip()) > studio.ASK_MAX:
            raise studio.invalid(
                f"What you ask for is 1 to {studio.ASK_MAX} characters of text.", "ask"
            )
        ask = ask.strip()
    rows = fields.get("rows")
    if rows is not None:
        known = {row["id"] for row in answer["rows"]}
        if not isinstance(rows, list) or not rows or len(rows) > len(known):
            raise studio.invalid("rows is a list of the rows you edited.", "rows")
        seen: set[str] = set()
        for row in rows:
            if not isinstance(row, dict) or set(row) != ROW_FIELDS:
                raise studio.invalid(
                    "An edited row is its id, its narration and its screen.", "rows"
                )
            if row["id"] not in known or row["id"] in seen:
                raise studio.invalid("An edited row is a row of this draft, named once.", "rows")
            seen.add(row["id"])
            for name in ("narration", "screen"):
                value = row[name]
                if not isinstance(value, str) or not value.strip() or len(value) > ROW_WORDS_MAX:
                    raise studio.invalid(
                        f"A row's {name} is 1 to {ROW_WORDS_MAX} characters of text.", "rows"
                    )
    if ask is None and rows is None:
        raise studio.invalid("Say what to change, edit a row, or both.")
    return {"ask": ask, "rows": rows}


@never_cached
async def post_revise(ctx: Context, request: Request) -> Response:
    """R5, R8: ask the drafter for a change. One job, which counts against the day's cap; the
    version it makes arrives when a page next reads the draft."""
    fields, target_id, _, _ = await writer(ctx, request, REVISE_FIELDS)
    record = studio.load(ctx, target_id, fields.get("id"))
    current = studio.body_of(ctx, record)
    if current is None:
        studio.check_changeable(record)
        raise studio.not_ready("This draft has no version yet.")
    request_doc = requested(fields, current["answer"])
    studio.check_changeable(record)
    studio.check_room(record)
    question = ctx.store.get_question(target_id, record["question"])
    if question is None:
        raise ApiError(404, "question-unknown", "This draft's question is no longer here.")
    job = studio.start_job(
        ctx,
        question,
        kind=studio.JOB_REVISE,
        draft={"answer": current["answer"], "scene": current["scene"]},
        request=request_doc,
    )
    after = studio.save(ctx, record, {**record, "pending": job, "reason": None})
    return answered(after, ctx, 202)


@never_cached
async def post_keep(ctx: Context, request: Request) -> Response:
    """R17: keep one of the current clip's warnings, with a reason. Not a version: the reason
    belongs to the clip the warning is about."""
    fields, target_id, _, _ = await writer(ctx, request, KEEP_FIELDS)
    record = studio.load(ctx, target_id, fields.get("id"))
    index, why = fields.get("warning"), fields.get("why")
    if isinstance(index, bool) or not isinstance(index, int):
        raise studio.invalid("warning is the number of a warning in the draft's list.", "warning")
    if not isinstance(why, str) or not why.strip() or len(why.strip()) > studio.WHY_MAX:
        raise studio.invalid(
            f"Say why the warning is kept, in 1 to {studio.WHY_MAX} characters.", "why"
        )
    if record["state"] != studio.READY:
        studio.check_changeable(record)
    body = studio.body_of(ctx, record)
    render = body["render"] if body is not None and studio.is_rendered(body) else None
    if render is None or not 0 <= index < len(render["warnings"]):
        raise studio.invalid("This draft has no warning with that number.", "warning")
    kept = {**record["kept"]}
    kept[str(render["of"])] = {**kept.get(str(render["of"]), {}), str(index): why.strip()}
    return answered(studio.save(ctx, record, {**record, "kept": kept}), ctx)


@never_cached
async def post_restore(ctx: Context, request: Request) -> Response:
    """R5: an earlier version made the newest. A new version; the old ones stay."""
    fields, target_id, _, login = await writer(ctx, request, RESTORE_FIELDS)
    record = studio.load(ctx, target_id, fields.get("id"))
    n = fields.get("version")
    if isinstance(n, bool) or not isinstance(n, int):
        raise studio.invalid("version is the number of the version to restore.", "version")
    studio.check_changeable(record)
    body = studio.body_of(ctx, record, n) if 1 <= n <= len(record["versions"]) else None
    if body is None:
        raise ApiError(
            404,
            "version-unknown",
            f"This draft has no version {n}.",
            details={"version": n},
        )
    studio.check_room(record)
    after = studio.add_version(
        ctx, record, body, by=login, kind=studio.VERSION_RESTORE, what=f"Restored version {n}."
    )
    return answered(after, ctx)


@never_cached
async def post_discard(ctx: Context, request: Request) -> Response:
    """End a draft. Nothing of it is deleted, and its question may be drafted again. A job
    still running for it is left to finish, and its result is not read."""
    fields, target_id, _, _ = await writer(ctx, request, DRAFT_FIELDS)
    record = studio.load(ctx, target_id, fields.get("id"))
    if record["state"] == studio.PUBLISHED:
        raise studio.not_ready("This draft has been published, so it cannot be discarded.")
    ctx.studio_polls.pop(record["id"], None)
    after = {**record, "state": studio.DISCARDED, "pending": None}
    return answered(studio.save(ctx, record, after), ctx)


# --- publishing (R18) ---------------------------------------------------------------------------


def check_publishable(ctx: Context, record: dict[str, Any]) -> dict[str, Any]:
    """The current version's body, when the draft may be published: ready, no job pending, its
    current version rendered, and every warning of its clip kept with a reason. Otherwise 409
    ``draft-not-ready``, saying which."""
    if record["state"] != studio.READY:
        studio.check_changeable(record)
    if record["pending"] is not None:
        raise studio.not_ready("A change to this draft is being made. Wait for it to finish.")
    body = studio.body_of(ctx, record)
    if body is None or not studio.is_rendered(body):
        raise studio.not_ready("This version has no clip yet, so it cannot be published.")
    render = body["render"]
    kept = record["kept"].get(str(render["of"]), {})
    left = [i for i in range(len(render["warnings"])) if str(i) not in kept]
    if left:
        raise studio.not_ready(
            f"{len(left)} of this clip's warnings are neither gone nor kept. Fix each, or keep "
            "it with a reason."
        )
    return body


def also_answered(ctx: Context, record: dict[str, Any], raw: Any) -> list[str]:
    """The other questions this answer answers, as ``also`` names them: each a question of the
    draft's target that is not hidden and has no answer yet. The draft's own question and a
    repeat are passed over. A list that is not one, or a question that already has its answer,
    is 400 ``draft-invalid``; an id that is no question here is 404 ``question-unknown``."""
    if raw is None:
        return []
    if (
        not isinstance(raw, list)
        or not raw
        or len(raw) > questions.LIST_MAX
        or not all(isinstance(i, str) and i for i in raw)
    ):
        raise studio.invalid(
            f"also is a list of 1 to {questions.LIST_MAX} question ids, or is left out.", "also"
        )
    out: list[str] = []
    for question_id in dict.fromkeys(raw):
        if question_id == record["question"]:
            continue
        question = questions.found_question(ctx, record["target_id"], question_id)
        if question.answer is not None:
            raise studio.invalid(
                "One of the other questions named already has an answer. Leave it out.", "also"
            )
        out.append(question.id)
    return out


def signature_text(
    ctx: Context, answer: dict[str, Any], digest: str, login: str, key: tuple[str, str]
) -> str:
    """R18, R19: the steward's signature on ``answer``, the record whose file is named
    ``digest``, as the file that lands: the fixed sentence, the clip's and the manifest's hashes
    as the answer states them, signed with the approval key for the login the session proved."""
    doc = stewards.sign_record(
        {
            "schema": answers.SIGNATURE_SCHEMA,
            "target": answer["target"],
            "answer": digest,
            "video": answer["media"]["video"],
            "manifest": answer["media"]["manifest"],
            "affirmation": answers.AFFIRMATION,
            "signer": login,
            "date": ctx.clock.now().strftime("%Y-%m-%d"),
            "via": stewards.VIA,
        },
        *key,
    )
    appends.validated(doc, answers.SIGNATURE_SCHEMA)
    return str(yaml.safe_dump(doc, sort_keys=False, allow_unicode=True))


@never_cached
async def post_publish(ctx: Context, request: Request) -> Response:
    """R18: file a ready draft on the record under the steward's own name, with their
    signature, in one pull request (F40-Q5), or refuse with nothing opened.

    In order: a draft that is not ready to publish (409), an ``also`` that names no open
    question (400, 404), no approval key (503: an answer is never filed without its signature),
    then everything ``POST /explanations/answers`` refuses of the same record, by the same
    function (``explanation_answers.checked``). The record is the clip's own, with the draft's
    current question and written answer; its author is the pseudonym of the person signed in,
    and the signature names their GitHub login. Once the pull request is open the draft is
    published and its question, and each question in ``also``, has the record's hash as its
    answer. The answer is on the page when the pull request merges."""
    fields, target_id, held, login = await writer(ctx, request, PUBLISH_FIELDS)
    record = studio.load(ctx, target_id, fields.get("id"))
    body = check_publishable(ctx, record)
    also = also_answered(ctx, record, fields.get("also"))
    key = stewards.approval_key(ctx)
    now = ctx.clock.now()
    doc = studio.record_document(
        target_id,
        body["render"]["record"],
        author=held.pseudonym,
        date=now.strftime("%Y-%m-%d"),
        question=body["answer"]["question"],
        text=body["answer"]["text"],
    )
    content = explanationroutes.record_text(doc, answers.SCHEMA)
    checked = answerroutes.checked(ctx, held, target_id, content)
    digest = answerroutes.digest_of(content)
    signed_at = f"{answerroutes.directory_of(target_id)}/{answers.SIGNED_DIR}/{digest}-1.yaml"
    receipt = answerroutes.filed(
        ctx,
        held,
        target_id,
        content,
        checked,
        beside={signed_at: signature_text(ctx, checked, digest, login, key)},
        extra_body=(
            f"\nWith it, in the same commit, `{login}`'s signature on it:\n\n`{signed_at}`\n"
        ),
    )
    at = clockmod.render(now)
    after = studio.save(
        ctx,
        record,
        record
        | {
            "state": studio.PUBLISHED,
            "reason": None,  # a note that an earlier change was not made is settled by publishing
            "published": {
                "hash": digest,
                "pr_number": receipt["pr_number"],
                "pr_url": receipt["pr_url"],
                "by": login,
                "at": at,
            },
        },
    )
    for question_id in (record["question"], *also):
        ctx.store.answer_question(target_id, question_id, digest, at)
    out = {
        "draft": studio.document(ctx, after),
        "pr_number": receipt["pr_number"],
        "pr_url": receipt["pr_url"],
        "hash": digest,
    }
    return JSONResponse(out, status_code=201)
