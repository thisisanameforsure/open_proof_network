"""The one routes table (F05-R1): every endpoint, with the D-35 row it is the plain path of.

The bijection audit (F09) reads this table: a write route (any method but GET) must name its
D-35 row, and every D-35 row a feature owns must have a route. Read routes may stand alone —
D-28 lists reads as repo-served files the service mirrors.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RouteSpec:
    method: str
    path: str
    handler: str  # ``module:function`` inside opn_api, resolved by app.py
    d35: str | None  # the D-35 plain-path row, verbatim as the document writes it
    authenticated: bool = False  # R5: bearer required
    feature: str = "F05"
    #: F23-R3: the route also accepts a web session from the site (the cookie, the site's exact
    #: Origin and ``X-OPN-Web: 1``) and answers the site's credentialed CORS. Every other route
    #: ignores the cookie.
    web: bool = False

    @property
    def write(self) -> bool:
        return self.method != "GET"

    @property
    def label(self) -> str:
        return f"{self.method} {self.path}"


# D-35's plain-path rows F05 owns (the token row and the claim row), verbatim.
D35_POST_TOKENS = "POST /tokens"
D35_POST_PRECHECK = "POST /precheck"
D35_GET_PRECHECK = "GET /precheck/<id>"
D35_POST_CLAIMS = "POST /claims"
D35_DELETE_CLAIM = "DELETE /claims/<id>"
D35_OWNED_BY_F05: frozenset[str] = frozenset({D35_POST_TOKENS, D35_POST_CLAIMS, D35_DELETE_CLAIM})
# F06 owns the precheck pair; GET is a read, so only the POST is a write route (AC13).
D35_OWNED_BY_F06: frozenset[str] = frozenset({D35_POST_PRECHECK, D35_GET_PRECHECK})
# F07's rows. D-35 gives ``submit_proof`` the endpoint by name; the three append tools share one
# row, whose plain path is the pull request itself — the endpoint only opens it.
D35_POST_SUBMISSIONS = "POST /submissions"
D35_APPEND_PR = "a PR appending the schema-checked file under the node or target"
# F07-T43 (ruling D5, 2026-09-24): the holder withdraws a pull request the service opened.
D35_DELETE_SUBMISSION = "DELETE /submissions/<id>"
D35_OWNED_BY_F07: frozenset[str] = frozenset(
    {D35_POST_SUBMISSIONS, D35_APPEND_PR, D35_DELETE_SUBMISSION}
)
# F08's row: the two proposal tools share one, whose plain path is the pull request that creates
# the node directory; witness completion is the same row, on a directory that already exists
# (F08-R5). Revision requests and defect claims share the other (T4).
D35_PROPOSAL_PR = "a PR creating the node directory with origin set"
D35_CLAIM_PR = "a PR appending the schema-checked record to the target"
D35_OWNED_BY_F08: frozenset[str] = frozenset({D35_PROPOSAL_PR, D35_CLAIM_PR})
# F13's row (D-35 v3.14): the fast check answers in the same response, so there is no polling read.
D35_POST_CHECK = "POST /check"
D35_OWNED_BY_F13: frozenset[str] = frozenset({D35_POST_CHECK})
# F20's row (D-35 v3.30): submit_gloss and withdraw_gloss, each by the endpoint D-35 names.
D35_POST_GLOSSES = "POST /glosses"
D35_POST_GLOSS_WITHDRAWALS = "POST /glosses/withdrawals"
D35_OWNED_BY_F20: frozenset[str] = frozenset({D35_POST_GLOSSES, D35_POST_GLOSS_WITHDRAWALS})
# F23's row (D-35 v3.33): the web session's own routes, the steward form and approvals. No MCP
# tool (v3.33: only a person may hold either role, and an agent cannot sign in with GitHub).
D35_GET_SESSION = "GET /session"
D35_POST_SESSION_END = "POST /session/end"
D35_POST_STEWARDS = "POST /stewards"
D35_POST_APPROVALS = "POST /approvals"
D35_OWNED_BY_F23: frozenset[str] = frozenset(
    {D35_GET_SESSION, D35_POST_SESSION_END, D35_POST_STEWARDS, D35_POST_APPROVALS}
)
# F24's row (D-35 v3.34): the panel. No MCP tool (only a person sits on a panel); the invitation
# path is POST /stewards taking a motion, already F23's row.
D35_POST_MOTIONS = "POST /motions"
D35_POST_VOTES = "POST /votes"
D35_POST_WRITEUPS = "POST /writeups"
D35_OWNED_BY_F24: frozenset[str] = frozenset({D35_POST_MOTIONS, D35_POST_VOTES, D35_POST_WRITEUPS})
# The literature row (D-35 v3.35; F05-T29, F23-T12): each opens a pull request that appends one
# schema-checked ``literature/v1`` file under the node, by the endpoint D-35 names.
D35_POST_LITERATURE = "POST /literature"
D35_POST_LITERATURE_CONFIRM = "POST /literature/confirm"
LITERATURE_ROUTES: frozenset[str] = frozenset({D35_POST_LITERATURE, D35_POST_LITERATURE_CONFIRM})
# F25's row (D-35 v3.37): names and registrations. The first appends one ``display-name/v1`` file
# at ``names/<pseudonym>.yaml`` for the bearer's own pseudonym, signed by the approval key; the
# second, for a signed-in curator or a steward of the target, one ``registration/v1`` file under
# the target. Neither talks to the registry.
D35_POST_ME_NAME = "POST /me/name"
D35_POST_REGISTRATIONS = "POST /registrations"
#: F25-R16 (Q24; D-23, D-35 v3.37): a live identity accepts the current sign-off text again.
D35_POST_DCO_ACCEPT = "POST /dco/accept"
DCO_ACCEPT_HANDLER = "identity:post_dco_accept"
D35_OWNED_BY_F25: frozenset[str] = frozenset(
    {D35_POST_ME_NAME, D35_POST_REGISTRATIONS, D35_POST_DCO_ACCEPT}
)
# F26's row (D-35 v3.39): the formalization review. The opening, for a web session or a bearer
# with a GitHub login whose role policy.json allows; a candidate with its Lean, for the bearer's
# identity under the blind rule; the intent signer's answer and a signer's decision, each signed
# by the approval key naming the login. The document spells the target ``<id>``.
D35_POST_REVIEWS = "POST /reviews"
D35_POST_REVIEW_CANDIDATES = "POST /reviews/<id>/candidates"
D35_POST_REVIEW_ANSWERS = "POST /reviews/<id>/answers"
D35_POST_REVIEW_SIGNATURES = "POST /reviews/<id>/signatures"
D35_OWNED_BY_F26: frozenset[str] = frozenset(
    {
        D35_POST_REVIEWS,
        D35_POST_REVIEW_CANDIDATES,
        D35_POST_REVIEW_ANSWERS,
        D35_POST_REVIEW_SIGNATURES,
    }
)
# F31's row (D-35 v3.47): shelving. A steward of the target or a curator shelves a statement or
# retires one of its merged decompositions, or lifts a shelving, by a signed ``shelving/v1``
# append under the node (D-14 v3.47). No MCP tool: only a person shelves.
D35_POST_SHELVINGS = "POST /shelvings"
D35_OWNED_BY_F31: frozenset[str] = frozenset({D35_POST_SHELVINGS})
# F35's row (D-35 v3.53): groupings. A contributor submits one reading of a target's Lean against
# a paper (D-37), refused before any pull request opens when it fails the gate's grouping check;
# a steward of the target or a curator signs one, by the approval key.
D35_POST_GROUPINGS = "POST /groupings"
D35_POST_GROUPING_SIGNATURES = "POST /groupings/signatures"
D35_OWNED_BY_F35: frozenset[str] = frozenset({D35_POST_GROUPINGS, D35_POST_GROUPING_SIGNATURES})

# F38's row (D-35 v3.54): explanations. ``POST /explanations`` appends one ``explanation/v1``
# file under the target for the bearer; the signature is ``POST /approvals`` (F23's row) with
# ``kind: explanation``. The tool is ``submit_explanation``; no tool signs.
D35_POST_EXPLANATIONS = "POST /explanations"
D35_OWNED_BY_F38: frozenset[str] = frozenset({D35_POST_EXPLANATIONS})
# F39's rows (D-35 v3.56). Answers: ``POST /explanations/answers`` appends one
# ``explanation-answer/v1`` file under the target for the bearer; the tool is
# ``submit_explanation_answer``.
D35_POST_EXPLANATION_ANSWERS = "POST /explanations/answers"
# Questions (no tool): D-35 writes the six routes as ``GET /explanations/questions``,
# ``POST /explanations/questions``, and ``POST /explanations/questions/same``, ``/hide``,
# ``/answered`` and ``/verdict``; the last three are named in short, so their routes name the
# ``/same`` cell they are written beside.
D35_GET_EXPLANATION_QUESTIONS = "GET /explanations/questions"
D35_POST_EXPLANATION_QUESTIONS = "POST /explanations/questions"
D35_POST_EXPLANATION_QUESTIONS_SAME = "POST /explanations/questions/same"
D35_OWNED_BY_F39: frozenset[str] = frozenset(
    {
        D35_POST_EXPLANATION_ANSWERS,
        D35_GET_EXPLANATION_QUESTIONS,
        D35_POST_EXPLANATION_QUESTIONS,
        D35_POST_EXPLANATION_QUESTIONS_SAME,
    }
)
# F40's row (D-35 v3.57): the Steward Studio, draft answers for a target's stewards and the
# curators. No tool: D-35 writes all nine routes in full (F39-Q10's lesson).
D35_GET_STUDIO = "GET /studio"
D35_GET_STUDIO_DRAFT = "GET /studio/draft"
D35_POST_STUDIO_DRAFTS = "POST /studio/drafts"
D35_POST_STUDIO_DRAFTS_WORDS = "POST /studio/drafts/words"
D35_POST_STUDIO_DRAFTS_REVISE = "POST /studio/drafts/revise"
D35_POST_STUDIO_DRAFTS_KEEP = "POST /studio/drafts/keep"
D35_POST_STUDIO_DRAFTS_RESTORE = "POST /studio/drafts/restore"
D35_POST_STUDIO_DRAFTS_DISCARD = "POST /studio/drafts/discard"
D35_POST_STUDIO_DRAFTS_PUBLISH = "POST /studio/drafts/publish"
D35_OWNED_BY_F40: frozenset[str] = frozenset(
    {
        D35_GET_STUDIO,
        D35_GET_STUDIO_DRAFT,
        D35_POST_STUDIO_DRAFTS,
        D35_POST_STUDIO_DRAFTS_WORDS,
        D35_POST_STUDIO_DRAFTS_REVISE,
        D35_POST_STUDIO_DRAFTS_KEEP,
        D35_POST_STUDIO_DRAFTS_RESTORE,
        D35_POST_STUDIO_DRAFTS_DISCARD,
        D35_POST_STUDIO_DRAFTS_PUBLISH,
    }
)
# F41's row (D-35 v3.58): the Studio's main video. One route opens it as a video draft; the
# draft routes of F40's row take a video draft's id as they take an answer's (F41-Q1).
D35_POST_STUDIO_VIDEO = "POST /studio/video"
D35_OWNED_BY_F41: frozenset[str] = frozenset({D35_POST_STUDIO_VIDEO})

ROUTES: tuple[RouteSpec, ...] = (
    # F05-T13, Q13: the index of this table, served at the root. Open, no D-35 row.
    RouteSpec("GET", "/", "index:get_index", None),
    RouteSpec("GET", "/health", "app:health", None),
    RouteSpec("GET", "/info.json", "info:get_info", None),
    RouteSpec("GET", "/dco.json", "identity:get_dco", None),
    RouteSpec("GET", "/frontier.json", "frontier:get_frontier", None),
    RouteSpec("GET", "/claims.json", "frontier:get_claims", None),
    RouteSpec("GET", "/auth/github/start", "identity:github_start", D35_POST_TOKENS),
    RouteSpec("GET", "/auth/github/callback", "identity:github_callback", D35_POST_TOKENS),
    RouteSpec("POST", "/tokens", "identity:post_tokens", D35_POST_TOKENS),
    # F23-R2 (D-35 v3.33): a first web sign-in's DCO tick. Sign-in under the D-19 identity rules,
    # so D-35's token row, as the two auth routes above are; it makes the identity and a web
    # session, never a token.
    RouteSpec(
        "POST", "/auth/web/accept", "identity:post_web_accept", D35_POST_TOKENS, feature="F23"
    ),
    # F05-T27, T29 (D-19 v3.29): optional rotation of a live token. Token issuance under the D-19
    # identity rules, so D-35's token row (Q27, Q29).
    RouteSpec("POST", "/tokens/renew", "identity:post_renew", D35_POST_TOKENS, authenticated=True),
    # F25-R16 (Q24; D-23 v3.37): a live identity accepts the current sign-off text. Every other
    # write of an identity whose recorded acceptance is older is refused ``dco-reaccept-required``
    # by the app until this is called (or the text is accepted again through POST /tokens or the
    # web form's tick). A bearer or a web session.
    RouteSpec(
        "POST",
        "/dco/accept",
        DCO_ACCEPT_HANDLER,
        D35_POST_DCO_ACCEPT,
        authenticated=True,
        feature="F25",
        web=True,
    ),
    RouteSpec("POST", "/claims", "claims:post_claims", D35_POST_CLAIMS, authenticated=True),
    RouteSpec(
        "DELETE", "/claims/{claim_id}", "claims:delete_claim", D35_DELETE_CLAIM, authenticated=True
    ),
    # F05-T14 (ruling D3(b), 2026-09-24): a caller's own claims with their ids, which the public
    # registry does not publish. A read with no D-35 row, like /checks/{check_id}; the bearer is
    # required because the list is the identity's own.
    RouteSpec("GET", "/claims/mine", "claims:get_my_claims", None, authenticated=True),
    # R2: the bearer is not required by the route table, because the tutorial node is open to an
    # unauthenticated caller (Q2); the handler authenticates for every other node.
    RouteSpec("POST", "/precheck", "precheck:post_precheck", D35_POST_PRECHECK, feature="F06"),
    RouteSpec(
        "GET", "/precheck/{job_id}", "precheck:get_precheck", D35_GET_PRECHECK, feature="F06"
    ),
    RouteSpec(
        "POST",
        "/submissions",
        "submissions:post_submissions",
        D35_POST_SUBMISSIONS,
        authenticated=True,
        feature="F07",
    ),
    # F07-T16: reads, like /frontier.json — what the service opened and how it is doing. The plain
    # path is the pull request on the host and, once merged, attestations/<n>.json.
    RouteSpec("GET", "/submissions.json", "pending:get_submissions", None, feature="F07"),
    # F07-T70 (the owner, 2026-10-04): the caller's own submissions, open and recently finished,
    # as /claims/mine is for claims. A read with no D-35 row; matched before the route below,
    # which would refuse "mine" as an id.
    RouteSpec(
        "GET",
        "/submissions/mine",
        "pending:get_my_submissions",
        None,
        authenticated=True,
        feature="F07",
    ),
    RouteSpec("GET", "/submissions/{submission_id}", "pending:get_submission", None, feature="F07"),
    # F07-T43 (ruling D5): the identity that opened a pull request closes it, unmerged.
    RouteSpec(
        "DELETE",
        "/submissions/{submission_id}",
        "withdraw:delete_submission",
        D35_DELETE_SUBMISSION,
        authenticated=True,
        feature="F07",
    ),
    RouteSpec(
        "POST",
        "/postmortems",
        "appends:post_postmortems",
        D35_APPEND_PR,
        authenticated=True,
        feature="F07",
    ),
    RouteSpec(
        "POST", "/annexes", "appends:post_annexes", D35_APPEND_PR, authenticated=True, feature="F07"
    ),
    RouteSpec(
        "POST",
        "/approach-records",
        "appends:post_approach_records",
        D35_APPEND_PR,
        authenticated=True,
        feature="F07",
    ),
    RouteSpec(
        "POST",
        "/proposals/speculative",
        "proposals:post_speculative",
        D35_PROPOSAL_PR,
        authenticated=True,
        feature="F08",
    ),
    RouteSpec(
        "POST",
        "/proposals/variant",
        "proposals:post_variant",
        D35_PROPOSAL_PR,
        authenticated=True,
        feature="F08",
    ),
    RouteSpec(
        "POST",
        "/proposals/witness",
        "proposals:post_witness",
        D35_PROPOSAL_PR,
        authenticated=True,
        feature="F08",
    ),
    RouteSpec(
        "POST",
        "/revision-requests",
        "requests:post_revision_requests",
        D35_CLAIM_PR,
        authenticated=True,
        feature="F08",
    ),
    RouteSpec(
        "POST",
        "/defect-claims",
        "requests:post_defect_claims",
        D35_CLAIM_PR,
        authenticated=True,
        feature="F08",
    ),
    # F20-R10 (D-35 v3.30): a gloss or explainer, and a withdrawal of one version, each refused
    # by the gate's own checks before any pull request opens.
    RouteSpec(
        "POST",
        "/glosses",
        "glosses:post_glosses",
        D35_POST_GLOSSES,
        authenticated=True,
        feature="F20",
        web=True,  # F23-R3
    ),
    RouteSpec(
        "POST",
        "/glosses/withdrawals",
        "glosses:post_withdrawals",
        D35_POST_GLOSS_WITHDRAWALS,
        authenticated=True,
        feature="F20",
        web=True,  # F23-R3
    ),
    # F23-R4 (D-35 v3.33): who is signed in on the site and their roles, and signing out. Both
    # read the web session alone, so the table asks no bearer of either.
    RouteSpec("GET", "/session", "session:get_session", D35_GET_SESSION, feature="F23", web=True),
    RouteSpec(
        "POST",
        "/session/end",
        "session:post_session_end",
        D35_POST_SESSION_END,
        feature="F23",
        web=True,
    ),
    # F23-R8: become a problem's steward, or step down, from the site; signed by the approval key.
    RouteSpec(
        "POST",
        "/stewards",
        "stewards:post_stewards",
        D35_POST_STEWARDS,
        authenticated=True,
        feature="F23",
        web=True,
    ),
    # F23-R10: a steward or curator approves sections of words; signed by the approval key.
    RouteSpec(
        "POST",
        "/approvals",
        "approvals:post_approvals",
        D35_POST_APPROVALS,
        authenticated=True,
        feature="F23",
        web=True,
    ),
    # F24-R8 (D-32, D-35 v3.34): the panel's motions, votes and write-up acts from the site,
    # each signed by the approval key as the signed-in login and opened as an append.
    RouteSpec(
        "POST",
        "/motions",
        "panel:post_motions",
        D35_POST_MOTIONS,
        authenticated=True,
        feature="F24",
        web=True,
    ),
    RouteSpec(
        "POST",
        "/votes",
        "panel:post_votes",
        D35_POST_VOTES,
        authenticated=True,
        feature="F24",
        web=True,
    ),
    RouteSpec(
        "POST",
        "/writeups",
        "panel:post_writeups",
        D35_POST_WRITEUPS,
        authenticated=True,
        feature="F24",
        web=True,
    ),
    # F05-T29 (D-25 v3.35): any contributor proposes what the literature says of a statement;
    # an unsigned append under the node, so D-35's append row.
    RouteSpec(
        "POST",
        "/literature",
        "literature:post_literature",
        D35_POST_LITERATURE,
        authenticated=True,
        feature="F05",
    ),
    # F23-T12 (D-25, D-32 v3.35): a steward of the target or a curator confirms a proposed
    # literature status, or states one, signed by the approval key; a web session or a bearer
    # with a GitHub login. A signed append under the node, so D-35's append row.
    RouteSpec(
        "POST",
        "/literature/confirm",
        "literature:post_confirm",
        D35_POST_LITERATURE_CONFIRM,
        authenticated=True,
        feature="F23",
        web=True,
    ),
    # F25-R15 (D-3, D-19, D-35 v3.37): a bearer's display name for its own pseudonym and no other,
    # signed by the approval key. A bearer alone: the pseudonym is the identity, however proved.
    RouteSpec(
        "POST",
        "/me/name",
        "names:post_me_name",
        D35_POST_ME_NAME,
        authenticated=True,
        feature="F25",
    ),
    # F25-R15 (D-10, D-35 v3.37): a curator or a steward of the target records a registration;
    # a web session or a bearer with a GitHub login, as POST /literature/confirm takes.
    RouteSpec(
        "POST",
        "/registrations",
        "registrations:post_registrations",
        D35_POST_REGISTRATIONS,
        authenticated=True,
        feature="F25",
        web=True,
    ),
    # F26-R14 (D-9, D-35 v3.39): the formalization review. The opening takes a web session or
    # a bearer with a GitHub login; a candidate a bearer alone (the author is the token's
    # identity); an answer and a signature a web session or a bearer with a GitHub login, as
    # POST /approvals does. The two reads are open: the blind rule is applied by the handler
    # to whatever bearer is presented (F26-R3, AC12), so the route table asks for none.
    RouteSpec(
        "POST",
        "/reviews",
        "reviews:post_reviews",
        D35_POST_REVIEWS,
        authenticated=True,
        feature="F26",
        web=True,
    ),
    RouteSpec("GET", "/reviews/{target_id}", "reviews:get_review", None, feature="F26"),
    RouteSpec(
        "GET", "/reviews/{target_id}/questions", "reviews:get_questions", None, feature="F26"
    ),
    RouteSpec(
        "POST",
        "/reviews/{target_id}/candidates",
        "reviews:post_candidates",
        D35_POST_REVIEW_CANDIDATES,
        authenticated=True,
        feature="F26",
    ),
    RouteSpec(
        "POST",
        "/reviews/{target_id}/answers",
        "reviews:post_answers",
        D35_POST_REVIEW_ANSWERS,
        authenticated=True,
        feature="F26",
        web=True,
    ),
    RouteSpec(
        "POST",
        "/reviews/{target_id}/signatures",
        "reviews:post_signatures",
        D35_POST_REVIEW_SIGNATURES,
        authenticated=True,
        feature="F26",
        web=True,
    ),
    # F31-R6 (D-14, D-32, D-35 v3.47): a steward of the target or a curator shelves a statement,
    # retires one of its merged decompositions, or lifts a shelving, signed by the approval key;
    # a web session or a bearer with a GitHub login, as POST /literature/confirm takes.
    RouteSpec(
        "POST",
        "/shelvings",
        "shelvings:post_shelvings",
        D35_POST_SHELVINGS,
        authenticated=True,
        feature="F31",
        web=True,
    ),
    # F35-R12 (D-35, D-37 v3.53): a grouping, held to the gate's grouping check before any pull
    # request opens; and a steward's or curator's signature on one, signed by the approval key,
    # for a web session or a bearer with a GitHub login, as POST /literature/confirm takes.
    RouteSpec(
        "POST",
        "/groupings",
        "groupings:post_groupings",
        D35_POST_GROUPINGS,
        authenticated=True,
        feature="F35",
    ),
    RouteSpec(
        "POST",
        "/groupings/signatures",
        "groupings:post_signatures",
        D35_POST_GROUPING_SIGNATURES,
        authenticated=True,
        feature="F35",
        web=True,
    ),
    # F38-R5 (D-35 v3.54): the script of an explanation video, refused before any pull request
    # opens when the record fails a check the merge would apply, read against the products.
    RouteSpec(
        "POST",
        "/explanations",
        "explanations:post_explanations",
        D35_POST_EXPLANATIONS,
        authenticated=True,
        feature="F38",
    ),
    # F39-R4 (D-35 v3.56): an answer to a question on an explanation, a short clip's record,
    # refused before any pull request opens when it fails a check the merge would apply.
    RouteSpec(
        "POST",
        "/explanations/answers",
        "explanation_answers:post_answers",
        D35_POST_EXPLANATION_ANSWERS,
        authenticated=True,
        feature="F39",
    ),
    # F39-T3 (R5, R6): viewers' questions on an explanation, the service's soft state. All six
    # are the site's own: each reads the web session itself (a bearer token is not a sign-in
    # here), so the table asks no bearer of any, and each answers the site's credentialed CORS.
    # The list is public; the cookie, when the page sends it, fills the reader's own fields.
    RouteSpec(
        "GET",
        "/explanations/questions",
        "questions:get_questions",
        D35_GET_EXPLANATION_QUESTIONS,
        feature="F39",
        web=True,
    ),
    RouteSpec(
        "POST",
        "/explanations/questions",
        "questions:post_question",
        D35_POST_EXPLANATION_QUESTIONS,
        feature="F39",
        web=True,
    ),
    RouteSpec(
        "POST",
        "/explanations/questions/same",
        "questions:post_same",
        D35_POST_EXPLANATION_QUESTIONS_SAME,
        feature="F39",
        web=True,
    ),
    RouteSpec(
        "POST",
        "/explanations/questions/hide",
        "questions:post_hide",
        D35_POST_EXPLANATION_QUESTIONS_SAME,
        feature="F39",
        web=True,
    ),
    RouteSpec(
        "POST",
        "/explanations/questions/answered",
        "questions:post_answered",
        D35_POST_EXPLANATION_QUESTIONS_SAME,
        feature="F39",
        web=True,
    ),
    RouteSpec(
        "POST",
        "/explanations/questions/verdict",
        "questions:post_verdict",
        D35_POST_EXPLANATION_QUESTIONS_SAME,
        feature="F39",
        web=True,
    ),
    # F40 (D-35 v3.57): the Steward Studio. All nine are the site's own: each reads the web
    # session itself and admits a steward of the target or a curator, so the table asks no
    # bearer of any, and each answers the site's credentialed CORS.
    RouteSpec(
        "GET",
        "/studio",
        "studio_drafts:get_studio",
        D35_GET_STUDIO,
        feature="F40",
        web=True,
    ),
    RouteSpec(
        "GET",
        "/studio/draft",
        "studio_drafts:get_draft",
        D35_GET_STUDIO_DRAFT,
        feature="F40",
        web=True,
    ),
    RouteSpec(
        "POST",
        "/studio/drafts",
        "studio_drafts:post_draft",
        D35_POST_STUDIO_DRAFTS,
        feature="F40",
        web=True,
    ),
    RouteSpec(
        "POST",
        "/studio/drafts/words",
        "studio_drafts:post_words",
        D35_POST_STUDIO_DRAFTS_WORDS,
        feature="F40",
        web=True,
    ),
    RouteSpec(
        "POST",
        "/studio/drafts/revise",
        "studio_drafts:post_revise",
        D35_POST_STUDIO_DRAFTS_REVISE,
        feature="F40",
        web=True,
    ),
    RouteSpec(
        "POST",
        "/studio/drafts/keep",
        "studio_drafts:post_keep",
        D35_POST_STUDIO_DRAFTS_KEEP,
        feature="F40",
        web=True,
    ),
    RouteSpec(
        "POST",
        "/studio/drafts/restore",
        "studio_drafts:post_restore",
        D35_POST_STUDIO_DRAFTS_RESTORE,
        feature="F40",
        web=True,
    ),
    RouteSpec(
        "POST",
        "/studio/drafts/discard",
        "studio_drafts:post_discard",
        D35_POST_STUDIO_DRAFTS_DISCARD,
        feature="F40",
        web=True,
    ),
    RouteSpec(
        "POST",
        "/studio/drafts/publish",
        "studio_drafts:post_publish",
        D35_POST_STUDIO_DRAFTS_PUBLISH,
        feature="F40",
        web=True,
    ),
    # F41 (D-35 v3.58): open the target's explanation as a video draft. The site's own, as F40's.
    RouteSpec(
        "POST",
        "/studio/video",
        "studio_drafts:post_video",
        D35_POST_STUDIO_VIDEO,
        feature="F41",
        web=True,
    ),
    # F13-R8, Q2: open like the tutorial precheck; a presented token is authenticated and charged
    # per identity, and an anonymous caller is charged per address, by the handler.
    RouteSpec("POST", "/check", "checks:post_check", D35_POST_CHECK, feature="F13"),
    # F13-R10: a caller's own call record. A read with no D-35 row, like /submissions/{id}; the
    # bearer is required because a record is readable by its identity alone.
    RouteSpec(
        "GET", "/checks/{check_id}", "checks:get_check", None, authenticated=True, feature="F13"
    ),
    # F13-R11, Q12: which hosted environment serves each pin and each target. Network
    # configuration, open like /dco.json; info.json stays the graph's product (info/v1, info/v2).
    RouteSpec("GET", "/hosted-checkers.json", "checks:get_hosted_checkers", None, feature="F13"),
    # --- F05-T23, F05-T24 (audit 2026-10-04, owner-approved): documentation an agent reads ---
    # Open reads with no D-35 row, like /hosted-checkers.json: the error-code catalog (F13-T29),
    # and the two plain-text files an agent or a crawler asks a host for first.
    RouteSpec("GET", "/errors.json", "errorcodes:get_errors", None),
    RouteSpec("GET", "/llms.txt", "wayfinding:get_llms_txt", None),
    RouteSpec("GET", "/robots.txt", "wayfinding:get_robots_txt", None),
)

#: F05-T13 (Q13): one sentence per route, keyed by its label and served by ``GET /``. A test
#: holds this to ``ROUTES`` in both directions, so a route cannot ship without saying what it
#: is for. The guide is where each is documented; these are for finding the way there.
PURPOSES: dict[str, str] = {
    "GET /": "This index: every route, whether it needs a bearer, and what it is for.",
    "GET /health": "Whether the service is configured and which store it runs on.",
    "GET /info.json": "The graph's info.json with the rate limits in force filled in.",
    "GET /dco.json": "The sign-off text a token is issued against, and its version.",
    "POST /dco/accept": "Accept the current sign-off text with a live token, after it changes; "
    "until then every write of the identity is refused dco-reaccept-required.",
    "GET /frontier.json": "The open statements, with the live claim counts laid over them.",
    "GET /claims.json": "The live claims registry alone, as the post-merge job commits it.",
    "GET /auth/github/start": "Begin the GitHub proof of identity for a token (browser).",
    "GET /auth/github/callback": "Finish the GitHub proof of identity and issue the token.",
    "POST /tokens": "Issue a token: from a passing tutorial precheck (no account) or GitHub.",
    "POST /auth/web/accept": "Finish a first sign-in on the site: accept the DCO, then return "
    "to the page with a web session (browser).",
    "POST /tokens/renew": (
        "Rotate a token (optional; one in use never lapses): a new token, the old one retired."
    ),
    "POST /claims": "Claim an open statement for a time, so others can see it is being worked.",
    "DELETE /claims/{claim_id}": "Release a claim you hold.",
    "GET /claims/mine": "Your own active claims with their ids, and who else holds each node.",
    "POST /precheck": "Run the gate on a bundle in the hosted sandbox before submitting it.",
    "GET /precheck/{job_id}": "A precheck job's state, and its signed attestation when done.",
    "POST /submissions": "Open the pull request for a prechecked proof or partial proof, or for "
    "a pair proof settling an open review pair direction (checked on submission, no precheck).",
    "GET /submissions.json": "Every pull request the service opened that is still open, in "
    "merge-queue order, each with its position.",
    "GET /submissions/mine": "Your own submissions: the open ones with their place in the "
    "queue, and the most recently merged or closed.",
    "GET /submissions/{submission_id}": "One submission: its pull request, where it stands, "
    "and its place in the merge queue with what is ahead.",
    "DELETE /submissions/{submission_id}": "Withdraw a pull request you opened, closed unmerged.",
    "POST /postmortems": "Record a failed attempt on a statement, by pull request.",
    "POST /annexes": "Attach informal mathematics to a statement, by pull request.",
    "POST /approach-records": "Record an approach to a whole problem, by pull request.",
    "POST /proposals/speculative": "Propose a new statement under a problem, by pull request.",
    "POST /proposals/variant": "Propose a variant of a problem's statement, by pull request.",
    "POST /proposals/witness": "Supply the witness a statement is waiting for, by pull request.",
    "POST /revision-requests": "Ask a curator to revise a statement, with the reason.",
    "POST /defect-claims": "Claim a statement is defective, with a Lean exhibit the gate checks.",
    "POST /glosses": "Say in words what a Lean file or a merged proof says, or revise those "
    "words, by pull request; refused first by the gate's own checks.",
    "POST /glosses/withdrawals": "Withdraw one version of a gloss or explainer, by pull "
    "request; the file stays and is read as absent.",
    "GET /session": "Who is signed in on the site (web session), and their roles: curator, and "
    "the problems they steward.",
    "POST /session/end": "Sign out of the site: end the web session and clear its cookie.",
    "POST /stewards": "Become a problem's steward, change the name and link the page shows for "
    "you (commit again while a steward), or step down, as your GitHub login: the record is "
    "signed with the network's approval key and opened by pull request.",
    "POST /approvals": "Approve sections of a gloss or explainer version, or sign the head "
    "version of an explanation video, as a steward of its problem or a curator, signed with the "
    "network's approval key, by pull request.",
    "POST /explanations": "File the script of an explanation video of a settled problem (an "
    "explanation/v1 record naming its statements and the video's hashes), by pull request; "
    "refused first when the root is not proved or a statement or its hash is not the "
    "published one.",
    "POST /explanations/answers": "File an answer to one question about one line of a settled "
    "problem's explanation video (an explanation-answer/v1 record naming the line, the "
    "question, the answer in words and the clip's hashes), by pull request; refused first when "
    "the line, the version of the explanation or a statement's hash is not the one on the "
    "record.",
    "GET /explanations/questions": "The questions people have asked about the lines of one "
    "problem's explanation video (?target_id=), at most 200, with how many have each question "
    "and whether its answers helped. Public; the site's web session fills the reader's own "
    "fields. Soft state: nothing of it is on the graph.",
    "POST /explanations/questions": "Ask a question about one line of a settled problem's "
    "explanation video, at a second of it, as the person signed in on the site (web session); "
    "ten an hour and thirty a day. Published under your GitHub name. Its text, without your "
    "name, goes to the studio's drafting job, where an AI system reads it to draft an answer "
    "for the problem's stewards to review (drafting: whether one was started).",
    "POST /explanations/questions/same": "Say you have the same question, as the person signed "
    "in on the site; once a person.",
    "POST /explanations/questions/hide": "Hide a question, as the person who asked it, a "
    "steward of the problem or a curator (web session).",
    "POST /explanations/questions/answered": "Record which merged answer answers which "
    "questions, as a steward of the problem or a curator (web session).",
    "POST /explanations/questions/verdict": "Say whether an answer answered the question, as "
    "the person signed in on the site; once a person per answer, the latest kept.",
    "POST /motions": "Open a motion before a problem's steward panel (invite a steward, verify "
    "a write-up, set the authorship threshold), signed with the network's approval key, by pull "
    "request.",
    "POST /votes": "Vote yes or no on an open motion as a member of the problem's panel, signed "
    "with the network's approval key, by pull request.",
    "POST /writeups": "Record a write-up of a problem, or act on one as its author (sign, arXiv, "
    "journal, withdraw), signed with the network's approval key, by pull request.",
    "POST /literature": "Propose what the literature says of a statement (open, known or "
    "elementary) with references, by pull request; a steward or curator confirms it.",
    "POST /literature/confirm": "Confirm a proposed literature status, or state one, as a "
    "steward of its problem or a curator: signed with the network's approval key, by pull request.",
    "POST /me/name": "Record the display name your pseudonym is shown by where the network names "
    "contributors outside itself (a registration's authors), or withdraw it with null; signed "
    "with the network's approval key, by pull request.",
    "POST /registrations": "Record a target's submission to, or registration in, Palomar as a "
    "curator or a steward of the target: registry id, wrapper and graph commits, proof and "
    "status, by pull request; the registry itself is never called.",
    "POST /reviews": "Open a target's formalization review as a curator, a steward of the "
    "target or the problem's proposer (role: proposer), if policy.json allows the role: the "
    "words, the cases and the concepts, by pull request on a review/ branch.",
    "GET /reviews/{target_id}": "A target's review as the records hold it: the words, cases, "
    "candidates, questions, answers, pairs, signatures and derived state; every candidate's "
    "Lean, and each open pair's pair-proof template (?n=<n> adds the refutation template), is "
    "withheld until a candidate of your own is on the record (the blind rule).",
    "GET /reviews/{target_id}/questions": "The questions waiting on a target's review, in "
    "words, each with what raised it; no Lean.",
    "POST /reviews/{target_id}/candidates": "Submit a candidate formalization of the review's "
    "words as your identity, blind: your Lean, the models that helped (or none) and whether you "
    "read another candidate's Lean (read_others, required), by pull request.",
    "POST /reviews/{target_id}/answers": "Answer a waiting question of the review in words as "
    "its intent signer (the proposer, or a steward of the target), citing a source or not; "
    "signed with the network's approval key, by pull request.",
    "POST /reviews/{target_id}/signatures": "Sign the review as its intent signer or as an "
    "independent signer who wrote no candidate: accept, split or send-back with a question; "
    "signed with the network's approval key, by pull request.",
    "POST /check": "Check Lean text within 20 s on a hosted checker, or preview a witness's "
    "expected type for a node or a statement's text (mode witness); never authoritative.",
    "GET /checks/{check_id}": "The record of one of your own fast-check calls.",
    "POST /shelvings": "Shelve a statement (it and its hole children), retire one merged "
    "decomposition of it, or lift a shelving, as a steward of its problem or a curator, with a "
    "cause: signed with the network's approval key, by pull request; not a status, and never "
    "the root or a statement a merged proof uses.",
    "POST /groupings": "Submit a grouping: one reading of a target's Lean against a "
    "paper, as named groups of nodes and of an import's declarations, each anchored to a "
    "place in a document, with the two compared. Commentary, by pull "
    "request; refused first by the gate's own grouping check.",
    "POST /groupings/signatures": "Sign a grouping as a steward of its problem or a "
    "curator, standing behind that reading: signed with the network's approval key, by "
    "pull request.",
    "GET /hosted-checkers.json": "Which hosted checker environment serves each pin and target.",
    "GET /studio": "One problem's viewers' questions with the state of each one's draft answer, "
    "for a signed-in steward of the problem or a curator.",
    "GET /studio/draft": "One draft answer with its versions, its clip and its warnings, for a "
    "steward of the problem or a curator; a job still running is checked on.",
    "POST /studio/drafts": "Start, or start again, the draft answer to one question, or make it "
    "from a steward's own words.",
    "POST /studio/drafts/words": "Change a draft's question or written answer; a new version, "
    "with no new clip.",
    "POST /studio/drafts/revise": "Ask for a change to a draft, by editing its script or in "
    "words; a job makes the new version.",
    "POST /studio/drafts/keep": "Keep one of the renderer's warnings on a draft, with a reason.",
    "POST /studio/drafts/restore": "Make an earlier version of a draft the current one, as a new "
    "version.",
    "POST /studio/drafts/discard": "Set a draft aside; its question stays.",
    "POST /studio/drafts/publish": "Sign and publish a draft: one pull request with the answer "
    "and the steward's signature on it.",
    "POST /studio/video": "Open a problem's explanation video as a draft whose first version is "
    "the video as merged; opening it again returns the same draft.",
    # --- F05-T23, F05-T24 ---
    "GET /errors.json": "Every error code the gate and the service emit, what it means and what "
    "to do about it; ?prefix= narrows it.",
    "GET /llms.txt": "Where an agent starts, as full URLs: the guide, this index, info.json, the "
    "error codes and the MCP endpoint.",
    "GET /robots.txt": "Crawlers are welcome everywhere; it names no path.",
}
