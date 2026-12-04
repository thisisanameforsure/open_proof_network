"""Viewers' questions on an explanation (F39-R5, R6, R7; D-35 v3.56).

A signed-in person asks a question about one line of a settled target's explanation video, at
the second they were watching. The service holds what they asked as soft state, as it holds a
claim: nothing of it is on the graph, it earns no status and no credit, and losing it loses no
record (D-35: nothing here is a second source of truth). Six routes, all the site's own:

* ``GET /explanations/questions?target_id=`` — public. At most ``LIST_MAX`` questions of one
  target, hidden ones left out, and those whose row is not in the target's *current*
  explanation left out; the session cookie, when the site's page sends it, fills the reader's
  own fields (``signed_in``, ``login``, ``mine``, ``i_same``, ``verdicts[..].mine``,
  ``may_moderate``). A question's ``answer`` is given once that answer is merged
  (``merged_only``): a draft published from the Studio (F40-R18) names it while its pull
  request is still open, and the page has no clip to show until then.
* ``POST /explanations/questions`` — ask. ``/same`` — "I have this question too", once a person.
  ``/hide`` — the asker, a steward of the target or a curator takes one down. ``/answered`` — a
  steward of the target or a curator records which merged answer answers which questions.
  ``/verdict`` — whether an answer answered it, once a person per answer, the latest kept.

**Who.** Every write needs the web session of F23, read under its cross-site rule
(``auth.web_session``: the cookie counts only with the site's ``Origin`` and ``X-OPN-Web: 1``),
of a person who signed in with GitHub; anything else is ``401 not-signed-in``. A bearer token is
not a sign-in here: a question is a person's, published under their GitHub login.

**One drafting job, no model here, no MCP (F40-R3, which replaces F39-R7).** A question that is
accepted starts one draft answer for the target's stewards (``studio.begin_for_asked``): its
text, the line and the second go into that job's input and nowhere else, and never the asker's
login. This service itself calls no model: this module imports no model client, no hosted
checker and no HTTP client, and the MCP registry carries no operation for these routes; two
tests hold it (``test_no_question_reaches_a_model_or_the_mcp``,
``test_a_question_reaches_only_the_drafting_job``). An answer on the record carries the wording
its filer chose for a question.

The refusals are worded for the page, which may show them as they are.
"""

from __future__ import annotations

import math
import tempfile
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from opn_api import appends, auth, pending, ratelimit, session, studio
from opn_api import identity as identitymod
from opn_api.app import ApiError
from opn_api.store import Question
from opn_gate import answers, explanations

if TYPE_CHECKING:
    from opn_api.app import Context

#: F05-T8: the fields each route reads; any other top-level key is refused.
ASK_FIELDS: tuple[str, ...] = ("target_id", "row", "t", "text", "follows")
ID_FIELDS: tuple[str, ...] = ("target_id", "id")
ANSWERED_FIELDS: tuple[str, ...] = ("target_id", "ids", "answer")
VERDICT_FIELDS: tuple[str, ...] = ("target_id", "answer", "helped")

TEXT_MIN = 10
TEXT_MAX = 300
#: The most questions of one target a list holds (spec §6), and the most ids ``/answered`` takes.
LIST_MAX = 200
NO_STORE = {"cache-control": "no-store"}
YAML_SUFFIXES = (".yaml", ".yml")
#: Characters that end a line beyond the control characters: the line and paragraph separators.
LINE_CATEGORIES = ("Zl", "Zp")
LINE_BREAKS = "\n\r\x0b\x0c\x85"


# --- the target's explanation, as far as a question reads it -------------------------------------


@dataclass(frozen=True)
class Head:
    """What the question routes read of a target's explanation and its answers, kept on the
    application while the files it was read from stand (``names``)."""

    names: tuple[tuple[str, ...], tuple[str, ...]]
    hash: str | None  # the head version, or None: the target has no explanation
    rows: dict[str, str]  # row id -> part id, in the explanation's order
    seconds: float  # the head's media.seconds
    answers: frozenset[str]  # every merged answer of the target, by hash


def _yaml_names(ctx: Context, directory: str) -> tuple[str, ...]:
    return tuple(sorted(n for n in session.listing(ctx, directory) if n.endswith(YAML_SUFFIXES)))


def head_of(ctx: Context, target_id: str) -> Head:
    """The target's head explanation and its merged answers, by the gate's own readers
    (``explanations.head_of``, ``answers.load``) over the files as the host holds them.

    Cheap by construction: two directory listings of this one target, through the per-head
    listing cache, and nothing else while the names stand. A version and an answer are named
    for their bytes, so the names are the content; the files are read (through the
    committed-file cache) and parsed only when a name appears or goes."""
    chain = f"targets/{target_id}/{explanations.EXPLANATION_DIR}"
    beside = f"{chain}/{answers.ANSWERS_DIR}"
    names = (_yaml_names(ctx, chain), _yaml_names(ctx, beside))
    kept = ctx.explanation_heads.get(target_id)
    if isinstance(kept, Head) and kept.names == names:
        return kept
    complete = True
    with tempfile.TemporaryDirectory(prefix="opn-questions-") as tmp:
        root = Path(tmp)
        for directory, listed in zip((chain, beside), names, strict=True):
            for name in listed:
                body = pending.optional_committed(ctx, f"{directory}/{name}")
                if body is None:  # listed and gone: a head moved between the two reads
                    complete = False
                    continue
                dest = root / directory / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(body)
        target_dir = root / "targets" / target_id
        version = explanations.head_of(target_dir)
        merged = frozenset(a.hash for a in answers.load(target_dir))
    if version is None:
        head = Head(names, None, {}, 0.0, merged)
    else:
        rows = {
            str(row["id"]): str(part["id"]) for part in version.doc["parts"] for row in part["rows"]
        }
        head = Head(names, version.hash, rows, float(version.doc["media"]["seconds"]), merged)
    if complete:
        ctx.explanation_heads[target_id] = head
    return head


# --- who is asking --------------------------------------------------------------------------------


def viewer(ctx: Context, request: Request) -> str | None:
    """The GitHub login signed in on the site's page that sent this request, or ``None``: no
    cookie, a session that ended, a request that is not the site's own (F23-R3), or an identity
    that proved no GitHub login."""
    found = auth.web_session(ctx, request)
    return session.login_of(found[1]) if found is not None else None


def signed_in(ctx: Context, request: Request) -> str:
    login = viewer(ctx, request)
    if login is None:
        raise ApiError(
            401,
            "not-signed-in",
            "Sign in with GitHub on the site to ask, to say you have the same question, or to "
            "say whether an answer helped.",
        )
    return login


async def asked_by(
    ctx: Context, request: Request, accepted: tuple[str, ...]
) -> tuple[dict[str, Any], str]:
    """A write's fields and the login that sent it. The body is read first, as every route
    reads it (F05-T8: a key the route does not define is refused before anything else), then
    the session: a signed-out caller is 401 whatever the fields say."""
    fields, _ = await identitymod.body_fields(request, accepted)
    return fields, signed_in(ctx, request)


def may_moderate(ctx: Context, target_id: str, login: str | None) -> bool:
    """A steward of the target or a listed curator, as the approval routes decide it."""
    return login is not None and (
        session.is_curator(ctx, login) or session.is_steward(ctx, target_id, login)
    )


def same_person(a: str, b: str) -> bool:
    return a.casefold() == b.casefold()


# --- what the page reads --------------------------------------------------------------------------


def view(question: Question, login: str | None) -> dict[str, Any]:
    """One question as the page reads it. ``same`` counts the people who have the question,
    the asker among them, so a question nobody else has is 1."""
    me = login.casefold() if login is not None else None
    return {
        "id": question.id,
        "explanation": question.explanation,
        "part": question.part,
        "row": question.row,
        "t": question.t,
        "text": question.text,
        "by": question.by,
        "asked_at": question.asked_at,
        "same": 1 + len(question.same),
        "i_same": me is not None and me in question.same,
        "mine": login is not None and same_person(login, question.by),
        "answer": question.answer,
        "follows": question.follows,
    }


def merged_only(row: dict[str, Any], head: Head) -> dict[str, Any]:
    """The row as the public list gives it: its ``answer`` only once that answer is on the
    record. A draft a steward published (F40-R18) names its answer while the pull request is
    still open, and the page has no clip to show for it until the merge."""
    if row["answer"] is not None and row["answer"] not in head.answers:
        return row | {"answer": None}
    return row


def tally(votes: dict[str, bool]) -> dict[str, Any]:
    yes = sum(1 for helped in votes.values() if helped)
    return {"yes": yes, "no": len(votes) - yes}


def my_verdict(votes: dict[str, bool], login: str | None) -> str | None:
    said = votes.get(login.casefold()) if login is not None else None
    return None if said is None else ("yes" if said else "no")


async def get_questions(ctx: Context, request: Request) -> Response:
    """The questions of one target, by row in the explanation's order and newest first within a
    row, with what people said of its answers. Public; never cached, since it changes as people
    ask."""
    target_id = appends.known_target(ctx, request.query_params.get("target_id"))
    head = head_of(ctx, target_id)
    login = viewer(ctx, request)
    listed = [q for q in ctx.store.list_questions(target_id, LIST_MAX) if q.row in head.rows]
    order = {row: n for n, row in enumerate(head.rows)}
    listed.sort(key=lambda q: order[q.row])  # stable: the store's newest first stays within a row
    verdicts = {
        answer: tally(votes) | {"mine": my_verdict(votes, login)}
        for answer, votes in sorted(ctx.store.list_verdicts(target_id).items())
    }
    doc = {
        "target_id": target_id,
        "explanation": head.hash,
        "signed_in": login is not None,
        "login": login,
        "may_moderate": may_moderate(ctx, target_id, login),
        "questions": [merged_only(view(q, login), head) for q in listed],
        "verdicts": verdicts,
    }
    return JSONResponse(doc, headers=NO_STORE)


# --- asking ---------------------------------------------------------------------------------------


def invalid(field: str, message: str) -> ApiError:
    return ApiError(400, "question-invalid", message, details={"field": field})


def clean_text(raw: Any) -> str:
    """R5: 10 to 300 characters after trimming, on one line, with no control characters."""
    if not isinstance(raw, str):
        raise invalid("text", "text is the question, in words.")
    text = raw.strip()
    if any(c in LINE_BREAKS or unicodedata.category(c) in LINE_CATEGORIES for c in text):
        raise invalid("text", "A question is one line; this one has a line break in it.")
    if any(unicodedata.category(c) == "Cc" for c in text):
        raise invalid("text", "A question cannot hold control characters, such as a tab.")
    if len(text) < TEXT_MIN:
        raise invalid(
            "text", f"A question is at least {TEXT_MIN} characters; this one is {len(text)}."
        )
    if len(text) > TEXT_MAX:
        raise invalid(
            "text", f"A question is at most {TEXT_MAX} characters; this one is {len(text)}."
        )
    return text


def clean_time(raw: Any) -> float:
    if isinstance(raw, bool) or not isinstance(raw, (int, float)) or not math.isfinite(raw):
        raise invalid("t", "t is the second of the video the question is about, as a number.")
    if raw < 0:
        raise invalid("t", "t is the second of the video the question is about: 0 or more.")
    return float(raw)


def charge(ctx: Context, login: str) -> None:
    """R5: ten questions an hour and thirty a day per login, through the service's limiter; the
    refusal is reworded for the page and keeps the limiter's ``Retry-After``."""
    subject = login.casefold()
    settings = ctx.settings
    for scope, limit, seconds, span in (
        ("question", settings.questions_per_hour, ratelimit.HOUR_S, "an hour"),
        ("question-day", settings.questions_per_day, ratelimit.DAY_S, "a day"),
    ):
        try:
            ratelimit.enforce(ctx, scope, subject, limit=limit, seconds=seconds)
        except ApiError as exc:
            raise ApiError(
                429,
                "rate-limited",
                f"You can ask {limit} questions {span}, and you have. Try again later.",
                headers=dict(exc.headers),
            ) from exc


async def post_question(ctx: Context, request: Request) -> Response:
    """R5: one question, pinned to a row of the head explanation and a second of its video,
    published under the asker's GitHub login; or refused with nothing stored."""
    fields, login = await asked_by(ctx, request, ASK_FIELDS)
    target_id = appends.known_target(ctx, fields.get("target_id"))
    text = clean_text(fields.get("text"))
    t = clean_time(fields.get("t"))
    row = fields.get("row")
    if not isinstance(row, str) or not row:
        raise invalid("row", "row is the id of the line of the video the question is about.")
    follows = fields.get("follows")
    if follows is not None and not isinstance(follows, str):
        raise invalid("follows", "follows is the hash of the answer this question follows up.")
    head = head_of(ctx, target_id)
    if head.hash is None:
        raise ApiError(
            409,
            "no-explanation",
            "This problem has no explanation video yet, so there is no line to ask about.",
            details={"target_id": target_id},
        )
    if t > head.seconds:
        raise invalid("t", f"t is at most {head.seconds:g}, the length of the video in seconds.")
    if row not in head.rows:
        raise ApiError(
            404,
            "row-unknown",
            "That line is not in the current version of the video. Reload the page and ask again.",
            details={"row": row, "explanation": head.hash},
        )
    if follows is not None and follows not in head.answers:
        raise unknown_answer(follows)
    charge(ctx, login)
    now = ctx.clock.now()
    question = ctx.store.add_question(
        Question(
            id=identitymod.new_ulid(now),
            target_id=target_id,
            explanation=head.hash,
            part=head.rows[row],
            row=row,
            t=t,
            text=text,
            by=login,
            asked_at=now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            follows=follows,
        )
    )
    # F40-R1: an accepted question starts one draft answer for the target's stewards, when a
    # drafting job may start; whether one did is all the asker is told.
    drafting = studio.begin_for_asked(ctx, question)
    return JSONResponse(
        {"question": view(question, login), "drafting": drafting},
        status_code=201,
        headers=NO_STORE,
    )


# --- the same question, hiding, answers and verdicts ----------------------------------------------


def bad(message: str, field: str) -> ApiError:
    return ApiError(400, "arguments-invalid", message, details={"field": field})


def unknown_answer(answer: str) -> ApiError:
    return ApiError(
        404,
        "answer-unknown",
        "That is not an answer on this problem's record.",
        details={"answer": answer},
    )


def found_question(ctx: Context, target_id: str, raw: Any, *, hidden: bool = False) -> Question:
    """The question ``raw`` names on this target; 404 ``question-unknown`` for none, and for a
    hidden one unless ``hidden`` (hiding twice is not an error)."""
    if not isinstance(raw, str) or not raw:
        raise bad("id is the id of a question, as the list gives it.", "id")
    question = ctx.store.get_question(target_id, raw)
    if question is None or (question.hidden and not hidden):
        raise ApiError(
            404, "question-unknown", "That question is not on this problem.", details={"id": raw}
        )
    return question


async def post_same(ctx: Context, request: Request) -> Response:
    """R6: "I have this question too", once a person. Saying it again changes nothing, and the
    asker is counted already."""
    fields, login = await asked_by(ctx, request, ID_FIELDS)
    target_id = appends.known_target(ctx, fields.get("target_id"))
    question = found_question(ctx, target_id, fields.get("id"))
    people = set(question.same)
    if not same_person(login, question.by):
        ctx.store.add_question_same(target_id, question.id, login.casefold())
        people.add(login.casefold())
    return JSONResponse({"same": 1 + len(people)}, headers=NO_STORE)


async def post_hide(ctx: Context, request: Request) -> Response:
    """R6: the asker takes their own question back; a steward of the target or a curator hides
    any. A hidden question is in no list."""
    fields, login = await asked_by(ctx, request, ID_FIELDS)
    target_id = appends.known_target(ctx, fields.get("target_id"))
    question = found_question(ctx, target_id, fields.get("id"), hidden=True)
    if not (same_person(login, question.by) or may_moderate(ctx, target_id, login)):
        raise ApiError(
            403,
            "not-yours",
            "Only the person who asked a question, a steward of this problem or a curator can "
            "hide it.",
        )
    ctx.store.hide_question(target_id, question.id)
    return JSONResponse({"hidden": True}, headers=NO_STORE)


async def post_answered(ctx: Context, request: Request) -> Response:
    """R6: a steward of the target or a curator records that a merged answer answers the
    questions listed. An id that is no question of the target is passed over; ``answered`` is
    how many were set."""
    fields, login = await asked_by(ctx, request, ANSWERED_FIELDS)
    target_id = appends.known_target(ctx, fields.get("target_id"))
    if not may_moderate(ctx, target_id, login):
        raise ApiError(
            403,
            "not-a-steward",
            "Only a steward of this problem or a curator can say which answer answers a question.",
        )
    ids = fields.get("ids")
    if (
        not isinstance(ids, list)
        or not ids
        or len(ids) > LIST_MAX
        or not all(isinstance(i, str) and i for i in ids)
    ):
        raise bad(f"ids is a list of 1 to {LIST_MAX} question ids.", "ids")
    answer = fields.get("answer")
    if not isinstance(answer, str) or not answer:
        raise bad("answer is the hash of an answer on this problem's record.", "answer")
    if answer not in head_of(ctx, target_id).answers:
        raise unknown_answer(answer)
    answered = 0
    # F40-R21: when, so the asker is told for thirty days
    at = ctx.clock.now().strftime("%Y-%m-%dT%H:%M:%SZ")
    for question_id in dict.fromkeys(ids):
        if ctx.store.get_question(target_id, question_id) is None:
            continue
        ctx.store.answer_question(target_id, question_id, answer, at)
        answered += 1
    return JSONResponse({"answered": answered}, headers=NO_STORE)


async def post_verdict(ctx: Context, request: Request) -> Response:
    """R6: whether an answer answered the question, once a person per answer; saying it again
    replaces what they said."""
    fields, login = await asked_by(ctx, request, VERDICT_FIELDS)
    target_id = appends.known_target(ctx, fields.get("target_id"))
    answer = fields.get("answer")
    if not isinstance(answer, str) or not answer:
        raise bad("answer is the hash of an answer on this problem's record.", "answer")
    helped = fields.get("helped")
    if not isinstance(helped, bool):
        raise bad("helped is true or false: did this answer it?", "helped")
    if answer not in head_of(ctx, target_id).answers:
        raise unknown_answer(answer)
    ctx.store.put_verdict(target_id, answer, login.casefold(), helped)
    votes = ctx.store.list_verdicts(target_id).get(answer, {})
    return JSONResponse(tally(votes), headers=NO_STORE)
