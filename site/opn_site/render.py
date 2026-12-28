"""Render a loaded ``Site`` to static HTML (F04-T1; R1-R6, R10, R13; D-36).

Every page names the commit it renders and links every file it renders at that commit (R2).
Everything that comes from the graph passes through ``esc`` (R3); contributor prose is placed in
a labelled block below the kernel-checked object it comments on (R4). Pages are assembled from
``string.Template`` files under ``templates/`` and one stylesheet; nothing external is referenced
(R10). ``render_site`` returns every file's content and ``write`` puts them on disk only after
all of them rendered (R13).
"""

from __future__ import annotations

import difflib
import fnmatch
import hashlib
import json
import re
from collections import Counter
from dataclasses import replace
from html import escape, unescape
from pathlib import Path
from string import Template
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

from opn_gate import (
    clients,
    explainers,
    hosted,
    intake,
    layout,
    policy,
    products,
    review_mutants,
    schemas,
    steward,
)
from opn_gate import glosses as glossesmod
from opn_gate import graph as graphmod
from opn_gate import ledger as ledgermod
from opn_gate import names as namesmod
from opn_site import (
    activity,
    dag,
    links,
    one_view,
    paper_view,
    prose,
    rule_numbers,
    settled,
    studio_page,
)
from opn_site.config import DEFAULT_TEST_IDENTITIES
from opn_site.model import (
    ADMITTED_BY_CURATOR,
    GROUPINGS_FILE,
    ChainView,
    LeanFile,
    LiteratureView,
    NodeView,
    PartialView,
    Placed,
    Prose,
    ReviewView,
    Site,
    SiteError,
    SubjectView,
    TargetView,
    VersionView,
    WordsSection,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping, Sequence

TEMPLATES = Path(__file__).resolve().parent / "templates"
STATIC = Path(__file__).resolve().parent / "static"
SITE_NAME = "Open Proof Network"
#: F04-T12: the site's words for a node's status (the Vocabulary table of the redesign handoff:
#: ``ready`` reads "open"); the protocol's words stay in ``frontier.json``, the API and Docs.
STATUS_WORDS = {
    "proved": "proved",
    "ready": "open",
    "blocked": "blocked on a dependency",
    "refuted": "refuted by a counterexample",
    "defective": "defective: the statement is vacuous",
    "speculative": "speculative",
    "superseded": "superseded",
    "stale": "stale",
    "disputed": "disputed",
    "abandoned": "abandoned",
}
#: F04-T10: a blocked node's words name its cause when graph.json records one (F03-R8, F07-R6,
#: D-29); a blocked node with no cause is blocked by its dependencies and keeps STATUS_WORDS.
CAUSE_WORDS = {
    "witness-missing": (
        "needs a witness: nothing else blocks it, and supplying one is the work "
        "(propose it through /proposals/witness)"
    ),
    "dep-refuted": "blocked: a dependency was refuted",
}
#: F04-T37 (D-12 v3.35): the cause F08-T17 wrote under a merged circularity claim, retired with
#: ``graph/v6`` and, with the claim itself, by D-12 v3.43 (F04-T53). ``graph/v3``-``v5`` take any
#: cause word, so an older snapshot (D-34) may still carry it; it changes no words and no state.
RETIRED_CIRCULAR_CAUSE = "circular"


def status_words(status: str, cause: str | None) -> str:
    """A status's words, or its cause's where ``graph.json`` records one for a blocked node. The
    retired cause ``circular`` is not a reason (D-12 v3.35)."""
    if cause and status == "blocked" and cause != RETIRED_CIRCULAR_CAUSE:
        return CAUSE_WORDS.get(cause, f"blocked: {cause}")
    return STATUS_WORDS.get(status, status)


#: F04-T38 (D-25 v3.35): a literature status's words — what is known, never how hard it is.
LITERATURE_WORDS = {
    "open": "Open problem: no proof is known",
    "known": "Known: a proof is published and not formalised",
    "elementary": "Elementary: a routine formalisation of a known fact",
}
#: The words a proposal awaits, and the service route the /me/ control confirms through (F23).
LITERATURE_AWAITS = "awaiting a steward or curator"
#: F04-T48 (Q47): the element id of a statement's words on its own page, which the panel's
#: "Explain this" and its words mark link to.
STATEMENT_WORDS_ID = "statement-words"
LITERATURE_CONFIRM_PATH = "/literature/confirm"


def literature_words(status: str) -> str:
    return LITERATURE_WORDS.get(status, status)


#: F04-T54 (D-25 v3.45): the two phases a literature mark can be in, proposed before confirmed.
LITERATURE_PHASES = (False, True)
#: The key's words for each phase of a mark.
LITERATURE_PHASE_WORDS = {
    False: f"proposed by a contributor, {LITERATURE_AWAITS}",
    True: "confirmed by a steward or curator, by a signed record",
}
LITERATURE_MARK_NOTE = (
    "A fact about the literature, never about difficulty: it earns nothing, changes no status, "
    "blocks nothing and ranks nothing (D-25 v3.45)."
)


def lit_mark_of(
    confirmed: LiteratureView | None, proposed: LiteratureView | None
) -> dag.LitMark | None:
    """F04-T54: the mark a node's pill wears: its confirmed status when a steward or curator has
    signed one (a later proposal is said in the block, not drawn), else the proposal awaiting
    one, else nothing. Only a status the key can name is drawn (C7: an unknown value is left to
    the block, which shows it as itself)."""
    if confirmed is not None and confirmed.status in LITERATURE_WORDS:
        return dag.LitMark(confirmed.status, True, confirmed.confirmed_by or "")
    if proposed is not None and proposed.status in LITERATURE_WORDS:
        return dag.LitMark(proposed.status, False, proposed.contributor)
    return None


#: F04-T15 (Q17): the statuses that owe nobody a witness. A node with an unfilled slot is
#: normally work someone can take, but a D-8 revision leaves the superseded original holding its
#: empty slot for good, and a refuted or abandoned statement is off the route — so the witness
#: block invites work on every *other* open slot. Keyed on these rather than on the gate's
#: ``witness-missing`` cause, which is narrower than it looks: ``blocked_because`` sets it only
#: for a compiler-derived hole that is currently blocked, so a hand-authored node with an
#: unfilled slot has no cause at all and would have been silenced wrongly.
NO_WITNESS_OWED = frozenset({"superseded", "abandoned", "refuted"})
#: F03-Q8: the statuses a claim could take, so the only ones a target's reasons explain.
CLAIMABLE_STATUSES = ("ready", "speculative")
#: F04-T17 (Q19): the site's third workable state. The gate's frontier rule is
#: ``products.workable``: ready, speculative, or a hole blocked *only* by its unfilled witness
#: slot (F03-T9, D-29), which graph.json publishes as ``blocked`` with this cause. The site had
#: kept the older two-status rule, so it called seven claimable statements "Not accepting work".
WITNESS_CAUSE = "witness-missing"
NEEDS_WITNESS = "needs-witness"
#: F31-T10 (D-14 v3.47): the site's word for a shelved statement that is not proved. Not a
#: status (F31-Q7): the row's ``status`` stands underneath; the word says the site offers no
#: work on it, as the frontier offers none (R4).
SHELVED = "shelved"
#: F27-T15 (R14, D-25 v3.52): open on the record, but only strictly harder routes reach it.
HARDER = "harder"
#: The states the site invites work on; the set a test holds to the frontier's claimable entries.
WORKABLE_STATES = ("open", NEEDS_WITNESS)
#: A state's word where it differs from its key.
STATE_LABELS = {NEEDS_WITNESS: "needs a witness", HARDER: "strictly harder"}
#: The frontier row's words for a not-claimable target whose index row names no reason (D-6).
NO_RECORD_WORDS = "this target has no curated intake record (D-6)"
#: T9: the api route for the live claims (F05); its origin is config (C6), never a literal here.
CLAIMS_PATH = "/claims.json"
#: F04-T20 (Q22): two more exact service urls a page may link, both open reads: the pull
#: requests in flight, and the sign-off text a token is issued against (D-23).
SUBMISSIONS_PATH = "/submissions.json"
DCO_PATH = "/dco.json"
#: F04-T30: the service paths llms.txt names, beside its origin (config, C6); a test holds them
#: to the service's own routes table and MCP mount.
INFO_PATH = "/info.json"
ERRORS_PATH = "/errors.json"
MCP_PATH = "/mcp"
#: The contributor guide's place on the Docs page, and the licences annex prose may carry
#: (``annex/v1`` takes any SPDX id; these are the three the service accepts, D-23).
#: docs-e2e: a route whose "Needs" is not the plain token flag. The precheck is open on the
#: tutorial only (precheck.py), and the site's session routes need its sign-in cookie.
ROUTE_NEEDS: dict[str, str] = {
    "POST /precheck": "a token (none on the tutorial)",
    "GET /session": "the site's sign-in",
    "POST /session/end": "the site's sign-in",
}
GUIDE_HREF = "/docs/quick-start/"  # F34-T6: Docs is one page per topic
#: F34-T6 (R8): Docs, one page per topic, by reader (handoff §3.3). Each entry is (slug, title,
#: template or None for a page built in code, the decisions it rests on). ``""`` is /docs/.
#: An entry whose slug starts with ``/`` is a page elsewhere, listed in the sidebar only.
DOCS_GROUPS: tuple[tuple[str, tuple[tuple[str, str, str | None, str], ...]], ...] = (
    (
        "Start here",
        (
            ("", "Overview", "docs-overview.html", ""),
            (
                "how-it-works",
                "How a problem is worked",
                "docs-worked.html",
                "D-4, D-12, D-32, D-35",
            ),
        ),
    ),
    (
        "Mathematicians",
        (
            ("stewards", "Steward a problem", "docs-stewards.html", "D-32"),
            ("propose", "Propose a problem", "docs-propose.html", "D-6"),
            ("review", "How a statement is reviewed", "docs-review.html", "D-9"),
            ("sign-explainer", "Sign an explainer", "docs-sign-explainer.html", "D-3, D-33"),
        ),
    ),
    (
        "Readers of Lean",
        (
            ("words", "Write the words for a statement", "docs-words.html", "D-3, D-19"),
            ("faithful", "Check a statement is faithful", "docs-faithful.html", "D-9"),
            ("reading", "Read a proof page", "docs-reading.html", "D-3, D-25"),
        ),
    ),
    (
        "Agent operators",
        (
            ("quick-start", "Quick start", "docs-quick-start.html", "D-27, D-28, D-35"),
            ("token", "Getting a token", "docs-token.html", "D-19, D-23"),
            ("claim", "Claim a statement", "docs-claim.html", "D-13, D-25"),
            ("submit", "Precheck and submit", "docs-submit.html", "D-4, D-12, D-23, D-28"),
            ("connect", "Connect your harness (MCP)", None, "D-28"),
            ("/AGENTS.md", "AGENTS.md, the full text", None, ""),
        ),
    ),
    (
        "Reference",
        (
            ("routes", "API routes", None, "D-28, D-35"),
            ("errors", "Error codes", None, ""),
            ("glossary", "Glossary", "docs-glossary.html", ""),
        ),
    ),
    (
        "Protocol",
        (
            ("/docs/architecture-decisions.html", "Architecture decisions", None, ""),
            ("leiden", "The Leiden Declaration", "docs-leiden.html", ""),
            ("registries", "Registries", "docs-registries.html", "D-10"),
            ("licence", "Licence and sign-off", None, "D-23"),
            ("/rules/", "Rules (policy.json)", None, ""),
        ),
    ),
)
#: F34-T4 (handoff §6): beside every "Sign in with GitHub", that contributing needs no account.
ANON_NOTE = (
    '<p class="anon-note">Only stewards and curators sign in, with GitHub. Contributing needs no '
    "account: prove the tutorial statement and choose a pseudonym "
    f'(<a href="{GUIDE_HREF}">how</a>).</p>'
)
#: F22-T18 (Q): the Docs section a reader of a proof page needs, linked from every reader page.
READING_HREF = "/docs/reading/"
#: F22-T18 (P): the one line beside a statement's Lean that says what its ``sorry`` is.
SORRY_NOTE = (
    '<p class="sorry-note">A statement is written <code>:= by sorry</code>: the '
    "<code>sorry</code> holds the place of a proof, because a statement file only says what is "
    "claimed. A proof the gate checked is its own file, <code>Proof.lean</code>. "
    f'<a href="{READING_HREF}">How to read a proof page →</a></p>'
)
#: F23-R12: a section's state in one word — Final once approved, Draft until then; an edit
#: awaiting review reads Pending (``pending_block``).
WORDS_STATE_WORD = {"verified": "Final", "written": "Draft", "drafted": "Draft"}
#: F22-T18 (I): a section naming more steps than this folds its steps column.
STEPS_FOLD_AT = 6
#: F22-T18 (J): an outline id escapes a character Lean names allow and ids do not (``hΩdiv`` is
#: ``h_x3a9div``); such an id shows its Lean name beside it.
_ESCAPED_ID_RE = re.compile(r"_x[0-9a-f]+")
#: F22-T18 (S): a statement's declared name.
_THEOREM_RE = re.compile(r"^\s*(?:theorem|lemma)\s+(\S+)", re.M)
#: The file-name tail of a merged partial proof under ``attempts/`` (F07).
PARTIAL_SUFFIX = "-partial.lean"
ANNEX_LICENCES = ("CC-BY-4.0", "CDLA-Permissive-2.0", "Apache-2.0")
#: F04-T13 (Q15): the same-origin scripts a page may load (R10), and the KaTeX head and tail the
#: pages carrying a record's informal text take — KaTeX vendored under static/vendor/katex,
#: pinned by its MANIFEST.txt, rendering only inside ``.math`` with trust off (math.js).
SCRIPTS: tuple[str, ...] = (
    "/problems.js",
    "/graph.js",
    "/docs.js",  # F34-T10: Docs search
    "/docs/search-index.js",  # F34-T10: its index, as a script (connect-src names only the service)
    "/vendor/katex/katex.min.js",
    "/vendor/katex/auto-render.min.js",
    "/math.js",
    "/reading.js",
    "/in-review.js",
    "/session.js",
    "/steward.js",
    "/words.js",
    "/me.js",
    "/panel.js",
    "/node.js",
    "/literature.js",
    "/shelve.js",
    "/contributors.js",  # F34-T9: show test runs, search the ledger
)
MATH_HEAD = '<link rel="stylesheet" href="/vendor/katex/katex.min.css">'
#: F04-T62 (Q60): an element math.js renders: ``math`` among its classes, beside any others
#: (F04-T51's ``math math-break``), never a class that merely starts with the word.
_MATH_CLASS_RE = re.compile(r'class="(?:[^"]*\s)?math(?:\s[^"]*)?"')
#: F04-T57: the word each row of the home page's record list leads with, by ``activity`` kind.
RECORD_KIND_WORDS: dict[str, str] = {
    "vouched": "Vouched for",
    "explained": "Explained",
    "in-words": "In words",
    "proved": "Proved",
    "partial": "Partial",
    "written-up": "Written up",
    "proposed": "Proposed",
    "dead-end": "Dead end",
}
#: F04-T50: opens the fold a link lands in on a statement's page.
NODE_SCRIPT = '<script src="/node.js"></script>'
#: F04-T54: draws Confirm and Dispute on an awaiting literature proposal, on ``/me/`` and on a
#: node's page, after ``session.js`` has answered; ``$repo`` is the graph repository, so a pull
#: request is linked only when it is on it.
LITERATURE_SCRIPT = '<script src="/literature.js" data-repo="$repo"></script>'
#: F31-T11 (R8): draws Shelve, Unshelve and Retire for a signed-in steward of the target or a
#: curator, on a statement's page and the problem page, after ``session.js`` has answered.
SHELVE_SCRIPT = '<script src="/shelve.js" data-repo="$repo"></script>'
MATH_SCRIPTS = (
    '<script src="/vendor/katex/katex.min.js"></script>'
    '<script src="/vendor/katex/auto-render.min.js"></script>'
    '<script src="/math.js"></script>'
)
#: F19-R11: the words every block on a node page and a reading view opens with, so what a block
#: is — kernel-checked, an audited statement, unverified prose, untrusted text — is said in text and
#: never by colour alone. ``unaudited`` and ``unchecked`` are the honest words for a statement no
#: QA pass covers and for Lean no attestation covers.
PROVENANCE: dict[str, str] = {
    "kernel": "Checked by the kernel",
    "audited": "Statement audited",
    "unaudited": "Statement not audited",
    "unverified": "Informal account, unverified",
    "untrusted": "Untrusted contributor text",
    "unchecked": "Not checked",
    # F20-T8 (R13): a gloss's fixed label, a root's words of record, and a definition module.
    "gloss": "In words, unverified",
    "informal": "Curated informal statement",
    "definition": "Shared definition",
}
#: F19-T9, F20-T12: the Docs page's table of those labels, for a reader who has never seen Lean —
#: (provenance key, what it means). Every key of ``PROVENANCE`` has a row; a test holds them equal.
READING_LABELS: tuple[tuple[str, str], ...] = (
    (
        "kernel",
        "Lean the gate's kernel accepted, with the record of that check. It proves exactly the "
        "formal statement shown; whether that statement means what the problem means is the "
        "audit's question, not the kernel's.",
    ),
    (
        "audited",
        "The problem's formal statement has been checked against the problem by the statement "
        "audit (D-9): a completed quality-assurance pass, or a signature by someone who did not "
        "write the Lean. The block names the audit's state and any signers.",
    ),
    (
        "unaudited",
        "A formal statement the audit does not cover: an interior lemma or a hole, or a problem "
        "whose audit is not complete.",
    ),
    (
        "informal",
        "The problem's words of record, chosen when it was listed; its audit was made against "
        "them.",
    ),
    (
        "gloss",
        "Words saying what the Lean beside them says, written by a person or drafted by a model, "
        "and named as such. A signature on them means only that the signer read them against the "
        "Lean and they agree.",
    ),
    (
        "unverified",
        "An account of how a proof works (an explainer), shown as unverified prose about a "
        "kernel-checked proof, with who wrote it and who has signed it.",
    ),
    (
        "untrusted",
        "Text a contributor wrote that the network passes on unchecked, such as an informal "
        "argument or a skeleton's plan. Read it as a claim, never as a result.",
    ),
    (
        "unchecked",
        "Lean no check covers yet, such as a witness slot still waiting for its witness.",
    ),
    ("definition", "A definition the problem's statements share."),
)
#: F20-T8 (R14, D-36): the fixed label every explainer version renders under.
EXPLAINER_LABEL = "unverified prose about a kernel-checked proof"
#: The footer's line on every page but one (``paper_view.MOTTO``).
MOTTO = "Every result checked by Lean. Every attempt kept. Done when a person has explained it."
#: D-6 v3.53: what the "imported" mark means, on hover or focus.
IMPORTED_WORDS = (
    "Imported: the proof entered with the Lean its authors wrote, built and kernel-checked "
    "here once. It is not a result of the network."
)
#: F20-T12: the guide's sections on the Docs page carry ids under this prefix (the
#: ``prose.heading_slug`` of each level-2 heading), apart from the page's own ids.
GUIDE_ANCHOR_PREFIX = "guide-"
#: F20-R14, Q16(a): where a reader learns to improve the words — the guide's section on glosses,
#: explainers and outlines (gate/agents/AGENTS.md, rendered on the Docs page). A test holds the
#: fragment to a heading the guide has.
GLOSS_GUIDE_SECTION = "Glosses, explainers and outlines"
GLOSS_GUIDE_HREF = "/docs/words/"  # F34-T6: the short page; AGENTS.md has the full section
#: F34-T6 (R8): every anchor of the old single /docs/ page, and the page that now holds it. The
#: landing keeps each as the id of the link to that page, so an old link still lands on it.
DOCS_OLD_ANCHORS: dict[str, str] = {
    "stewards": "stewards",
    "propose": "propose",
    "review": "review",
    "registries": "registries",
    "leiden": "leiden",
    "reading": "reading",
    "glossary": "glossary",
    "connectors": "connect",
    "agents": "quick-start",
    f"{GUIDE_ANCHOR_PREFIX}{prose.heading_slug(GLOSS_GUIDE_SECTION)}": "words",
}
#: A gloss subject's kind in the page's words.
GLOSS_KIND_WORDS = {
    "statement": "statement",
    "witness": "witness",
    "relation": "relation",
    "definition": "definition module",
}
#: The words for each merged artifact an explainer chain sits on (``glosses/v1`` kinds).
ARTIFACT_WORDS = {
    "proof": "the proof",
    "alternate": "the alternate proof",
    "partial": "the partial assembly",
    "absent": "a proof no longer in the tree",
}
#: The static tree's text files ship as pages do; its binary files (the fonts) are copied by
#: ``write``.
STATIC_TEXT_SUFFIXES = frozenset({".css", ".js", ".svg", ".txt", ""})
#: F04-T12 (Q14): the Glossary, one row per site word — (key, on the site, meaning, in the
#: protocol). It is the single source for every hover card and for the Docs page's table, so a
#: definition can never differ between the two.
GLOSSARY: tuple[tuple[str, str, str, str], ...] = (
    (
        "problem",
        "Problem",
        "An open mathematical question listed on the network, with the statements its proof needs.",
        "target",
    ),
    (
        "statement",
        "Statement",
        "One formal Lean statement in a problem's proof graph. The problem's own statement is "
        "the root; the rest are pieces a proof of it draws on, or variants of it.",
        "node",
    ),
    (
        "open",
        "open",
        "No proof has closed this statement and nothing blocks starting on it. Anyone may work "
        "on it now.",
        "ready · on the frontier",
    ),
    (
        "blocked",
        "blocked",
        "Waits on other statements, or on a definition that has not been checked yet. Not "
        "accepting work. A statement waiting only for its witness is not blocked in this "
        "sense: it needs a witness.",
        "blocked",
    ),
    (
        NEEDS_WITNESS,
        "needs a witness",
        "Left open by a proof skeleton and waiting only for its witness. Supplying one is the "
        "work here and anyone may do it; once it merges, the statement is open for proof.",
        "blocked · cause witness-missing · on the frontier",
    ),
    (
        "witness",
        "witness",
        "A Lean term showing that a statement's hypotheses can all hold at once, so the "
        "statement is not true for an empty reason. It is one declaration named witness whose "
        "type is ∃ over the statement's variables of the ∧ of its hypotheses, or True when the "
        "statement has none. The gate checks it at step 7.",
        "Witness.lean · D-29 · D-4 step 7",
    ),
    (
        "proved",
        "proved",
        "A proof passed all nine checks and was merged. Proved is not the same as explained.",
        "proved",
    ),
    # F04-T14 (Q16): the statuses the statement graph's key can show beyond the three above.
    (
        "stale",
        "stale",
        "A statement this one depends on was replaced or invalidated, so this one waits to be "
        "re-derived against the replacement. Not accepting work.",
        "stale (D-8, D-18)",
    ),
    (
        "superseded",
        "superseded",
        "Replaced by a corrected version of the same statement. It keeps its history and any "
        "credit already earned; work goes to the newer version.",
        "superseded (D-8)",
    ),
    (
        "disputed",
        "disputed",
        "A dispute about this statement has been accepted for review. New work that depends on "
        "it is on hold until the dispute is settled.",
        "disputed (D-18)",
    ),
    (
        "abandoned",
        "abandoned",
        "A route given up as unreachable, or killed by a counterexample. It stays on the record "
        "with its cause and is never deleted.",
        "abandoned (D-14)",
    ),
    (
        "refuted",
        "refuted",
        # F04-T55 (D-12, D-30 v3.46): the root may also be refuted through a refuting variant.
        "A counterexample to this statement passed the checks and was merged, or, for the "
        "problem's own statement, a variant whose checked relation refutes it was proved. The "
        "statement is false as written.",
        "refuted (D-12, D-30 v3.46)",
    ),
    (
        "defective",
        "defective",
        "A proof that the statement is vacuous passed the checks and was merged. A curator "
        "repairs it with a new version; nobody edits a statement.",
        "defective (D-12, D-8)",
    ),
    # F04-T33 (Q34): the solid line, which every drawing with a dependency shows.
    (
        "depends-on",
        "depends on",
        "A solid line runs up from a statement to one that declared it as a dependency: the "
        "upper statement's proof may build on the lower one.",
        "deps (META.yaml)",
    ),
    # F30-T9: the selector's heading word.
    # F04-T55 (D-25 v3.46): a set settles the problem either way.
    (
        "sufficient-set",
        "sufficient set",
        "A way to settle the problem: a sufficient set is a set of statements whose proofs "
        "would settle the problem's own statement, either proving it or refuting it through a "
        "variant whose relation the gate checked, with the closing proofs of the decomposed "
        "statements on the way still to submit: one choice of route at every fork. Each set "
        "says which way it settles the problem. The tree under this heading is the navigation "
        "device: select a set, a family of sets or one route choice and the drawing shows just "
        "that part.",
        "sufficient sets (D-25 v3.40, v3.46; F27)",
    ),
    # F30-T2 (R2): the route marks the merged drawing shows (F27's AND and OR), the dead route,
    # and the closable statement (F28), each keyed when the drawing has one.
    (
        "route-and",
        "route: all of its holes",
        "A dot on the way down from a statement to the holes of one merged decomposition of it: "
        "the route closes the statement only when every hole beneath the dot is proved (AND).",
        "decompositions[] (D-12), routes (D-25 v3.40)",
    ),
    (
        "route-or",
        "any one route closes it",
        "A diamond under a statement that two or more routes, or a resolving variant, could "
        "close: any one of them suffices (OR), and so would a direct proof.",
        "routes (D-25 v3.40)",
    ),
    (
        "route-dead",
        "a route that closes nothing",
        "A crossed ring: a merged decomposition one of whose holes is refuted, defective, "
        "abandoned, superseded or not traced, so no proof can come through it.",
        "routes[].live false (D-25 v3.40)",
    ),
    # F04-T55 (D-30 v3.46): the trunk from a variant into the root, one per relation label.
    (
        "relation-resolves",
        "resolves the problem",
        "A line from a variant up into the problem's own statement: the variant's Relation.lean, "
        "checked by the gate at admission, proves that the variant implies the problem, so a "
        "proof of the variant proves the problem.",
        "relation: resolves (D-30)",
    ),
    (
        "relation-refutes",
        "refutes the problem",
        "A line, in its own colour, from a variant up into the problem's own statement: the "
        "variant's Relation.lean, checked by the gate at admission, proves that the variant "
        "implies the problem is false, so a proof of the variant refutes the problem. The "
        "statements on that side keep their status colours: a statement is not refuting by itself.",
        "relation: refutes (D-30 v3.46)",
    ),
    # F30-T16 (the owner, 2026-10-22): a partial variant is connected to the problem by its line.
    (
        "relation-partial",
        "a weaker version of the problem",
        "A dashed line from a variant up into the problem's own statement: the variant's "
        "Relation.lean, checked by the gate at admission, proves that the problem implies the "
        "variant, so the variant is a weaker version of it and a proof of it is partial progress, "
        "never a proof of the problem.",
        "relation: partial (D-30)",
    ),
    (
        "closable",
        "closable",
        "A small square: the statement's proof exists in parts, its merged decomposition and "
        "the proofs of what it needs, and nothing is proved until the closing proof that joins "
        "them passes the gate.",
        "closable (D-12 v3.41, F28)",
    ),
    (
        "use",
        "used lemma",
        "A dashed line: the proof declares this statement's merged proof as a lemma it uses, "
        "beyond the dependencies its statement declared.",
        "use line, import Nodes.«id».Proof (D-12 v3.25)",
    ),
    # F04-T39 (D-12 v3.38): the dash-dot line from a restated node under another branch.
    (
        "lemma",
        "lemma from another branch",
        "A dash-dot line runs up from a statement under another branch to one whose merged "
        "decomposition restated it as a hole. The upper statement may draw on it once it is "
        "proved and never waits on it: a hole's standing, without a hole's place in the tree.",
        "lemmas (META.yaml, D-12 v3.38)",
    ),
    (
        "outline",
        "has an outline",
        "A numbered tab: how many outlines the statement carries, an outline being an annex "
        "that names its steps. Its panel lists each one, which merged skeleton followed it and "
        "the statements that skeleton made, or that none has; an annex with no steps is listed "
        "under Notes and not counted. An outline is the contributor's own text, unverified.",
        "annex/v2 steps (D-31 v3.26)",
    ),
    # F30-T11 (D-14 v3.26 as amended by v3.46): the band under the drawing.
    (
        "proposed-for",
        "speculative statement",
        "A statement not connected to the problem: a speculative statement proposed for it (or "
        "its revision), or a related variant, with its own holes, in the column at the right of "
        "the drawing. No line joins it to the tree at rest: hover or select it to light the "
        "lines the record has measured from it (a proof that uses it, a lemma, a relation). "
        "Everything connected to the problem, variants with a checked relation included, is in "
        "the tree; a statement lives in one place, never both.",
        "proposed-for record (D-14 v3.26, v3.46)",
    ),
    (
        "unmeasured",
        "not measured",
        "The gate has not yet recorded which statements this proof's term uses (it was merged "
        "before the record kept that), so the drawing follows what was declared instead, which "
        "can only add statements the proof did not need.",
        "proofs[].used null (F08-T27)",
    ),
    (
        "explained",
        "Explained",
        "A person who can explain the proof without the tool that produced it has signed the "
        "explainer. This is the count the network is judged by.",
        "digested",
    ),
    ("written", "Written up", "A paper or note about the proof exists.", "written-up"),
    (
        "steward",
        "Steward",
        "The named mathematician who has committed to understand and write up whatever the "
        "network produces on a problem. A problem without one does not accept work.",
        "steward (D-32)",
    ),
    # F04-T31: the words a resolved problem wears when its root was not proved (D-33, F03-T17).
    (
        "disproved",
        "disproved",
        "A counterexample to the problem's own statement passed the checks and was merged, so "
        "the conjecture is false as stated. The problem is resolved; its statements take no more "
        "work at the root.",
        "resolved · root refuted (D-33, D-12)",
    ),
    (
        "ill-posed",
        "shown ill-posed",
        "A proof that the problem's own statement is vacuous passed the checks and was merged: "
        "as formalized it holds for an empty reason and says nothing. The problem is resolved; a "
        "curator may list a repaired version.",
        "resolved · root defective (D-33, D-12, D-8)",
    ),
    (
        "needs-steward",
        "Needs a steward",
        "Listed and reviewable, but no mathematician has committed to it yet, so it does not "
        "accept work.",
        "no steward · refuses claims",
    ),
    (
        "curator",
        "Curator",
        "Reads the prior art before a problem is listed. A problem found in the literature is "
        "relabelled a known result.",
        "curator (D-6)",
    ),
    (
        "unchecked",
        "statement unchecked",
        "Nobody other than its author has yet judged whether the Lean says what the conjecture "
        "says. The kernel cannot decide this; a person must.",
        "fidelity: mechanical-only",
    ),
    (
        "checked",
        "statement checked",
        "Someone read the Lean back into words and compared it with the conjecture, but has not "
        "signed. Grade rises to signed once a non-author signs.",
        "fidelity: hand-checked, unsigned",
    ),
    (
        "signed",
        "statement signed",
        "Someone who did not write the Lean has signed that it says what the conjecture says.",
        "fidelity: non-author signature",
    ),
    (
        "work-on",
        "Work on",
        "A courtesy signal to others that you are working on a statement. It expires on its own "
        "and never blocks anyone.",
        "claim (D-25)",
    ),
    (
        "shelved",
        "shelved",
        "A steward of the problem or a curator judged that the statement does not serve the "
        "root, and said why. It is hidden from the routes view, off the frontier, and work on "
        "it is refused, until an unshelve record lifts it. Its status is unchanged: a proved "
        "statement stays proved, and a route may still rest on it.",
        "shelving record (D-14 v3.47)",
    ),
    (
        "harder",
        "strictly harder",
        "Every way to settle the problem through this statement needs everything some other "
        "way needs, and more, so it is not offered: it is hidden from the routes view, off the "
        "frontier and out of the sets, and no one can claim it. Nobody decided this; it is "
        "worked out again at every merge, so it comes back by itself once the extra work is "
        "done or a new route changes the picture. Work on it is still accepted.",
        "strictly harder route (D-25 v3.52)",
    ),
    (
        "attempt",
        "Attempt",
        "Any proof submitted, pass or fail. Failures are kept on the record and count as "
        "contributions.",
        "attempt (D-13)",
    ),
)
GLOSSARY_BY_KEY: dict[str, tuple[str, str, str]] = {
    key: (label, meaning, proto) for key, label, meaning, proto in GLOSSARY
}
#: The Problems page's legend, in order: the glossary keys it shows and which carry a status dot.
LEGEND_KEYS = (
    "open",
    NEEDS_WITNESS,
    "blocked",
    "proved",
    "explained",
    "written",
    "steward",
    "unchecked",
    "work-on",
)
#: F04-T14 (Q16): the statement graph's key. The three base states are always shown; a status
#: from ``LEGEND_EXTRA`` is shown, in this order, when a statement in the graph has it. Each is a
#: glossary key and a ``dot-<key>`` / ``status-<key>`` class in the stylesheet.
LEGEND_BASE = ("proved", "open", "blocked")
#: The keys that wear a status dot wherever a legend shows them.
DOTTED_KEYS = (*LEGEND_BASE, NEEDS_WITNESS)
LEGEND_EXTRA = ("stale", "disputed", "superseded", "abandoned", "refuted", "defective")
#: F30-T2 (R2): the drawing's route marks, in key order, each shown when the drawing has one.
ROUTE_MARK_KEYS = (
    "route-and",
    "route-or",
    "route-dead",
    "closable",
    "relation-resolves",  # F04-T55 (D-30 v3.46): the trunks, each when the drawing has one
    "relation-refutes",
    "relation-partial",  # F30-T16
    SHELVED,  # F31-T10 (R7): a mark on a statement's pill, not a status (F31-Q7)
    "harder",  # F27-R14 (D-25 v3.52): a mark too, never a status
)
#: F04-T21 (Q23): the Docs state map's keys. Every status ``graph.json`` can publish, as the
#: site's word (F03-Q8: ``speculative`` reads open, so nine words for ten statuses), and the seven
#: words a problem's status tag can wear; each key item is the hover card those pages use.
STATE_MAP_STATEMENT_KEYS = (
    "open",
    NEEDS_WITNESS,
    "blocked",
    "proved",
    "refuted",
    "defective",
    "stale",
    "disputed",
    "superseded",
    "abandoned",
)
#: F04-T31 (F03-T17, D-33 as written): a resolved problem's word follows its root's status in
#: ``graph.json`` — a counterexample or a vacuity certificate resolves a problem as a proof does,
#: and the site may not call either one "proved". Any other root status (a problem resolved by a
#: ``resolves`` variant) reads "proved".
RESOLUTION_WORDS: dict[str, str] = {"refuted": "disproved", "defective": "shown ill-posed"}
#: What a resolved problem's page says is on the record, by its word.
RESOLUTION_RECORD: dict[str, str] = {
    "proved": "a proof is on the record",
    "disproved": "a counterexample is on the record",
    "shown ill-posed": "a vacuity certificate is on the record",
}
#: The closing artifact each word names, for the digestion counts.
RESOLUTION_ARTIFACT: dict[str, str] = {
    "proved": "proof",
    "disproved": "counterexample",
    "shown ill-posed": "vacuity certificate",
}
STATE_MAP_PROBLEM_KEYS = (
    "open",
    "needs a steward",
    "proved",
    "disproved",
    "shown ill-posed",
    "dormant",
    "known result",
)
#: A problem's status on the public pages (the handoff's three words), each with its definition.
PROBLEM_STATUS_DEFS: dict[str, str] = {
    "open": "Listed, and its statements accept work.",
    "proved": "Its root statement has a merged proof. Not yet explained or written up.",
    # F04-T55 (D-30 v3.46): or a proved variant whose checked relation refutes the root.
    "disproved": (
        "A merged counterexample, or a proved variant whose checked relation refutes it, "
        "refutes its root statement: the conjecture is false as stated."
    ),
    "shown ill-posed": (
        "A merged vacuity certificate shows its root statement holds for an empty reason, so as "
        "formalized it says nothing."
    ),
    "needs a steward": (
        "Listed and reviewable, but nobody has committed to it yet, so it does not accept work."
    ),
    "dormant": "Set aside: its source lists it as resolved elsewhere, or a curator paused it.",
    "known result": "Found in the literature after listing, so it is a known result, not open.",
}
#: F04-T64: the mark on a problem its own source lists as settled, and what the mark means.
SETTLED_MARK = "settled elsewhere"
#: F04-T65: a variant's relation that settles the problem (D-30), as the head says it.
SETTLED_HERE = {
    "refutes": ("Disproved here", "a disproof"),
    "resolves": ("Proved here", "a proof"),
}
SETTLED_WORDS = (
    "Settled elsewhere: the source this problem came from now lists it as settled. That is the "
    "source's word. The status here changes only when something that settles it merges here."
)
#: The Erdős site's words for a problem the usual axioms were shown not to prove, not to refute, or
#: neither: no proof or counterexample is on offer, so "settled" would say more than is known.
AXIOM_STATES: frozenset[str] = frozenset({"independent", "not provable", "not disprovable"})
AXIOMS_MARK = "limited by the axioms"
AXIOMS_WORDS = (
    "Limited by the axioms: work elsewhere shows that the usual axioms of set theory cannot prove "
    "this statement, cannot refute it, or can do neither. The source's word says which."
)
#: The sources a notice can cite, by the start of the url it cites (``opn_gate.watch``).
NOTICE_SOURCES: tuple[tuple[str, str], ...] = (
    ("https://github.com/google-deepmind/formal-conjectures/", "Formal Conjectures"),
    ("https://www.erdosproblems.com/", "The Erdős problems site"),
)
#: The fidelity grades the index publishes, as the site's tag words (Vocabulary).
FIDELITY_KEYS: dict[str, str] = {
    "mechanical-only": "unchecked",
    "hand-checked": "checked",
    "screened-and-signed": "signed",
    "signed": "signed",
}
#: The words for a statement's place in its problem, by origin (graph/v3).
ORIGIN_ROLES: dict[str, str] = {
    "skeleton-hole": "left open by a proof skeleton",
    "compiler-derived": "derived by the compiler",
    # F22-T17 (8): a statement's origin says who proposed it; whether a proof uses it is the proof
    # row's to say, from the term (F18), and a contributor's proposal may be used by none.
    "authored": "proposed by a contributor",
}
RELATION_ROLES: dict[str, str] = {
    "resolves": "a variant that resolves the problem",
    "refutes": "a variant that refutes the problem",  # D-30 v3.46 (F04-T55)
    # Testers 2026-10-27 (D-F-D4): a partial variant is the problem made weaker, never a route
    # (a route is a decomposition); the words are the drawing key's (``relation-partial``).
    "partial": "a weaker version of the problem: partial progress, never a proof of it",
    "related": "a related variant",
}
#: F04-T55 (D-30 v3.46): a root refuted through a proved ``refutes`` variant (D-12 v3.42's
#: closure, the other way) reads "disproved" like one with its own counterexample, but what is on
#: the record is the variant's proof, never a counterexample file.
REFUTED_BY_VARIANT_RECORD = "a refuting variant is proved on the record"
REFUTED_BY_VARIANT_ARTIFACT = "refuting variant's proof"
#: F04-T27 (testers 2026-09-29, item 9): the pages said a problem without a steward "refuses
#: work" while the index carried ``policy.steward_rule.enforced: false`` and every such problem
#: was claimable. The sentences that state the rule are chosen by that switch: in force, or
#: announced and not yet enforced. Each in-force sentence keeps its one home in the constants
#: above; these are the announced forms, substituted by :func:`wording`.
ANNOUNCED = "not yet enforced"
STEWARD_ANNOUNCED = (
    "The named mathematician who has committed to understand and write up whatever the "
    "network produces on a problem. The rule that a problem without one would refuse work is "
    f"announced and {ANNOUNCED}: such a problem still accepts work and says so."
)
NEEDS_STEWARD_ANNOUNCED = (
    "Listed and reviewable, and no mathematician has committed to it yet. It still accepts "
    f"work: the steward rule is announced and {ANNOUNCED}."
)
NEEDS_STEWARD_PROTO_ANNOUNCED = "no steward · still claimable"
NEEDS_STEWARD_STATUS_ANNOUNCED = (
    "Listed and reviewable, and nobody has committed to it yet; it still accepts work until the "
    f"steward rule is enforced ({ANNOUNCED})."
)
RULE_STEWARD_ANNOUNCED = (
    "A named mathematician commits to understand and write up whatever is produced. The rule "
    f"that a problem without one would refuse work is announced and {ANNOUNCED}: today such a "
    "problem is published, says it needs a steward, and still accepts work."
)
ABOUT_STEWARD_IN_FORCE = (
    "It accepts work only while a named mathematician, its steward, has signed a commitment to "
    "understand and write up whatever the network produces on it, and who may prove on it as "
    "well."
)
ABOUT_STEWARD_ANNOUNCED = (
    "It is to have a named mathematician, its steward, who signs a commitment to understand and "
    "write up whatever the network produces on it, and who may prove on it as well; the rule "
    f"that a problem without one would refuse work is announced and {ANNOUNCED}, so such a "
    "problem "
    "still accepts work and says so."
)
DOCS_STEWARD_IN_FORCE = (
    "An open problem is claimable on this network only while it has a steward: a mathematician "
    "who has committed, before anyone starts proving, to receive whatever comes of it (D-32 "
    "v3.17)."
)
DOCS_STEWARD_ANNOUNCED = (
    "An open problem is meant to have a steward: a mathematician who has committed, before "
    "anyone starts proving, to receive whatever comes of it (D-32 v3.17). The rule that a "
    f"problem is claimable only while it has one is announced and {ANNOUNCED}: until the "
    "graph's policy.json enforces it, a problem without a steward still accepts work and its "
    "page says so."
)
STATES_STEWARD_IN_FORCE = "an open problem accepts work only while it has a steward"
STATES_STEWARD_ANNOUNCED = (
    f"an open problem is to accept work only with a steward, a rule announced and {ANNOUNCED}"
)
DOCS_STEP_DOWN_IN_FORCE = (
    "a problem left with no steward is published and reviewable but refuses claims until "
    "someone else commits."
)
DOCS_STEP_DOWN_ANNOUNCED = (
    "a problem left with no steward says so on its page, and will refuse claims until someone "
    f"else commits once the rule is enforced ({ANNOUNCED} today)."
)


def wording(enforced: bool) -> dict[str, Any]:
    """Every sentence that states the steward rule, in the form the switch calls for: the
    glossary (by key and in order), the problem-status definitions, the About rules and the
    template sentences (F04-T27)."""
    glossary = list(GLOSSARY)
    rules = list(ABOUT_RULES)
    about, docs, step_down = ABOUT_STEWARD_IN_FORCE, DOCS_STEWARD_IN_FORCE, DOCS_STEP_DOWN_IN_FORCE
    states = STATES_STEWARD_IN_FORCE
    status = dict(PROBLEM_STATUS_DEFS)
    if not enforced:
        for i, (key, label, _meaning, proto) in enumerate(glossary):
            if key == "steward":
                glossary[i] = (key, label, STEWARD_ANNOUNCED, proto)
            elif key == "needs-steward":
                glossary[i] = (key, label, NEEDS_STEWARD_ANNOUNCED, NEEDS_STEWARD_PROTO_ANNOUNCED)
        rules = [
            (title, RULE_STEWARD_ANNOUNCED if title == "Worked on only with a steward" else words)
            for title, words in rules
        ]
        status["needs a steward"] = NEEDS_STEWARD_STATUS_ANNOUNCED
        about, docs, step_down = (
            ABOUT_STEWARD_ANNOUNCED,
            DOCS_STEWARD_ANNOUNCED,
            DOCS_STEP_DOWN_ANNOUNCED,
        )
        states = STATES_STEWARD_ANNOUNCED
    return {
        "glossary": tuple(glossary),
        "by_key": {key: (label, meaning, proto) for key, label, meaning, proto in glossary},
        "status_defs": status,
        "rules": tuple(rules),
        "about_steward": about,
        "docs_steward": docs,
        "docs_step_down": step_down,
        "states_steward": states,
    }


#: F15-R13 copy for the About page's four rules (the design file's ``steps3``).
ABOUT_RULES: tuple[tuple[str, str], ...] = (
    (
        "Listed only after a search",
        "A curator searches the literature and records what was found. A problem found there "
        "is relabelled a known result.",
    ),
    (
        "Worked on only with a steward",
        "A named mathematician commits to understand and write up whatever is produced. "
        "Without one the problem is published and refuses work.",
    ),
    (
        "Statement checked by a non-author",
        "A statement is graded unsigned until someone who did not write the Lean signs that it "
        "means what the conjecture means; the signatures are counted and named.",
    ),
    (
        "Proved, then explained",
        "A merged proof marks the problem proved and unexplained until a person signs the "
        "explainer and a paper or note exists.",
    ),
)
DECISIONS_DOC = Path(__file__).resolve().parents[2] / "docs" / "architecture_decisions.html"
FUNNEL_DOCS = Path(__file__).resolve().parents[1] / "docs"  # F10-R9: site/docs/*.md
#: F04-T40 (Q41): who runs the network and how to reach them, on the About page.
CONTACT_NAME = "Michael Higgins"
CONTACT_EMAIL = "michael.higgins.data@gmail.com"
CONTACT_LINKEDIN = "https://www.linkedin.com/in/michael-higgins-data/"
#: F15-R11: the off-site links the site's own copy may carry — dated external evidence and the
#: About page's two contact links (F04-T40), each url exact, the one other way past F04-R13's
#: checker besides a validated record (F11-Q11). A page that links anywhere else off-origin is a
#: build failure; the rule itself is unchanged.
COPY_LINKS: frozenset[str] = frozenset(
    {
        "https://mathandai.org/",  # the declaration of 2026-09-11, 25 Fields medallists
        "https://leidendeclaration.ai/",  # the Leiden Declaration, 2026-06-02
        "https://terrytao.wordpress.com/2026/08/12/a-digestion-of-the-proof-of-sendovs-conjecture/",
        "https://terrytao.wordpress.com/2026/09/11/a-severe-misalignment-of-ai-in-mathematics/",
        "https://palomar-registry.org/",  # F25-R17: the registry the Docs page describes (D-10)
        f"mailto:{CONTACT_EMAIL}",  # F04-T40
        CONTACT_LINKEDIN,  # F04-T40
    }
)
#: F15-R11: the Leiden compliance table, one row per objection of the research note's §5
#: (docs/research_math_and_ai_2026-09.html), read against decisions v3.17: (objection, what
#: the protocol does, what it does not).
LEIDEN_ROWS: tuple[tuple[str, str, str], ...] = (
    (
        "A certificate is not understanding",
        "Explainers per proved node, hashed, attributed and labelled unverified (D-3); an "
        "explainer may be signed by a real-identity contributor affirming they can explain the "
        "proof without the tool that produced it, and only signed explainers count (D-3 v3.17); "
        "a resolved target carries a digestion state, undigested until every node of the closing "
        "proof is explained and written-up once the paper exists (D-33 v3.17); each problem "
        "shows proved, explained and written up as its mark (D-36 v3.48).",
        "Nothing renders the graph as a blueprint yet, and an explainer still waits for a person "
        "to press merge.",
    ),
    (
        "Benchmark racing corrupts incentives",
        "No leaderboard (D-34); the home page shows what happened lately on the record, and no "
        "counts (D-36 v3.48); the network announces no result beyond the registry report-back, "
        "which "
        "carries the digestion state, and the paper (D-33 v3.17); the raw resolution count is "
        "too rare to steer by (Stages).",
        "The record is public, so anyone else may still count.",
    ),
    (
        "Undigested proofs are abandoned",
        "A steward is attached to every open problem before it can be claimed, committed to "
        "understand and write it up, and the problem refuses claims without one (D-6, D-32 "
        "v3.17); the write-up role is theirs from the first day.",
        "Best efforts and no deadline: a steward may step down, and the record then waits.",
    ),
    (
        "Attribution, plagiarism, scooping",
        "A prior-art search before listing, and a target found in the literature is relabelled "
        "a known result, never paid as novelty (D-6); statements are inherited from the public "
        "registry and resolutions reported back to it (D-10); every node records the human "
        "operator, the model and the tooling (D-19, D-23); no machine authorship (D-32); a "
        "registration's authors are the ledger's identities under their pseudonyms or recorded "
        "names and never a model (D-19 v3.37); an upstream edit or a resolution elsewhere is "
        "watched for (D-10 v3.12).",
        "The search performed at intake is recorded as its summary, not as the queries run.",
    ),
    (
        "The training pipeline for students is destroyed",
        "Nothing.",
        "A proof network has no answer for students; the sentence below says so.",
    ),
    (
        "Fields are evacuated once their problems fall",
        "Intake is curated, not open, and a problem is listed only when a mathematician from its "
        "community has committed to it or proposed it (D-6 v3.17); a proposer may keep a "
        "statement in-network rather than upstream it (D-10 v3.17).",
        'No reservation mechanism: a community cannot say "not this one" except by no steward '
        "committing.",
    ),
    (
        "Companies set the agenda; the process is undisclosed",
        "Public by default (D-26); every gate run's attestation is published, pass or fail (D-5, "
        "D-34); failed attempts are first-class records with typed goal states (D-13); the "
        "harness is anyone's (D-1); problems come from mathematicians' own proposals first "
        "(D-6 v3.17).",
        "The network is not an entity and formally endorses nothing (D-24).",
    ),
    (
        "Volume nobody can check",
        "Kernel replay, an axiom allowlist and a pinned toolchain on every proof (D-4); graded "
        "statement fidelity with a screening pass and non-author signatures (D-9); intake "
        "bounded by the stewards willing to receive it (D-32 v3.17).",
        "Fidelity is checked; nothing bounds how much a steward has to digest.",
    ),
    (
        "Ethics, environment, ownership of training data",
        "The data licence is fixed before the first external contributor, and annex prose is "
        "licensed by its author or not accepted (D-23).",
        "Nothing beyond the open items the decisions already record.",
    ),
)
PROPOSAL_FORM = "problem-proposal.yml"  # the graph's .github/ISSUE_TEMPLATE/ (F15-R13)
#: F15-R10 (D-10 v3.17): the report-back sentence per digestion state, the words a source
#: registry reads instead of "solved".
DIGESTION_WORDS: dict[str, str] = {
    "undigested": "kernel-checked, not yet explained",
    "explained": "kernel-checked and explained by a person",
    "written-up": "kernel-checked, explained and written up",
}


def document_head(text: str) -> tuple[str, str]:
    """A document's title (its first heading) and summary (its first paragraph's first sentence)."""
    title, summary = "Untitled", ""
    lines = [line.strip() for line in text.splitlines()]
    for i, line in enumerate(lines):
        if line.startswith("# "):
            title = line[2:].strip()
            rest = lines[i + 1 :]
            paragraph: list[str] = []
            for after in rest:
                if not after and paragraph:
                    break
                if after and not after.startswith("#"):
                    paragraph.append(after)
            summary = " ".join(paragraph).split(". ")[0].rstrip(".") + "." if paragraph else ""
            break
    return title, summary


_STRIP_RE = re.compile(r"<link\b[^>]*>|<script\b.*?</script>", re.S | re.I)
#: F34-T10: a tag, for the search index's plain text
_TAG_RE = re.compile(r"<[^>]+>")
_STYLE_RE = re.compile(r"<style\b[^>]*>(.*?)</style>", re.S | re.I)
#: F34-T1 (R3): the wordmark is the way home, so the nav names the four sections only.
NAV = (
    ("/problems/", "Problems"),
    ("/contributors/", "Contributors"),
    ("/docs/", "Docs"),
    ("/about/", "About"),
)
#: The masthead's one primary action (F04-T12): every open statement, filtered client-side.
NAV_ACTION = ("/problems/?filter=open", "Work on a statement")
#: Where the merged Problems page lives, and the old paths that now redirect to it (Q14).
PROBLEMS_PATH = "/problems/"
#: F04-T63 (Q61): the registry's collections, by the second segment of a record's upstream path.
#: A segment not listed is split on its capitals ("WrittenOnTheWallII" → "Written On The Wall II").
COLLECTIONS: dict[str, str] = {
    "ErdosProblems": "Erdős Problems",
    "Wikipedia": "Wikipedia",
    "GreensOpenProblems": "Green's open problems",
    "Paper": "Papers",
    "Millennium": "Millennium problems",
    "Millenium": "Millennium problems",
    "OEIS": "OEIS",
    "Arxiv": "arXiv",
    "Books": "Books",
    "Mathoverflow": "MathOverflow",
    "HilbertProblems": "Hilbert's problems",
    "Kourovka": "Kourovka notebook",
    "LittProblems": "Litt's problems",
    "OptimizationConstants": "Optimization constants",
    "Other": "Other collections",
}
#: Domain tags whose words are not the tag with its hyphens replaced and its first letter raised.
TOPIC_WORDS: dict[str, str] = {"pde": "PDE", "oeis": "OEIS"}


def collection_label(record: dict[str, Any] | None) -> str:
    """F04-T63: which of the registry's collections a problem's statement came from, from the
    record's ``provenance.upstream_path``; empty for a statement with no upstream path."""
    path = str(((record or {}).get("provenance") or {}).get("upstream_path") or "")
    parts = path.split("/")
    if len(parts) < 3:
        return ""
    segment = parts[1]
    if segment in COLLECTIONS:
        return COLLECTIONS[segment]
    return re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", segment)


#: F36-T12: a record's source by its kind (``target/v4``'s enum), in words.
SOURCE_KINDS: dict[str, str] = {
    "erdos": "the Erdős problems site",
    "formal-conjectures": "Formal Conjectures",
    "arxiv": "arXiv",
    "other": "an outside source",
}


def licence_words(licence: str) -> str:
    """A source's licence, escaped; ``none-stated`` is a real answer (F11-R10), said in words."""
    if licence == "none-stated":
        return "the source states no licence"
    return f"licence {esc(licence)}"


#: F34-T29: the longest title head the kicker takes as the problem's name.
PROBLEM_NAME_MAX = 40
#: F34-T49: how many routes "also used by" names before it counts the rest.
ALSO_USED_MAX = 3


def route_of_view(selector: str, view: str | None) -> tuple[str, str] | None:
    """F34-T33: the route name and counts the selector's numbered end for ``view`` carries, or
    ``None`` when no end draws that view (no routes, or a view that is not one route)."""
    if not view:
        return None
    m = re.search(
        rf'<g class="sel-node kind-leaf[^"]*" data-view="{re.escape(escape(view))}"[^>]*'
        r'data-route="([^"]+)" data-count="([^"]+)"',
        selector,
    )
    return (unescape(m.group(1)), unescape(m.group(2))) if m else None


def plain_label(label: str) -> str:
    """F34-T42: a label as plain text for an SVG chip: TeX delimiters and markdown emphasis
    dropped, since the chip's text is never rendered as markup."""
    return re.sub(r"[$*_`]", "", label).strip()


def group_heading(named: str, routes: Sequence[str]) -> str:
    """F34-T44 (REMINDERS item 18): a §2 group's heading — 'For "<the statement>"', then the
    routes it lies on ("(Route 2)", "(Routes 2, 5)"); none named for a statement on every route."""
    head = f"For &ldquo;{named}&rdquo;"
    if not routes:
        return head
    if len(routes) == 1:
        return f"{head} ({esc(routes[0])})"
    nums = ", ".join(esc(r.removeprefix("Route ")) for r in routes)
    return f"{head} (Routes {nums})"


def routes_drawing(selector: str, layouts_json: str) -> dict[str, list[tuple[str, str]]]:
    """F34-T49: each statement's routes as (name, view) — "Route n" and the view its numbered end
    draws — from the pickers' numbered ends (T33; the harder picker's too, each end once) and the
    statements each one's layout draws, a fold's among them (the route's whole layout)."""
    ends = list(
        dict.fromkeys(
            (unescape(m.group(1)), unescape(m.group(2)).split(" · ", 1)[0])
            for m in re.finditer(
                r'<g class="sel-node kind-leaf[^"]*" data-view="([^"]+)"[^>]*data-route="([^"]+)"',
                selector,
            )
        )
    )
    body = re.search(r">(.*)</script>", layouts_json, re.S)
    lays = json.loads(body.group(1).replace("<\\/", "</")) if body else {}
    out: dict[str, list[tuple[str, str]]] = {}
    for view, name in sorted(ends, key=lambda e: int(e[1].split()[-1])):
        whole = lays.get(f"{view}{one_view.ALL_OPEN}") or lays.get(view) or {}
        for nid in whole.get("nodes") or {}:
            out.setdefault(nid, []).append((name, view))
    return out


def routes_holding(selector: str, layouts_json: str) -> dict[str, list[str]]:
    """F34-T44: each statement's routes ("Route n"), from the selector's numbered ends (T33) and
    the statements each one's layout draws; a statement on every route maps to none."""
    drawn = routes_drawing(selector, layouts_json)
    total = len({view for held in drawn.values() for _name, view in held})
    return {n: ([name for name, _v in r] if len(r) < total else []) for n, r in drawn.items()}


#: A file link labelled with its whole path in the graph (``Renderer.file_link``'s default).
_FILE_PATH_LABEL = re.compile(r'(<a class="file" href="[^"]*">)targets/[^<]*/([^/<]+)</a>')


def short_file_labels(html: str) -> str:
    """F34 round 2 (no raw id outside the sidenotes and the Record): in a statement's panel a
    link to a file of the record is labelled with the file's name; its whole path, which spells
    out the statement's id, is where the link goes."""
    return _FILE_PATH_LABEL.sub(r"\1\2</a>", html)


def beneath_proved(
    off: Iterable[str], deps: Mapping[str, Sequence[str]], proved: Iterable[str]
) -> set[str]:
    """F34-T49 (ROUND-2 D7): of the statements no route draws (``off``), those only a finished
    proof rests on — a dependency of a proved statement, or of another such piece."""
    off, done = set(off), set(proved)
    users: dict[str, list[str]] = {}
    for user, needs in deps.items():
        for n in needs:
            users.setdefault(n, []).append(user)
    out: set[str] = set()
    changed = True
    while changed:
        changed = False
        for n in off - out:
            if any(u in done or u in out for u in users.get(n, [])):
                out.add(n)
                changed = True
    return out


def problem_name(title: str) -> str | None:
    """F34-T29 (REMINDERS item 2): the problem's name, the head of a record title before its
    colon ("Erdős problem 257: Let A ..." names "Erdős problem 257"); ``None`` for a title with
    no short head, or one with mathematics in it."""
    head, colon, _rest = title.partition(":")
    head = head.strip()
    if not colon or not head or len(head) > PROBLEM_NAME_MAX or "$" in head:
        return None
    return head


def topic_words(tag: str) -> str:
    """A domain tag as a heading: ``number-theory`` → ``Number theory``."""
    if tag in TOPIC_WORDS:
        return TOPIC_WORDS[tag]
    words = tag.replace("-", " ")
    return words[:1].upper() + words[1:]


def topic_of(record: dict[str, Any] | None) -> str:
    """The problem's first domain tag, or ``other`` for a problem with no curated record."""
    domains = (record or {}).get("domains") or []
    return str(domains[0]) if domains else "other"


#: F34-T24 (R15): the outline's fold rule, one with the drawing's home module


def figure_top(svg: str, layouts_json: str, *, rows: int = 3) -> tuple[str, int]:
    """F34-T21 (Home's Figure 1, as the mockup): the routes drawing at rest cut after its first
    ``rows`` rows of statements, and how many statements the cut leaves out. A junction is no
    row; the drawing is returned whole when it has no more rows than that."""
    found = re.search(r'id="graph-layouts">(.*?)</script>', layouts_json, re.S)
    if found is None:
        return svg, 0
    lay = json.loads(found.group(1).replace("<\\/", "</")).get(one_view.ROUTES) or {}
    statements = {nid: at[1] for nid, at in (lay.get("nodes") or {}).items() if "@" not in nid}
    levels = sorted(set(statements.values()))
    if len(levels) <= rows:
        return svg, 0
    cut = levels[rows]
    more = sum(1 for y in statements.values() if y >= cut)
    height = max(cut - 12, 1)
    out = re.sub(
        r'viewBox="0 0 (\d+(?:\.\d+)?) [\d.]+"', rf'viewBox="0 0 \1 {height}"', svg, count=1
    )
    out = re.sub(
        r'(<svg class="dag"[^>]*?) height="[\d.]+"', rf'\1 height="{height}"', out, count=1
    )
    return out, more


def question_groups(kinds: list[str]) -> list[tuple[int, int, str]]:
    """F34-T19: runs of one kind in a list of questions, as (first, last, kind), 1-based."""
    out: list[tuple[int, int, str]] = []
    for i, kind in enumerate(kinds, start=1):
        if out and out[-1][2] == kind:
            out[-1] = (out[-1][0], i, kind)
        else:
            out.append((i, i, kind))
    return out


def question_group_head(first: int, last: int, kind: str) -> str:
    """The heading of a run of several questions of one kind; ``""`` for a single question."""
    return "" if first == last else f"Questions {first}\N{EN DASH}{last}: {kind} changes"


STEWARD_PATH = "/steward/"
#: F34-T12 (R14): the routes' two views, switched by graph.js.
ROUTE_TABS = (
    '<div class="route-tabs" role="tablist" aria-label="Routes" hidden>'
    '<button type="button" role="tab" aria-controls="sets-tree" aria-selected="true">Tree'
    "</button>"
    '<button type="button" role="tab" aria-controls="sets-list" aria-selected="false">List'
    "</button></div>"
)
#: F34-T53: §1's opening sentence and the figure's caption, as the mockups word them; a problem
#: with no route keeps the plain ones.
ROUTES_CUE = (
    "The problem is taken apart into Lean statements along routes: each route is a set of "
    "statements that would settle it. Choose a route to draw it as a tree; select any statement "
    "to read it in the panel."
)
PLAIN_CUE = (
    "The problem's own statement is the one selected when the page opens. A statement is drawn "
    "above the statements it depends on, so the pieces of its proof are below it and a variant "
    "that uses it is above it. Select one to see its record."
)
FIGURE_CAPTION = (
    "<strong>Figure 1.</strong> The selected route as a tree: each statement above the "
    'statements its proof needs; a dot <span class="cap-dot" aria-hidden="true"></span> joins '
    "statements proved together. Proved statements fold into one box, except on a route with "
    "nothing open, which is drawn whole. Select a statement to read it in the panel."
)
PLAIN_CAPTION = "Select a statement to see its record."
#: F36-T11: a problem with one route: there is nothing to choose, so nothing says to.
ONE_ROUTE_CUE = (
    "The problem is taken apart into the Lean statements below, which together would settle it. "
    "Select any statement to read it in the panel."
)
ONE_ROUTE_CAPTION = FIGURE_CAPTION.replace("The selected route as a tree", "The route as a tree")


def picker_hint(*, refutes: bool, proofs: bool = False) -> str:
    """F34-T53: the one line under the picker's tree. The colours are named only when a route
    of the other colour is there to tell apart, and (F36-T11) the ends marked P when there is
    a finished proof."""
    sides = (
        ' <strong>Black</strong>: proves the problem. <strong class="hint-rust">Rust</strong>: '
        "would disprove it, through a counterexample statement."
        if refutes
        else ""
    )
    ends_p = (
        " An end marked <strong>P</strong> is a finished proof: it draws the statements that "
        "proof&rsquo;s Lean term rests on."
        if proofs
        else ""
    )
    return (
        '<p class="picker-hint"><span class="hint-ends">Each numbered end is a route; click one '
        f"to draw it below.</span>{ends_p}{sides}</p>"
    )


REDIRECTS = (("targets/index.html", PROBLEMS_PATH), ("frontier/index.html", PROBLEMS_PATH))
#: F24-R9 (D-32 v3.34): the rules page, every panel setting with its value, day and reason.
RULES_PATH = "/rules/"
#: The write-up ladder, lowest first (D-32 v3.34); ``withdrawn`` is outside it.
WRITEUP_LADDER = (
    "drafted",
    "written",
    "steward-signed",
    "panel-verified",
    "released",
    "on-arxiv",
    "submitted",
    "accepted",
)
#: writeup/v2's patterns: an identifier the site builds a link from must match them, so a link is
#: only ever ``https://arxiv.org/abs/<id>`` or ``https://doi.org/<doi>`` (F11-Q11).
ARXIV_RE = re.compile(r"^[0-9]{4}\.[0-9]{4,5}(v[0-9]+)?$")
DOI_RE = re.compile(r"^10\.[0-9]{4,9}/[!-~]+$")
#: Each panel setting's name in words; a setting this map does not know is named from its key,
#: so a new one in the schema still reaches the rules page.
SETTING_WORDS = {
    "vote_threshold": "Share of counted votes a motion needs",
    "vote_window_days": "How long a motion stays open",
    "vote_minimum": "Fewest counted votes on a larger panel",
    "vote_minimum_from": "Panel size from which that minimum applies",
    "steward_cap": "Most stewardships one person may hold",
    "steward_lapse_days": "Quiet time before a steward lapses",
}
#: A definition's Lean, for the statement row's role word (the mock's "definition" rows).
_DECL_RE = re.compile(
    r"^\s*(?:@\[[^\]]*\]\s*)?(?:noncomputable\s+|private\s+|protected\s+)*"
    r"(def|abbrev|inductive|structure|class)\b",
    re.M,
)


def more_statements_words(n: int, n_open: int) -> str:
    """F04-T34: a problem card's fold, in words ("14 more statements, 3 open")."""
    words = f"{n} more statement{'' if n == 1 else 's'}"
    return f"{words}, {n_open} open" if n_open else words


def esc(value: object) -> str:
    """The one escaping function: everything from the graph goes through it (R3)."""
    return escape(str(value), quote=True)


def esc_code(value: object) -> str:
    """``esc``, then each backticked span as code: a review question names Lean that way
    (F26-Q24). The backticks are matched after escaping, so nothing but ``<code>`` is added."""
    return re.sub(r"`([^`]+)`", r"<code>\1</code>", esc(value))


#: F04-T36: the longest outline title shown before it is cut (its first line; the whole text is
#: on the statement's record page).
TITLE_LIMIT = 140
#: What may close a sentence, and what may follow its last mark ("(see below.)", a closing quote).
SENTENCE_ENDS = (".", "?", "!", "…")
SENTENCE_CLOSERS = ")]}\"'\u2019\u201d\u00bb"  # and the curly closing quotes, guillemet


def clip(text: str, limit: int = TITLE_LIMIT) -> str:
    """F04-T36: ``text`` whole when it fits, else cut at the last space within ``limit`` and
    marked with "…" — never mid-word. A text with no space to cut at is cut at ``limit``."""
    if len(text) <= limit:
        return text
    head = text[:limit]
    if text[limit].isspace() or head[-1].isspace():  # the limit falls between words
        cut = head
    elif any(c.isspace() for c in head.strip()):
        cut = head.rsplit(None, 1)[0]
    else:
        cut = head
    return cut.rstrip(" ,;:-\u2013\u2014") + "…"  # no dangling comma or dash before the mark


def sentence(text: str) -> str:
    """F04-T36: ``text`` ended as a sentence — with a full stop added only when it does not
    already end with one of ``SENTENCE_ENDS`` (before any closing bracket or quote)."""
    stripped = text.rstrip()
    return stripped if stripped.rstrip(SENTENCE_CLOSERS).endswith(SENTENCE_ENDS) else stripped + "."


def math(text: str, *, allowed_urls: frozenset[str] = frozenset()) -> str:
    """Record prose that may carry TeX between dollar signs (F04-T13) and a registry
    docstring's inline Markdown (T19): escaped like everything from the graph, the four inline
    forms rendered, then marked for the same-origin math renderer, which reads the text back."""
    return f'<span class="math">{prose.inline_statement(text, allowed_urls=allowed_urls)}</span>'


def canonical_model(name: str) -> str:
    """F34-T9 (R11): one name per model however an entry spelled it. An id in parentheses wins
    (``Claude Opus 5.5 (claude-opus-5-5)``); otherwise the words before them, lower-cased
    (``Aristotle (Harmonic, …)`` is ``aristotle``)."""
    m = re.match(r"^\s*(.*?)\s*\(([^)]*)\)\s*$", name)
    if m and re.fullmatch(r"[a-z0-9][a-z0-9.:/-]*", m.group(2).strip()):
        return m.group(2).strip()
    head = m.group(1) if m else name
    return " ".join(head.split()).lower()


def canonical_framework(name: str) -> str:
    """F34-T9 (R11): one name per harness, its version and notes aside: the words before any
    parenthesis, comma or plus, with a trailing version and the word "subagent" dropped."""
    head = re.split(r"[(,+]", name, maxsplit=1)[0]
    head = re.sub(r"\s+(?:v?\d[\w.]*|subagent)\s*$", "", head.strip(), flags=re.I)
    return " ".join(head.split()) or name.strip()


def move_codes(html: str) -> tuple[str, list[str]]:
    """F34-T7 (R6): a Docs body with each parenthesis of decision codes taken out of its sentence,
    and the decisions it held, in order and once each, for the page's foot. Only a parenthesis
    that holds nothing but codes moves (``(D-6 v3.17)``, ``(D-32; D-33 v3.17)``); words, tags,
    ``<pre>`` and ``<code>`` are left as they are. A build note (``F16-Q9``) leaves the sentence
    and is not a decision, so it goes nowhere."""
    found: list[str] = []

    def drop(m: re.Match[str]) -> str:
        for d in re.findall(r"D-\d+", m.group(0)):
            if d not in found:
                found.append(d)
        return ""

    parts = _PROTECTED_RE.split(html)
    out = [
        part if _PROTECTED_RE.fullmatch(part) else _CODE_PAREN_RE.sub(drop, part) for part in parts
    ]
    return "".join(out), found


#: F34-T7: one code (a decision with its version, step or number, or a build note), and a
#: parenthesis of nothing but codes, with the space before it.
_CODE_ITEM = r"(?:D-\d+|F\d\d-[TRQ]\d+)(?:\s+v\d+\.\d+)?(?:\s+steps?\s+\d+)?(?:\s*#\d+)?"
_CODE_PAREN_RE = re.compile(rf"\s*\(\s*{_CODE_ITEM}(?:\s*(?:[,;]|and)\s*{_CODE_ITEM})*\s*\)")
_PROTECTED_RE = re.compile(
    r'(<pre\b.*?</pre>|<code\b.*?</code>|<span class="proto">.*?</span>|<[^>]+>)', re.S
)  # a hover card's protocol line keeps its codes: a hover is where R6 lets them stay


def proposed_anchor(target: str) -> str:
    """F34-T27: the anchor of the §2 group of statements proposed for ``target``."""
    return "proposed-for-" + re.sub(r"[^A-Za-z0-9_-]", "-", target)


def record_words(text: str) -> str:
    """F34-T2 (R4): one line of a record's words (a title, a label, a review's question, an annex's
    title): escaped, its inline Markdown rendered, and marked for the math renderer only when it
    carries a ``$``, so a plain line stays plain and its page loads no KaTeX for it."""
    if "$" in text:
        return math(text)
    return prose.inline_statement(text, allowed_urls=frozenset())


def static_files() -> tuple[dict[str, str], dict[str, bytes]]:
    """The static tree, text files (stylesheets, scripts, the vendor manifest and licence) apart
    from binary ones (the fonts), each keyed by its path under the site root."""
    text: dict[str, str] = {}
    binary: dict[str, bytes] = {}
    for path in sorted(p for p in STATIC.rglob("*") if p.is_file()):
        rel = path.relative_to(STATIC).as_posix()
        if path.suffix in STATIC_TEXT_SUFFIXES:
            text[rel] = path.read_text(encoding="utf-8")
        else:
            binary[rel] = path.read_bytes()
    return text, binary


def without_slot(lean: str) -> tuple[str, str]:
    """F36-T9: a proved statement's Lean without the closing ``sorry``, the slot a proof fills
    (``paper_view.statement_lean`` decides what that is), and the sentence saying what was taken
    out. Its comments stay unless one stands inside the slot; Lean with no slot is left alone."""
    plain = paper_view.statement_lean(lean)
    if plain == paper_view.without_comments(lean):
        return lean, ""
    head, tail = (part.strip() for part in lean.rsplit(":=", 1))
    comments = ""
    if paper_view.without_comments(tail) != tail or paper_view.statement_lean(head) != plain:
        head, comments = plain, "its comments and without "
    without = "the closing <code>sorry</code>, the slot a proof fills."
    return head, f"Shown without {comments}{without}"


def sorry_note(statement: str) -> str:
    """F22-T18 (P, Q): the note a statement's Lean carries when it is written with ``sorry``."""
    return SORRY_NOTE if "sorry" in statement else ""


#: F04-T51: rendered prose that opens with a display block (``prose.render(..., math=True)``).
_OPENING_DISPLAY_RE = re.compile(r'^(\s*<p>)<span class="math">\$\$(.+?)\$\$</span>', re.S)


def breakable_opening(html: str) -> str:
    """F04-T51 (Q50): a gloss's opening ``$$X$$`` as ``$\\displaystyle X$``, marked ``.math-break``.

    KaTeX never breaks a display-mode formula, so in a statement panel the end of a long one (the
    statement's conclusion) was cut off. As inline math under ``\\displaystyle`` it is set the
    same, and KaTeX breaks the line after a top-level relation or binary operator; what cannot
    break scrolls in the ``.math-break`` box. Only the opening block changes, and only when it
    opens the text; the text is already escaped, and a block holding a lone ``$`` is left as it
    is, since it could not be delimited inline."""
    m = _OPENING_DISPLAY_RE.match(html)
    if m is None or "$" in m.group(2) or not m.group(2).strip():
        return html
    tex = " ".join(m.group(2).split())
    return (
        f'{m.group(1)}<span class="math math-break">$\\displaystyle {tex}$</span>' + html[m.end() :]
    )


def annex_anchor(a: Prose) -> str:
    """F04-T45: the element id of an annex on its node's page, from its file name's digest."""
    return f"annex-{Path(a.path).stem[:12]}"


def theorem_name(statement: str) -> str | None:
    """F22-T18 (S): the name a statement declares, or None."""
    m = _THEOREM_RE.search(statement)
    return m.group(1) if m else None


def lean_name(sid: str, step: dict[str, Any] | None) -> str:
    """F22-T18 (J): beside an escaped outline id, the step's own Lean name; "" otherwise."""
    last = sid.rsplit(".", 1)[-1]
    name = (step or {}).get("name")
    if not name or name == last or not _ESCAPED_ID_RE.search(last):
        return ""
    return f' <span class="po-name">(<code>{esc(name)}</code>)</span>'


def declaration_only(statement: str) -> str:
    """A statement's Lean without its header: the panel shows the declaration and its doc
    comment; the whole file, imports included, is on the statement's own page."""
    lines = statement.rstrip("\n").splitlines()
    last_import = max(
        (i for i, line in enumerate(lines) if line.startswith(("import ", "open "))), default=-1
    )
    body = lines[last_import + 1 :]
    while body and not body[0].strip():
        body.pop(0)
    if body and body[0].startswith("/-"):  # the module doc comment: prose, kept on the page
        end = next((i for i, line in enumerate(body) if line.rstrip().endswith("-/")), None)
        if end is not None:
            body = body[end + 1 :]
            while body and not body[0].strip():
                body.pop(0)
    return "\n".join(body) if body else statement.rstrip("\n")


def _template(name: str) -> Template:
    return Template((TEMPLATES / name).read_text(encoding="utf-8"))


class Renderer:
    def __init__(  # noqa: PLR0913 — one keyword per configured part of the site (C6)
        self,
        site: Site,
        *,
        repo_url: str,
        decisions_doc: Path | None = DECISIONS_DOC,
        api_url: str | None = None,
        featured_target: str | None = None,
        test_identities: tuple[str, ...] = DEFAULT_TEST_IDENTITIES,
    ) -> None:
        self.site = site
        #: F34-R12: the ledger identities that are test runs (config, C6)
        self.test_identities = test_identities
        self.repo_url = repo_url.rstrip("/")
        self.decisions_doc = decisions_doc
        self.api_url = api_url.rstrip("/") if api_url else None
        #: F04-T57: the problem the home page draws (config ``OPN_SITE_FEATURED_TARGET``).
        self.featured_target = featured_target
        self.base = _template("base.html")
        #: T19: the urls record prose may link, which are the ones the link checker admits.
        self.cited = cited_urls(site)
        #: F04-T27: the steward rule's sentences, as the record enforces it or announces it.
        self.words = wording(site.steward_rule_enforced)
        #: F34-T5: each target's ledger entries and newest date, read once (``activity``).
        self._activity: dict[str, tuple[int, str | None]] | None = None
        self._readings: dict[str, paper_view.Reading | None] = {}

    # -- links -------------------------------------------------------------------------------

    @property
    def proposal_url(self) -> str:
        """F15-R13: the proposal form on the graph repository — an issue, never a commit."""
        return f"{self.repo_url}/issues/new?template={PROPOSAL_FORM}"

    def file_link(self, rel: str, *, commit: str | None = None, label: str | None = None) -> str:
        """A link to a graph file at the rendered commit (R2), labelled with its path."""
        at = commit or self.site.commit
        url = f"{self.repo_url}/blob/{at}/{rel}"
        return f'<a class="file" href="{esc(url)}">{esc(label or rel)}</a>'

    @property
    def agents_href(self) -> str:
        """F34-T6: AGENTS.md served whole beside the site, or, for a graph with none, its place in
        the graph repository (the link is never to a page that does not exist, R13)."""
        if (self.site.root / "AGENTS.md").is_file():
            return "/AGENTS.md"
        return f"{self.repo_url}/blob/{self.site.commit}/AGENTS.md"

    @staticmethod
    def target_path(target_id: str) -> str:
        return f"{PROBLEMS_PATH}{target_id}/"

    @staticmethod
    def node_path(target_id: str, node_id: str) -> str:
        return f"/nodes/{target_id}/{node_id}/"

    def node_link(self, target_id: str, node_id: str) -> str:
        link = f'<a href="{esc(self.node_path(target_id, node_id))}">{esc(node_id)}</a>'
        return link + self.thm_label(target_id, node_id)

    def thm_label(self, target_id: str, node_id: str) -> str:
        """F22-T18 (S): a spec-* id names nothing, so its statement's theorem name rides beside
        it wherever the node is labelled."""
        if not node_id.startswith("spec-"):
            return ""
        tv = self.site.targets.get(target_id)
        nv = tv.nodes.get(node_id) if tv is not None else None
        name = theorem_name(nv.statement) if nv is not None else None
        return f' <code class="thm-name">{esc(name)}</code>' if name else ""

    @staticmethod
    def status_mark(status: str, cause: str | None = None) -> str:
        """The status as a coloured mark and words. A blocked node's cause picks the words; an
        unknown cause is shown as itself, escaped, rather than as a reason it is not."""
        words = status_words(status, cause)
        return (
            f'<span class="status status-{esc(status)}"><span class="mark"></span>'
            f"{esc(words)}</span>"
        )

    # -- pages -------------------------------------------------------------------------------

    def rules_line(self, rules: Sequence[str]) -> str:
        """F36-T12: the protocol rules a page's sentences rest on, for its "Source of this page"."""
        if not rules:
            return ""
        href = "/docs/architecture-decisions.html"
        doc = f'<a href="{href}">architecture decisions</a>' if self.docs_listed(href) else ""
        return (
            '<p class="rules">Protocol rules this page&rsquo;s sentences rest on'
            f"{f' ({doc})' if doc else ''}: {esc(' · '.join(rules))}</p>"
        )

    def page(  # noqa: PLR0913 — one argument per part of the frame
        self,
        title: str,
        body: str,
        *,
        renders: list[str],
        path: str | None = None,
        head: str = "",
        script: str = "",
        motto: str = MOTTO,
        rules: Sequence[str] = (),
    ) -> str:
        """The frame: masthead, the body, the provenance bar (R2). ``path`` marks the current
        nav entry; ``head`` and ``script`` are the page's own same-origin extras (R10); ``motto``
        is the footer's line, which a page of unchecked commentary replaces (F36-T5); ``rules`` are
        the decisions taken out of the body's sentences, kept in the source fold (F36-T12)."""
        links_ = []
        for p, label in NAV:
            current = ' aria-current="page"' if p == path else ""
            links_.append(f'<a href="{esc(p)}"{current}>{esc(label)}</a>')
        nav = "".join(links_)
        commit = self.site.commit
        # T20: the footer names the checkout; the products in it may have been rendered at an
        # earlier commit (the bot's own commit follows each merge), and then the page says so.
        rendered = str(self.site.frontier.get("rendered_from") or commit)
        products = (
            f" · products rendered at <code>{esc(rendered[:12])}</code>"
            if rendered != commit
            else ""
        )
        sources = ", ".join(self.file_link(r) for r in renders) or "nothing in the graph"
        live = (
            f' · <a href="{esc(self.api_url + CLAIMS_PATH)}">claims.json ↗</a>'
            if self.api_url
            else ""
        )
        # F23-R1, R15: the header's sign-in slot is empty in the static file; session.js fills it
        # only once the service answers GET /session, and loads before the page's own scripts,
        # which read the same answer. No service configured: the slot stays empty (C7).
        session = (
            f'<script src="/session.js" data-api="{esc(self.api_url)}"></script>'
            if self.api_url
            else ""
        )
        if self.api_url and 'class="words-ctl"' in body:
            # F23-R12: the words controls, drawn by script after the session answers.
            licences = ",".join(ANNEX_LICENCES)
            script += f'<script src="/words.js" data-licences="{esc(licences)}"></script>'
        return self.base.substitute(
            title=esc(title),
            site=esc(SITE_NAME),
            nav=nav,
            action_href=esc(NAV_ACTION[0]),
            action_label=esc(NAV_ACTION[1]),
            head=head,
            body=body,
            motto=esc(motto),
            rules=self.rules_line(rules),
            script=session + script,
            commit=esc(commit),
            commit_short=esc(commit[:12]),
            commit_url=esc(f"{self.repo_url}/tree/{commit}"),
            # F34-T1: the repository itself; under links.check's rule a link into the repository
            # ends past its slash, so the root is written with one.
            repo_url=esc(self.repo_url.rstrip("/") + "/"),
            products=products,
            sources=sources,
            frontier_link=self.file_link("frontier.json", label="frontier.json ↗"),
            live=live,
        )

    @staticmethod
    def math_frame(body: str) -> dict[str, str]:
        """F22-T15: the page frame's KaTeX, only for a body that carries math (F19-T6's rule), so
        a page with none stays script-free."""
        if not _MATH_CLASS_RE.search(body):
            return {}
        return {"head": MATH_HEAD, "script": MATH_SCRIPTS}

    def redirect(self, to: str, *, words: str = "This page moved to") -> str:
        """A page at an old path that sends the reader to the new one (Q14): a meta refresh and
        a link, inside the frame so it names the commit like every page (R2)."""
        body = f'<p class="lead">{esc(words)} <a href="{esc(to)}">{esc(to)}</a>.</p>'
        head = f'<meta http-equiv="refresh" content="0; url={esc(to)}">'
        return self.page("Moved", body, renders=[], head=head)

    def not_found(self) -> str:
        """Testers 2026-10-27 (B-F3): the page the distribution serves for a missing path, which
        had been the home page under a 404. It says so and offers the two ways back in; a
        statement's panel is on its problem's page, at ``#node=<id>``."""
        body = (
            '<h1>Page not found</h1><p class="lead">Nothing on the site lives at this address. '
            'Start from <a href="/">the home page</a> or <a href="/problems/">the problems</a>; a '
            "statement is shown on its problem's page, at <code>/problems/&lt;problem&gt;/#node="
            "&lt;statement id&gt;</code>.</p>"
        )
        return self.page("Not found", body, renders=[])

    # -- hover cards (the Glossary, F04-T12) ---------------------------------------------------

    @staticmethod
    def hover(label: str, body: str, *, classes: str = "") -> str:
        """A term with its definition card: shown on hover or focus, plain CSS, no pointer
        needed (``tabindex``). ``label`` and ``body`` are HTML already escaped by the caller.
        The card opens and closes with a space (F04-T41): a block's edge whitespace collapses on
        screen, and a reader who strips the tags gets ``open Listed, …`` rather than
        ``openListed, …``."""
        cls = f"term {classes}".strip()
        return (
            f'<span class="{esc(cls)}" tabindex="0">{label}'
            f'<span class="term-card" role="tooltip"> {body} </span></span>'
        )

    def term(self, key: str, *, label: str | None = None, dot: bool = False) -> str:
        """A glossary word with its card; the legend's status chips carry a dot."""
        word, meaning, proto = self.words["by_key"][key]
        mark = self.dot(key) if dot else ""
        body = f'{esc(meaning)}<span class="proto"> protocol: {esc(proto)}</span>'
        return self.hover(mark + esc(label or word), body)

    @staticmethod
    def dot(state: str) -> str:
        """A 9px status dot: filled for proved, an accent ring for open, a neutral ring else."""
        return f'<span class="dot dot-{esc(state)}"></span>'

    # -- what the site says about a problem (F04-T12) ----------------------------------------

    @staticmethod
    def node_state(nv: NodeView) -> str:
        """The row's word: proved, open (a claim could take it, F03-Q8) or the status itself.
        F31-T10: a shelved statement that is not proved reads ``shelved`` — it is off the
        frontier (R4), so the site must not call it work; a shelved proved one stays proved.
        F27-T15: so does one only strictly harder routes reach, which reads ``harder``."""
        if nv.status == "proved":
            return "proved"
        if nv.shelved is not None:
            return SHELVED
        if nv.status in CLAIMABLE_STATUSES:
            state = "open"
        elif nv.status == "blocked" and nv.cause == WITNESS_CAUSE:
            state = NEEDS_WITNESS  # T17: the witness is the work (D-29), so this is not "blocked"
        else:
            return nv.status
        # F27-T15: the frontier leaves it off (R14), so the site must not call it work either
        return HARDER if nv.harder else state

    @staticmethod
    def state_label(state: str) -> str:
        return STATE_LABELS.get(state, state)

    @staticmethod
    def dot_state(state: str) -> str:
        """The dot a state wears: its own when the key has one (T14), the neutral ring else."""
        return state if state in (*DOTTED_KEYS, *LEGEND_EXTRA, SHELVED, HARDER) else "blocked"

    def graph_legend(
        self, tv: TargetView, drawn: one_view.Drawing | None = None, *, toggle: bool = True
    ) -> str:
        """The statement graph's key (F04-T14, Q16): the three base states, then every other
        status a statement in this graph has, each a glossary hover card with its dot."""
        # F30-T16: a superseded statement is never drawn, so the key does not name it.
        present = {self.node_state(nv) for nv in tv.nodes.values() if nv.status != "superseded"}
        keys = (*LEGEND_BASE, *(k for k in (NEEDS_WITNESS, *LEGEND_EXTRA) if k in present))
        # F30-T2 (R2): the route marks the merged drawing shows, each only when it has one.
        marks = tuple(k for k in ROUTE_MARK_KEYS if k in (drawn.marks if drawn else ()))
        # F30-T11: the band's key entry follows the drawing that has a band.
        if drawn is not None and drawn.band and "proposed-for" not in self.proof_legend(tv):
            marks = (*marks, "proposed-for")
        return (
            "".join(self.term(k, dot=True) for k in (*keys, *marks, *self.proof_legend(tv)))
            + self.literature_key(self.literature_marks(tv).values())
            # F34-T21: the problem page folds the key and places the toggle beside the fold
            + (drawn.toggle if drawn and toggle else "")
        )

    # -- F04-T54 (D-25 v3.45): the literature mark ------------------------------------------

    @staticmethod
    def literature_marks(tv: TargetView) -> dict[str, dag.LitMark]:
        """The mark each of the target's pills wears, keyed by node id; nodes with no record are
        absent. Read from the views alone, so the drawing and the badge agree."""
        marks = {
            nid: lit_mark_of(nv.literature, nv.literature_proposed) for nid, nv in tv.nodes.items()
        }
        return {nid: m for nid, m in marks.items() if m is not None}

    @staticmethod
    def lit_badge_html(mark: dag.LitMark | None) -> str:
        """The inline badge (the listing row, the node page's head, the key): the same classes
        as the drawing's mark, its words in the title. Nothing for no mark."""
        if mark is None:
            return ""
        return (
            f'<span class="lit-badge lit-{esc(mark.status)} {mark.phase}" '
            f'title="{esc(mark.words)}"></span>'
        )

    def lit_badge(self, nv: NodeView) -> str:
        return self.lit_badge_html(lit_mark_of(nv.literature, nv.literature_proposed))

    @classmethod
    def literature_key(cls, marks: Iterable[dag.LitMark]) -> str:
        """One key item per state the drawing shows — a status and a phase, in the words'
        order, proposed before confirmed — each a hover card naming the status's words and
        what the phase means. The drawing's key names every state its marks can take (Q16)."""
        present = {(m.status, m.confirmed) for m in marks}
        items = []
        for status in LITERATURE_WORDS:
            for confirmed in LITERATURE_PHASES:
                if (status, confirmed) not in present:
                    continue
                mark = dag.LitMark(status, confirmed, "")
                badge = f'<span class="lit-badge lit-{esc(status)} {mark.phase}"></span>'
                body = (
                    f"Literature: {esc(literature_words(status))} &mdash; "
                    f"{esc(LITERATURE_PHASE_WORDS[confirmed])}. {esc(LITERATURE_MARK_NOTE)}"
                )
                items.append(
                    cls.hover(badge + esc(f"{status}, {mark.phase}"), body, classes="lit-term")
                )
        return "".join(items)

    @staticmethod
    def proof_legend(tv: TargetView) -> tuple[str, ...]:
        """F18-T2, T6: the proof drawing's keys and the pointer's, each only when the drawing can
        show it."""
        drawn = {kind for _src, _dst, kind in dag.lines(tv.graph["nodes"])}
        # T33: the line kinds first, each when the drawing has one, proof or no proof.
        line_keys = ("depends-on",) if "edge" in drawn else ()
        if "edge use" in drawn:
            line_keys = (*line_keys, "use")
        if "edge lemma" in drawn:  # F04-T39 (D-12 v3.38)
            line_keys = (*line_keys, "lemma")
        pointed = ("proposed-for",) if dag.proposed(tv.graph["nodes"]) else ()  # F30-T11: the band
        if any(a.stepped for nv in tv.nodes.values() for a in nv.annexes):  # T45 (Q44)
            pointed = ("outline", *pointed)
        # F30 (Q4): a proof is a leaf of the selector, so the drawing no longer marks "on this
        # proof" or "not needed"; an unmeasured closure is said in the proof's note.
        return (*line_keys, *pointed)

    def proof_notes(self, tv: TargetView, picture: one_view.Drawing | None = None) -> str:
        """F18-T2 (R3), restated by F30 (Q4): one note per way the problem is proved, each
        keyed by its proof view and shown when that leaf of the selector is selected; nothing
        for a problem nobody has proved. F36-T11: ``picture`` is given where the picker is not
        shown: the notes stand in the figure, and a proof that draws other statements than the
        page opened on has a link that draws it."""
        proofs = target_proofs(tv)
        if not proofs:
            return ""
        notes = []
        for k, p in enumerate(proofs):
            label = self.proof_label(k, p)
            n = len(p["closure"])
            words = (
                f"{label}: {n} statement{'' if n == 1 else 's'}, the proof's own and what its "
                "Lean term rests on."
            )
            if p.get("unmeasured"):
                words += (
                    " Which statements its Lean term uses is not yet measured for "
                    + ", ".join(str(u) for u in p["unmeasured"])
                    + ", so those are drawn through what they declared."
                )
            read = (
                f' <a href="{esc(self.reading_path(tv.target_id, p))}">Read proof {k + 1}, '
                "dependencies first, every step beside its Lean →</a>"
            )
            if picture is None:
                notes.append(
                    f'<p class="proof-note" data-view="proof/{k}" hidden>{esc(words)}{read}</p>'
                )
                continue
            draw = (
                ""
                if f"proof/{k}" in picture.proofs_at_home
                else f' · <a class="route-ref" href="#view=proof/{k}">Draw it in Figure 1</a>'
            )
            notes.append(f'<p class="figure-proof">{esc(words)}{read}{draw}</p>')
        return "".join(notes)

    @staticmethod
    def proof_label(k: int, p: dict[str, Any]) -> str:
        """``Proof 1 · root · by alice`` / ``Proof 2 · variant-x (resolves) · alternate · …``."""
        where = "root" if p.get("relation") is None else f"{p['node_id']} ({p['relation']})"
        kind = " · alternate" if p.get("kind") == "alternate" else ""
        who = f"by {p['submitter']}" if p.get("submitter") else "submitter not recorded"
        return f"Proof {k + 1} · {where}{kind} · {who}"

    @staticmethod
    def proof_marks(tv: TargetView) -> list[dag.ProofMarks]:
        """F18-T2: each proof's nodes and the edges its term follows. An edge from ``d`` to ``n``
        is on a proof when both are in its closure and ``d`` is among what ``n``'s proof used —
        this proof's own ``used`` at its own node, else ``n``'s first proof's — or, where that
        was not measured, among what ``n`` declared and uses."""
        rows = {str(n["node_id"]): n for n in tv.graph["nodes"]}
        out = []
        for p in target_proofs(tv):
            closure = frozenset(str(c) for c in p["closure"])
            edges: set[tuple[str, str]] = set()
            for node_id in closure:
                row = rows.get(node_id)
                if row is None:
                    continue
                own = [
                    r for r in row.get("proofs") or [] if r["artifact_hash"] == p["artifact_hash"]
                ]
                first = (own or row.get("proofs") or [None])[0]
                used = first.get("used") if first else None
                rests = used if used is not None else [*row["deps"], *(row.get("uses") or [])]
                edges.update((str(d), node_id) for d in rests if str(d) in closure)
            out.append(dag.ProofMarks(nodes=closure, edges=frozenset(edges)))
        return out

    def outlines_block(self, tv: TargetView, nv: NodeView) -> str:
        """F18-T4, T5 (R5, R7): the node's outlines (annexes, D-31) — each followed by the merged
        skeletons that cite it, with the holes they made, or not followed — and, for a stepped
        outline, the checklist of its steps against the nodes named after them. The title line
        and the summaries are contributor text: escaped and labelled (C9, D-28).

        F04-T45 (Q44): only an annex that names its steps (``annex/v2``, D-31 v3.26) is an
        outline; every other annex is listed beneath, under "Notes", labelled by its kind."""
        if not nv.annexes:
            return ""
        decomps = list(nv.graph_entry.get("decompositions") or [])
        stepped = [self.annex_item(tv, nv, a, decomps) for a in nv.annexes if a.stepped]
        notes = [
            self.annex_item(tv, nv, a, decomps, kind=self.note_kind(a))
            for a in nv.annexes
            if not a.stepped
        ]
        out = ""
        if stepped:
            out += (
                '<div class="panel-outlines"><span class="kicker">Outlines</span>'
                '<p class="cue">Untrusted contributor text (D-31): an outline is an informal '
                "argument in named steps, not a proof. The full text is on the statement&rsquo;s "
                "record page.</p>"
                f'<ul class="outlines">{"".join(stepped)}</ul>'
            )
            out += self.outline_checklist(tv, nv) + "</div>"
        if notes:
            out += (
                '<div class="panel-outlines panel-notes"><span class="kicker">Notes</span>'
                '<p class="cue">Untrusted contributor text (D-31): an annex that names no steps '
                "is a note, an informal argument, not a proof and not an outline. The full text "
                "is on the statement&rsquo;s record page.</p>"
                f'<ul class="outlines notes">{"".join(notes)}</ul></div>'
            )
        return out

    @staticmethod
    def note_kind(a: Prose) -> str:
        """F04-T45 (Q44): what a note is, by its record: the schema it was written under."""
        if a.schema == "annex/v1":
            return "annex/v1 note"
        if a.schema:
            return f"{a.schema} note, no steps"
        return "note, no front matter"

    def annex_item(
        self,
        tv: TargetView,
        nv: NodeView,
        a: Prose,
        decomps: list[dict[str, Any]],
        *,
        kind: str | None = None,
    ) -> str:
        """One annex as the panel lists it: its title line, its author and the merged skeletons
        that cite it (or none); a note carries its kind."""
        digest = Path(a.path).stem
        title = clip(
            next(
                (line.strip().lstrip("#").strip() for line in a.text.splitlines() if line.strip()),
                "untitled",
            )
        )
        by = f" by {esc(a.author)}" if a.author else ""
        following = [d for d in decomps if d.get("annex") == digest]
        node_dir = Path(nv.statement_path).parent.as_posix()
        if following:
            runs = "; ".join(
                self.file_link(f"{node_dir}/{d['partial']}", label=Path(d["partial"]).name)
                + (
                    ": " + ", ".join(self.hole_link(tv, h) for h in d["holes"])
                    if d["holes"]
                    else ""
                )
                for d in following
            )
            state = f"followed by {runs}"
        else:
            state = "not followed by any merged decomposition"
        cls = "outline note" if kind is not None else "outline"
        label = f'<span class="note-kind">{esc(kind)}</span> ' if kind is not None else ""
        full = esc(f"{self.node_path(tv.target_id, nv.node_id)}#{annex_anchor(a)}")
        return (
            f'<li class="{cls}" data-annex="{esc(digest)}">{label}<span class="untrusted-title">'
            f'{record_words(title)}</span>{by} — {state} · <a href="{full}">full text →</a></li>'
        )

    def outline_checklist(self, tv: TargetView, nv: NodeView) -> str:
        """F18-T5 (R7): the stepped outline the node's skeleton followed, step by step."""
        out = ""
        outline = nv.graph_entry.get("outline")
        if isinstance(outline, dict) and outline.get("steps"):
            steps = []
            for s in outline["steps"]:
                node = s.get("node")
                where = (
                    self.hole_link(tv, {"name": "", "node": node}, named=False)
                    if node
                    else "carried by the assembly"
                )
                steps.append(
                    f"<li><code>{esc(s['step'])}</code> "
                    f'<span class="untrusted-title">{record_words(s["summary"])}</span>'
                    f" — {where}</li>"
                )
            out += (
                '<p class="cue">The stepped outline this statement&rsquo;s skeleton followed, '
                "step by step:</p>"
                f'<ol class="outline-steps">{"".join(steps)}</ol>'
                '<p class="cue">A matching name shows the structure was followed, not that the '
                "Lean says what the prose says (D-31 v3.26).</p>"
            )
        return out

    def hole_link(self, tv: TargetView, hole: dict[str, Any], *, named: bool = True) -> str:
        """A hole as the outline names it: its name, the node it became (an in-page link that
        selects the node's panel) and that node's state with its dot; a hole the tree does not
        hold says so."""
        name = f"<code>{esc(hole['name'])}</code> → " if named and hole.get("name") else ""
        node_id = hole.get("node")
        nv = tv.nodes.get(str(node_id)) if node_id else None
        if nv is None:
            return f"{name}no statement on the record"
        state = self.node_state(nv)
        return (
            f'{name}<a href="#node={esc(nv.node_id)}">{esc(nv.node_id)}</a> '
            f"({self.dot(self.dot_state(state))}{esc(self.state_label(state))})"
        )

    def proof_row(self, tv: TargetView, nv: NodeView) -> str:
        """F18-T2: the panel's line saying which proofs a statement is on, when there are any."""
        proofs = target_proofs(tv)
        if not proofs:
            return ""
        on = [str(k + 1) for k, p in enumerate(proofs) if nv.node_id in p["closure"]]
        if not on:
            words = "Not needed by any proof of this problem"
        else:
            noun = "proof" if len(on) == 1 else "proofs"
            words = f"On {noun} {', '.join(on)}" + (f" of {len(proofs)}" if len(proofs) > 1 else "")
        return f"<dt>proof</dt><dd>{esc(words)}</dd>"

    def open_count(self, tv: TargetView) -> int:
        """The statements the site invites work on: the frontier's workable set (T17)."""
        return sum(1 for n in tv.nodes.values() if self.node_state(n) in WORKABLE_STATES)

    @staticmethod
    def resolution(tv: TargetView) -> str:
        """F04-T31: how a resolved problem was resolved, by its root's status in ``graph.json``
        (proved, disproved, shown ill-posed). Only meaningful when the index says resolved."""
        root = tv.nodes.get(str(tv.index_entry.get("root") or ""))
        status = root.status if root is not None else "proved"
        return RESOLUTION_WORDS.get(status, "proved")

    @staticmethod
    def refuted_through_variant(tv: TargetView) -> bool:
        """F04-T55 (D-30 v3.46): the root reads refuted and the record's way of settling it is
        a proved ``refutes`` variant (``target_proofs[].relation``, or such a variant proved),
        not a counterexample of its own."""
        root = tv.nodes.get(str(tv.index_entry.get("root") or tv.root))
        if root is None or root.status != "refuted":
            return False
        if any(p.get("relation") == "refutes" for p in target_proofs(tv)):
            return True
        return any(
            n.get("relation") == "refutes" and n.get("status") == "proved"
            for n in tv.graph.get("nodes") or []
        )

    @classmethod
    def resolution_record(cls, tv: TargetView) -> str:
        """What a resolved problem's page says is on the record, by its word; a root refuted
        through a variant names the variant's proof (F04-T55)."""
        if cls.refuted_through_variant(tv):
            return REFUTED_BY_VARIANT_RECORD
        return RESOLUTION_RECORD[cls.resolution(tv)]

    @classmethod
    def resolution_artifact(cls, tv: TargetView) -> str:
        """The closing artifact the digestion counts name, by its word (F04-T55 as above)."""
        if cls.refuted_through_variant(tv):
            return REFUTED_BY_VARIANT_ARTIFACT
        return RESOLUTION_ARTIFACT[cls.resolution(tv)]

    @staticmethod
    def problem_status(tv: TargetView) -> str:
        """open · needs a steward, how a resolved problem was resolved (F04-T31), or the D-33
        word for a dormant or known result."""
        status = str(tv.index_entry["status"])
        if status == "resolved":
            return Renderer.resolution(tv)
        if status == "dormant":
            return "dormant"
        if status == "known-result":
            return "known result"
        reasons = [str(r) for r in tv.index_entry.get("not_claimable") or []]
        if intake.NO_STEWARD in reasons:
            return "needs a steward"
        return "open"

    def status_tag(self, tv: TargetView) -> str:
        """The status tag with its definition, and for a problem that refuses work, why."""
        status = self.problem_status(tv)
        body = esc(self.words["status_defs"].get(status, status))
        e = tv.index_entry
        if not e.get("claimable") and str(e["status"]) != "resolved":
            reasons = [esc(intake.explain(str(r))) for r in e.get("not_claimable") or []]
            why = "; ".join(reasons) or esc(NO_RECORD_WORDS)
            body += f'<span class="why"> Not claimable: {why}.</span>'
        return self.hover(esc(status), body, classes="tag")

    def fidelity_tag(self, tv: TargetView) -> str:
        grade = str(tv.index_entry.get("fidelity") or "")
        key = FIDELITY_KEYS.get(grade)
        if key is None:  # a grade this generator has no word for: shown as itself
            return f'<span class="tag tag-outline">{esc(grade)}</span>'
        word, meaning, proto = self.words["by_key"][key]
        body = f'{esc(meaning)}<span class="proto"> protocol: {esc(proto)}</span>'
        return self.hover(esc(word), body, classes="tag tag-outline")

    def stage_marks(self, tv: TargetView) -> str:
        """Proved · Explained · Written up: which of the three a problem has reached. A problem
        resolved against its statement says so in the first mark (F04-T31)."""
        digestion = tv.digestion or {}
        state = str(digestion.get("state") or "")
        resolved = str(tv.index_entry["status"]) == "resolved"
        first = self.resolution(tv).capitalize() if resolved else "Proved"
        reached = (
            (first, resolved),
            ("Explained", state in ("explained", "written-up")),
            ("Written up", state == "written-up"),
        )
        marks = "".join(
            f'<span class="stage {"on" if on else "off"}">'
            f"{self.dot('proved' if on else 'blocked')}{esc(label)}</span>"
            for label, on in reached
        )
        return f'<span class="stages">{marks}</span>'

    def steward_words(self, tv: TargetView) -> str:
        """ "Steward · name" (linked), or the cue for a problem that has none."""
        stewards = tv.stewards
        if stewards:
            names = ", ".join(self.steward_named(tv, s) for s in stewards)
            return f'<span class="steward has">Steward · {names}</span>'
        if tv.calibration:
            return '<span class="steward">Calibration target, no steward needed</span>'
        if str(tv.index_entry["status"]) == "resolved":
            return '<span class="steward wanted">Steward wanted for write-up</span>'
        if tv.record is None or tv.record.get("track") != "open":
            return '<span class="steward">No steward: not an open problem</span>'
        return '<span class="steward wanted">Needs a steward</span>'

    def informal_words(self, tv: TargetView) -> str:
        """The informal statement, or the paraphrase that stands in for an unlicensed source."""
        if tv.record is None:
            return "No informal statement is recorded for this problem yet."
        text = tv.record.get("informal") or tv.record.get("paraphrase")
        if not text:
            return "No informal statement is recorded for this problem yet."
        return math(str(text), allowed_urls=self.cited)

    def source_line(self, tv: TargetView) -> str:
        """One line: where the statement came from, each source linked (its url is a validated
        record's, F11-Q11); the licence prose stays on the problem page."""
        if tv.record is None:
            return "No curated record yet."
        sources = tv.record.get("sources") or []
        if not sources:
            return self.origin_words(tv)
        parts = []
        for s in sources:
            kind, licence = str(s.get("kind", "other")), str(s.get("licence", ""))
            parts.append(  # F36-T12: in words, never the record's keys
                f'The statement comes from <a href="{esc(str(s["url"]))}">'
                f"{esc(SOURCE_KINDS.get(kind, kind))}</a>"
                + (f"; {licence_words(licence)}" if licence else "")
            )
        forum = ((tv.record.get("prior_art") or {}).get("forum_url")) if tv.record else None
        if forum:
            shown = esc(str(forum).removeprefix("https://").removeprefix("www."))
            parts.append(f'<a href="{esc(str(forum))}">{shown}</a>')
        return " · ".join(parts)

    def origin_words(self, tv: TargetView) -> str:
        """T20: what a record with no ``sources`` list says of its statement. Only a statement
        the record calls the network's is called that; three live calibration targets name
        ``formal-conjectures`` in ``source`` and ``provenance`` and were called the network's
        own, because the page read the plural list alone."""
        record = tv.record or {}
        source = record.get("source") or {}
        stated = str((record.get("provenance") or {}).get("statement_source") or "")
        kind = str(source.get("kind") or stated)
        if not kind or kind == "network":
            return "The network's own statement, no external source."
        ref = str(source.get("ref") or "")
        if kind == "other" and ref:  # the schema's catch-all: the reference is the name
            words = f"Statement from {esc(ref)}"
        else:
            words = f"Statement from {esc(kind)}" + (f" ({esc(ref)})" if ref else "")
        if source.get("url"):  # a validated record's url, already in ``cited_urls``
            url = str(source["url"])
            shown = esc(url.removeprefix("https://").removeprefix("www."))
            words += f' · <a href="{esc(url)}">{shown}</a>'
        return words + "; the record lists no licensed source text."

    def node_role(self, tv: TargetView, nv: NodeView) -> str:
        if nv.node_id == tv.root:
            return "the tutorial statement" if nv.tutorial else "the problem's statement"
        if _DECL_RE.search(nv.statement):
            return "definition"
        e = nv.graph_entry
        if e.get("origin") == "variant":
            return RELATION_ROLES.get(str(e.get("relation")), "a variant")
        return ORIGIN_ROLES.get(str(e.get("origin")), str(e.get("origin")))

    def state_hover(self, nv: NodeView) -> str:
        """The row's status dot with the state's definition, and a blocked node's cause."""
        state = self.node_state(nv)
        if state in ("proved", *WORKABLE_STATES, SHELVED, HARDER) or state in LEGEND_EXTRA:
            _word, meaning, proto = self.words["by_key"][state]
            body = f'{esc(meaning)}<span class="proto"> protocol: {esc(proto)}</span>'
        else:
            words = status_words(nv.status, nv.cause)
            meaning = self.words["by_key"]["blocked"][1] if nv.status == "blocked" else ""
            body = f"{esc(words)}. {esc(meaning)}".strip()
        return self.hover(self.dot(self.dot_state(state)), body, classes="dot-term")

    @staticmethod
    def attempts_words(nv: NodeView) -> str:
        n = nv.attempts.count
        return f"{n} attempt{'' if n == 1 else 's'}"

    def node_action(self, tv: TargetView, nv: NodeView) -> str:
        state = self.node_state(nv)
        href = esc(self.node_path(tv.target_id, nv.node_id))
        if state == "open":
            return f'<a class="act act-open" href="{href}">Work on this →</a>'
        if state == NEEDS_WITNESS:
            return f'<a class="act act-open" href="{href}">Supply a witness →</a>'
        if state == "proved":
            return f'<a class="act act-proved" href="{href}">View proof →</a>'
        if state == SHELVED:  # F31-T10: off the frontier by a person's judgment, not a wait
            return f'<a class="act act-blocked" href="{href}">Shelved</a>'
        if state == HARDER:  # F27-T15: not offered, though a proof of it is still accepted
            return f'<a class="act act-blocked" href="{href}">Strictly harder</a>'
        return f'<a class="act act-blocked" href="{href}">Blocked</a>'

    def home(self) -> str:
        """F04-T57 (R15; D-36 v3.48): what the network is for, then the record moving — the
        hero, six lines on how it differs, what happened lately, the three ways in, and one
        problem drawn. No count of the network's own: the counts were the D-25 series, and a
        series belongs where it can be read over time, not on the front door."""
        site = self.site
        worked = self.worked_section()
        body = _template("home.html").substitute(
            steward_term=self.term("steward", label="steward"),
            proposal_url=esc(self.proposal_url),
            worked_button=(
                '<a class="btn btn-primary" href="#worked">See a problem being worked</a>'
                if worked
                else ""
            ),
            rule_pairs="\n".join(
                f'<li class="rule-pair"><s>{esc(was)}</s><span>{esc(here)}</span></li>'
                for was, here in self.rule_pairs()
            ),
            record_list=self.record_list(
                activity.events_of(
                    site.targets,
                    (e for entries in ledgermod.contributions(site.root).values() for e in entries),
                )
            ),
            needs_steward=self.needs_steward_link(classes="btn btn-secondary"),
            worked=worked,
        )
        return self.page(
            SITE_NAME,
            body,
            renders=["targets/index.json", "frontier.json", "ledger/"],
            path="/",
            head=MATH_HEAD,
            script=MATH_SCRIPTS,
        )

    def rule_pairs(self) -> list[tuple[str, str]]:
        """F04-T57, Q55: what is crossed out and what the network does instead. Each line is
        true of the record it is rendered from: the steward line claims the rule only while
        ``policy.json`` enforces it (F04-T27's switch)."""
        steward = (
            "Each problem has a named mathematician who answers for it."
            if self.site.steward_rule_enforced
            else (
                "Each problem has a named mathematician who answers for it, or says plainly "
                "that it does not have one yet."
            )
        )
        return [
            ("Announced, then checked", "Nothing is announced. The record is the announcement."),
            ("Failures stay private", "Every failed attempt is published, with where it stopped."),
            ("Nobody to ask", steward),
            ("Done when it compiles", "Done when a person has explained it."),
            (
                "The statement taken on trust",
                "A statement is marked unchecked until someone who did not write it signs "
                "that it is faithful.",
            ),
            (
                "Prior work found afterwards",
                "A problem is listed only after its literature has been searched.",
            ),
        ]

    def record_list(self, events: list[activity.Event]) -> str:
        """F04-T57: the newest rows of the record, each linked to where it happened."""
        shown = events[: activity.SHOWN]
        if not shown:
            return '<p class="cue">Nothing is on the record yet.</p>'
        rows = "".join(
            f'<li class="pulse-row" data-kind="{esc(ev.kind)}" data-date="{esc(ev.date)}">'
            f'<span class="pulse-kind">{esc(RECORD_KIND_WORDS[ev.kind])}</span>'
            f'<span class="pulse-text">{self.record_words(ev)}</span>'
            f'<time datetime="{esc(ev.date)}">{esc(ev.date)}</time></li>'
            for ev in shown
        )
        return f'<ul class="pulse">{rows}</ul>'

    def record_words(self, ev: activity.Event) -> str:
        """One row's sentence: the one statement by its label when the row is one event, the
        problem when it groups several."""
        tv = self.site.targets[ev.target_id]
        problem = (
            f'<a class="mono" href="{esc(self.target_path(tv.target_id))}">{esc(tv.target_id)}</a>'
        )
        nv = tv.nodes.get(ev.node_id or "")
        if nv is None:
            node = problem
        else:
            label = self.node_label(nv)
            shown = math(label) if label else f'<span class="mono">{esc(nv.node_id)}</span>'
            node = f'<a href="{esc(self.node_path(tv.target_id, nv.node_id))}">{shown}</a>'
        n = ev.count
        signer = esc(ev.signer or "")
        one, many = {
            "vouched": (
                f"<strong>{signer}</strong> vouched for the words on {node}",
                f"<strong>{signer}</strong> vouched for {n} pieces of writing on {problem}",
            ),
            "explained": (
                f"The proof of {node} got a written explanation",
                f"{n} proofs on {problem} got written explanations",
            ),
            "in-words": (
                f"{node} got a plain-language reading",
                f"{n} statements on {problem} got plain-language readings",
            ),
            "proved": (
                f"{node} was proved in Lean",
                f"{n} statements on {problem} were proved in Lean",
            ),
            "partial": (
                f"A partial proof of {node} left smaller statements for others",
                f"{n} partial proofs on {problem} left smaller statements for others",
            ),
            "written-up": (f"{problem} got a write-up", f"{problem} got {n} write-ups"),
            "proposed": (
                f"{node} was proposed as a statement",
                f"{n} statements were proposed on {problem}",
            ),
            "dead-end": (
                f"An attempt on {node} stopped; its postmortem says where",
                f"{n} attempts on {problem} stopped; each postmortem says where",
            ),
        }[ev.kind]
        return one if n == 1 else many

    def worked_section(self) -> str:
        """F04-T57: the featured problem (``OPN_SITE_FEATURED_TARGET``) drawn as its own page
        draws it; nothing when it is unset or the graph does not list it (C7)."""
        tv = self.site.targets.get(self.featured_target or "")
        if tv is None:
            return ""
        href = esc(self.target_path(tv.target_id))
        # F34-T20 (handoff §3.0): the drawing as Figure 1, captioned, beside the statement;
        # F34-T21: its first rows only, the rest counted, as the mockup has it
        picture = self.problem_drawing(tv)
        top, more = figure_top(picture.svg, picture.layouts_json)
        rest = (
            f'<p class="figure-more"><a href="{href}">… {more} more statement'
            f"{'' if more == 1 else 's'}</a></p>"
            if more
            else ""
        )
        return (
            '<section class="home-band home-worked" id="worked">'
            '<figure class="home-figure">'
            f'<div class="worked-drawing">{top}{rest}</div>'
            f"<figcaption><strong>Figure 1.</strong> {esc(tv.target_id)}, taken apart. Each box "
            "is one Lean statement, filled when proved; a problem is proved when every statement "
            "under one of its routes is.</figcaption></figure>"
            '<div class="worked-copy"><h2><span class="sec">§1</span> One problem, worked</h2>'
            f'<p class="informal">{self.informal_words(tv)}</p>'
            '<p class="muted">People and agents prove the pieces one at a time. Failed attempts '
            "stay on the record beside the pieces they tried.</p>"
            f'<p><a href="{href}">Open {esc(tv.target_id)} →</a></p></div></section>'
        )

    # -- the Problems page: Targets and Frontier merged (F04-T12, Q14) -------------------------

    def problems(self) -> str:
        """F34-T5 (R7): the problems with work on the record, then the ones waiting for a first
        steward. No stat row (handoff §6: "Open 602" counted statements beside problems); every
        row in the HTML, filtered, sorted and paged by ``problems.js`` from its ``data-``
        attributes, each filter a URL parameter."""
        targets = [tv for _tid, tv in sorted(self.site.targets.items())]
        worked = [tv for tv in targets if self.has_work(tv)]
        waiting = [tv for tv in targets if not self.has_work(tv)]
        # F34-T59 (Q36): most work first — contributions, then statements proved, then newest
        # activity — so the page opens on the problems with something to see; the same order
        # ``problems.js`` calls "work", its default. Ties fall to the name, ascending.
        worked.sort(key=lambda tv: tv.target_id)

        def most_work(tv: TargetView) -> tuple[int, int, str]:
            n, last = self.activity(tv)
            return (n, self.proved_count(tv), last or "")

        worked.sort(key=most_work, reverse=True)
        areas: dict[str, int] = {}
        for tv in targets:
            areas[topic_of(tv.record)] = areas.get(topic_of(tv.record), 0) + 1
        chips = (
            '<button type="button" class="chip" data-area="" aria-pressed="true">'
            f'All <span class="n">{len(targets)}</span></button>'
            + "".join(
                f'<button type="button" class="chip" data-area="{esc(tag)}" aria-pressed="false">'
                f'{esc(topic_words(tag))} <span class="n">{n}</span></button>'
                for tag, n in sorted(areas.items(), key=lambda kv: (-kv[1], topic_words(kv[0])))
            )
        )
        needs_words = sum(1 for tv in targets if tv.words_needed)
        if needs_words:  # F21-R9: the problems with a Lean file or proof that has no words yet
            chips += (
                '<button type="button" class="chip chip-flag" data-flag="words" '
                f'aria-pressed="false">Needs words <span class="n">{needs_words}</span></button>'
            )
        body = _template("problems.html").substitute(
            chips=chips,
            worked="".join(self.problem_row(tv) for tv in worked)
            or (
                '<p class="cue">No problems are listed yet.</p>'
                if not targets
                else '<p class="cue">No problem has work on the record yet.</p>'
            ),
            worked_n=len(worked),
            worked_noun="problem" if len(worked) == 1 else "problems",
            waiting_noun="problem" if len(waiting) == 1 else "problems",
            waiting="".join(self.waiting_row(tv) for tv in waiting),
            waiting_n=len(waiting),
            proposal_url=esc(self.proposal_url),
            claims_note=self.claims_note(),
            # the steward rule, in force or announced (F04-T27), defined where the filter is
            steward_term=self.term("steward", label="Steward"),
            needs_steward=self.needs_steward_link(),  # F23-R5: the link and its count
        )
        return self.page(
            "Problems",
            body,
            renders=["targets/index.json", "frontier.json"],
            path=PROBLEMS_PATH,
            head=MATH_HEAD,
            script=MATH_SCRIPTS + '<script src="/problems.js"></script>',
        )

    def activity(self, tv: TargetView) -> tuple[int, str | None]:
        """F34-T5 (Q19): the ledger entries on a problem and the date of the newest, the
        contributions a row counts and the activity it is sorted by."""
        if self._activity is None:
            seen: dict[str, tuple[int, str | None]] = {}
            for entries in ledgermod.contributions(self.site.root).values():
                for e in entries:
                    tid = str(e.get("target", ""))
                    n, last = seen.get(tid, (0, None))
                    date = str(e.get("date", ""))[:10] or None
                    seen[tid] = (n + 1, max(filter(None, (last, date)), default=None))
            self._activity = seen
        return self._activity.get(tv.target_id, (0, None))

    def has_work(self, tv: TargetView) -> bool:
        """F34-Q19: "Waiting for a first steward" holds exactly the problems that need one and
        have nothing on the ledger; every other problem — with work, with a steward, settled, or
        one that takes no steward (a calibration target, the tutorial) — is listed above it."""
        settled = str(tv.index_entry["status"]) in ("resolved", "known-result")
        return settled or not (self.row_steward(tv) == "needs" and not self.activity(tv)[0])

    @staticmethod
    def proved_count(tv: TargetView) -> int:
        return sum(1 for n in tv.nodes.values() if n.status == "proved")

    def row_status(self, tv: TargetView) -> str:
        """``proved`` for a settled problem, ``worked`` for one with ledger entries, else
        ``notstarted`` — the Status filter's three values."""
        if str(tv.index_entry["status"]) == "resolved":
            return "proved"
        return "worked" if self.activity(tv)[0] else "notstarted"

    def row_steward(self, tv: TargetView) -> str:
        if tv.stewards:
            return "has"
        return "needs" if self.takes_steward(tv) else "none"

    def statement_line(self, tv: TargetView) -> str:
        """The problem's words: its informal statement (or the paraphrase standing in for it),
        rendered with its math (R4); the row holds it to three lines."""
        record = tv.record or {}
        text = str(record.get("informal") or record.get("paraphrase") or record.get("title") or "")
        # display math set inline, so the stylesheet can hold the line to its rows (F34-T5)
        return record_words(" ".join(text.replace("$$", "$").split())) if text else ""

    def row_attrs(self, tv: TargetView) -> str:
        last = self.activity(tv)[1] or ""
        attrs = {
            "id": tv.target_id,
            "name": tv.target_id,
            "status": self.problem_status(tv),
            "stage": self.row_status(tv),
            "steward": self.row_steward(tv),
            "area": topic_of(tv.record),
            "open": str(self.open_count(tv)),
            "proved": str(self.proved_count(tv)),
            "contribs": str(self.activity(tv)[0]),
            "words": "" if tv.words_needed is None else str(len(tv.words_needed)),
            "last": last,
        }
        return " ".join(f'data-{k}="{esc(v)}"' for k, v in attrs.items())

    def stage_mark(self, tv: TargetView, *, worded: bool = False) -> str:
        """F34-T5 (handoff §2.3): proved → explained → written up as three dots on a line, each
        filled once reached, with the words for a reader who cannot see it."""
        digestion = tv.digestion or {}
        state = str(digestion.get("state") or "")
        resolved = str(tv.index_entry["status"]) == "resolved"
        reached = (
            (self.resolution(tv) if resolved else "proved", resolved),
            ("explained", state in ("explained", "written-up")),
            ("written up", state == "written-up"),
        )
        words = " · ".join(f"{w}: {'yes' if on else 'not yet'}" for w, on in reached)
        if worded:  # F36-T7: the settled page's status line says each stage beside its dot
            named = '<span class="stage-line"></span>'.join(
                f'<span class="stage-dot{" on" if on else ""}"></span>'
                f'<span class="stage-word{"" if on else " off"}">{esc(w)}'
                f'{"" if on else "<span class=visually-hidden> (not yet)</span>"}</span>'
                for w, on in reached
            )  # fmt: skip
            return f'<span class="stage-mark worded">{named}</span>'
        dots = '<span class="stage-line"></span>'.join(
            f'<span class="stage-dot{" on" if on else ""}"></span>' for _w, on in reached
        )
        return f'<span class="stage-mark" role="img" aria-label="{esc(words)}">{dots}</span>'

    def problem_row(self, tv: TargetView) -> str:
        """One row of "With work on the record": the id, status (its tag, with the reasons a
        problem refuses work) and area; one line of the statement; the proved and open statements
        as a bar that says its numbers; the steward or what the problem needs; contributions and
        the newest one's date; the stage mark."""
        tid = tv.target_id
        proved, open_ = self.proved_count(tv), self.open_count(tv)
        total = proved + open_
        n, last = self.activity(tv)
        noun = "contribution" if n == 1 else "contributions"
        when = f" · last {esc(last)}" if last else ""
        collection = collection_label(tv.record)
        coll = f'<span class="collection">{esc(collection)}</span>' if collection else ""
        return (
            f'<article class="prow" {self.row_attrs(tv)}>'
            '<div class="prow-main"><div class="prow-head">'
            f'<a class="id" href="{esc(self.target_path(tid))}">{esc(tid)}</a>'
            f"{self.status_tag(tv)}{self.imported_mark(tv)}{self.settled_mark(tv)}"
            f'<span class="area">{esc(topic_words(topic_of(tv.record)))}</span>{coll}'
            f'</div><p class="prow-stmt">{self.statement_line(tv)}</p></div>'
            '<div class="prow-bar">'
            f'<progress max="{max(total, 1)}" value="{proved}" '
            f'aria-label="{proved} of {total} statements proved"></progress>'
            f'<span class="bar-label">{proved} proved · {open_} open</span></div>'
            f'<div class="prow-side">{self.steward_words(tv)}{self.words_line(tv)}'
            f'<span class="muted">{n} {noun}{when}</span>{self.stage_mark(tv)}</div>'
            "</article>"
        )

    def waiting_row(self, tv: TargetView) -> str:
        tid = tv.target_id
        collection = collection_label(tv.record)
        coll = f'<span class="collection">{esc(collection)}</span>' if collection else ""
        action = (
            f'<a href="{esc(self.steward_path(tid))}">Steward this</a>'
            if self.takes_steward(tv)
            else ""
        )
        return (
            f"<tr {self.row_attrs(tv)}>"
            f'<td class="wid"><a href="{esc(self.target_path(tid))}">{esc(tid)}</a>'
            f"{self.status_tag(tv)}{self.settled_mark(tv)}</td>"
            f'<td class="wstmt"><span class="clamp">{self.statement_line(tv)}</span></td>'
            f'<td class="warea">{esc(topic_words(topic_of(tv.record)))}{coll}</td>'
            f'<td class="wact">{action}{self.words_line(tv)}</td></tr>'
        )

    def problem_card(self, tv: TargetView) -> str:
        tid = tv.target_id
        status = self.problem_status(tv)
        rows = self.statement_rows(tv)
        resolved = str(tv.index_entry["status"]) == "resolved"
        action = "View the graph →" if resolved else "View problem →"
        collection = collection_label(tv.record)
        return _template("problem-card.html").substitute(
            target_id=esc(tid),
            href=esc(self.target_path(tid)),
            status=esc(status),
            topic=esc(topic_of(tv.record)),
            collection=f'<span class="collection">{esc(collection)}</span>' if collection else "",
            open_count=self.open_count(tv),
            status_tag=self.status_tag(tv) + self.settled_mark(tv),
            fidelity_tag=self.fidelity_tag(tv),
            informal=self.informal_words(tv),
            source=self.source_line(tv),
            stages=self.stage_marks(tv),
            steward=self.steward_words(tv),
            words="" if tv.words_needed is None else str(len(tv.words_needed)),
            needs_steward="1" if self.takes_steward(tv) and not tv.stewards else "0",
            words_line=self.words_line(tv),
            action=esc(action),
            rows=rows,
        )

    @staticmethod
    def words_line(tv: TargetView) -> str:
        """F21-R9: how many of the problem's Lean files and merged proofs have no words yet
        (``glosses.needed``, the rows ``list_words_needed`` serves); nothing when the count is
        zero, or unknown because the products predate F20."""
        n = len(tv.words_needed or ())
        if not n:
            return ""
        noun = "file needs" if n == 1 else "files need"
        return f'<span class="words wanted">{n} {noun} words</span>'

    def statement_rows(self, tv: TargetView) -> str:
        """F04-T34 (Q35): the problem's own statement, then every other statement folded into a
        closed ``<details>`` whose summary counts them and the open ones among them, so each
        card takes about the same height until a reader asks for more. One statement, no fold."""
        root, *rest = self.ordered_nodes(tv)
        head = self.statement_row(tv, root)
        if not rest:
            return head
        n_open = sum(1 for nv in rest if self.node_state(nv) in WORKABLE_STATES)
        folded = "".join(self.statement_row(tv, nv) for nv in rest)
        return (
            f'{head}<details class="more"><summary><span class="show">Show</span>'
            f'<span class="hide">Hide</span> {esc(more_statements_words(len(rest), n_open))}'
            f'<span class="caret" aria-hidden="true">▾</span></summary>{folded}</details>'
        )

    @staticmethod
    def ordered_nodes(tv: TargetView) -> list[NodeView]:
        """The problem's own statement first, then the rest by id."""
        root = tv.nodes[tv.root]
        return [root, *(nv for nid, nv in sorted(tv.nodes.items()) if nid != tv.root)]

    def statement_row(self, tv: TargetView, nv: NodeView) -> str:
        state = self.node_state(nv)
        return _template("problem-row.html").substitute(
            state=esc(state),
            workable="1" if state in WORKABLE_STATES else "0",
            dot=self.state_hover(nv),
            node=self.node_link(tv.target_id, nv.node_id),
            role=esc(self.node_role(tv, nv)),
            state_word=esc(self.state_label(state)),
            lit=self.lit_badge(nv),  # F04-T54: the literature mark beside the state
            attempts=esc(self.attempts_words(nv)),
            action=self.node_action(tv, nv),
            # F20-T8 (R13): a statement's words, first sentence; a root's are the card's own.
            gloss="" if nv.node_id == tv.root else self.gloss_line(tv, nv.node_id),
        )

    # -- the About page (F04-T12): the long argument, moved off the home page -----------------

    def about(self) -> str:
        rules = "".join(
            f'<div class="rule-item"><span class="kicker">0{i}</span><h4>{esc(title)}</h4>'
            f"<p>{esc(words)}</p></div>"
            for i, (title, words) in enumerate(self.words["rules"], start=1)
        )
        body = _template("about.html").substitute(
            rules=rules,
            steward_sentence=esc(self.words["about_steward"]),
            commitment=esc(steward.COMMITMENT),
            proposal_url=esc(self.proposal_url),
            contact_name=esc(CONTACT_NAME),
            contact_email=esc(CONTACT_EMAIL),
            contact_linkedin=esc(CONTACT_LINKEDIN),
            issues_url=esc(f"{self.repo_url}/issues"),
        )
        return self.page("Why this exists", body, renders=[], path="/about/")

    # -- F23-T8: the steward pages (R5, R7; D-32 v3.33, D-36 v3.33) ----------------------------

    def takes_steward(self, tv: TargetView) -> bool:
        """A problem a steward can take: an open problem, or a resolved one waiting for its
        write-up; never the tutorial (D-27) or a calibration target (Stages v3.17)."""
        if self.is_tutorial(tv) or tv.calibration:
            return False
        if str(tv.index_entry["status"]) == "resolved":
            return True
        return tv.record is not None and tv.record.get("track") == "open"

    def needs_steward(self) -> list[TargetView]:
        """R5: the problems with no active steward that can take one — the lines /steward/
        lists, and the count Home and Problems link to it with."""
        return [
            tv
            for _tid, tv in sorted(self.site.targets.items())
            if self.takes_steward(tv) and not tv.stewards
        ]

    def needs_steward_link(self, *, classes: str = "") -> str:
        n = len(self.needs_steward())
        cls = f"needs-steward {classes}".strip()
        return (
            f'<a class="{esc(cls)}" href="{STEWARD_PATH}">Needs a steward '
            f'<span class="n">{n}</span></a>'
        )

    def steward_index(self) -> str:
        """R5: one line per problem waiting for a steward, each with Steward this to its form."""
        rows = "".join(
            f'<li class="steward-row" data-target="{esc(tv.target_id)}">'
            f'<a class="id" href="{esc(self.target_path(tv.target_id))}">{esc(tv.target_id)}</a>'
            f'<span class="informal">{self.informal_words(tv)}</span>'
            f'<a class="btn btn-secondary" href="{esc(self.steward_path(tv.target_id))}">'
            "Steward this</a></li>"
            for tv in self.needs_steward()
        )
        listing = (
            f'<ul class="steward-list">{rows}</ul>'
            if rows
            else '<p class="cue">Every problem that can have a steward has one.</p>'
        )
        body = (
            '<section class="page-head"><div><h1>Problems that need a steward</h1>'
            '<p class="lead">A steward is a mathematician who commits to understand and write up '
            "whatever the network proves on a problem. Sign in with GitHub, tick one box, and "
            "your name goes on the problem. "
            f'<a href="{esc(self.proposal_url)}">Have a problem of your own? Propose it →</a>'
            f"</p></div></section>{listing}"
        )
        return self.page(
            "Needs a steward",
            body,
            renders=["targets/index.json"],
            path=PROBLEMS_PATH,
            **self.math_frame(body),
        )

    def steward_next(self, tv: TargetView) -> str:
        """F34-T19 (handoff §3.5): what happens after the form, as five steps in order, each with
        its way in — the onboarding, so a new steward knows their first jobs. ``""`` for a
        problem that takes no steward."""
        if not self.takes_steward(tv):
            return ""
        tid = tv.target_id
        page = esc(self.target_path(tid))
        review = (
            f'<a href="{page}review/">its review</a>'
            if tv.review_records is not None
            else '<a href="/docs/review/">how a statement is reviewed</a>'
        )
        steps = (
            f'Your name goes on <a href="{page}">the problem&rsquo;s page</a> once the pull '
            "request the form opens merges.",
            f"Answer the review&rsquo;s questions: does the Lean say the conjecture? See {review}.",
            "Confirm the literature statuses proposed for its statements, from "
            '<a href="/me/">My problems</a> (a dispute is filed from the statement&rsquo;s page).',
            "Approve the words written for its statements, a statement at a time, from "
            '<a href="/me/">My problems</a>.',
            "When a proof closes it, sign the explainer and start the write-up "
            '(<a href="/docs/sign-explainer/">how</a>).',
        )
        items = "".join(f"<li>{s}</li>" for s in steps)
        return f'<section class="steward-next"><h2>What happens next</h2><ol>{items}</ol></section>'

    def steward_page(self, tv: TargetView) -> str:
        """R7: one screen — the problem in prose, what the role asks in three lines, Read more,
        and an empty slot steward.js draws the form into once the service answers (R15). The
        commitment sentence rides as data, from its one home (``opn_gate.steward``)."""
        tid = tv.target_id
        current = (
            "<p>Its steward"
            + ("s" if len(tv.stewards) > 1 else "")
            + ": "
            + ", ".join(self.steward_named(tv, s) for s in tv.stewards)
            + ". A problem may have several, who hold the role jointly.</p>"
            if tv.stewards
            else ""
        )
        # F04-T44 (D-32 v3.34, F24-R4): once the panel has a member, a new steward comes by a
        # passed invitation or a curator, and the gate refuses a self-commitment; the page says
        # so up front, and the slot (kept for a current steward's Step down) draws no form.
        invited = self.takes_steward(tv) and bool(self.panel_logins(tv))
        if invited:
            panel_href = esc(self.target_path(tid) + "#panel")
            current += (
                '<p class="cue invitation-only">This problem has a steward, so a new steward '
                "joins by invitation: a member of its panel invites you by your GitHub login and "
                f'you accept in <a href="{panel_href}">the problem&rsquo;s Panel section</a>, or '
                "a curator adds you directly (D-32). Co-stewards are welcome: to ask, write to a "
                f'steward or <a href="{esc(self.repo_url)}/issues">open an issue</a>. '
                f'<a href="{RULES_PATH}">The panel&rsquo;s rules →</a></p>'
                # F04-T58: the member reading this page is the one who invites.
                '<p class="cue member-invites">Already a steward here? Invite someone from '
                f'<a href="{panel_href}">the Panel section of the problem&rsquo;s page</a>: '
                "sign in with GitHub, and the Invite form is there. It takes their GitHub "
                "login, not an email address.</p>"
            )
        if self.takes_steward(tv):
            flag = ' data-invitation="required"' if invited else ""  # the card stays hidden
            # F24-T7: the name and link each steward holds now, so a steward's form starts there.
            held = json.dumps(
                {str(s["login"]): {"name": s["name"], "link": s["link"]} for s in tv.stewards},
                ensure_ascii=False,
            )
            form = (
                f'<div class="card steward-form-card"><div class="steward-form" '
                f'data-target="{esc(tid)}" data-return="{esc(self.steward_path(tid))}" '
                f'data-commitment="{esc(steward.COMMITMENT)}" data-stewards="{esc(held)}"{flag}>'
                f"</div>{ANON_NOTE}</div>"
            )
            script = (
                f'<script src="/steward.js" data-api="{esc(self.api_url)}"></script>'
                if self.api_url
                else ""
            )
        else:
            why = (
                "the tutorial, off the ledger (D-27)"
                if self.is_tutorial(tv)
                else "a calibration target, a known result"
                if tv.calibration
                else "not an open problem"
            )
            form = f'<p class="cue">This problem takes no steward: it is {esc(why)}.</p>'
            script = ""
        body = (
            '<section class="page-head steward-head"><div>'
            f'<p class="crumbs"><a href="{STEWARD_PATH}">Needs a steward</a> / {esc(tid)}</p>'
            f'<h1>Steward <span class="mono">{esc(tid)}</span></h1>'
            f'<p class="informal-big">{self.informal_words(tv)}</p>'
            f'<p><a href="{esc(self.target_path(tid))}">The problem&rsquo;s page →</a></p>'
            f"{current}</div></section>"
            '<section class="steward-grid">'
            '<div class="card steward-asks"><span class="kicker">What the role asks</span><ul>'
            '<li class="asks">Understand what the network proves on this problem.</li>'
            '<li class="asks">Write it up, and sign the explainer of the proof that closes it.'
            "</li>"
            '<li class="asks">Best efforts, no deadline: step down at any time.</li></ul>'
            '<a href="/docs/stewards/">Read more about stewards →</a></div>'
            f"{form}</section>{self.steward_next(tv)}"
        )
        frame = self.math_frame(body)
        return self.page(
            f"Steward {tid}",
            body,
            renders=["targets/index.json"],
            path=PROBLEMS_PATH,
            head=frame.get("head", ""),
            script=frame.get("script", "") + script,
        )

    # -- F23-T9: /me/ (R13) ---------------------------------------------------------------------

    def waiting_groups(self, tv: TargetView) -> list[dict[str, Any]]:
        """F34-T19 (R20), replacing R13's flat list: what waits for a steward on one problem, by
        statement — each group its
        page, its label, the rows ``waiting`` lists for it, and the approvals that clear it as
        ``POST /approvals`` takes them, one per (kind, version) with its sections (``None``: a
        whole version, under ``glosses/v1``). Most waiting first."""
        by: dict[str, dict[str, Any]] = {}
        for subject in tv.subjects:
            node = subject.node or ""
            href = self.node_path(tv.target_id, node) if node else self.target_path(tv.target_id)
            label = node or subject.module or tv.target_id
            group = by.setdefault(
                f"{node}|{subject.module or ''}",
                {"node": node, "href": href, "label": label, "rows": [], "approvals": {}},
            )
            what = f"{subject.record} of the {subject.kind}"
            for chain in subject.chains:
                # Exactly what the statement's pages offer to approve (approve_slot): never words
                # that describe since-changed Lean; for a gloss, its first shown section, as the
                # gloss block carries; every section of an explainer; every edit awaiting review.
                items: list[tuple[str, str, str]] = [
                    (p.version, p.key, "pending") for p in chain.pending
                ]
                v = chain.words() if subject.record == "gloss" else chain.current_version
                if v is None or v.describes_current is False:
                    pass
                elif chain.sectioned:
                    shown = chain.shown[:1] if subject.record == "gloss" else chain.shown
                    items[:0] = [
                        (p.version, p.key, p.state) for p in shown if p.state != "verified"
                    ]
                elif not v.signers:
                    items.insert(0, (v.hash, "", "written"))
                for version, key, state in items:
                    group["rows"].append((what, key, state))
                    sections = group["approvals"].setdefault((subject.record, version), [])
                    if key:
                        sections.append(key)
        out = []
        for group in by.values():
            if not group["rows"]:
                continue
            group["approvals"] = [
                {"kind": kind, "version": version, "sections": sorted(set(keys)) or None}
                for (kind, version), keys in group["approvals"].items()
            ]
            out.append(group)
        out.sort(key=lambda g: (-len(g["rows"]), g["label"]))
        return out

    def waiting_block(self, tv: TargetView) -> str:
        """F34-T19 (R20): the problem's waiting words on My problems, one section per statement
        with how many wait and, as data, the approvals "Approve all" sends; hidden until me.js
        shows it to a steward of the problem or a curator. ``""`` when nothing waits."""
        groups = self.waiting_groups(tv)
        if not groups:
            return ""
        parts = []
        for g in groups:
            n = len(g["rows"])
            rows = "".join(
                f"<li>{esc(what)}"
                + (f" · <code>{esc(key)}</code>" if key else "")
                + f" · {esc(WORDS_STATE_WORD.get(state, 'Pending'))}</li>"
                for what, key, state in g["rows"]
            )
            approvals = json.dumps(g["approvals"], separators=(",", ":"))
            parts.append(
                f'<section class="waiting-statement" data-node="{esc(g["node"])}" '
                f'data-approvals="{esc(approvals)}">'
                f'<h4><a href="{esc(g["href"])}">{esc(g["label"])}</a> '
                f'<span class="waiting-count">{n} section{"" if n == 1 else "s"} waiting</span>'
                f"</h4><details><summary>Which</summary><ul>{rows}</ul></details></section>"
            )
        return (
            f'<div class="waiting" data-target="{esc(tv.target_id)}" hidden>{"".join(parts)}'
            "</div><!-- /waiting -->"
        )

    def literature_waiting(self, tv: TargetView) -> str:
        """F04-T38 (D-25, D-32 v3.35): the target's unconfirmed literature records, one row per
        node with what a confirmation needs as data (the node, the record relative to it, the
        status, the references and the summary the proposal gave), hidden until me.js shows the
        list to a steward of the target or a curator and adds the Confirm control (R15). Empty
        when nothing waits, so the page carries no list for the target."""
        rows = [
            self.lit_row(tv, nid, nv.literature_proposed)
            for nid, nv in sorted(tv.nodes.items())
            if nv.literature_proposed is not None
        ]
        if not rows:
            return ""
        return (
            f'<ul class="literature-waiting" data-target="{esc(tv.target_id)}" hidden>'
            f"{''.join(rows)}</ul>"
        )

    def lit_row(self, tv: TargetView, nid: str, lit: LiteratureView) -> str:
        """One awaiting proposal as a row carrying what a confirmation or a dispute needs as
        data (F04-T54: the same row on ``/me/`` and on the node's page, so ``literature.js``
        draws the controls from one function). ``data-record`` is the proposal relative to the
        node, as ``POST /literature/confirm`` takes ``record`` and ``disputes``."""
        node_dir = f"targets/{tv.target_id}/nodes/{nid}/"
        rel = lit.record[len(node_dir) :] if lit.record.startswith(node_dir) else lit.record
        refs = json.dumps(
            [{"title": r.title, "url": r.url, "note": r.note} for r in lit.references],
            ensure_ascii=False,
        )
        return (
            f'<li class="lit-row" data-node="{esc(nid)}" data-record="{esc(rel)}" '
            f'data-status="{esc(lit.status)}" data-references="{esc(refs)}" '
            f'data-summary="{esc(lit.summary or "")}">'
            f'<a href="{esc(self.node_path(tv.target_id, nid))}">{esc(nid)}</a> · '
            f"{esc(literature_words(lit.status))} · proposed by "
            f"<code>{esc(lit.contributor)}</code>"
            + (f" · {esc(lit.date)}" if lit.date else "")
            + f" · {self.file_link(lit.record, label='record')}</li>"
        )

    def literature_act(self, tv: TargetView, nv: NodeView) -> str:
        """F04-T54 (D-25 v3.45): on the node's page, the proposal awaiting a steward or curator
        as a hidden row with its data; ``literature.js`` shows it with Confirm and Dispute to a
        signed-in steward of the target or a curator once ``GET /session`` answers (F23-R15),
        and to nobody else. Nothing without a service address, a confirmed-only node or no
        record. Every value is an escaped attribute; the contributor's text never reaches the
        page unescaped (C9)."""
        lit = nv.literature_proposed
        if not self.api_url or lit is None:
            return ""
        return (
            f'<div class="lit-act" data-target="{esc(tv.target_id)}" '
            f'data-node="{esc(nv.node_id)}" hidden>'
            '<p class="cue">As a steward of this problem or a curator, you may confirm this '
            "proposal, or dispute it with your own reading of the literature (D-25 v3.45).</p>"
            f'<ul class="literature-waiting">{self.lit_row(tv, nv.node_id, lit)}</ul></div>'
        )

    def literature_script(self, tv: TargetView, nv: NodeView) -> str:
        """The script that draws the controls, included only where there is a row to draw."""
        if not self.literature_act(tv, nv):
            return ""
        return LITERATURE_SCRIPT.replace("$repo", esc(self.repo_url))

    # -- F31-T11 (R8; D-14 v3.47): the shelving controls ---------------------------------------

    def shelve_act(self, tv: TargetView, nv: NodeView) -> str:
        """On a statement's page, one hidden slot carrying what a shelving record needs as
        data: the target, the node, whether it is shelved and by whom, when, with what cause.
        ``shelve.js`` shows Shelve (or, on a shelved node, Unshelve) to a signed-in steward of
        the target or a curator once ``GET /session`` answers, and to nobody else. Nothing
        without a service address, and nothing on the root, which is never shelved (R1, R6:
        ``node-root``). Every value is an escaped attribute (C9)."""
        if not self.api_url or nv.node_id == tv.root:
            return ""
        fact = nv.shelved or {}
        return (
            f'<div class="shelve-act" data-target="{esc(tv.target_id)}" '
            f'data-node="{esc(nv.node_id)}" data-shelved="{1 if nv.shelved else 0}" '
            f'data-cause="{esc(str(fact.get("cause") or ""))}" '
            f'data-by="{esc(str(fact.get("by") or ""))}" '
            f'data-date="{esc(str(fact.get("date") or ""))}" hidden></div>'
        )

    def shelved_note(self, tv: TargetView, nv: NodeView) -> str:
        """The shelving as the page states it, regardless of sign-in: who, when, through which
        record, and the cause — a person's words, demarcated as the literature summary is
        (D-31). Nothing on a statement that is not shelved."""
        fact = nv.shelved
        if fact is None:
            return ""
        via = str(fact.get("via") or nv.node_id)
        through = (
            f" (reached through <code>{esc(via)}</code>&rsquo;s record)"
            if via != nv.node_id
            else ""
        )
        return (
            '<div class="shelved-note prose-block untrusted" data-block="shelving">'
            + self.provenance(
                "untrusted",
                "a shelving record (D-14 v3.47): a steward&rsquo;s or curator&rsquo;s judgment "
                "that the statement does not serve the root, not a verdict on it.",
            )
            + f'<p class="label">Shelved by <code>{esc(str(fact.get("by") or ""))}</code> on '
            f"{esc(str(fact.get('date') or ''))}{through}. Rendered from "
            f"{self.file_link(self.shelving_record_path(tv, nv))}.</p>"
            f'<div class="prose"><p>{esc(str(fact.get("cause") or ""))}</p></div></div>'
        )

    @staticmethod
    def shelving_record_path(tv: TargetView, nv: NodeView) -> str:
        """The record that shelved the node, relative to the graph: ``record`` is relative to
        ``via``, the node whose record reaches this one (``graph/v15``)."""
        fact = nv.shelved or {}
        via = str(fact.get("via") or nv.node_id)
        return f"targets/{tv.target_id}/nodes/{via}/{fact.get('record') or ''}"

    def shelved_badge(self, nv: NodeView) -> str:
        """The word beside the status in a statement's head: the key's own term, so the page
        says shelved in text and not by colour alone; the status mark stands unchanged."""
        return f" {self.term(SHELVED, dot=True)}" if nv.shelved is not None else ""

    def shelve_script(self, tv: TargetView, nv: NodeView) -> str:
        if not self.shelve_act(tv, nv):
            return ""
        return SHELVE_SCRIPT.replace("$repo", esc(self.repo_url))

    def me(self) -> str:
        """R13: a static shell. Every problem's waiting sections are in it, hidden; me.js shows
        the signed-in login's roles, the waiting sections of the problems they steward, their
        open pull requests and Step down, once the service answers (R15). F04-T38: each
        problem's unconfirmed literature records are in it too, hidden the same way."""
        lists = []
        for _tid, tv in sorted(self.site.targets.items()):
            lists.append(self.waiting_block(tv))  # F34-T19 (R20): by statement
            lists.append(self.literature_waiting(tv))
        body = (
            '<section class="page-head"><div><h1>My problems</h1>'
            '<p class="lead me-intro">Signed in with GitHub, this page lists your roles, the '
            "words waiting for your approval on the problems you steward, and your open pull "
            f"requests.</p>{ANON_NOTE}</div></section>"
            f'<div class="me" data-me data-repo="{esc(self.repo_url)}">{"".join(lists)}</div>'
        )
        script = (
            LITERATURE_SCRIPT.replace("$repo", esc(self.repo_url))
            + '<script src="/me.js"></script>'
            if self.api_url
            else ""
        )
        return self.page("My problems", body, renders=["targets/index.json"], script=script)

    # --- F11-R10: why a listed target cannot be claimed, and under what licence it is quoted ---

    def informal_line(self, tv: TargetView) -> str:
        """The informal statement, or the network's own paraphrase in its place.

        A source that states no licence has not licensed its wording, so intake refuses to store
        it at all (F11-R10) and there is simply nothing here to reproduce — the paraphrase and
        the citation below are what the page has, which is the honest thing to show.
        """
        if tv.record is None:
            return "No informal statement is recorded for this target yet (D-6 intake, F11)."
        informal = tv.record.get("informal")
        if informal:
            return math(str(informal), allowed_urls=self.cited)
        paraphrase = tv.record.get("paraphrase")
        if paraphrase:
            return (
                f"{math(str(paraphrase), allowed_urls=self.cited)} "
                '<span class="note">(the network\'s own paraphrase: the '
                "source states no licence, so its wording is cited rather than reproduced)</span>"
            )
        return "No informal statement is recorded for this target yet (D-6 intake, F11)."

    def statement_note(self, tv: TargetView) -> str:
        """F34-T52 (ROUND-2 D6): what §3 opens with besides the review. The statement is the
        page's headline and is said once, so a record with its own informal wording adds nothing
        here; a paraphrase adds its note (why the wording is the network's), and a problem with
        no record says so."""
        if tv.record is None:
            return (
                '<p class="informal">No informal statement is recorded for this target yet '
                "(D-6 intake, F11).</p>"
            )
        if tv.record.get("informal"):
            return ""
        if tv.record.get("paraphrase"):
            return (
                '<p class="informal note">The statement above is the network\'s own paraphrase: '
                "the source states no licence, so its wording is cited rather than reproduced.</p>"
            )
        return (
            '<p class="informal">No informal statement is recorded for this target yet '
            "(D-6 intake, F11).</p>"
        )

    def why_not_claimable(self, tv: TargetView, *, detail: bool = True) -> str:
        """R10: the reason a listed target is not claimable, named rather than implied. The node
        page (F04-T10) shows the reasons without the target's signatures and posting."""
        e = tv.index_entry
        if e.get("claimable"):
            return ""
        reasons = [str(r) for r in e.get("not_claimable") or []]
        if not reasons:
            return (
                '<p class="why-not">Not claimable: this target has no curated intake record '
                "(D-6), so nothing may be claimed under it.</p>"
            )
        items = "".join(f"<li>{esc(intake.explain(r))}</li>" for r in reasons)
        if not detail:
            return f'<p class="why-not">Not claimable, because:</p><ul class="why-not">{items}</ul>'
        posted = e.get("posting")
        where = (
            f' Posted at <a href="{esc(str(posted["url"]))}">{esc(str(posted["venue"]))}</a> '
            f"on {esc(str(posted['date']))}."
            if posted
            else ""
        )
        signed = "; ".join(
            f"{esc(str(s['subject']))} {esc(str(s['grade']))}"
            f" ({s['signature_count']} signature{'' if s['signature_count'] == 1 else 's'}"
            + (f": {esc(', '.join(str(n) for n in s['signers']))}" if s["signers"] else "")
            + ")"
            for s in e.get("subjects") or []
        )
        signatures = (
            f'<p class="signatures">Fidelity by subject: {signed}.{where}</p>' if signed else ""
        )
        return (
            '<p class="why-not">Not claimable, because:</p>'
            f'<ul class="why-not">{items}</ul>{signatures}'
        )

    def target_claimable(self, tv: TargetView) -> str:
        """F14-R10: the target page says in words whether it can be claimed, and if not, why."""
        if self.is_tutorial(tv):
            # F04-T23: it read "proved" and "open for work" at once. Both are true of the
            # tutorial and mean something else there, so the page says what it is for.
            guide = f'<a href="{GUIDE_HREF}">Start here →</a>'
            return (
                '<p class="claimable">The tutorial. Its statement reads proved and may be proved '
                "again by anyone: that is how you check your setup and, with no account, earn a "
                f"write token (D-19, D-27). {guide}</p>"
            )
        if tv.index_entry.get("claimable"):
            guide = f'<a href="{GUIDE_HREF}">How to contribute →</a>'
            if self.open_count(tv):
                return ""  # F34-T29: the head sentence says "Open for work"
            return (
                '<p class="claimable">This problem accepts work, but no statement of it is '
                f"workable right now: each one waits on another. {guide}</p>"
            )
        if str(tv.index_entry["status"]) == "resolved":
            # D-33 v3.20 (F04-T22): resolved is a fact about the root. What was proposed beneath
            # it is open work, and the page says how much rather than closing the door on it.
            # F04-T31: and how it was resolved, since a counterexample resolves it too.
            word = self.resolution(tv)
            head = f"{word.capitalize()}: {self.resolution_record(tv)}"
            beneath = self.open_count(tv) if self.open_beneath(tv) else 0
            if beneath:
                guide = f'<a href="{GUIDE_HREF}">How to contribute →</a>'
                noun = "statement" if beneath == 1 else "statements"
                return (
                    f'<p class="claimable">{esc(head)}, so the problem\'s own statement is '
                    f"closed. {beneath} {noun} proposed beneath it "
                    f"{'is' if beneath == 1 else 'are'} open for work. {guide}</p>"
                )
            return f'<p class="claimable">{esc(head)}, so its statement no longer accepts work.</p>'
        return self.why_not_claimable(tv)

    @staticmethod
    def open_beneath(tv: TargetView) -> bool:
        """The gate's own rule (``products.open_beneath``), so the page and the frontier cannot
        disagree about whether the statements under a settled root take work."""
        reasons = tuple(str(r) for r in tv.index_entry.get("not_claimable") or [])
        return products.open_beneath(reasons)

    def sources_block(self, tv: TargetView) -> str:
        """R10: where the statement came from, its attribution, and its licence."""
        if tv.record is None:
            return ""
        sources = tv.record.get("sources") or []
        if not sources:
            return f'<p class="sources">{self.origin_words(tv)}</p>'
        items = "".join(
            f'<li><a href="{esc(str(s["url"]))}">{esc(str(s["url"]))}</a> &mdash; '
            f"{esc(str(s['attribution']))}; {licence_words(str(s['licence']))}; "
            f"{esc(str(s['quote_policy']))} only</li>"
            for s in sources
        )
        return (
            f'<p class="sources">Sources and licences (D-10):</p><ul class="sources">{items}</ul>'
        )

    def qa_block(self, tv: TargetView) -> str:
        """R10: the statement-QA summary, so a reader sees what was checked (D-9 v3.12)."""
        if tv.record is None:
            return ""
        summary = tv.record.get("qa_summary")
        if not summary:
            return '<p class="qa">No statement-QA pass is recorded yet (D-9 v3.12).</p>'
        return f'<p class="qa">Statement QA (D-9 v3.12): {esc(str(summary))}</p>'

    def problem_drawing(self, tv: TargetView) -> one_view.Drawing:
        """The problem's one drawing (F30-T2), as the problem page draws it; the home page's
        featured problem is the same picture (F04-T57)."""
        tid = tv.target_id
        href = {nid: self.node_path(tid, nid) for nid in tv.nodes}
        # T17: the pill wears the state the key and the rows name, not the bare graph status.
        drawn = [
            {**n, "status": NEEDS_WITNESS}
            if n.get("status") == "blocked" and n.get("cause") == WITNESS_CAUSE
            else n
            for n in tv.graph["nodes"]
        ]
        # T45 (Q44): the tab counts outlines, the annexes that name their steps; notes are not.
        outlines = {
            nid: n for nid, nv in tv.nodes.items() if (n := sum(a.stepped for a in nv.annexes))
        }
        # F30-T2 (R1): one drawing — the statements, the route junctions, the selector and the
        # sets table — read by the function the MCP tool reads (opn_gate.routes) from graph.json
        # and this target's frontier.json entries (F27-Q1). F22-T18 (S): a spec pill's title
        # carries the theorem name of an id that names nothing.
        proofs = target_proofs(tv)
        spec_names = {
            nid: name
            for nid, nv in tv.nodes.items()
            if nid.startswith("spec-") and (name := theorem_name(nv.statement))
        }
        return one_view.drawing(
            tv.graph,
            [e for e in self.site.frontier.get("entries") or [] if e.get("target_id") == tid],
            href=href,
            prefix=tid,
            nodes=drawn,
            proofs=self.proof_marks(tv),
            proof_labels=[self.proof_label(k, p) for k, p in enumerate(proofs)],
            outlines=outlines,
            titles={
                nid: f"{nid} ({name}): {tv.nodes[nid].status}" for nid, name in spec_names.items()
            },
            literature=self.literature_marks(tv),  # F04-T54 (D-25 v3.45)
            controls=bool(self.api_url),  # F31-Q18: the Routes column's retire controls
        )

    def target(self, tv: TargetView) -> str:
        """The problem page (F04-T12): header, steward card, the statement graph with one panel
        per statement, then the record's detail sections as before."""
        tid = tv.target_id
        picture = self.problem_drawing(tv)
        svg = picture.svg
        panels = "".join(self.statement_panel(tv, nv) for nv in self.ordered_nodes(tv))
        off_route = self.not_on_route(  # F34-T18, T26, T44
            tv,
            picture.on_route,
            picture.mini,
            routes_holding(picture.selector, picture.layouts_json),
            routes_drawing(picture.selector + picture.harder_selector, picture.layouts_json),
        )
        chips = self.speculative_chips(tv, picture.on_route)  # F34-T27
        svg = one_view.with_spec_chips(svg, chips)
        svg = one_view.with_uses_chips(svg, self.uses_chips(tv))  # F34-T42
        # F34-T33 (REMINDERS item 5): which route is drawn, under the selector and as the
        # figure's caption; rendered for the opening route, rewritten by graph.js on a change.
        opening = route_of_view(picture.selector, picture.home)
        drawn_below = (
            f'<p class="drawn-below">Drawn below ↓ <strong>{esc(opening[0])} · '
            f"{esc(opening[1])}</strong></p>"
            if opening
            else ""
        )
        # F36-T11 (item 19): with one route at most there is nothing to pick. The picker stays in
        # the page, hidden: graph.js reads each end's name, counts and view from it.
        choice = picture.route_ends > (1 if opening else 0)
        figure_cap = (
            '<p class="figure-cap"><span class="figure-n">Figure 1 · '
            f"the {'selected ' if choice else ''}route</span> "
            f"<strong>{esc(opening[0])} · {esc(opening[1])}</strong></p>"
            if opening
            else ""
        )
        # T7: the selector sits at the top of the drawing's card and stays in view; the table
        # keeps its place beneath the drawing.
        selector_block = (
            # F34-T53: the picker is the tree alone, as the mockup draws it; what a numbered
            # end is, and which colour settles which way, is one line under it (picker_hint)
            '<div class="selector-wrap">'
            f"{picture.selector}"
            # F34-T48: the picker with the harder routes, in a box of its own that scrolls
            + (
                f'<div class="harder-scroll">{picture.harder_selector}</div>'
                if picture.harder_selector
                else ""
            )
            +
            # F34-T38 (REMINDERS item 21): the phone's one line of help under the selector
            '<p class="sel-tap">Tap a numbered end to draw that route below.</p>'
            f"{self.proof_notes(tv) if choice else ''}"
            '<p class="sel-tip" hidden></p></div>'
            + picker_hint(
                refutes="side-refutes" in picture.table, proofs="kind-proof" in picture.selector
            )
            if picture.selector
            else ""
        )
        # F31-T11 (R8): the drawn routes, each with its Retire control, beside the sets table.
        # F31-Q18: the retire control is in the sets table's Routes column; no routes list.
        # F34-T50 (ROUND-2 D4): the phone's row of route buttons, under the picker
        selector_block += picture.route_buttons if picture.selector else ""
        sets_block = picture.layouts_json
        # (F34-T55: the statements on no route are a quiet link under the drawing, to §2)
        # F34-T12 (R14): Tree and List, two tabs over the selector and the list, each pane in a
        # wrapper of its own; the tabs are hidden until the script can switch them, so without it
        # both stay on the page. F34-T47 (ROUND-2 D1): the List is one row per route, beside the
        # tree in the drawing's card, and "Drawn below" stands under whichever is shown.
        # F34-T53: the picker is a card of its own, headed "Routes" with the switch at its right;
        # the harder routes' quiet control (F34-T48) and "Drawn below" close it.
        if picture.selector:
            selector_block = (
                f'<div class="picker-card card"{"" if choice else " hidden"}>'
                '<div class="picker-head">'
                '<h3 class="picker-title">Routes</h3>'
                f"{ROUTE_TABS if picture.table else ''}</div>"
                f'<div id="sets-tree">{selector_block}</div>'
                + (f'<div id="sets-list">{picture.table}</div>' if picture.table else "")
                + picture.harder_toggle
                + drawn_below
                + "</div>"
            )
        # F34-T47: the figure's heading says its proved statements are folded and unfolds them
        figure_folds = (
            '<p class="figure-folds" hidden>Proved statements folded · '
            '<button type="button" class="unfold-all" aria-pressed="false">unfold</button></p>'
            if opening
            else ""
        )
        n = len(tv.nodes)
        if tv.approaches:
            approaches = (
                "<ul>"
                + "".join(
                    f"<li>{self.file_link(f'targets/{tid}/approaches/{name}')}</li>"
                    for name in tv.approaches
                )
                + "</ul>"
            )
        else:
            approaches = "<p>No approach records yet (D-14).</p>"
        note = (
            self.untrusted_block(
                "untrusted",
                Prose(path=f"targets/{tid}/note.md", text=tv.note),
                what="state-of-the-problem note (D-32)",
            )
            if tv.note is not None
            else "<p>No state-of-the-problem note yet (D-32).</p>"
        )
        e = tv.index_entry
        resolved = str(tv.index_entry["status"]) == "resolved"
        values = dict(
            agents_href=esc(self.agents_href),  # F34-T6: the fast check is in AGENTS.md
            # F04-T31: the section names the first stage as the problem reached it.
            digestion_heading=esc(self.resolution(tv).capitalize() if resolved else "Proved"),
            target_id=esc(tid),
            status_head=self.status_head(tv),  # F34-T29
            settled_note=self.settled_note(tv),  # F04-T64
            review_note=self.review_note(tv),  # F34-T29: the check and the review, one note
            informal=self.informal_words(tv),
            # F34-T52 (ROUND-2 D6): the note keeps the id and the source; the statement is the
            # headline's, said once
            provenance=self.source_line(tv),
            stages=self.stage_marks(tv),
            # F34-T11 (handoff §3.4.1): the head's kicker, mark and one sentence; the needs card
            kicker=self.problem_kicker(tv),
            stage_mark=self.stage_mark(tv),
            head_sentence=self.head_sentence(tv),
            needs=self.needs_card(tv),
            review_card=self.review_card(tv),  # F34-T21
            not_on_route=off_route,
            outline=self.route_outline(tv, picture.outline, chips),  # F34-T17, T27
            not_on_route_link=' · <a href="#not-on-route">Not on a route</a>',
            claimable=self.target_claimable(tv),
            calibration=self.calibration_label(tv),
            registrations=self.registration_lines(tv),
            steward_card=self.steward_card(tv),
            cue=(ROUTES_CUE if choice else ONE_ROUTE_CUE)
            if picture.route_ends
            else esc(f"{n} statement{'' if n == 1 else 's'}") + ". " + PLAIN_CUE,
            dag_caption=(FIGURE_CAPTION if choice else ONE_ROUTE_CAPTION)
            if picture.route_ends
            else PLAIN_CAPTION,
            legend=self.graph_legend(tv, picture, toggle=False),
            # F34-T21: beside the folded key, never inside it; F27-R14 the harder toggle beside
            view_toggle=picture.toggle,
            # F34-T33; F36-T11: and, with no picker, the finished proofs in words
            figure_cap=figure_cap + ("" if choice else self.proof_notes(tv, picture)),
            # F34-T55 (the owner, 2026-11-28): one row under the heading — the fold control
            # (T47) and "Retire this route…" (T41) — and nothing else above the drawing
            figure_acts=f'<div class="figure-acts">{figure_folds}{picture.retire}</div>'
            if figure_folds or picture.retire
            else "",
            dag=svg,
            band=picture.band,  # F30-T11: the proposed statements, under the drawing
            selector=selector_block,
            panels=panels,
            sets=sets_block,
            digestion=self.digestion_section(tv),
            proved_in_words=self.proved_in_words(tv),
            grouping=self.grouping_section(tv),  # F35-T9 (D-37 v3.53)
            stewards=self.stewards_section(tv),
            panel=self.panel_section(tv),
            writeup=self.writeup_section(tv),
            sources=self.sources_block(tv),
            qa_block=self.qa_block(tv),
            informal_full=self.statement_note(tv),
            approaches=approaches,
            definitions=self.definitions_section(tv),
            note=note,
            qa=self.qa_section(tv),
            review=esc(self.review_sentence(tv)),
            graph_link=self.file_link(f"targets/{tid}/graph.json"),
            fast_check=esc(self.fast_check(e.get("mathlib_sha"))),
        )
        body = self.target_body(tv, values)
        # F20-T8: the panels' glosses and the definition modules' are rendered here too.
        glossed = [p for nid in tv.nodes for p in self.gloss_renders(tv, nid, kinds=("statement",))]
        renders = [
            f"targets/{tid}/graph.json",
            *(["frontier.json"] if picture.sets else []),
            *(f.path for f in tv.definitions),
            *self.grouping_renders(tv),  # F35-T9
            *(self.paper_texts(tv) if self.is_settled(tv) else []),
            *self.gloss_renders(tv, None),
            *glossed,
        ]
        body, rules = rule_numbers.take_out(body)  # F36-T12: the rules stand in the source fold
        return self.page(
            tid,
            body,
            rules=rules,
            renders=list(dict.fromkeys(renders)),
            path=PROBLEMS_PATH,
            motto=paper_view.MOTTO if self.is_settled(tv) else MOTTO,
            head=MATH_HEAD,
            script=MATH_SCRIPTS
            + '<script src="/graph.js"></script>'
            + ('<script src="/panel.js"></script>' if self.api_url else "")
            + ('<script src="/watch.js"></script>' if tv.explanation is not None else "")  # F38
            # F39-T5: questions on the video; after watch.js, whose checked manifest it waits for
            + ('<script src="/questions.js"></script>' if tv.explanation is not None else "")
            + ('<script src="/settled.js"></script>' if self.is_settled(tv) else "")  # F36-T7
            + (
                SHELVE_SCRIPT.replace("$repo", esc(self.repo_url))
                if self.api_url and 'class="retire-act"' in picture.table + picture.retire
                else ""
            ),
        )

    def target_body(self, tv: TargetView, values: dict[str, str]) -> str:
        """The page's own pieces in the order the problem's state calls for: a settled problem with
        a paper or a video opens on those (F36-T7), every other one on its proof."""

        def piece(name: str, **over: str) -> str:
            return _template(f"target_{name}.html").substitute({**values, **over})

        if not self.is_settled(tv):
            return _template("target.html").substitute(
                values, **{k: piece(k) for k in ("proof", "statement", "record")}
            )
        # the words open the folded proof, with no heading of their own (feedback item 20)
        told = re.sub(r"<h2>.*?</h2>", "", values["proved_in_words"], count=1, flags=re.S)
        page = settled.Settled(self, tv)
        return page.html(
            {
                "proof": f'{told}<div class="statements-section">'
                f"{piece('proof', proved_in_words='', grouping='')}</div>",
                "off_route": values["not_on_route"],
                "statement": f'<div class="detail">{piece("statement")}</div>',
                "record": f'<div class="detail">{values["calibration"]}'
                f'<p class="provenance-line">{values["provenance"]}</p>{values["registrations"]}'
                f"{piece('record')}{page.held()}</div>",  # F39-R3
            }
        )

    def is_settled(self, tv: TargetView) -> bool:
        """F36-T7: resolved, with a paper to read or a video to watch."""
        shown = tv.explanation is not None or (
            tv.groupings is not None and self.paper_reading(tv) is not None
        )
        return shown and str(tv.index_entry["status"]) == "resolved"

    @staticmethod
    def statement_unchecked(tv: TargetView) -> bool:
        """Whether nobody has signed that the statement's Lean says what the problem asks."""
        return FIDELITY_KEYS.get(str(tv.index_entry.get("fidelity") or "")) == "unchecked"

    # -- F26-T12 (R16, R17; D-9 v3.39): the review's state line and its page ---------------

    @staticmethod
    def review_path(target_id: str) -> str:
        return f"{PROBLEMS_PATH}{target_id}/review/"

    @staticmethod
    def review_state_words(review: dict[str, Any]) -> str:
        """The review's state in words, from ``graph/v9``'s derived object: the counts while it
        runs ("6 candidates, 1 cluster, 2 questions waiting"), "needs an intent signer" with the
        counts when questions wait and nobody can answer them (F26-Q5), "complete" with the
        candidates and the cluster. "" for a target with no review."""
        state = str(review.get("state") or "none")
        if state == "none":
            return ""
        c, k, q = (
            int(review.get(key) or 0) for key in ("candidates", "clusters", "questions_waiting")
        )
        candidates = f"{c} candidate{'' if c == 1 else 's'}"
        clusters = f"{k} cluster{'' if k == 1 else 's'}"
        waiting = (
            "no question waiting" if q == 0 else f"{q} question{'' if q == 1 else 's'} waiting"
        )
        if state == "complete":
            return f"complete · {candidates}, {clusters}"
        counts = f"{candidates}, {clusters}, {waiting}"
        if state == "needs-intent-signer":
            return f"needs an intent signer · {counts}"
        return counts

    def review_state_tag(self, tv: TargetView) -> str:
        """The "Review" line beside the grade, linking the review page; nothing for a target
        with no review or on a graph older than v9, which does not say."""
        words = self.review_state_words(tv.review) if tv.review is not None else ""
        if not words:
            return ""
        return (
            f'<a class="tag tag-outline review-state" href="{esc(self.review_path(tv.target_id))}">'
            f"review: {esc(words)}</a>"
        )

    def imported_mark(self, tv: TargetView) -> str:
        """F35-T9 (D-6, D-38 v3.53): the "imported" mark, beside the status wherever the site
        shows an imported target proved; nothing for any other target, or before it is proved."""
        if not tv.imported or str(tv.index_entry["status"]) != "resolved":
            return ""
        return self.hover("imported", esc(IMPORTED_WORDS), classes="tag tag-outline imported-mark")

    @staticmethod
    def settled_elsewhere(tv: TargetView) -> dict[str, Any] | None:
        """F04-T64 (D-10 v3.12): the watcher's notice that the source lists the problem as
        settled, for a problem that is not resolved here."""
        drift = tv.index_entry.get("drift") or {}
        if drift.get("kind") != "resolved-elsewhere":
            return None
        if str(tv.index_entry["status"]) in ("resolved", "known-result"):
            return None
        return dict(drift)

    @staticmethod
    def notice_word(drift: dict[str, Any]) -> str:
        """The source's own word for the problem, without the registry's ``research``."""
        status = str((drift.get("citation") or {}).get("status"))
        return re.sub(r"\s*\(lean\)$", "", status.removeprefix("research "), flags=re.I)

    def settled_mark(self, tv: TargetView) -> str:
        drift = self.settled_elsewhere(tv)
        if drift is None:
            return ""
        axioms = self.notice_word(drift) in AXIOM_STATES
        mark, words = (AXIOMS_MARK, AXIOMS_WORDS) if axioms else (SETTLED_MARK, SETTLED_WORDS)
        return self.hover(mark, esc(words), classes="tag tag-outline settled-mark")

    @staticmethod
    def settling_variant(tv: TargetView) -> tuple[str, str] | None:
        """F04-T65 (D-30 v3.46): the proved variant that settles a problem which does not read
        resolved yet, with its relation (``refutes`` or ``resolves``): its root closes by
        derivation only once the statement is vouched for (D-12 v3.42)."""
        if str(tv.index_entry["status"]) in ("resolved", "known-result"):
            return None
        return next(
            (
                (str(n["node_id"]), str(n["relation"]))
                for n in tv.graph.get("nodes") or []
                if n.get("relation") in SETTLED_HERE and n.get("status") == "proved"
            ),
            None,
        )

    def settled_note(self, tv: TargetView) -> str:
        """The head's sentences for a problem settled in all but its status: a merged variant
        that settles it and why it reads open, then the source's word that it is settled."""
        variant = self.settling_variant(tv)
        if variant is None:
            return self.elsewhere_note(tv, " Nothing that settles it has merged here yet.")
        node_id, relation = variant
        lead, what = SETTLED_HERE[relation]
        return (
            f'<p class="settled-note"><strong>{lead}.</strong> Lean has checked {what} of the '
            f"statement as written: {self.node_link(tv.target_id, node_id)}. The problem still "
            "reads open, because nothing on the record yet vouches that the statement says what "
            'the problem says (<a href="#statement">its review</a>).</p>'
        ) + self.elsewhere_note(tv, "")

    def elsewhere_note(self, tv: TargetView, last: str) -> str:
        """The watcher's notice: who says so, in the source's words, and since when; ``last`` is
        what is said of this network's own record."""
        drift = self.settled_elsewhere(tv)
        if drift is None:
            return ""
        cite = drift.get("citation") or {}
        url = str(cite.get("url"))
        source = next((name for at, name in NOTICE_SOURCES if url.startswith(at)), "Its source")
        word = self.notice_word(drift)
        lead = AXIOMS_MARK if word in AXIOM_STATES else SETTLED_MARK
        return (
            f'<p class="settled-note"><strong>{esc(lead.capitalize())}.</strong> '
            f'<a href="{esc(url)}">{esc(source)}</a> lists it as &ldquo;{esc(word)}&rdquo; '
            f"(seen {esc(str(drift.get('date'))[:10])}).{last}</p>"
        )

    # -- F36-T5 (D-37): the proof beside its paper ---------------------------------------------

    def paper_reading(self, tv: TargetView) -> paper_view.Reading | None:
        """The shown grouping as both pages read it, so the one line and the page cannot differ."""
        assert tv.groupings is not None
        if tv.target_id not in self._readings:
            self._readings[tv.target_id] = paper_view.read(tv.groupings)
        return self._readings[tv.target_id]

    def grouping_section(self, tv: TargetView) -> str:
        """One line on the problem page, linking the paper page; nothing for a target with no
        ``groupings.json``."""
        if tv.groupings is None:
            return ""
        return paper_view.problem_line(self, tv, tv.groupings, self.paper_reading(tv))

    @staticmethod
    def grouping_renders(tv: TargetView) -> list[str]:
        """The files the line and the page are rendered from: the product, the shown grouping."""
        view = tv.groupings
        if view is None:
            return []
        shown = [view.shown_path] if view.shown_path else []
        return [f"targets/{tv.target_id}/{GROUPINGS_FILE}", *shown]

    def paper_texts(self, tv: TargetView) -> list[str]:
        """The held sources whose text is shown."""
        reading = self.paper_reading(tv) if tv.groupings is not None else None
        if reading is None or tv.groupings is None:
            return []
        return [tv.groupings.held[str(t.doc["id"])] for t in reading.texts if t.paper]

    def paper_page(self, tv: TargetView) -> str:
        """``/problems/<id>/paper/``: what the network checked, then the paper, complete, with
        the drafter's labels beside it (``paper_view``)."""
        view = tv.groupings
        assert view is not None
        reading = self.paper_reading(tv)
        texts = self.paper_texts(tv)
        body = paper_view.page_body(self, tv, view, reading)
        return self.page(
            f"{tv.target_id}: the paper and the Lean",
            body,
            renders=[*self.grouping_renders(tv), *texts],
            motto=paper_view.MOTTO,
            **self.math_frame(body),
        )

    def status_head(self, tv: TargetView) -> str:
        """F34-T29 (REMINDERS item 1): the problem's status as a dot and a word, its definition
        on hover, beside the stage mark — no pill."""
        status = self.problem_status(tv)
        tag = self.status_tag(tv)
        body = tag[tag.index('<span class="term-card"') :].removesuffix("</span>")
        # F36-T7: a resolved problem's word is "proved" (T31), never "resolved", so the dot had
        # been the neutral ring beside it
        dot = {"open": "open", "proved": "proved", "disproved": "refuted"}.get(status, "blocked")
        return (
            f'<span class="status-head">{self.dot(dot)}'
            f'<span class="term" tabindex="0">{esc(status)}{body}</span></span>'
            f"{self.imported_mark(tv)}{self.settled_mark(tv)}"
        )

    def review_note(self, tv: TargetView) -> str:
        """F34-T29 (REMINDERS item 1; the mockup's note): one sentence for the statement's check
        and its review in place of the two badges — "The statement is not yet checked. Its
        review waits for the intent signer: 8 questions. Open the review →"."""
        grade = str(tv.index_entry.get("fidelity") or "")
        key = FIDELITY_KEYS.get(grade)
        if key == "unchecked":
            word, meaning, proto = self.words["by_key"][key]
            card = f'{esc(meaning)}<span class="proto"> protocol: {esc(proto)}</span>'
            check = f"<strong>The statement is {self.hover('not yet checked', card)}.</strong>"
        elif key is not None:
            word, meaning, proto = self.words["by_key"][key]
            card = f'{esc(meaning)}<span class="proto"> protocol: {esc(proto)}</span>'
            check = f"<strong>The statement:</strong> {self.hover(esc(word), card)}."
        else:
            check = f"<strong>The statement:</strong> {esc(grade)}." if grade else ""
        review = tv.review or {}
        state = str(review.get("state") or "none") if tv.review is not None else "none"
        line = ""
        if state != "none":
            q = int(review.get("questions_waiting") or 0)
            questions = f"{q} question{'' if q == 1 else 's'}"
            if state == "needs-intent-signer":
                line = f"Its review waits for the intent signer: {questions}."
            elif state == "complete":
                line = "Its review is complete."
            else:
                line = f"Its review is under way: {esc(self.review_state_words(review))}."
            line += f' <a href="{esc(self.review_path(tv.target_id))}">Open the review →</a>'
        if not (check or line):
            return ""
        return f'<div class="review-note" role="note"><span>{check} {line}</span></div>'.replace(
            "<span> ", "<span>"
        )

    @staticmethod
    def pill(kind: str, words: str) -> str:
        return f'<span class="pill pill-{esc(kind)}">{esc(words)}</span>'

    def review_lean(self, rv: ReviewView, rid: str, *, open_: bool = False) -> str:
        """A record's Lean, preformatted and escaped, as written (R10: the signer reads it
        rendered mechanically), folded unless ``open_``; a link to the file beside it."""
        lean = rv.lean.get(rid)
        if lean is None:
            return ""
        state = " open" if open_ else ""
        return (
            f"<details{state}><summary>Lean · "
            f"{self.file_link(lean.path, label=lean.path.rsplit('/', 1)[-1])}"
            f" · sha256 <code>{esc(lean.content_hash[:12])}</code></summary>"
            f'<pre class="lean">{esc(lean.text.rstrip())}</pre></details>'
        )

    def review_author_words(self, c: dict[str, Any]) -> str:
        models = [str(m) for m in c.get("models") or []]
        if c.get("method") == "manual" and not models:
            who = f"<code>{esc(str(c['author']))}</code> — a person's"
        else:
            named = ", ".join(esc(m) for m in models) or "unnamed"
            method = esc(str(c["method"]))
            who = f"<code>{esc(str(c['author']))}</code> — a model's: {named} ({method})"
        read = c.get("read_others")
        if read is True:
            who += "; declares having read another candidate's Lean (a claim, not a fact)"
        elif read is False:
            who += "; declares having read no other candidate's Lean (a claim, not a fact)"
        return who

    @staticmethod
    def review_origin_words(c: dict[str, Any]) -> str:
        origin = str(c.get("origin"))
        src = c.get("source") or {}
        if origin == "ported":
            return f"ported from {esc(str(src.get('kind')))} {esc(str(src.get('ref')))}"
        if origin == "wrapper":
            return f"the review's wrapper of <code>{esc(str(src.get('ref')))}</code> (F26-R5)"
        return "submitted through the service"

    def review_candidates(self, tv: TargetView, rv: ReviewView) -> str:
        tid = tv.target_id
        rows = []
        for c in rv.candidates:
            cid = str(c["id"])
            result, eid = rv.result_of(cid)
            ex = rv.exhibit(eid)
            if result == "surviving":
                verdict = self.pill("ok", "surviving")
            else:
                kind = (
                    f" · {esc(str(ex['kind']))}" if ex is not None and result == "discarded" else ""
                )
                verdict = self.pill("bad" if result == "discarded" else "warn", result) + kind
                if ex is not None:
                    detail = esc(str(ex["detail"]))
                    link = ""
                    if ex.get("lean_file"):
                        rel = f"targets/{tid}/review/exhibits/{ex['lean_file']}"
                        link = f" · {self.file_link(rel, label='the exhibit')}"
                    verdict += (
                        f'<div class="exhibit-detail">exhibit <code>{esc(str(ex["id"]))}</code>: '
                        f"{detail}{link}</div>"
                    )
                    if result == "discarded":
                        verdict += self.review_lean(rv, str(ex["id"]))
            rows.append(
                f'<tr data-candidate="{esc(cid)}" data-result="{esc(result)}">'
                f"<td><code>{esc(cid)}</code> · {esc(str(c['date']))}"
                f"{self.review_lean(rv, cid, open_=result == 'surviving')}</td>"
                f"<td>{self.review_author_words(c)}</td>"
                f"<td>{self.review_origin_words(c)}</td>"
                f"<td>{verdict}</td></tr>"
            )
        if not rows:
            return "<p>No candidate has been submitted yet.</p>"
        return (
            '<div class="table-wrap"><table class="review-candidates"><thead><tr>'
            "<th>Candidate and its Lean</th><th>Author</th><th>Origin</th>"
            "<th>Stage-3 result</th></tr></thead><tbody>" + "".join(rows) + "</tbody></table></div>"
        )

    def review_direction(self, rv: ReviewView, d: dict[str, Any], words: str) -> str:
        state = str(d.get("state"))
        out = f'<span class="pair-direction {esc(state)}">{esc(words)}: {esc(state)}</span>'
        ex = rv.exhibit(d.get("exhibit"))
        if ex is not None:
            out += f" (exhibit <code>{esc(str(ex['id']))}</code>: {esc(str(ex['detail']))})"
        att = d.get("attempt")
        if isinstance(att, dict) and state == "open":
            out += (
                f" — last tried by <code>{esc(str(att['who']))}</code> with "
                f"{esc(str(att['tool']))}, {esc(str(att['budget_s']))} s; claimable work"
            )
        return out

    def review_pairs(self, rv: ReviewView) -> str:
        clusters = rv.clusters()
        n = len(clusters)
        parts = [f"<p>{n} cluster{'' if n == 1 else 's'} among the surviving candidates"]
        if clusters:
            parts.append(
                ": "
                + "; ".join(
                    "{" + ", ".join(f"<code>{esc(c)}</code>" for c in cl) + "}" for cl in clusters
                )
            )
        parts.append(".</p>")
        if not rv.pairs:
            parts.append("<p>No pair has been compared yet.</p>")
            return "".join(parts)
        items = []
        for pr in rv.pairs:
            a, b = str(pr["a"]), str(pr["b"])
            both = all(pr[d]["state"] == "proved" for d in ("forward", "backward"))
            head = f"<code>{esc(a)}</code> and <code>{esc(b)}</code>"
            head += " — proved both ways: one cluster" if both else ""
            items.append(
                f"<li>{head}<ul>"
                f"<li>{self.review_direction(rv, pr['forward'], f'{a} implies {b}')}</li>"
                f"<li>{self.review_direction(rv, pr['backward'], f'{b} implies {a}')}</li>"
                "</ul></li>"
            )
        parts.append('<ul class="review-pairs">' + "".join(items) + "</ul>")
        return "".join(parts)

    @staticmethod
    def intent_signer_words(tv: TargetView, rv: ReviewView) -> str:
        """Who answers and signs as the intent signer: the proposer who opened the review, else
        the target's steward; with none, "needs an intent signer" (F26-Q5)."""
        opened = rv.opening.get("opened_by") or {}
        if opened.get("role") == "proposer":
            return f"the proposer, <code>{esc(str(opened.get('identity')))}</code>"
        stewards = [str(s["login"]) for s in tv.stewards]
        if stewards:
            return "the steward, " + ", ".join(f"<code>{esc(x)}</code>" for x in stewards)
        return (
            "nobody yet: this problem has no steward, so the review needs an intent signer (D-32)"
        )

    def review_questions(self, tv: TargetView, rv: ReviewView) -> str:
        if not rv.questions:
            return "<p>No question has been raised.</p>"
        items = []
        kinds = [self.question_kind(rv, q) for q in rv.questions]
        for q in rv.questions:
            qid = str(q["id"])
            raised = q.get("raised_by") or {}
            head = (
                f'<p class="question-text"><code>{esc(qid)}</code> {esc_code(q["question"])}</p>'
                f'<p class="cue">raised by a {esc(str(raised.get("kind")))} '
                f"(<code>{esc(str(raised.get('ref')))}</code>), {esc(str(q['date']))}</p>"
            )
            if raised.get("kind") == "mutant":
                head += self.review_mutant_variant(rv, str(raised.get("ref")))
            a = rv.answer_to(qid)
            if a is None:
                body = (
                    f'<p class="waiting">Waiting for the intent signer: '
                    f"{self.intent_signer_words(tv, rv)}.</p>"
                )
            else:
                cites = a.get("cites")
                source = (
                    f"cites {esc(str(cites))}"
                    if cites
                    else '<span class="flag-inline">no source cited</span>'
                )
                became = rv.test_from(str(a["id"]))
                test = (
                    f" Became intent test <code>{esc(str(became['id']))}</code>."
                    if became is not None
                    else " No intent test has been built from it yet."
                )
                body = (
                    f'<div class="answer"><p>Answered by <code>{esc(str(a["login"]))}</code> on '
                    f"{esc(str(a['date']))} ({source}; signed via {esc(str(a['via']))}):</p>"
                    f'<blockquote class="answer-text">{esc(str(a["answer"]))}</blockquote>'
                    f"<p>{test}</p></div>"
                )
            items.append(f'<li class="question" data-question="{esc(qid)}">{head}{body}</li>')
        # F34-T19 (handoff §3.5): questions of one kind in a row are one group, headed by its range
        out = []
        for first, last, kind in question_groups(kinds):
            words = question_group_head(first, last, kind)
            listed = (
                f'<ol class="review-questions" start="{first}">'
                + "".join(items[first - 1 : last])
                + "</ol>"
            )
            # F34-T21 (the mockup): a run of one kind folds behind its heading
            out.append(
                f'<details class="question-run"><summary class="question-group">{esc(words)}'
                f"</summary>{listed}</details>"
                if words
                else listed
            )
        return "".join(out)

    def question_kind(self, rv: ReviewView, q: dict[str, Any]) -> str:
        """A question's kind for grouping: a mutant's class of change (``constant``,
        ``connective``, ...), read from its exhibit's label, else who raised it."""
        raised = q.get("raised_by") or {}
        if raised.get("kind") == "mutant":
            ex = rv.exhibit(str(raised.get("ref")))
            parsed = review_mutants.label_of(str(ex.get("detail") or "")) if ex else None
            if parsed is not None:
                return str(parsed[1])
        return str(raised.get("kind") or "other")

    def review_mutant_variant(self, rv: ReviewView, ref: str) -> str:
        """F26-T22 (Q24): the change a mutant question is about, with the statement and the
        variant, rebuilt from the candidate's Lean by the gate's own ``mutants`` from the label
        the exhibit's detail carries; nothing when the exhibit, its label or the Lean is
        missing, so the question still reads as it was written."""
        ex = rv.exhibit(ref)
        parsed = review_mutants.label_of(str(ex.get("detail") or "")) if ex else None
        lean = rv.lean.get(str(ex["candidate"])) if ex else None
        if ex is None or parsed is None or lean is None:
            return ""
        label, cls = parsed
        concepts = [str(c) for c in rv.opening.get("concepts") or []]
        changed = review_mutants.variant(lean.text, concepts, label)
        if changed is None:
            return ""
        statement = review_mutants.claim_line(lean.text, concepts)
        change = re.sub(r" at \d+$", "", label)
        return (
            '<div class="mutant-variant">'
            f'<p class="cue">The change: {esc_code(change)} (a {esc(cls)} change) to the claim of '
            f"<code>{esc(str(ex['candidate']))}</code>.</p>"
            f'<p class="kicker">The statement</p><pre class="lean">{esc(statement)}</pre>'
            f'<p class="kicker">The variant</p><pre class="lean">{esc(changed)}</pre>'
            "</div>"
        )

    def review_answer_ctl(self, tv: TargetView, rv: ReviewView) -> str:
        """F26-R16: the answer form's placeholder, filled by session.js only once a session is
        signed in (F23's pattern); nothing in the static page posts. No service, no control."""
        if not self.api_url:
            return ""
        waiting = [
            {"id": str(q["id"]), "question": str(q["question"])}
            for q in rv.questions
            if rv.answer_to(str(q["id"])) is None
        ]
        data = esc(json.dumps(waiting, ensure_ascii=False))
        return (
            f'<div class="review-answer-ctl" data-review-answer data-target="{esc(tv.target_id)}" '
            f'data-questions="{data}" hidden></div>'
        )

    def review_tests(self, rv: ReviewView) -> str:
        caught, tried = rv.mutants_caught()
        parts = [
            f'<p class="mutants">{caught} of {tried} mutants caught by the tests'
            + (
                "; a mutant every test passed became a question (section 3)."
                if caught < tried
                else "."
            )
            + "</p>"
        ]
        if not rv.tests:
            parts.append("<p>No intent test has been written.</p>")
            return "".join(parts)
        rows = []
        for t in rv.tests:
            exp = t["expected"]
            rows.append(
                f"<tr><td><code>{esc(str(t['id']))}</code>{self.review_lean(rv, str(t['id']))}</td>"
                f"<td>{esc(str(t['case']))}</td><td>{esc(str(t['probe']))}"
                + (f" of {esc(str(t['concept']))}" if t.get("concept") else "")
                + f"</td><td>{esc(str(exp['value']))} — from {esc(str(exp['source']))} "
                f"(<code>{esc(str(exp['ref']))}</code>)</td></tr>"
            )
        parts.append(
            '<div class="table-wrap"><table class="review-tests"><thead><tr><th>Test</th>'
            "<th>Case</th><th>Probe</th><th>Expected, and its source</th></tr></thead><tbody>"
            + "".join(rows)
            + "</tbody></table></div>"
        )
        head = "".join(f"<th><code>{esc(str(c['id']))}</code></th>" for c in rv.candidates)
        body = []
        for t in rv.tests:
            cells = []
            for c in rv.candidates:
                ex = rv.cell(str(c["id"]), str(t["id"]))
                if ex is None:
                    cells.append('<td class="cell not-run">—</td>')
                else:
                    r = str(ex["result"])
                    cells.append(
                        f'<td class="cell {esc(r)}" title="{esc(str(ex["detail"]))}">{esc(r)}</td>'
                    )
            body.append(f"<tr><th><code>{esc(str(t['id']))}</code></th>{''.join(cells)}</tr>")
        parts.append(
            '<div class="table-wrap"><table class="review-matrix"><thead><tr>'
            "<th>test ↓ · candidate →</th>"
            + head
            + "</tr></thead><tbody>"
            + "".join(body)
            + "</tbody></table></div>"
        )
        return "".join(parts)

    def review_screens(self, rv: ReviewView) -> str:
        screens = [e for e in rv.exhibits if e["kind"] in ("compile", "screen")]
        if screens:
            rows = "".join(
                f"<tr><td><code>{esc(str(e['candidate']))}</code></td><td>{esc(str(e['kind']))}</td>"
                f'<td class="result-{esc(str(e["result"]))}">{esc(str(e["result"]))}</td>'
                f"<td>{esc(str(e['detail']))}{self.review_lean(rv, str(e['id']))}</td></tr>"
                for e in screens
            )
            table = (
                '<div class="table-wrap"><table class="review-screens"><thead><tr>'
                "<th>Candidate</th><th>Check</th><th>Result</th><th>Detail</th></tr></thead><tbody>"
                + rows
                + "</tbody></table></div>"
            )
        else:
            table = "<p>No screen has run yet.</p>"
        brief = (
            '<aside class="judgement brief"><span class="kicker">Brief · '
            "a model's judgement</span>"
            "<p>A brief is a model's reading of a candidate beside the words. It is a judgement, "
            "never evidence for a grade (D-9 v3.12), and the review's records carry none: the "
            "signer reads the Lean above, rendered as written, and the questions in section 3.</p>"
            "</aside>"
        )
        return table + brief

    def review_signatures(self, tv: TargetView, rv: ReviewView) -> str:
        slots = []
        for role, title, may in (
            ("intent", "Intent signer", self.intent_signer_words(tv, rv)),
            (
                "independent",
                "Independent signer",
                "anyone who reads Lean, wrote no candidate in the surviving cluster and is not the "
                "intent signer",
            ),
        ):
            sig = rv.accepted(role)
            if sig is not None:
                body = (
                    f"<strong>{esc(title)}: <code>{esc(str(sig['login']))}</code></strong> — "
                    f"accepted cluster <code>{esc(str(sig['cluster']))}</code> on "
                    f"{esc(str(sig['date']))}, signed via {esc(str(sig['via']))}."
                )
                cls = "filled"
            else:
                body = f"<strong>{esc(title)}: empty</strong> — may sign: {may}."
                cls = "empty"
            others = [s for s in rv.signatures if s["role"] == role and s["decision"] != "accept"]
            if others:
                body += " Earlier: " + "; ".join(
                    f"{esc(str(s['decision']))} by <code>{esc(str(s['login']))}</code> on "
                    f"{esc(str(s['date']))}"
                    + (
                        f" (question <code>{esc(str(s['question']))}</code>)"
                        if s.get("question")
                        else ""
                    )
                    for s in others
                )
            slots.append(f'<div class="signature-slot {cls}"><p>{body}</p></div>')
        return '<div class="signature-slots">' + "".join(slots) + "</div>"

    def review_sign_ctl(self, tv: TargetView, rv: ReviewView) -> str:
        """F26-T23 (R9, R14; Q24): the sign form's placeholder, filled by session.js once a
        session is signed in, as the answer form's is; nothing in the static page posts. It
        carries the clusters (each named by its first member, the candidate a signature names),
        the logins that hold the intent role (so the script can choose the role; the service
        decides), every question a send-back may name, and how many still wait."""
        if not self.api_url or not rv.candidates:
            return ""
        opened = rv.opening.get("opened_by") or {}
        intent = (
            [str(opened.get("identity"))]
            if opened.get("role") == "proposer"
            else [str(s["login"]) for s in tv.stewards]
        )
        waiting = sum(1 for q in rv.questions if rv.answer_to(str(q["id"])) is None)

        def attr(value: object) -> str:
            return esc(json.dumps(value, ensure_ascii=False))

        return (
            f'<div class="review-sign-ctl" data-review-sign data-target="{esc(tv.target_id)}" '
            f'data-clusters="{attr(rv.clusters())}" data-intent="{attr(intent)}" '
            f'data-questions="{attr([str(q["id"]) for q in rv.questions])}" '
            f'data-waiting="{attr(waiting)}" hidden></div>'
        )

    def review_progress(self, tv: TargetView, rv: ReviewView) -> str:
        """F34-T21 (the mockup's strip): the review's six stages in order, each done, now (the
        first not done) or later, with its count, from the records alone."""
        asked = len(rv.questions)
        answered = sum(1 for q in rv.questions if rv.answer_to(str(q["id"])) is not None)
        screens = [e for e in rv.exhibits if e.get("kind") in ("compile", "screen")]
        clusters = len(rv.clusters())
        stages = [
            ("Candidates", f"{len(rv.surviving)} surviving", bool(rv.surviving)),
            (
                "Pairs",
                f"{clusters} cluster{'' if clusters == 1 else 's'}",
                bool(rv.candidates) and not tv.open_pairs,
            ),
            ("Answers", f"{answered} of {asked}", asked > 0 and answered == asked),
            ("Intent tests", f"{len(rv.tests)} run" if rv.tests else "none yet", bool(rv.tests)),
            ("Screens", "passed" if screens else "none yet", bool(screens)),
            ("Signatures", f"{len(rv.signatures)} of 2", len(rv.signatures) >= 2),
        ]
        now = next((i for i, (_n, _w, done) in enumerate(stages) if not done), None)
        items = []
        for i, (name, words, done) in enumerate(stages):
            state = "done" if done else ("now" if i == now else "later")
            items.append(
                f'<li class="rp-{state}"><span class="rp-n">{i + 1} · {state}</span>'
                f"<strong>{esc(name)}</strong><span>{esc(words)}</span></li>"
            )
        return f'<ol class="review-progress">{"".join(items)}</ol>'

    def review_card(self, tv: TargetView) -> str:
        """F34-T21 (§3 in the mockup): the review as a card on the problem page — the question it
        asks, the way in and its six stages; ``""`` for a problem with no review."""
        rv = tv.review_records
        if rv is None:
            return ""
        href = esc(self.target_path(tv.target_id) + "review/")
        return (
            '<div class="review-card"><p class="rc-head"><strong>Does the Lean say the '
            f'conjecture?</strong> <a href="{href}">Open the review →</a></p>'
            f"{self.review_progress(tv, rv)}</div>"
        )

    def review_page(self, tv: TargetView) -> str:
        """F26-R16: one page per target with a review, from the record only."""
        rv = tv.review_records
        assert rv is not None
        tid = tv.target_id
        head = rv.opening
        opened_by = head.get("opened_by") or {}
        opened = (
            f"Opened {esc(str(head.get('date')))} by "
            f"<code>{esc(str(opened_by.get('identity')))}</code> "
            f"({esc(str(opened_by.get('role')))})"
        )
        if head.get("tracking"):
            opened += f", tracked at <code>{esc(str(head['tracking']))}</code>"
        state = self.review_state_words(tv.review) if tv.review is not None else ""
        state_words = f"; state: {esc(state)}" if state else ""
        caught, tried = rv.mutants_caught()
        waiting = sum(1 for q in rv.questions if rv.answer_to(str(q["id"])) is None)
        stats = "".join(
            f'<div class="stat"><b>{esc(str(n))}</b><span>{esc(label)}</span></div>'
            for n, label in (
                (len(rv.candidates), "candidate" if len(rv.candidates) == 1 else "candidates"),
                (len(rv.surviving), "surviving"),
                (len(rv.clusters()), "cluster" if len(rv.clusters()) == 1 else "clusters"),
                (waiting, "question waiting" if waiting == 1 else "questions waiting"),
                (
                    len(tv.open_pairs),
                    "open pair direction" + ("" if len(tv.open_pairs) == 1 else "s"),
                ),
                (f"{caught} / {tried}", "mutants caught"),
            )
        )
        cases = head.get("cases") or []
        cases_html = (
            '<div class="review-cases"><span class="kicker">The proposer\'s cases</span><ul>'
            + "".join(
                f"<li><em>{esc(str(c.get('kind')))}</em>: {esc(str(c.get('text')))}</li>"
                for c in cases
            )
            + "</ul></div>"
            if cases
            else ""
        )
        concepts = [str(c) for c in head.get("concepts") or []]
        if concepts:
            cases_html += (
                '<p class="cue">Concepts every candidate must name as its own predicate (F26-R5): '
                + ", ".join(f"<code>{esc(c)}</code>" for c in concepts)
                + ".</p>"
            )
        title = str((tv.record or {}).get("title") or "")
        named = title.split(":", 1)[0].strip() if title else tid  # F34-T19: the problem's name
        body = _template("review.html").substitute(
            named=math(named),
            progress=self.review_progress(tv, rv),  # F34-T21
            # F34-T28: "Your turn", filled by session.js for the signed-in intent signer alone
            your_turn=(
                f'<div class="your-turn" role="note" data-your-turn="{esc(tv.target_id)}" '
                "hidden></div>"
                if self.api_url
                else ""
            ),
            target_id=esc(tid),
            target_href=esc(self.target_path(tid)),
            words=math(str(head.get("words") or "")),  # F34-T19: the TeX renders
            opened=opened,
            state_words=state_words,
            stats=stats,
            cases=cases_html,
            candidates=self.review_candidates(tv, rv),
            pairs=self.review_pairs(rv),
            questions=self.review_questions(tv, rv),
            answer_ctl=self.review_answer_ctl(tv, rv),
            tests=self.review_tests(rv),
            screens=self.review_screens(rv),
            signatures=self.review_signatures(tv, rv),
            sign_ctl=self.review_sign_ctl(tv, rv),
        )
        renders = [f"targets/{tid}/review/review.yaml", f"targets/{tid}/graph.json"]
        frame = self.math_frame(body)
        return self.page(
            f"{tid} · review",
            body,
            renders=renders,
            path=PROBLEMS_PATH,
            head=frame.get("head", ""),
            script=frame.get("script", ""),
        )

    def proved_in_words(self, tv: TargetView) -> str:
        """F22-T18 (M): for a proved problem, the opening section of the explainer of its first
        proof — the overview, or the first section when none names no step — under its provenance
        and D-36's label, with a link to the rest; and the record's cited sources, when it has
        any. Nothing for a problem with no proof."""
        proofs = target_proofs(tv)
        if not proofs:
            return ""
        entry = proofs[0]
        nid = str(entry["node_id"])
        picked: tuple[Any, VersionView] | None = None
        for subject in tv.explainer_subjects(nid):
            if subject.kind != "proof" or subject.lean_hash not in (None, entry["artifact_hash"]):
                continue
            for chain in subject.chains:
                picked = picked or self.opening_section(chain)
        href = esc(self.node_path(tv.target_id, nid))
        parts = [
            '<section class="proved-in-words"><h2>How it was proved (in words, unverified)</h2>'
        ]
        if picked is None:
            parts.append(
                '<p class="cue">No explainer of this proof yet: its Lean and outline are on '
                f'<a href="{href}">its page</a>, and the proof written as a journal would print '
                "it is the next thing a writer could add "
                f'(D-3; <a href="{GLOSS_GUIDE_HREF}">how</a>).</p>'
            )
        else:
            sec, v = picked
            when = f", {esc(v.date)}" if v.date else ""
            detail = (
                f"{EXPLAINER_LABEL}; the opening of the explainer of proof 1, "
                f"{self.who_wrote(v)}{when}."
            )
            heading = (
                f"<h3>{prose.inline_math(sec.heading)}</h3>"
                if sec is not None and sec.heading
                else ""
            )
            text = prose.render(sec.text if sec is not None else v.body, math=True)
            parts.append(
                '<div class="prose-block unverified" data-block="explainer">'
                f"{self.provenance('unverified', detail)}{heading}"
                f'<div class="prose">{text}</div>'
                f'<p class="gloss-foot"><a href="{href}#explainer">Read the whole explainer, each '
                "section beside the steps it explains →</a> · "
                f'<a href="{READING_HREF}">How to read a proof page →</a></p></div>'
            )
        sources = (tv.record or {}).get("sources") or []
        if sources:
            items = "".join(
                f"<li>{esc(str(src.get('attribution') or ''))} &mdash; "
                f'<a href="{esc(str(src["url"]))}">{esc(str(src["url"]))}</a></li>'
                for src in sources
            )
            parts.append(
                f'<p>The result in its sources (D-10):</p><ul class="sources">{items}</ul>'
            )
        parts.append("</section>")
        return "".join(parts)

    @staticmethod
    def opening_section(chain: ChainView) -> tuple[Any, VersionView] | None:
        """F22-T18 (M): a chain's opening words as shown — its first section naming no step, else
        its first section — and the version they come from; None for a withdrawn chain."""
        found: list[tuple[Any, VersionView]] = []
        if chain.sectioned and chain.shown:
            for placed in chain.shown:
                shown = chain.version(placed.version)
                part = shown.part(placed.key) if shown is not None else None
                if shown is not None and part is not None:
                    found.append((part, shown))
        elif chain.current_version is not None:
            v = chain.current_version
            found = [(sec, v) for sec in v.sections] or [(None, v)]
        if not found:
            return None
        return next(((sec, v) for sec, v in found if sec is not None and not sec.steps), found[0])

    def definitions_section(self, tv: TargetView) -> str:
        """F34-T11 (R19): each definition module of the problem linked, never printed, with its
        words beside it (F20-R13's gloss), folded. The bulk load gave many problems every module
        of their source, printed in full: 19,500px of Lean on abc, none of it abc's."""
        if not tv.definitions:
            return ""
        prefix = f"targets/{tv.target_id}/defs/"
        items = []
        for f in tv.definitions:
            module = f.path.removeprefix(prefix)
            items.append(
                f"<li>{self.file_link(f.path, label=module)}"
                f"{self.gloss_slot(tv, 'definition', f'defs/{module}', module=module)}</li>"
            )
        return (
            f'<details class="defs"><summary>Shared definitions ({len(items)})</summary>'
            '<p class="cue">Modules the problem\'s statements import, each a file in the graph; '
            f'they change only by a curator\'s revision.</p><ul class="defs-list">{"".join(items)}'
            "</ul></details>"
        )

    def not_on_route(
        self,
        tv: TargetView,
        on_route: frozenset[str],
        mini: Callable[[Sequence[str]], str] | None = None,
        routes_of: Mapping[str, Sequence[str]] | None = None,
        drawn_by: Mapping[str, Sequence[tuple[str, str]]] | None = None,
    ) -> str:
        """F34-T18 (R18; handoff §3.4.4): every statement no route uses, so the page places each
        statement of the problem exactly once — drawn on a route, or listed here. Proposed
        statements grouped by the statement they were proposed for, then those proposed for
        none, related results, special cases no split uses, superseded statements with what
        replaced them, and anything else no route reaches. ``""`` when every statement is on a
        route."""
        groups: dict[str, list[str]] = {}
        order = ("proposed", "unattached", "related", "special", "pieces", "superseded", "other")
        heads = {
            "unattached": "Proposed for no statement",
            "related": "Related results",
            "special": "Special cases no split uses",
            # F34-T49 (ROUND-2 D7): what only the proof of a proved statement rests on
            "pieces": "Inside a proof already complete",
            "superseded": "Superseded",
            "other": "On no route",
        }
        by_target: dict[str, list[str]] = {}
        members: dict[str, list[str]] = {}  # F34-T26: each group's statements, for its tree
        where = self.off_route_places(tv, on_route)
        used_by = self.also_used(tv, on_route, drawn_by or {})  # F34-T49
        for nid in where:
            key, item = where[nid], self.off_route_item(tv, tv.nodes[nid], used_by.get(nid, ""))
            if key.startswith("for:"):
                by_target.setdefault(key.removeprefix("for:"), []).append(item)
                members.setdefault(key.removeprefix("for:"), []).append(nid)
            else:
                groups.setdefault(key, []).append(item)
        if not groups and not by_target:
            # F34-T49 (ROUND-2 D7): the section always stands, so the numbering never skips
            return (
                '<section class="off-route">'
                '<h2 id="not-on-route"><span class="sec">§2</span> Not on a route</h2>'
                '<p class="cue">Every statement is on a route.</p></section>'
            )
        parts = [
            '<section class="off-route">'
            '<h2 id="not-on-route"><span class="sec">§2</span> Not on a route</h2>'
            '<p class="cue">Statements no way of settling the problem uses yet: proposed ones, '
            "related results, special cases, the pieces of proofs already complete, and "
            "statements a revision replaced.</p>"
        ]
        for key in order:
            if key == "proposed":
                for target in sorted(by_target):
                    # F34-T44 (REMINDERS item 18): the statement by its words, and its routes
                    named = (
                        f'<a href="{esc(self.node_path(tv.target_id, target))}">'
                        f"{record_words(self.node_label(tv.nodes[target]) or target)}</a>"
                        if target in tv.nodes
                        else esc(target)
                    )
                    # F34-T26 (Q26 closed): the group drawn as a small tree, then listed
                    drawn = mini(members[target]) if mini is not None else ""
                    # F34-T43 (REMINDERS item 17): a group drawn as a tree prints no list; the
                    # tree is the list. With no tree (no drawing to hand), the list stays.
                    listed = "" if drawn else f"<ul>{''.join(by_target[target])}</ul>"
                    if drawn:  # the tree is the list: its used statements say so under it
                        listed = "".join(
                            '<p class="also-used">'
                            f"{record_words(self.node_label(tv.nodes[m]) or m)} is "
                            f"{used_by[m]}.</p>"
                            for m in members[target]
                            if m in used_by
                        )
                    parts.append(
                        f'<div class="off-group" id="{esc(proposed_anchor(target))}">'
                        f"<h3>{group_heading(named, (routes_of or {}).get(target, []))}</h3>"
                        f"{drawn}{listed}</div><!-- /off-group -->"
                    )
            elif groups.get(key):
                parts.append(f"<h3>{heads[key]}</h3>\n<ul>{''.join(groups[key])}</ul>")
        parts.append("</section>")
        return "".join(parts)

    def off_route_places(self, tv: TargetView, on_route: frozenset[str]) -> dict[str, str]:
        """Each statement no route uses, and the key of its group in "Not on a route"."""
        off = one_view.off_route(tv.nodes, on_route)  # F36-T10: and the figure's link's count
        where = {nid: self.off_route_group(tv.nodes[nid]) for nid in off}
        # A statement no route reaches that an off-route statement rests on (a proposed
        # statement's holes, say) joins that statement's group: the handoff's small trees.
        changed = True
        while changed:
            changed = False
            for nid in off:
                if where[nid] != "other":
                    continue
                for m in off:
                    if where[m] != "other" and nid in tv.nodes[m].deps:
                        where[nid] = where[m]
                        changed = True
                        break
        # F34-T49 (ROUND-2 D7): what is left that only a finished proof rests on
        pieces = beneath_proved(
            (n for n in off if where[n] == "other"),
            {n: list(nv.deps) for n, nv in tv.nodes.items()},
            (n for n, nv in tv.nodes.items() if nv.status == "proved"),
        )
        for nid in pieces:
            where[nid] = "pieces"
        return where

    def also_used(
        self,
        tv: TargetView,
        on_route: frozenset[str],
        drawn_by: Mapping[str, Sequence[tuple[str, str]]],
    ) -> dict[str, str]:
        """F34-T49 (ROUND-2 D7; the rest of REMINDERS item 18): for each statement no route draws
        that a route's statement uses (graph.json's ``uses``), the words saying so — "also used
        by Route 1", each route a link that draws it. Three routes are named, the rest counted.
        Beside the statement's own line they stand as they are; under a group's small tree the
        statement's name leads them."""
        out: dict[str, str] = {}
        for nid in tv.nodes:
            if nid in on_route:
                continue
            held: dict[str, str] = {}
            for user in tv.nodes.values():
                if user.node_id in on_route and nid in (user.graph_entry.get("uses") or []):
                    for name, view in drawn_by.get(user.node_id, []):
                        held.setdefault(name, view)
            if not held:
                continue
            names = sorted(held, key=lambda n: int(n.split()[-1]))
            links = [
                f'<a href="#view={esc(quote(held[n], safe="/@:~"))}" class="route-ref">{esc(n)}</a>'
                for n in names[:ALSO_USED_MAX]
            ]
            more = len(names) - ALSO_USED_MAX
            tail = f" and {more} more" if more > 0 else ""
            out[nid] = f"also used by {', '.join(links)}{tail}"
        return out

    def speculative_chips(
        self, tv: TargetView, on_route: frozenset[str]
    ) -> dict[str, tuple[int, str]]:
        """F34-T27 (handoff §3.4.2): each statement with statements proposed for it, how many
        its §2 group holds and that group's anchor."""
        counts = Counter(
            k.removeprefix("for:")
            for k in self.off_route_places(tv, on_route).values()
            if k.startswith("for:")
        )
        return {t: (n, proposed_anchor(t)) for t, n in counts.items()}

    def uses_chips(self, tv: TargetView) -> dict[str, list[tuple[str, str]]]:
        """F34-T42: each statement's used statements (graph.json's ``uses``), by id and label."""
        out: dict[str, list[tuple[str, str]]] = {}
        for nid, nv in tv.nodes.items():
            used = [str(u) for u in nv.graph_entry.get("uses") or [] if str(u) in tv.nodes]
            if used:
                out[nid] = [(u, plain_label(self.node_label(tv.nodes[u]) or u)) for u in used]
        return out

    @staticmethod
    def off_route_group(nv: NodeView) -> str:
        """Which group of "Not on a route" a statement belongs to by its own record:
        ``for:<id>`` for one proposed for a statement, else a group's key."""
        e = nv.graph_entry
        if nv.status == "superseded":
            return "superseded"
        if e.get("relation") == "related":
            return "related"
        if e.get("relation") == "partial":
            return "special"
        if e.get("proposed_for"):
            return f"for:{e['proposed_for']}"
        if e.get("origin") == "authored" or nv.status == "speculative":
            return "unattached"
        return "other"

    def off_route_item(self, tv: TargetView, nv: NodeView, used: str = "") -> str:
        """One statement in "Not on a route": its label linked (its id only when it has no name
        of its own: ROUND-2, no raw id outside the sidenotes and the Record), its status, for a
        superseded one what replaced it, and (F34-T49) the routes that also use it."""
        label = self.node_label(nv)
        href = esc(self.node_path(tv.target_id, nv.node_id))
        name = (
            f'<a href="{href}">{record_words(label)}</a>'
            if label
            else f'<a href="{href}" class="mono">{esc(nv.node_id)}</a>'
        )
        words = status_words(nv.status, nv.graph_entry.get("cause"))
        after = ""
        if nv.status == "superseded" and nv.superseded_by:
            by = tv.nodes.get(nv.superseded_by)
            by_label = self.node_label(by) if by is not None else None
            # by its name when it has one (ROUND-2: no raw id outside the sidenotes and Record)
            after = " · replaced by " + (
                f'<a href="{esc(self.node_path(tv.target_id, nv.superseded_by))}">'
                f"{record_words(by_label)}</a>"
                if by_label
                else self.node_link(tv.target_id, nv.superseded_by)
            )
        also = f' <span class="also-used">{used}</span>' if used else ""
        return (
            f'<li data-node="{esc(nv.node_id)}">{name} '
            f'<span class="status-word">{esc(words)}</span>{after}{also}</li>'
        )

    def problem_kicker(self, tv: TargetView) -> str:
        """F34-T11, T29 (the mockup): the small caps above the headline — the problem's name
        from its title (else the collection it came from, if any), then its area."""
        title = str((tv.record or {}).get("title") or "")
        named = problem_name(title)
        # a title's head is record text: its emphasis is set, never printed raw (F34-T2)
        name = record_words(named) if named else esc(collection_label(tv.record))
        area = topic_words(topic_of(tv.record))
        area = esc(area[:1].lower() + area[1:])
        return " · ".join(p for p in (name, area) if p)

    def head_sentence(self, tv: TargetView) -> str:
        """F34-T11 (handoff §3.4.1): one sentence under the headline — who stewards the problem,
        or what it lacks, and how many of its statements are open."""
        open_ = self.open_count(tv)
        count = f"{open_} statement{'' if open_ == 1 else 's'} open"
        guide = ""
        if open_ and tv.index_entry.get("claimable") and not self.is_tutorial(tv):
            # F34-T29 (REMINDERS item 3): "open for work" is said here, not on a line of its own,
            # with the way in it used to carry
            are = "is" if open_ == 1 else "are"
            count = f"Open for work: {open_} statement{'' if open_ == 1 else 's'} {are} open"
            guide = f' <a href="{GUIDE_HREF}">How to contribute →</a>'
        if tv.stewards:
            names = ", ".join(self.steward_named(tv, s) for s in tv.stewards)
            return f"Stewarded by {names}. {count}.{guide}"
        if tv.calibration:
            return f"A calibration target: it takes no steward. {count}.{guide}"
        if self.takes_steward(tv):
            href = esc(self.steward_path(tv.target_id))
            return f'No steward yet (<a href="{href}">steward it</a>). {count}.{guide}'
        return f"{count[0].upper()}{count[1:]}.{guide}"

    def needs_card(self, tv: TargetView) -> str:
        """F34-T11 (R19; handoff §3.4.5): what a problem with no work on the record needs, each
        with its way in; nothing for a problem with work."""
        if self.has_work(tv):
            return ""
        tid = tv.target_id
        review = (
            f'<a href="{esc(self.target_path(tid))}review/">Its review →</a>'
            if tv.review_records is not None
            else '<a href="/docs/review/">How a statement is reviewed →</a>'
        )
        return (
            '<div class="needs-card"><h3>What this problem needs</h3><ol>'
            "<li><strong>A steward.</strong> A mathematician who will understand what comes of it "
            f'and write it up. <a href="{esc(self.steward_path(tid))}">Steward this problem →</a>'
            "</li><li><strong>A check that the Lean says the conjecture.</strong> Read the "
            f"statement below against the problem's words. {review}</li>"
            "<li><strong>A first attempt.</strong> Prove a statement, or write up where an "
            'attempt stopped: both count. <a href="/docs/quick-start/">Start here →</a></li>'
            "</ol></div>"
        )

    @staticmethod
    def is_tutorial(tv: TargetView) -> bool:
        """The graph's tutorial target (D-27): its root is the tutorial statement."""
        root = tv.nodes.get(str(tv.index_entry.get("root") or ""))
        return bool(root is not None and root.tutorial)

    def steward_card(self, tv: TargetView) -> str:
        """The problem page's steward card: the names, or why there is none and how to be it."""
        stewards = tv.stewards
        if self.is_tutorial(tv):
            # F04-T23: the tutorial read "proved but not explained … Become its steward" (agent
            # A, 2026-09-19). It is off the ledger and nobody writes it up (D-27).
            names, words, button = (
                "None needed",
                "The tutorial: a statement kept for checking a setup end to end and for earning "
                "a write token. It is off the ledger and has no steward (D-27).",
                "",
            )
        elif stewards:
            # F34-T45 (REMINDERS item 20): the stewards are named once, in the list beside this
            # card with how they were admitted and the day they committed; the card says what a
            # steward commits to and how to join
            names = ""
            words = (
                "Committed to understand and write up whatever the network produces here, and "
                "to sign the explainer of the proof that closes it."
            )
            button = self.co_steward_cue(tv)
        elif tv.calibration:
            names, words, button = (
                "None needed",
                "A calibration target: a known result taken in to exercise the pipeline. It "
                "counts toward no open-problem claim and has no steward.",
                "",
            )
        elif str(tv.index_entry["status"]) == "resolved":
            names, words = (
                "None yet",
                f"This problem is {self.resolution(tv)} but not explained. It waits for a "
                "mathematician to commit to writing it up and to sign the explainer.",
            )
            button = self.become_button(tv)
        elif tv.record is None or tv.record.get("track") != "open":
            names, words, button = "None", "Not an open problem, so it has no steward.", ""
        else:
            names, words = (
                "None yet",
                "A steward is a mathematician who commits to understand and write up whatever "
                "the network produces on this problem, with no deadline. Their name goes here, "
                "and the write-up is theirs.",
            )
            button = self.become_button(tv)
        return (
            '<aside class="card steward-card"><span class="kicker">Steward</span>'
            + (f'<span class="names">{names}</span>' if names else "")
            + f"<p>{words}</p>{button}</aside>"
        )

    def revision_note(self, tid: str, nv: NodeView, *, in_page: bool) -> str:
        """F04-T18 (Q20): a superseded statement names its replacement and the curator's reason;
        the replacement names what it revises. On the problem page the link selects the other
        statement's panel (``#node=``); on a statement's own page it goes to the other's page.
        An id that is not a statement of this problem is shown, never linked (R13)."""
        target = self.site.targets.get(tid)
        known = target.nodes if target is not None else {}

        def link(nid: str) -> str:
            if nid not in known:
                return f"<code>{esc(nid)}</code>"
            href = f"#node={nid}" if in_page else self.node_path(tid, nid)
            # by its name when it has one (ROUND-2: no raw id outside the sidenotes and Record)
            named = self.node_label(known[nid]) if in_page else None
            return f'<a href="{esc(href)}">{record_words(named) if named else esc(nid)}</a>'

        parts: list[str] = []
        if nv.status == "superseded":
            if nv.superseded_by:
                parts.append(
                    f"Superseded by {link(nv.superseded_by)}. Work continues on the replacement; "
                    "this statement is kept for its history (D-8)."
                )
            if nv.superseded_cause:
                parts.append(
                    f'<span class="why"> The curator\'s record: {esc(nv.superseded_cause)}</span>'
                )
        if nv.supersedes:
            parts.append(f"Revises {link(nv.supersedes)}, which it replaced (D-8).")
        note = f'<p class="revision-note">{" ".join(parts)}</p>' if parts else ""
        return note

    def literature_block(self, nv: NodeView) -> str:
        """F04-T38 (D-25, D-32 v3.35): what the literature says of the statement. A confirmed
        status is a fact: its words, who confirmed it, the records; then the references and the
        summary, which is the contributor's text and is demarcated as such (D-31). A proposal
        no confirmed record covers reads "Proposed by X, awaiting a steward or curator"; under a
        confirmed status it is one line beneath. Nothing here colours or orders by the status."""
        confirmed, proposed = nv.literature, nv.literature_proposed
        if confirmed is None and proposed is None:
            return ""
        parts = []
        if confirmed is not None:
            lead = (
                f"<strong>{esc(literature_words(confirmed.status))}</strong> &middot; confirmed by "
                f"<code>{esc(confirmed.confirmed_by or '')}</code>"
            )
            dispute = ""
            if confirmed.disputes is not None:  # F04-T54 (D-25 v3.45)
                rejected = confirmed.disputes
                dispute = (
                    f'<p class="literature-dispute"><code>{esc(confirmed.confirmed_by or "")}'
                    f"</code> disputed <code>{esc(rejected.contributor)}</code>&rsquo;s proposal "
                    f"({esc(literature_words(rejected.status))}; "
                    f"{self.file_link(rejected.record, label='record')}) and reads the statement "
                    f"as <strong>{esc(literature_words(confirmed.status))}</strong>.</p>"
                )
            parts.append(self.literature_entry(confirmed, lead, after=dispute))
            if proposed is not None:
                parts.append(
                    '<p class="literature-later">A later proposal by '
                    f"<code>{esc(proposed.contributor)}</code> "
                    f"({esc(literature_words(proposed.status))}) awaits confirmation: "
                    f"{self.file_link(proposed.record)}.</p>"
                )
        elif proposed is not None:
            lead = (
                f"Proposed by <code>{esc(proposed.contributor)}</code>, {LITERATURE_AWAITS}: "
                f"<strong>{esc(literature_words(proposed.status))}</strong>"
            )
            parts.append(self.literature_entry(proposed, lead))
        return (
            '<div class="literature" data-block="literature"><span class="kicker">Literature '
            f"status</span>{''.join(parts)}</div>"
        )

    def literature_entry(self, lit: LiteratureView, lead: str, *, after: str = "") -> str:
        """One status's fact line (``after`` follows it: F04-T54's dispute sentence), its
        references and its demarcated summary."""
        records = [self.file_link(lit.record, label="record")]
        if lit.confirmation and lit.confirmation != lit.record:
            records.append(self.file_link(lit.confirmation, label="confirmation"))
        when = f", {esc(lit.date)}" if lit.date else ""
        head = f'<p class="literature-fact">{lead} ({" · ".join(records)}{when}).</p>{after}'
        if not lit.readable:
            return head + (
                '<p class="cue">Its record could not be read at this commit; only what the '
                "products say of it is shown.</p>"
            )
        items = []
        for ref in lit.references:
            title = f'<a href="{esc(ref.url)}">{esc(ref.title)}</a>' if ref.url else esc(ref.title)
            note = f" &mdash; {esc(ref.note)}" if ref.note else ""
            items.append(f"<li>{title}{note}</li>")
        refs = f'<ul class="literature-refs">{"".join(items)}</ul>' if items else ""
        drafted = f", drafted with {esc(lit.model)}" if lit.model else ""
        by = f"by {esc(lit.contributor)}{drafted}"
        summary = (
            '<div class="prose-block untrusted" data-block="literature-summary">'
            + self.provenance(
                "untrusted",
                "a literature summary (D-25 v3.35): the contributor&rsquo;s reading, not a "
                "verdict.",
            )
            + f'<p class="label">Untrusted: summary {by}. Rendered from '
            f"{self.file_link(lit.record)}.</p>"
            f'<div class="prose"><p>{esc(lit.summary or "")}</p></div></div>'
        )
        return head + refs + summary

    def literature_renders(self, nv: NodeView) -> list[str]:
        """The literature records a node's page links (R2)."""
        found = []
        for lit in (nv.literature, nv.literature_proposed):
            if lit is not None:
                found.append(lit.record)
                if lit.confirmation:
                    found.append(lit.confirmation)
                if lit.disputes is not None:  # F04-T54: the rejected proposal, linked too
                    found.append(lit.disputes.record)
        return found

    def defect_claims_note(self, nv: NodeView) -> str:
        """F08-T36 (D-16 v3.28): every open defect claim against the statement — its class, its
        file at the rendered commit and the words "claim open"; "disputed" beside the one a
        curator's record accepts for adjudication (D-18 v3.28). A filed claim blocks nothing, so
        the page says so; a withdrawn claim is not open and is not shown. Nothing at all for a
        statement with no open claim, so such a page is unchanged."""
        node_dir = f"targets/{nv.target_id}/nodes/{nv.node_id}"
        history = self.retired_claims_note(nv, node_dir)
        claims = nv.open_claims
        if not claims:
            return f'<div class="defect-claims">{history}</div>' if history else ""
        items = []
        for c in claims:
            accepted = (
                " · <strong>disputed</strong>: a curator has accepted it for adjudication, so "
                "this statement is off the frontier and takes no new claim (D-18)"
                if c.get("accepted")
                else ""
            )
            link = self.file_link(f"{node_dir}/{c.get('file', '')}")
            items.append(
                f"<li><code>{esc(str(c.get('class', '')))}</code> · claim open · "
                f"{link}{accepted}</li>"
            )
        one = len(claims) == 1
        return (
            '<div class="defect-claims"><p>'
            f"{'A defect claim is' if one else f'{len(claims)} defect claims are'} open against "
            "this statement (D-16). A claim says the statement may not mean what it should; it "
            "blocks nothing until a curator accepts it.</p>"
            f"<ul>{''.join(items)}</ul>{history}</div>"
        )

    def retired_claims_note(self, nv: NodeView, node_dir: str) -> str:
        """F04-T53 (D-12 v3.43): claims of the retired circularity class, as history. Each said a
        proof of this statement would prove one above it, which holds of every hole by its
        assembly; so they say nothing about the statement and are not open against it."""
        claims = nv.retired_claims
        if not claims:
            return ""
        items = "".join(
            f"<li><code>{esc(str(c.get('class', '')))}</code> · "
            + self.file_link(f"{node_dir}/{c.get('file', '')}")
            + "</li>"
            for c in claims
        )
        return (
            "<p>Filed before its class was retired (D-12 v3.43), kept as history: a claim of "
            "this class said a proof of this statement would prove one above it, which is true "
            "of every hole, so it says nothing about this statement.</p>"
            f"<ul>{items}</ul>"
        )

    def closing_note(self, tv: TargetView, nv: NodeView) -> str:
        """The "closable through its holes" line (2026-09-21), on a node that has holes and is
        not settled. Two outside agents worked a target's holes for a session before finding, by
        experiment, that the root could not be assembled from them. Since F00-T10 it can: the
        holes' theorems reach a proof through the node's own Context, which a statement written
        since 2026-09-20 imports and an older one's proof may import itself. The panel says
        which, with the line to add. ``layout.imports_own_context`` decides, as it does for the
        MCP's ``get_node``; a hole is what the graph calls one (``graph.is_hole_of``)."""
        if nv.status in ("proved", "superseded"):
            return ""
        holes = [
            other
            for other, ov in tv.nodes.items()
            if graphmod.is_hole_of(nv.node_id, other, str(ov.graph_entry.get("origin")))
            and ov.status != "superseded"
        ]
        if not holes:
            return ""
        lead = "Closable through its holes: once they are proved, a proof of this statement may "
        if layout.imports_own_context(nv.node_id, nv.statement):
            words = lead + "name their theorems, which its Context already carries."
        else:
            line = f"import {layout.node_module(nv.node_id, 'Context')}"
            words = (
                lead + "name their theorems. This statement predates the Context import, so the "
                f"proof adds <code>{esc(line)}</code> directly after the statement's last "
                "import: the one import the gate allows a proof to add."
            )
        return f'<p class="closing-note">{words} A direct proof is accepted at any time.</p>'

    def statement_panel(self, tv: TargetView, nv: NodeView) -> str:
        """One "Selected statement" panel per node; the script shows the selected one and the
        page without it shows the root's.

        F04-T48 (Q47): a summary for a mathematician surveying the problem, in the owner's order —
        the header (id, status, attempts, one line of role), what is claimed, how it is being
        proved, what is known, work on it — and the record details, closed, holding the full
        words, the outlines' checklists, the hashes and files and the reading notes. The
        statement's own page stays the full record."""
        nid = nv.node_id
        e = nv.graph_entry
        state = self.node_state(nv)
        files = [self.file_link(nv.statement_path, label="Statement.lean ↗")]
        if nv.attestation_path:
            files.append(self.file_link(nv.attestation_path, label="attestation ↗"))
        if nv.proof_path and state == "proved":
            files.append(self.file_link(nv.proof_path, label="Proof.lean ↗"))
        origin = str(e.get("origin", "")) + (f" ({e['relation']})" if e.get("relation") else "")
        title, id_line = self.panel_heading(tv, nv)
        known, work = self.known_section(tv, nv), self.work_section(tv, nv)
        markup = _template(
            "statement-panel.html"
        ).substitute(
            node_id=esc(nid),
            title=title,
            # ROUND-2 ("no raw ids outside the sidenotes and the Record"): a named statement's id
            # is in the panel's Record tab; an unnamed one is headed by its id, as before
            id_row=f"<dt>id</dt><dd>{id_line}</dd>" if id_line else "",
            rename=esc(self.statement_words_href(tv, nv)),
            hidden="" if nid == tv.root else " hidden",
            dot=self.dot(self.dot_state(state)),
            state_word=esc(self.state_label(state)),
            attempts=esc(self.attempts_words(nv)),
            proof_row=self.proof_row(tv, nv),
            role=self.panel_role(tv, nv),
            restated=self.hole_origin(tv, nv, restated=True),  # F34-T54: in the Record tab
            claim=self.claim_block(tv, nv),
            how=self.how_block(tv, nv),
            known=known,
            work=work,
            # F34-T35 (REMINDERS item 14): Proof counts the ways it is being proved, Work its
            # attempts, as the mockup's "Proof 1" and "Work 3"
            tabs=self.panel_tabs(
                known,
                work,
                {
                    "how": len(e.get("decompositions") or [])
                    + (1 if nv.proof_path and state == "proved" else 0),
                    "work": nv.attempts.count,
                },
            ),
            path=self.panel_path(tv, nv),
            always=(
                f'<p class="panel-always">{self.panel_action(tv, nv)}'
                f'<a class="panel-open" href="{esc(self.node_path(tv.target_id, nid))}">'
                "Open its page →</a></p>"
            ),
            glosses=self.gloss_slot(
                tv, "statement", f"nodes/{nid}/Statement.lean", node=nid, ids=f"p-{nid}-"
            ),
            outlines=self.outlines_block(tv, nv),
            boilerplate=self.panel_reading_notes(nv),
            hash=esc(str(e.get("statement_hash", ""))[:12]),
            origin=esc(origin),
            mathlib=esc(str(tv.index_entry.get("mathlib_sha") or "")[:12] or "Lean core only"),
            files=" · ".join(files),
        )
        return short_file_labels(markup)

    # --- F04-T48 (Q47): the panel's sections, each a helper so the layout can move them ---------

    def panel_role(self, tv: TargetView, nv: NodeView, *, page: bool = False) -> str:
        """The header's one line: a hole names the parent it came from (T46); any other node its
        role, with a related variant's pertinence (D-30). ``page``: on the statement's own page,
        where a link goes to the other statement's page rather than its panel (F04-T50)."""
        # F34-T54: the panel opens with one line, the split that made the hole; the splits that
        # restated the statement are in its Record tab. Its own page says all of them here.
        hole_of = self.hole_origin(tv, nv, page=page, restated=None if page else False)
        if hole_of:
            return hole_of
        role = esc(sentence(self.node_role(tv, nv).capitalize()))
        return f'<p class="panel-note">{role}{self.pertinence(nv.graph_entry)}</p>'

    def node_label(self, nv: NodeView) -> str | None:
        """F29-R3 (D-3 v3.44): the statement's label when the record gives it one — a gloss's,
        a hole's own name or the target's title; ``None`` when the label is the id (or the
        products predate labels), so the id is shown as before."""
        e = nv.graph_entry
        label = e.get("label")
        if label and e.get("label_source") not in (None, "id"):
            return str(label)
        return None

    def panel_heading(self, tv: TargetView, nv: NodeView) -> tuple[str, str]:
        """F29-T5 (R9): the panel's heading and the line beneath it. Headed by the label, the id
        beneath in the ``panel-id`` style; where the label is the id, the id is the heading and
        there is no second line."""
        ident = esc(nv.node_id) + self.thm_label(tv.target_id, nv.node_id)
        label = self.node_label(nv)
        if label is None:
            return f'<span class="panel-title mono">{ident}</span>', ""
        return (
            f'<span class="panel-title">{record_words(label)}</span>',
            f'<span class="panel-id">{ident}</span>',
        )

    def node_heading(self, tv: TargetView, nv: NodeView) -> str:
        """The statement's own page, headed the same way (F29-T5): ``<h1>`` the label with the
        id beneath, or the id alone as before."""
        ident = esc(nv.node_id) + self.thm_label(tv.target_id, nv.node_id)
        label = self.node_label(nv)
        if label is None:
            return f'<h1 class="mono">{ident}</h1>'
        return f'<h1>{record_words(label)}</h1>\n<p class="panel-id">{ident}</p>'

    def statement_words_href(self, tv: TargetView, nv: NodeView) -> str:
        """Where a statement's words live in full: its page, at the words (``#statement-words``),
        where the history, the controls and the cue for writing them are."""
        return f"{self.node_path(tv.target_id, nv.node_id)}#{STATEMENT_WORDS_ID}"

    @staticmethod
    def shown_lean(nv: NodeView, cls: str, *, page: bool) -> str:
        """A statement's declaration. F36-T9: a proved one, on the problem page, is shown without
        the closing ``sorry`` and says so; its own page (``page``) shows it as it is filed."""
        text, said = declaration_only(nv.statement), ""
        if nv.status == "proved" and not page:
            text, said = without_slot(text)
        note = f'<p class="cue slot-note">{said}</p>' if said else ""
        return f'<pre class="{esc(cls)}">{esc(text)}</pre>{note}'

    def claim_block(self, tv: TargetView, nv: NodeView, *, page: bool = False) -> str:
        """What is claimed. A current statement gloss that opens with math (F20-T16) leads with
        that math and its convention notes, one mark saying whether it is signed, and the Lean
        folded; otherwise the Lean leads, a gloss that is not math first follows as its first
        sentence, and "Explain this" goes to where the words are written."""
        state = self.node_state(nv)
        lean = self.shown_lean(nv, f"lean statement st-{state}", page=page)
        note = sorry_note(nv.statement)
        if page and note:  # F04-T50: on the statement's page the Lean says why, one click away
            lean += (
                '<details class="sorry-fold"><summary>Why does it end in <code>sorry</code>?'
                f"</summary>{note}</details>"
            )
        href = esc(self.statement_words_href(tv, nv))
        subject = tv.gloss_subject("statement", node=nv.node_id)
        current = subject.describing() if subject is not None else []
        v = current[0] if current else None
        if v is not None and glossesmod.opens_with_math(v.body):
            head, _, rest = v.body.strip().partition("\n\n")
            notes = (
                f'<div class="prose claim-notes">{prose.render(rest, math=True)}</div>'
                if rest.strip()
                else ""
            )
            return (
                f'<div class="prose claim-math">{breakable_opening(prose.render(head, math=True))}'
                f"</div>{notes}"
                f"{self.words_mark(v, href)}"
                f'<details class="panel-lean"><summary>Lean</summary>{lean}</details>'
            )
        words = ""
        if v is not None:
            first = prose.first_sentence(v.body)
            words = (
                f'<p class="claim-words">{self.words_mark(v, href, inline=True)} '
                f'<span class="gloss-line">{prose.inline_math(first)}</span></p>'
            )
        return (
            f"{lean}{words}"
            f'<p class="explain"><a class="explain-this" href="{href}">Explain this →</a></p>'
        )

    @staticmethod
    def words_mark(v: VersionView, href: str, *, inline: bool = False) -> str:
        """One compact mark for a gloss: signed by whom, or unverified, linked to its history."""
        if v.signers:
            word = "signed by " + ", ".join(esc(s) for s, _d, _f in v.signers)
        else:
            word = "unverified"
        link = f'<a class="words-mark" href="{href}">{word} · history</a>'
        return link if inline else f'<p class="claim-mark">{link}</p>'

    @staticmethod
    def open_line(*, has_holes: bool) -> str:
        """An open statement's one line."""
        if has_holes:
            return "Open. A direct proof, or proofs of its holes, close it."
        return "Open. A direct proof closes it."

    def holes_of(self, tv: TargetView, nv: NodeView) -> list[str]:
        return [
            other
            for other, ov in tv.nodes.items()
            if graphmod.is_hole_of(nv.node_id, other, str(ov.graph_entry.get("origin")))
            and ov.status != "superseded"
        ]

    def node_href(self, tid: str, nid: str, *, page: bool) -> str:
        """F04-T50: another statement, as the panel links it (``#node=``, selecting its panel) or as
        a statement's own page does (its page)."""
        return self.node_path(tid, nid) if page else f"#node={nid}"

    def closure_line(self, tv: Any, nv: Any) -> str:
        """F28-T8 (D-12 v3.42): a node proved by closure — what the gate joined, the inputs whose
        proofs it joined them with, and the signed record. Proved exactly while every input is."""
        c = nv.closure
        kind = {
            "route": "its merged decomposition",
            "variant": "a resolving variant&rsquo;s relation",
        }.get(str(c["kind"]), "a merged link")
        inputs = ", ".join(self.node_link(tv.target_id, str(i)) for i in c["inputs"])
        record = self.file_link(f"targets/{tv.target_id}/nodes/{c['record']}", label="closure.json")
        return (
            f'<p class="how-line">Proved by closure: the gate joined {kind} with the proofs of '
            f"{inputs}, and the kernel checked the result ({record}). It stays proved exactly "
            "while each of those does; no proof file was written for it.</p>"
        )

    def how_block(
        self, tv: TargetView, nv: NodeView, *, page: bool = False, revision: bool = True
    ) -> str:
        """How it is being proved: a revision note (F04-T18), one line — the
        proof and its attestation, open, or the status in words — then the split (T46, T47), and
        the Context-import note folded (2026-09-21)."""
        e = nv.graph_entry
        state = self.node_state(nv)
        if state == "proved":
            bits = []
            if nv.proof_path:
                bits.append(self.file_link(nv.proof_path, label="Proof.lean"))
            line = "Proved" + (f" by {bits[0]}" if bits else "")
            if e.get("proof_commit"):
                line += f" (merged in <code>{esc(str(e['proof_commit'])[:12])}</code>)"
            if nv.attestation_path:
                stem = Path(nv.attestation_path).stem
                line += " · " + self.file_link(
                    nv.attestation_path, label=f"attestation {stem.split('.')[0]}"
                )
            line += "."
        elif state == "open":
            line = esc(self.open_line(has_holes=bool(self.holes_of(tv, nv))))
        elif nv.node_id == tv.root and self.refuted_through_variant(tv):
            # F04-T55 (D-30 v3.46): the root is refuted by derivation, not by a counterexample.
            line = esc(f"Refuted: {REFUTED_BY_VARIANT_RECORD}.")
        else:
            line = esc(sentence(status_words(nv.status, nv.cause).capitalize()))
        closing = self.closing_note(tv, nv)
        if closing:
            closing = (
                '<details class="panel-small"><summary>Closing it through its holes</summary>'
                f"{closing}</details>"
            )
        note = self.revision_note(tv.target_id, nv, in_page=not page) if revision else ""
        return (
            f'{note}<p class="how-line">{line}</p>{self.split_blocks(tv, nv, page=page)}{closing}'
        )

    def first_sentence_of(self, a: Prose) -> str:
        """An annex by its first sentence, as inline words with math (F04-T48)."""
        return prose.inline_math(prose.first_sentence(a.text) or "untitled")

    def known_section(self, tv: TargetView, nv: NodeView) -> str:
        """What is known: the literature status in one line with its references and summary
        folded (F04-T38), then the notes (unstepped annexes, T45) by their first sentence, each
        linked to its full text on the statement's page. Nothing when neither exists."""
        parts = self.known_parts(tv, nv)
        if not parts:
            return ""
        return (
            '<section class="panel-sec" data-section="known"><h3 class="kicker">What is known'
            f"</h3>{''.join(parts)}</section>\n"
        )

    def known_parts(self, tv: TargetView, nv: NodeView) -> list[str]:
        """The content of "What is known", shared by the panel and the statement's page."""
        parts = []
        confirmed, proposed = nv.literature, nv.literature_proposed
        lit = confirmed or proposed
        if lit is not None:
            if confirmed is not None:
                who = f"confirmed by <code>{esc(confirmed.confirmed_by or '')}</code>"
            else:
                who = f"proposed by <code>{esc(lit.contributor)}</code>, {LITERATURE_AWAITS}"
            parts.append(
                f'<p class="lit-line">Literature: <strong>{esc(literature_words(lit.status))}'
                f"</strong> · {who}</p>"
                '<details class="panel-small"><summary>References and summary</summary>'
                f"{self.literature_block(nv)}</details>"
            )
        notes = [a for a in nv.annexes if not a.stepped]
        if notes:
            page = self.node_path(tv.target_id, nv.node_id)
            items = "".join(
                f'<li class="note" data-annex="{esc(Path(a.path).stem)}">'
                f'<span class="math">{self.first_sentence_of(a)}</span> '
                f'<a href="{esc(page)}#{annex_anchor(a)}">full text →</a></li>'
                for a in notes
            )
            parts.append(f'<p class="sub">Notes</p><ul class="panel-list notes">{items}</ul>')
        return parts

    def work_section(self, tv: TargetView, nv: NodeView) -> str:
        """Work on it: the plans (stepped annexes, T45) by their first sentence, each saying which
        merged decomposition followed it; on the root, the target's approach records (D-14),
        which name no node (Q47); then the action."""
        # F34-T16 (handoff §3.4.3): the action is under the tabs, always visible, not in Work
        parts = self.work_parts(tv, nv)
        if not parts:
            return ""
        return (
            '<section class="panel-sec" data-section="work">'
            f'<h3 class="kicker">Work on it</h3>{"".join(parts)}</section>\n'
        )

    def route_outline(
        self,
        tv: TargetView,
        rows: tuple[tuple[str, int], ...],
        chips: Mapping[str, tuple[int, str]] | None = None,
    ) -> str:
        """F34-T17 (R17; handoff §3.4.6): the routes as an outline, which a phone shows in place
        of the drawing — each statement a 44px link to its page, indented by its depth (a class,
        the site's policy allowing no inline style); graph.js keeps it to the selected route and
        opens a statement's record under it. ``""`` when there is no route to outline.
        ``chips`` (F34-T27): a statement with proposals links to its §2 group under its row."""
        if len(rows) < 2:
            return ""
        rows = tuple((n, d) for n, d in rows if n in tv.nodes)
        # F34-T56: no fold of its own — graph.js folds the rows the drawing folds for the route
        # shown, so a phone and a desktop count the same statements
        items = []
        for nid, depth in rows:
            nv = tv.nodes[nid]
            label = record_words(self.node_label(nv) or nid)
            more = ""
            if chips and nid in chips:
                n, anchor = chips[nid]
                more = f'<a class="spec-more" href="#{esc(anchor)}">+ {n} speculative ↓</a>'
            items.append(
                f'<li class="depth-{min(depth, 8)}" data-node="{esc(nid)}">'
                f'<a href="{esc(self.node_path(tv.target_id, nid))}" data-node="{esc(nid)}">'
                f"{self.dot(self.dot_state(self.node_state(nv)))}"
                f'<span class="outline-label">{label}</span></a>{more}</li>'
            )
        return (
            '<ol class="route-outline" aria-label="The selected route, as an outline">'
            f"{''.join(items)}</ol>"
        )

    def panel_tabs(self, known: str, work: str, counts: Mapping[str, int] | None = None) -> str:
        """F34-T16 (R16): the panel's tab row — Claim, Proof, Known, Work, Record, only the parts
        the panel has — hidden until graph.js can switch it, so without it every part shows.
        F34-T35: a tab with a count above zero in ``counts`` carries it."""
        counts = counts or {}
        tabs = [("claim", "Claim"), ("how", "Proof")]
        if known:
            tabs.append(("known", "Known"))
        if work:
            tabs.append(("work", "Work"))
        tabs.append(("record", "Record"))
        buttons = "".join(
            f'<button type="button" role="tab" data-tab="{part}" aria-selected="false">{name}'
            + (f' <span class="tab-n">{counts[part]}</span>' if counts.get(part) else "")
            + "</button>"
            for part, name in tabs
        )
        return (
            f'<div class="panel-tabs" role="tablist" aria-label="Its record" hidden>{buttons}</div>'
        )

    def panel_path(self, tv: TargetView, nv: NodeView) -> str:
        """F34-T16 (R16): the statement and its path from the problem's own statement, as words
        and as data (the ids along it, which graph.js draws heavier)."""
        path = self.path_from_root(tv, nv.node_id)
        steps = [
            record_words(self.node_label(tv.nodes[n]) or n) if n in tv.nodes else esc(n)
            for n in path
        ]
        steps[-1] = f"<strong>{steps[-1]}</strong>"  # F34-T34: the selection itself, bold
        words = " &rsaquo; ".join(steps)
        return f'<p class="panel-path cue" data-path="{esc(" ".join(path))}">{words}</p>'

    @staticmethod
    def path_from_root(tv: TargetView, nid: str) -> list[str]:
        """The shortest path of dependencies from the root to ``nid``; just ``nid`` when none
        reaches it (a variant, a proposed statement)."""
        if nid == tv.root:
            return [nid]
        seen = {tv.root: [tv.root]}
        queue = [tv.root]
        while queue:
            cur = queue.pop(0)
            for dep in tv.nodes[cur].deps if cur in tv.nodes else []:
                if dep in seen:
                    continue
                seen[dep] = [*seen[cur], dep]
                if dep == nid:
                    return seen[dep]
                queue.append(dep)
        return [nid]

    def work_parts(self, tv: TargetView, nv: NodeView) -> list[str]:
        """The plans and approach records of "Work on it", shared by the panel and the page."""
        parts = []
        decomps = list(nv.graph_entry.get("decompositions") or [])
        node_dir = Path(nv.statement_path).parent.as_posix()
        page = self.node_path(tv.target_id, nv.node_id)
        plans = []
        for a in (a for a in nv.annexes if a.stepped):
            digest = Path(a.path).stem
            following = [d for d in decomps if d.get("annex") == digest]
            if following:
                runs = ", ".join(
                    self.file_link(f"{node_dir}/{d['partial']}", label=Path(d["partial"]).name)
                    for d in following
                )
                state = f"followed by {runs}"
            else:
                state = "not followed by any merged decomposition"
            plans.append(
                f'<li class="plan" data-annex="{esc(digest)}">'
                f'<span class="math">{self.first_sentence_of(a)}</span> — {state} · '
                f'<a href="{esc(page)}#{annex_anchor(a)}">full text →</a></li>'
            )
        if plans:
            parts.append(
                f'<p class="sub">Plans</p><ul class="panel-list plans">{"".join(plans)}</ul>'
            )
        if nv.node_id == tv.root and tv.approaches:
            where = f"targets/{tv.target_id}/approaches"
            items = "".join(
                f"<li>{self.file_link(f'{where}/{name}', label=name)}</li>"
                for name in tv.approaches
            )
            parts.append(
                '<p class="sub">Approaches recorded as tried (D-14)</p>'
                f'<ul class="panel-list approaches">{items}</ul>'
            )
        return parts

    def panel_action(self, tv: TargetView, nv: NodeView) -> str:
        state = self.node_state(nv)
        href = esc(self.node_path(tv.target_id, nv.node_id))
        if state == "open":
            return (
                f'<a class="btn btn-primary btn-block" href="{href}">Work on this statement →</a>'
            )
        if state == NEEDS_WITNESS:
            return f'<a class="btn btn-primary btn-block" href="{href}">Supply a witness →</a>'
        if state == "proved":
            return f'<a class="btn btn-primary btn-block" href="{href}">View the proof →</a>'
        return f'<a class="btn btn-secondary btn-block" href="{href}">View the record →</a>'

    def panel_reading_notes(self, nv: NodeView) -> str:
        """The explanatory sentences the panel used to show inline, kept in its record details:
        the ``:= by sorry`` note (F22-T18), what a split's partial proof does and where a hole's
        words come from (T46), and how to read the record."""
        split = (
            "<p>In a split, the partial proof assumes each and proves this statement from them. "
            "A hole&rsquo;s words are the opening math of its gloss, contributor text not checked "
            "against the Lean (D-3); without one, its Lean.</p>"
            if nv.graph_entry.get("decompositions")
            else ""
        )
        return (
            f"{sorry_note(nv.statement)}{split}"
            f'<p><a href="{READING_HREF}">How to read this →</a></p>'
        )

    # --- F04-T46, T47 (Q45, Q46): how a statement was split, self-contained -------------------
    # Everything the "Split into" block and a hole's origin line need is read here, from the
    # node's ``graph.json`` row (``decompositions``) and the tree, so the block can move to
    # wherever the panel's layout puts it: the panel template only places ``$split``/``$hole_of``.

    def split_blocks(self, tv: TargetView, nv: NodeView, *, page: bool = False) -> str:
        """T46: one "Split into" block per merged decomposition of the node, in record order."""
        decomps = [d for d in nv.graph_entry.get("decompositions") or [] if isinstance(d, dict)]
        return "".join(self.split_block(tv, nv, d, page=page) for d in decomps)

    def partial_view(self, nv: NodeView, partial: str) -> PartialView | None:
        """The ``attempts/`` file a decomposition names (node-relative), as the model read it."""
        rel = f"{Path(nv.statement_path).parent.as_posix()}/{partial}"
        return next((p for p in nv.partials if p.file.path == rel), None)

    def split_block(
        self, tv: TargetView, nv: NodeView, d: dict[str, Any], *, page: bool = False
    ) -> str:
        """T46: the partial that split the node, that it merged (and its attestation when one
        names it), then a row per hole; T47: the partial's Lean, folded."""
        partial = str(d.get("partial") or "")
        rel = f"{Path(nv.statement_path).parent.as_posix()}/{partial}"
        name = Path(partial).name
        pv = self.partial_view(nv, partial)
        merged = "merged"
        if pv is not None and pv.merge_commit:
            merged += f" in <code>{esc(pv.merge_commit[:12])}</code>"
        if pv is not None and pv.attestation_path:
            stem = Path(pv.attestation_path).stem
            merged += ", " + self.file_link(
                pv.attestation_path, label=f"attestation {stem.split('.')[0]}"
            )
        holes = [h for h in d.get("holes") or [] if isinstance(h, dict)]
        rows = "".join(self.split_hole_row(tv, h, page=page) for h in holes)
        noun = "hole" if len(holes) == 1 else "holes"
        return (
            f'<section class="split-into" data-partial="{esc(partial)}">'
            '<span class="kicker">Split into</span>'
            f'<p class="split-by">Reduced to {"this" if len(holes) == 1 else "these"} {noun} by '
            f"{self.file_link(rel, label=name)} ({merged}).</p>"
            f'<ul class="split-holes">{rows}</ul>'
            f"{self.split_lean(pv, rel)}</section>"
        )

    def split_hole_row(self, tv: TargetView, hole: dict[str, Any], *, page: bool = False) -> str:
        """T46: one hole — its name, the node it became as an in-page link with its state, and
        what that node says."""
        node_id = str(hole.get("node") or "")
        child = tv.nodes.get(node_id) if node_id else None
        name = f"<code>{esc(str(hole.get('name') or ''))}</code>"
        if child is None:
            return (
                f'<li class="split-hole"><span class="split-name">{name}</span> '
                "no statement on the record</li>"
            )
        state = self.node_state(child)
        # ROUND-2 (no raw id outside the sidenotes and the Record): the hole's statement by its
        # name; its id only when it has none
        label = self.node_label(child)
        shown = record_words(label) if label else esc(child.node_id)
        return (
            f'<li class="split-hole" data-node="{esc(child.node_id)}">'
            f'<span class="split-name">{name} → '
            f'<a href="{esc(self.node_href(tv.target_id, child.node_id, page=page))}">'
            f"{shown}</a> ({self.dot(self.dot_state(state))}"
            f"{esc(self.state_label(state))})</span>"
            f"{self.hole_statement(tv, child, page=page)}</li>"
        )

    def hole_statement(self, tv: TargetView, child: NodeView, *, page: bool = False) -> str:
        """T46: the first block of the child's current statement gloss when the gloss opens with
        math (F20-T16's contract), rendered for the math renderer; otherwise its Lean
        declaration."""
        subject = tv.gloss_subject("statement", node=child.node_id)
        for v in subject.describing() if subject is not None else []:
            if glossesmod.opens_with_math(v.body):
                first = v.body.strip().split("\n\n", 1)[0]
                html = breakable_opening(prose.render(first, math=True))
                return f'<div class="prose split-gloss">{html}</div>'
        return self.shown_lean(child, "lean split-stmt", page=page)

    def split_lean(self, pv: PartialView | None, rel: str) -> str:
        """T47 (Q46): the partial's Lean from its theorem line on (the statement panel's trim,
        ``declaration_only``: imports, ``open`` lines and the module doc comment left to the
        file), closed by default, with its link. Nothing when the tree does not hold the file."""
        if pv is None:
            return ""
        return (
            '<details class="split-lean"><summary>Read the partial proof (Lean)</summary>'
            f'<pre class="lean">{esc(declaration_only(pv.file.text))}</pre>'
            '<p class="split-link">The gate replayed this file at its merge, each hole a '
            f"<code>sorry</code> (D-12 #5); the whole file: {self.file_link(rel)}</p></details>"
        )

    def hole_origin(
        self, tv: TargetView, nv: NodeView, *, page: bool = False, restated: bool | None = None
    ) -> str:
        """T46: on a hole's panel, the parent whose merged partial made it, one line each (a
        node a partial restated as a lemma hole is named by that parent too). ``restated``
        (F34-T54): ``False`` keeps only the first split that made the hole — the panel's one
        opening line — ``True`` every other line (a later split of the same parent that reused
        the hole, and the splits that restated it), ``None`` all of them."""
        lines = []
        seen_own = False
        for parent in tv.nodes.values():
            for d in parent.graph_entry.get("decompositions") or []:
                if not isinstance(d, dict):
                    continue
                for h in d.get("holes") or []:
                    if not isinstance(h, dict) or h.get("node") != nv.node_id:
                        continue
                    partial = str(d.get("partial") or "")
                    rel = f"{Path(parent.statement_path).parent.as_posix()}/{partial}"
                    own = graphmod.is_hole_of(
                        parent.node_id, nv.node_id, str(nv.graph_entry.get("origin"))
                    )
                    first = own and not seen_own
                    seen_own = seen_own or own
                    if restated is not None and restated == first:
                        continue
                    what = "Hole" if own else "Restated as hole"
                    href = self.node_href(tv.target_id, parent.node_id, page=page)
                    of = self.node_label(parent)
                    shown = record_words(of) if of else esc(parent.node_id)
                    lines.append(
                        f'<p class="hole-of">{what} <code>{esc(str(h.get("name") or ""))}</code> '
                        f'of <a href="{esc(href)}">{shown}</a> '
                        f"(split by {self.file_link(rel, label=Path(partial).name)}).</p>"
                    )
        return "".join(lines)

    # --- F15-R10: stewards, the digestion state, the calibration label ----------------------------

    def status_words(self, tv: TargetView) -> str:
        """The status, and for a resolved target its digestion state beside it: "resolved —
        undigested" until the state moves (D-33 v3.17)."""
        status = str(tv.index_entry["status"])
        digestion = tv.digestion
        if status == "resolved" and digestion and digestion.get("state"):
            return f"{status} — {digestion['state']}"
        return status

    def digestion_words(self, tv: TargetView) -> str:
        """The D-10 report-back sentence for a resolved target, or "" for any other status."""
        digestion = tv.digestion
        state = str(digestion.get("state") or "") if digestion else ""
        return DIGESTION_WORDS.get(state, "")

    def registration_lines(self, tv: TargetView) -> str:
        """F25-R17 (D-10 v3.37): one line per registration of the target in a public registry,
        in the header beside the other status lines; nothing when there is none. The registry
        entry is linked only when the status is ``registered`` and the record carries a url —
        that url is on the allowlist because the record validated (F11-Q11); a submission's url
        is not a registry entry and is never linked. Every string is escaped."""
        lines = []
        for reg in tv.registrations:
            if reg.get("registry") != "palomar":
                continue  # the only registry the schema names; a later one gets its own words
            rid, version, url = reg.get("registry_id"), reg.get("version"), reg.get("url")
            ident = (
                f"{esc(str(rid))}{' v' + esc(str(version)) if version is not None else ''}"
                if rid
                else ""
            )
            status = reg.get("status")
            if status == "registered":
                shown = ident or "an entry"
                if url:
                    shown = f'<a href="{esc(str(url))}">{shown}</a>'
                words = f"Registered in Palomar as {shown}"
            elif status == "submitted":
                words = "Submitted to Palomar, under review"
            elif status == "revision_required":
                words = "Palomar asked for revisions" + (f" ({ident})" if ident else "")
            elif status == "rejected":
                words = "Palomar declined" + (f" ({ident})" if ident else "")
            else:
                continue  # not a status the schema publishes
            lines.append(f'<p class="registration">{words}</p>')
        return "".join(lines)

    def calibration_label(self, tv: TargetView) -> str:
        if not tv.calibration:
            return ""
        return (
            '<p class="flag calibration">A calibration target: a result already known, taken in '
            "on the formalization track to exercise the pipeline (Stages v3.17). It counts toward "
            "no open-problem claim and needs no steward.</p>"
        )

    def steward_link(self, s: dict[str, Any]) -> str:
        """A steward's name linked to the identity link the validated record carries; the url is
        on the allowlist because the record validated (F15 §7, F11-Q11)."""
        if not s.get("link"):  # steward/v2: the link is optional under open admission
            return f'<span class="steward-name">{esc(str(s["name"]))}</span>'
        return f'<a href="{esc(str(s["link"]))}">{esc(str(s["name"]))}</a>'

    @staticmethod
    def steward_path(target_id: str) -> str:
        """F23-R6: a problem's steward form."""
        return f"{STEWARD_PATH}{target_id}/"

    @staticmethod
    def become_button(tv: TargetView) -> str:
        """F23-R6: a known problem's call to steward it goes to its form."""
        return (
            f'<a class="btn btn-secondary" href="{esc(Renderer.steward_path(tv.target_id))}">'
            "Become its steward</a>"
        )

    @staticmethod
    def panel_logins(tv: TargetView) -> list[str]:
        """The problem's panel as the gate counts it for admission (F24-R4): its unlapsed
        members, or before the panel index (targets-index/v9) its stewards."""
        if tv.panel is not None:
            return [str(m) for m in tv.panel.get("members") or []]
        return [str(s["login"]) for s in tv.stewards]

    def co_steward_cue(self, tv: TargetView) -> str:
        """F04-T44 (D-32 v3.34): on a problem with a steward, a co-steward is welcome and joins by
        the panel's invitation or a curator, which the steward form page explains."""
        # F04-T58: a slot panel.js fills once the service answers (F23-R15) — a member or a
        # curator gets a button to the Invite form, a signed-out visitor the sign-in link.
        slot = '<div class="invite-cue"></div>' if self.api_url else ""
        return (
            '<p class="co-steward">Co-stewards are welcome. The problem&rsquo;s panel invites a '
            "new steward, who accepts, or a curator adds one. "
            f'<a href="{esc(self.steward_path(tv.target_id))}">How to join →</a> · '
            f'<a href="{RULES_PATH}">the panel&rsquo;s rules</a></p>{slot}'
        )

    @staticmethod
    def admitted(tv: TargetView, s: dict[str, Any]) -> str:
        """F23-R14: how a steward was admitted, read from the record they are active under:
        ``self-admitted``, ``admitted by <curator>``, or for a ``steward/v1`` record, which a
        curator merged before the switch existed, ``admitted by curator``."""
        # targets-index/v8 carries it on the row (null: a v1 record, curator-merged); an older
        # index leaves the site to read it from the record itself.
        if "admitted_by" in s:
            how = str(s["admitted_by"]) if s["admitted_by"] else ADMITTED_BY_CURATOR
        else:
            how = tv.admissions.get(str(s["login"]), "")
        if not how:
            return ""
        if how == "self":
            key, words = "self", "self-admitted"
        elif how == ADMITTED_BY_CURATOR:
            key, words = "curator", "admitted by curator"
        elif how.startswith("motion:"):
            # F34-T5 (R6): the panel's invitation (F24), in words; the motion's number stays on
            # the element for anyone who follows the record, never in the sentence
            n = how.removeprefix("motion:")
            return (
                f' <span class="admitted" data-admitted="panel" data-motion="{esc(n)}">'
                "invited by the panel</span>"
            )
        else:
            key, words = "reviewed", f"admitted by {how}"
        return f' <span class="admitted" data-admitted="{key}">{esc(words)}</span>'

    def steward_named(self, tv: TargetView, s: dict[str, Any]) -> str:
        return self.steward_link(s) + self.admitted(tv, s)

    def stewards_line(self, tv: TargetView) -> str:
        stewards = tv.stewards
        if not stewards:
            return f'<a href="{esc(self.steward_path(tv.target_id))}">none yet</a>'
        return ", ".join(
            f"{self.steward_named(tv, s)} (since {esc(str(s['since']))})" for s in stewards
        )

    def stewards_section(self, tv: TargetView) -> str:
        """The target page's stewards: each by name and link with the date they committed, or
        one cue saying what a steward commits to and receives, linked to the Docs section."""
        stewards = tv.stewards
        if stewards:
            items = "".join(
                f"<li>{self.steward_named(tv, s)} (<code>{esc(str(s['login']))}</code>), committed "
                f"{esc(str(s['since']))}</li>"
                for s in stewards
            )
            return f'<ul class="stewards">{items}</ul>'
        if tv.record is None or tv.record.get("track") != "open" or tv.calibration:
            return "<p>No stewards: this target is not an open problem (D-6 v3.17).</p>"
        return (
            '<p class="cue">No steward yet. A steward is a mathematician who commits to '
            "understand and write up whatever the network produces on this problem, with no "
            "deadline, and receives their name here, the write-up role and a mention on the "
            "graph whenever anything merges on it; once the steward rule is enforced the problem "
            "refuses claims until one commits. "
            f'<a href="{esc(self.steward_path(tv.target_id))}">Become its steward</a></p>'
        )

    # -- F24-T6: the panel, its motions and the write-up ladder (R9; D-32 v3.34) ---------------

    def lapse_days(self) -> int | None:
        settings = self.site.panel_settings or {}
        lapse = settings.get("steward_lapse_days")
        return int(lapse["value"]) if isinstance(lapse, dict) else None

    def vote_window_days(self) -> int | None:
        settings = self.site.panel_settings or {}
        window = settings.get("vote_window_days")
        return int(window["value"]) if isinstance(window, dict) else None

    @staticmethod
    def writeup_items(tv: TargetView) -> list[dict[str, Any]]:
        w = tv.index_writeups
        return [dict(i) for i in w.get("items") or []] if w else []

    @staticmethod
    def motion_words(m: dict[str, Any], items: list[dict[str, Any]]) -> str:
        """A motion in plain words, every free text escaped."""
        subject = m.get("subject") or {}
        kind = str(m["kind"])
        if kind == "invite":
            note = subject.get("note")
            return f"Invite <code>{esc(subject.get('login', ''))}</code>" + (
                f" — {esc(note)}" if note else ""
            )
        if kind == "verify-writeup":
            n = subject.get("writeup")
            title = next((str(i["title"]) for i in items if i.get("n") == n), None)
            named = f"\u2018{esc(title)}\u2019" if title else f"number {esc(n)}"
            return f"Verify the write-up {named}"
        if kind == "authorship-threshold":
            return f"Set the authorship threshold to {esc(f'{float(subject["threshold"]):g}')}"
        return esc(kind)

    @staticmethod
    def logins(names: list[str]) -> str:
        return ", ".join(f"<code>{esc(n)}</code>" for n in names)

    def motion_line(self, m: dict[str, Any], items: list[dict[str, Any]]) -> str:
        state = str(m["state"])
        tally = f"{esc(m['yes'])} yes · {esc(m['no'])} no"
        head = (
            f'<li data-motion="{esc(m["n"])}"><span class="motion-n">#{esc(m["n"])}</span> '
            f"{self.motion_words(m, items)} "
            f'<span class="motion-meta">· opened by <code>{esc(m["opened_by"])}</code> '
            f"{esc(m['opened'])} · "
        )
        if state == "open":
            line = head + f"closes {esc(m['closes'])} · {tally} so far"
        elif state == "passed" and not m["yes"] and not m["no"]:
            # F34-T4: a vote passes a motion only with more yes than no, so a passed motion with no
            # counted vote passed at once: its opener was the panel's only member, or a curator
            # opened an invitation. "passed, 0 yes · 0 no" read as a vote nobody cast.
            line = (
                head + f"closed {esc(m['closes'])}</span> · "
                '<span class="outcome passed">passed at once, without a vote</span>'
            )
        else:
            line = (
                head + f"closed {esc(m['closes'])}</span> · "
                f'<span class="outcome {esc(state)}">{esc(state)}</span>, {tally}'
            )
        uncounted = [str(u) for u in m.get("uncounted") or []]
        if uncounted:
            line += f" · voted, not counted (helped prove it): {self.logins(uncounted)}"
        return line + ("</span></li>" if state == "open" else "</li>")

    def panel_section(self, tv: TargetView) -> str:
        """R9: the members, the lapsed stewards apart with their last act, the open motions with
        their running tally and the decided ones with their outcome, and the slot panel.js
        draws the controls into once the service answers (F23-R15)."""
        rules = f'<a href="{RULES_PATH}">the panel&rsquo;s rules</a>'
        panel = tv.panel
        if panel is None:
            return f"<p>This index predates the panel (targets-index/v9); see {rules}.</p>"
        by_login = {str(s["login"]): s for s in tv.all_stewards}
        members = [str(m) for m in panel.get("members") or []]
        lapsed = [s for s in tv.all_stewards if s.get("lapsed")]
        motions = [dict(m) for m in panel.get("motions") or []]
        items = self.writeup_items(tv)
        parts: list[str] = []
        if not members and not lapsed and not motions:
            parts.append(
                "<p>No panel yet: the problem&rsquo;s stewards are its panel, and it has none. "
                f"How a panel votes, invites and lapses is in {rules}.</p>"
            )
        else:
            parts.append(
                '<p class="cue">The problem&rsquo;s stewards who have not lapsed. They decide '
                f"together by motions, under {rules}.</p>"
            )
            rows = "".join(  # F34-T45: a member by login and last act; named once, above
                "<li>"
                + f"<code>{esc(m)}</code>"
                + (
                    f" · last act {esc(by_login[m]['last_act'])}"
                    if m in by_login and by_login[m].get("last_act")
                    else ""
                )
                + "</li>"
                for m in members
            )
            parts.append(
                f'<ul class="panel-members">{rows}</ul>'
                if rows
                else '<ul class="panel-members"><li>No member: every steward has lapsed.</li></ul>'
            )
        if lapsed:
            days = self.lapse_days()
            quiet = f"for {days} days" if days else "for the lapse period"
            names = "; ".join(
                f"<code>{esc(s['login'])}</code>, last act {esc(s.get('last_act') or 'unknown')}"
                for s in lapsed
            )
            parts.append(
                f'<p class="panel-lapsed">Lapsed (no signed act on this problem {quiet}; '
                f"they may rejoin by invitation): {names}</p>"
            )
        open_ = [m for m in motions if m.get("state") == "open"]
        decided = [m for m in motions if m.get("state") != "open"]
        if open_:
            parts.append("<h3>Open motions</h3>")
            parts.append(
                '<ul class="motions open">'
                + "".join(self.motion_line(m, items) for m in open_)
                + "</ul>"
            )
        if decided:
            parts.append("<h3>Decided motions</h3>")
            parts.append(
                '<ul class="motions decided">'
                + "".join(self.motion_line(m, items) for m in reversed(decided))
                + "</ul>"
            )
        if self.api_url and (members or lapsed or tv.stewards):
            data = json.dumps(
                {
                    "members": members,
                    "open": [{"n": m["n"], "kind": m["kind"]} for m in open_],
                },
                ensure_ascii=False,
            )
            # F04-T58: the vote window, so the Invite form can say when a motion passes.
            window = self.vote_window_days()
            window_attr = f' data-window-days="{window}"' if window is not None else ""
            parts.append(
                f'<div class="panel-ctl" data-target="{esc(tv.target_id)}" '
                f'data-panel="{esc(data)}" data-commitment="{esc(steward.COMMITMENT)}"'
                f"{window_attr}></div>"
            )
        return "".join(parts)

    @staticmethod
    def arxiv_url(arxiv: object) -> str | None:
        return (
            f"https://arxiv.org/abs/{arxiv}"
            if isinstance(arxiv, str) and ARXIV_RE.match(arxiv)
            else None
        )

    @staticmethod
    def doi_url(doi: object) -> str | None:
        if not isinstance(doi, str) or not DOI_RE.match(doi):
            return None
        return "https://doi.org/" + quote(doi, safe="/:;()._-~")

    def authors_line(self, item: dict[str, Any]) -> str:
        signed = {str(a) for a in item.get("signed") or []}
        return ", ".join(
            f"<code>{esc(a)}</code> ({'signed' if a in signed else 'not yet signed'})"
            for a in (str(a) for a in item.get("authors") or [])
        )

    def ladder(self, stage: str) -> str:
        reached = WRITEUP_LADDER.index(stage) if stage in WRITEUP_LADDER else -1
        rungs = []
        for k, rung in enumerate(WRITEUP_LADDER):
            cls = "reached" if k == reached else ("passed" if k < reached else "ahead")
            current = ' aria-current="step"' if k == reached else ""
            rungs.append(f'<li class="rung {cls}"{current}>{esc(rung)}</li>')
        return f'<ol class="ladder" aria-label="Stages of a write-up">{"".join(rungs)}</ol>'

    def publication(self, item: dict[str, Any]) -> str:
        bits = []
        if (url := self.arxiv_url(item.get("arxiv"))) is not None:
            bits.append(f'arXiv <a href="{esc(url)}">{esc(item["arxiv"])}</a>')
        if item.get("journal"):
            bits.append(f"journal: {esc(item['journal'])}")
        if (url := self.doi_url(item.get("doi"))) is not None:
            bits.append(f'DOI <a href="{esc(url)}">{esc(item["doi"])}</a>')
        return " · ".join(bits)

    def paper_here(self, tv: TargetView) -> str:
        """F36-T7 (item 21): a published paper shown on this page is said before "no write-up"."""
        if not self.is_settled(tv) or tv.groupings is None:
            return ""
        reading = self.paper_reading(tv)
        held = [t.doc for t in (reading.texts if reading else ()) if t.paper]
        if not held:
            return ""
        out = ""
        for d in held:
            source = tv.groupings.sources.get(str(d["id"])) or {}
            grant = source.get("permission") or {}
            licence = str(source.get("licence") or grant.get("licence") or "")
            terms = f" under {esc(licence)}, its author&rsquo;s licence" if licence else ""
            out += (
                f'<p>The paper is on this page{terms}: <a href="#paper">{esc(d["title"])}</a>, '
                f"{esc(', '.join(str(a) for a in d['authors']))}.</p>"
            )
        return out

    def writeup_section(self, tv: TargetView) -> str:
        """R9: the official write-up (D-32 v3.34: the highest stage, newest within it), its
        stage on the whole ladder so a reader sees what comes next, its authors and who has
        signed, its coauthors and where it is published; the other write-ups beneath with
        their stages. Every url is a validated record's or built from a fixed template."""
        w = tv.index_writeups
        items = self.writeup_items(tv)
        ctl = (
            f'<div class="writeup-ctl" data-target="{esc(tv.target_id)}" data-writeups="'
            + esc(
                json.dumps(
                    [
                        {"n": i["n"], "title": i["title"], "stage": i["stage"],
                         "authors": i["authors"], "signed": i["signed"]}
                        for i in items
                    ],
                    ensure_ascii=False,
                )
            )
            + '"></div>'
            if self.api_url and w is not None
            else ""
        )  # fmt: skip
        if w is None:
            return "<p>This index predates write-up stages (targets-index/v9).</p>"
        if not items:
            return (
                self.paper_here(tv)
                + "<p>No write-up has been recorded for this problem yet. Anyone signed in may "
                "record one; it then climbs the ladder: "
                + ", ".join(WRITEUP_LADDER)
                + ".</p>"
                + ctl
            )
        official = next((i for i in items if i["n"] == w.get("official")), None)
        parts = []
        if official is None:
            parts.append("<p>No official write-up: every one recorded has been withdrawn.</p>")
        else:
            model_ = official.get("model")
            pub = self.publication(official)
            coauthors = [str(c) for c in official.get("coauthors") or []]
            parts.append(
                '<div class="writeup-official card">'
                '<p class="writeup-title">'
                f'<span class="writeup-kind">{esc(official["kind"])}</span> '
                f'<a href="{esc(official["url"])}">{esc(official["title"])}</a></p>'
                f"{self.ladder(str(official['stage']))}"
                f"<p>Authors: {self.authors_line(official)}</p>"
                f"<p>Coauthors: {self.logins(coauthors) if coauthors else 'none yet'}</p>"
                + (f"<p>Drafted with <code>{esc(model_)}</code>.</p>" if model_ else "")
                + (f"<p>{pub}</p>" if pub else "")
                + "</div>"
            )
        others = [i for i in items if official is None or i["n"] != official["n"]]
        if others:
            rows = "".join(
                f'<li><a href="{esc(i["url"])}">{esc(i["title"])}</a> · {esc(i["kind"])} · '
                f'<span class="stage stage-{esc(i["stage"])}">{esc(i["stage"])}</span>'
                f" · {self.authors_line(i)}"
                + (f" · drafted with <code>{esc(i['model'])}</code>" if i.get("model") else "")
                + (f" · {pub}" if (pub := self.publication(i)) else "")
                + "</li>"
                for i in others
            )
            parts.append(f'<h3>Other write-ups</h3><ul class="writeups-other">{rows}</ul>')
        return "".join(parts) + ctl

    def rules(self) -> str:
        """R9: every panel setting, its name in words, value, description (read from the policy
        schema at build time, never copied), the day it was set and why; and the steward-
        admission switch."""
        schema = schemas.load_schema(policy.SCHEMA_V3)
        described = schema["properties"]["panel"]["properties"]
        settings = self.site.panel_settings or {}
        rows = []
        for key, spec in described.items():
            entry = settings.get(key)
            value = entry.get("value") if isinstance(entry, dict) else None
            if isinstance(value, dict) and {"numerator", "denominator"} <= set(value):
                shown = f"{value['numerator']}/{value['denominator']}"
            elif value is None:
                shown = "not published"
            elif key.endswith("_days"):
                shown = f"{value} days"
            else:
                shown = str(value)
            since = entry.get("since") if isinstance(entry, dict) else None
            reason = entry.get("reason") if isinstance(entry, dict) else None
            set_ = f"{esc(since)}: {esc(reason or '')}" if since else "the default (never changed)"
            name = SETTING_WORDS.get(key) or key.replace("_", " ").capitalize()
            rows.append(
                f'<tr data-setting="{esc(key)}"><td data-label="Setting"><strong>{esc(name)}'
                f'</strong><br><code>{esc(key)}</code></td><td data-label="Value">{esc(shown)}</td>'
                f'<td data-label="What it does">{esc(spec.get("description", ""))}</td>'
                f'<td data-label="Set">{set_}</td></tr>'
            )
        try:
            admission = policy.load(self.site.root).admission
        except schemas.SchemaError:
            admission = ""
        admission_words = {
            "open": "open: a problem&rsquo;s first steward admits themself by signing the "
            "commitment; later stewards join by the panel&rsquo;s invitation or a curator.",
            "reviewed": "reviewed: a curator merges each first steward&rsquo;s record.",
        }.get(admission, "unknown: the graph&rsquo;s policy.json could not be read.")
        note = (
            ""
            if settings
            else "<p>This index predates the panel settings; the values are not published.</p>"
        )
        body = (
            '<section class="page-head"><div><h1>Rules</h1><p class="lead">Every number a '
            "problem&rsquo;s steward panel runs on, as the graph&rsquo;s "
            f"{self.file_link('policy.json')} sets it. A change is one curator pull request "
            "naming its reason, and applies from the next motion opened.</p>"
            f"</div></section>{note}"
            '<div class="table-wrap"><table class="rules"><thead><tr><th>Setting</th>'
            "<th>Value</th><th>What it does</th><th>Set</th></tr></thead><tbody>"
            + "".join(rows)
            + '<tr data-setting="steward_admission"><td data-label="Setting"><strong>How a '
            "first steward is admitted</strong><br><code>steward_admission</code></td>"
            f'<td data-label="Value">{esc(admission)}</td>'
            f'<td data-label="What it does">{admission_words}</td><td data-label="Set">'
            f"{self.file_link('policy.json')}</td></tr>"
            "</tbody></table></div>"
        )
        return self.page("Rules", body, renders=["policy.json", "targets/index.json"])

    def digestion_section(self, tv: TargetView) -> str:
        """For a resolved target: the digestion state, the report-back sentence D-10 carries,
        the closure counts and the write-up records; for any other status, one line."""
        digestion = tv.digestion
        if not digestion or not digestion.get("state"):
            return "<p>Not resolved, so no digestion state yet (D-33 v3.17).</p>"
        state = str(digestion["state"])
        # F04-T31: a counterexample or vacuity certificate closes the root too (F03-T17), and its
        # closure counts settled nodes, not only proved ones.
        word = self.resolution(tv)
        settled = "proved" if word == "proved" else "settled"
        parts = [
            f'<p class="lead">Resolved — <strong>{esc(state)}</strong>. Reported back as: '
            f"<em>{esc(DIGESTION_WORDS[state])}</em> (D-10 v3.17).</p>",
            f"<p>{esc(str(digestion['closure_explained']))} of "
            f"{esc(str(digestion['closure']))} {settled} nodes in the closing "
            f"{self.resolution_artifact(tv)}'s dependency closure carry a signed explainer.</p>",
        ]
        if tv.writeups:
            items = "".join(
                f'<li>{esc(str(w["kind"]))}: <a href="{esc(str(w["url"]))}">'
                f"{esc(str(w['title']))}</a>, {esc(str(w['signer']))}, {esc(str(w['date']))}</li>"
                for w in tv.writeups
            )
            parts.append(f'<ul class="writeups">{items}</ul>')
        else:
            parts.append("<p>No paper or note recorded yet (D-32).</p>")
        return "".join(parts)

    def vouched_lines(self, nv: NodeView) -> str:
        """R10: above the unverified label, one line per valid signature."""
        return "".join(
            f'<p class="vouched">Explained and vouched for by <strong>{esc(v.signer)}</strong>, '
            f"{esc(v.date)} (<em>I can explain this proof without the tool that produced it</em>; "
            f"D-3 v3.17). Rendered from {self.file_link(v.path)}.</p>"
            for v in nv.signatures
        )

    # --- F14-R10: what a proof needs, and the evidence behind it ----------------------------------

    @staticmethod
    def review_sentence(tv: TargetView) -> str:
        """One sentence: whether a proof of this root merges on the gate or waits for a person, and
        why (F14-R5, R9). Empty for an index version older than v5, which does not say."""
        e = tv.index_entry
        basis = e.get("step9")
        if e.get("status") == "resolved":
            # F04-T32: the root is settled, so no proof of it is asked step 9 any more.
            return (
                "This problem's statement is settled: a further proof of it merges as an "
                "alternate, which no person reviews (D-3 v3.13), and nothing beneath it waits for "
                "anyone either (v3.20)."
            )
        if basis == "certificate":
            return (
                "A proof of this statement merges on the gate: the root carries a non-author's "
                "fidelity certificate (D-4 step 9)."
            )
        if basis == "evidence":
            summary = e.get("statement_evidence") or {}
            return (
                "A proof of this statement merges on the gate without a human reviewer: its "
                f"recorded catalog evidence scores {summary.get('score')} "
                f"({summary.get('letter')}), at or above the high grade (D-4 step 9, F14)."
            )
        if basis == "review":
            return (
                "A proof of this statement waits for a non-author's approving review on its pull "
                "request: the root has no counting signature and no catalog evidence at the high "
                "grade (D-4 step 9). Nothing beneath it waits for anyone: a hole, a crux, a "
                "skeleton or a variant merges on the gate (v3.20)."
            )
        if basis == "calibration":
            return (
                "Everything on this problem merges on the gate, its root included: it is a "
                "calibration target, a result already in the literature, and a proof of it "
                "settles no open conjecture (D-4 step 9, v3.20)."
            )
        return ""

    def evidence_section(self, tv: TargetView) -> str:
        """F14-R10: the catalog evidence for the root — score, letter and the reasons that sum to
        it, the registry history, misformalization issues and hazards — and each second
        formalization with its equivalence verdict. Every value from the graph is escaped."""
        e = tv.index_entry
        if "statement_evidence" not in e:  # an index older than v5
            return ""
        parts: list[str] = []
        doc = tv.evidence
        summary = e.get("statement_evidence")
        if doc is None or summary is None:
            parts.append(
                '<p class="evidence">No catalog evidence is recorded for this root (F14-R3).</p>'
            )
        else:
            catalog = doc["catalog"]
            standing = (
                "pinned to the root as it stands"
                if summary.get("current")
                else "recorded against an earlier statement, so it counts for nothing now"
            )
            reasons = "".join(f"<li>{esc(str(r))}</li>" for r in catalog.get("reasons") or [])
            history = doc.get("registry_history")
            history_line = (
                f" In the registry since {esc(str(history['first']))}, last changed "
                f"{esc(str(history['last']))}, {esc(str(history['commits']))} commits."
                if history
                else ""
            )
            issues = doc.get("misformalization") or []
            issue_line = (
                "No misformalization issue on record."
                if not issues
                else "Misformalization issues: "
                + "; ".join(
                    f"#{esc(str(i['number']))} {esc(str(i['state']))} ({esc(str(i['created']))})"
                    for i in issues
                )
                + "."
            )
            hazards = doc.get("hazards") or []
            hazard_line = (
                f" Wording hazards: {esc(', '.join(str(h) for h in hazards))}." if hazards else ""
            )
            parts.append(
                '<div class="evidence"><p class="label">Catalog evidence (F14): score '
                f"<strong>{esc(str(catalog['score']))}</strong> "
                f"({esc(str(catalog['letter']))}) for <code>{esc(str(catalog['key']))}</code>, "
                f"{esc(standing)}; recorded by {esc(str(doc['recorded_by']))} on "
                f"{esc(str(doc['date']))} from the catalog at "
                f"<code>{esc(str(catalog['network_commit'])[:12])}</code>.</p>"
                # F04-T43: a reason's "+2" is score points, not a count of attempts; said so,
                # it no longer reads against the attempts line below.
                f'<p class="reasons-head">Catalog score {esc(str(catalog["score"]))}: the '
                "reasons, in score points (not counts of attempts):</p>"
                f'<ul class="reasons">{reasons}</ul>'
                f"<p>{issue_line}{history_line}{hazard_line}</p></div>"
            )
        formalizations = e.get("formalizations") or []
        if formalizations:
            items = "".join(
                f"<li><code>{esc(str(f['name']))}</code>: equivalence with the root "
                + (
                    f"<strong>{esc(str(f['equivalence']))}</strong>"
                    if f.get("equivalence")
                    else "not run yet"
                )
                + (f" ({self.file_link(str(f['exhibit']))})" if f.get("exhibit") else "")
                + "</li>"
                for f in formalizations
            )
            parts.append(
                '<div class="formalizations"><p class="label">Second formalizations of this '
                "conjecture, kept outside the graph's nodes (D-9 layer 4). A proved equivalence is "
                f"kernel-checked evidence; a failure is never negative:</p><ul>{items}</ul></div>"
            )
        return "".join(parts)

    @staticmethod
    def fast_check(sha: str | None) -> str:
        """F13-R11: the hosted checker serving this target's Mathlib pin, from the network's
        configuration (``opn_gate.hosted``), never from the graph. The check is ``POST /check``;
        its answer carries no authority (D-4 v3.14)."""
        try:
            found = hosted.lookup(hosted.load(), sha)
        except hosted.MappingError:
            return "unknown: the hosted-checker mapping could not be read"
        if found is None or found.environment is None:
            if sha is None:
                return "none: no hosted environment serves a Lean-core-only target"
            return "none: no hosted environment serves this Mathlib pin"
        if found.exact:
            return f"{found.environment} on AXLE (exact)"
        return f"{found.environment} on AXLE (nearest: {found.note or 'not the same Mathlib'})"

    # --- F12-R14: what was checked, who signed, what was attempted, what moved upstream -------

    @staticmethod
    def pertinence(entry: dict[str, Any]) -> str:
        """D-30 v3.12: a related variant is pertinent only with its one signature."""
        relevance = entry.get("relevance")
        if not isinstance(relevance, dict):
            return ""
        if relevance.get("pertinent"):
            return (
                f' <span class="pertinent">pertinent to the target, signed by '
                f"{esc(str(relevance.get('signer')))} on {esc(str(relevance.get('date')))}</span>"
            )
        return ' <span class="note">not yet signed as pertinent to the target (D-30 v3.12)</span>'

    def qa_section(self, tv: TargetView) -> str:
        """The statement-QA state per subject and check, the signers, the counted attempts and
        the drift flag with its escaped upstream excerpt (F12-R14; D-9 v3.12, D-10 v3.12).

        A pre-F11 target (an index row without the F12 fields) says so and shows nothing else;
        every string from the graph or from upstream passes through ``esc`` (§7)."""
        e = tv.index_entry
        subjects = e.get("subjects") or []
        if "attempts" not in e:
            return "<p>No statement-QA record: this target predates the QA pass (F12).</p>"
        parts: list[str] = []
        first: dict[str, Any] = subjects[0] if subjects else {}
        checks: list[str] = list((first.get("qa") or {}).get("checks") or {})
        if not subjects:
            parts.append(
                "<p>No statement-QA record: this target has no curated record (F11), so the "
                "pass has no subject to check.</p>"
            )
        elif checks:
            head = "".join(f"<th>{esc(c)}</th>" for c in checks)
            rows: list[str] = []
            states: list[str] = []
            for s in subjects:
                qa = s.get("qa") or {}
                cells = "".join(
                    f'<td class="qa-{esc(str(qa.get("checks", {}).get(c) or "unrun"))}">'
                    f"{esc(str(qa.get('checks', {}).get(c) or '—'))}</td>"
                    for c in checks
                )
                state = "complete" if qa.get("complete") else "incomplete"
                if qa.get("stale"):
                    state += ", stale (the statement or the pin moved)"
                if qa.get("unrouted_findings"):
                    state += f"; {qa['unrouted_findings']} finding(s) await routing"
                signers = ", ".join(esc(str(n)) for n in s.get("signers") or []) or "none yet"
                rows.append(f"<tr><td>{esc(str(s['subject']))}</td>{cells}</tr>")
                states.append(
                    f"<li><strong>{esc(str(s['subject']))}</strong>: pass {esc(state)}; "
                    f"{esc(str(s['grade']))}; {s.get('signature_count', 0)} signature"
                    f"{'' if s.get('signature_count', 0) == 1 else 's'} ({signers})</li>"
                )
            parts.append(
                '<div class="table-wrap"><table class="qa"><thead><tr><th>Subject</th>'
                f"{head}</tr></thead><tbody>{''.join(rows)}</tbody></table></div>"
                f'<ul class="qa-state">{"".join(states)}</ul>'
            )
        attempts = e.get("attempts") or {}
        counted, recorded = attempts.get("counted", 0), attempts.get("recorded", 0)
        parts.append(
            f'<p class="attempts">Documented external attempts counted as evidence for the '
            f"statement (D-9): "
            f"<strong>{counted}</strong> against the statement as it stands"
            + (
                f"; {recorded - counted} recorded against an earlier revision no longer count."
                if recorded > counted
                else "."
            )
            + "</p>"
        )
        parts.append(self.evidence_section(tv))
        drift = e.get("drift")
        if not drift:
            parts.append('<p class="drift">No upstream drift on record (D-10 v3.12).</p>')
            return "".join(parts)
        record = next((r for r in tv.drift if r.name == drift.get("record")), None)
        kind, date = esc(str(drift.get("kind"))), esc(str(drift.get("date")))
        if drift.get("kind") == "upstream-edit":
            up = drift.get("upstream") or {}
            excerpt = "\n".join((record.diff or "").splitlines()[:40]) if record else ""
            parts.append(
                f'<div class="prose-block untrusted drift"><p class="label">Drift flag: '
                f"<strong>{kind}</strong> on {date} — the statement was imported from "
                f"{esc(str(up.get('repo')))} at {esc(str(up.get('pinned_commit', ''))[:12])} and "
                f"{esc(str(up.get('path')))} differs at head "
                f"{esc(str(up.get('head_commit', ''))[:12])}. Proving compute is frozen until a "
                f"curator acts (D-10 v3.12). Upstream text, untrusted:</p>"
                f'<pre class="diff">{esc(excerpt)}</pre></div>'
            )
        else:
            cite = drift.get("citation") or {}
            parts.append(
                f'<div class="prose-block untrusted drift"><p class="label">Drift flag: '
                f"<strong>{kind}</strong> on {date} — "
                f'<a href="{esc(str(cite.get("url")))}">{esc(str(cite.get("url")))}</a> lists the '
                f"problem as {esc(str(cite.get('status')))}; flagged for D-33 dormancy, the status "
                f"untouched. Source text, untrusted:</p>"
                f'<pre class="diff">{esc(str(cite.get("text", "")))}</pre></div>'
            )
        return "".join(parts)

    def node(self, nv: NodeView) -> str:
        """A statement's page (F04-T50, Q49): the record, read top down the way its panel reads.

        A header carrying the claim; the explainer's overview when one exists, its steps folded;
        how it was (or is being) proved, the outline and the Lean folded; what is known; work on
        it; and the record, each part closed, holding everything else. Beside it a column states
        each fact once: status, target, what it depends on and what uses it, the proof's merge,
        the checks it passed and who submitted it. Every link and anchor of the old page is kept;
        ``static/node.js`` opens a fold when a link lands inside one."""
        e = nv.graph_entry
        tid, nid = nv.target_id, nv.node_id
        # A node rendered outside a loaded site (never the case for a built one) stands in a
        # problem of its own, so the page states what the node carries and nothing more.
        tv = self.site.targets.get(tid) or TargetView(
            target_id=tid, graph={"root": nid}, index_entry={}, spec={}, nodes={nid: nv},
            approaches=(),
            note=None,
        )  # fmt: skip
        renders = [nv.statement_path, f"targets/{tid}/nodes/{nid}/META.yaml"]
        if nv.status == "proved" and e["proof_commit"] and nv.proof_path:
            renders.append(nv.proof_path)
        renders.extend(alt.path for alt in nv.alternates)
        if nv.attestation_path:
            renders.append(nv.attestation_path)
        if nv.explainer is not None:
            renders.append(nv.explainer.path)
            renders.extend(v.path for v in nv.signatures)
        renders.extend(self.gloss_renders(tv, nid))
        renders.extend(f.path for f in (nv.witness, nv.relation) if f is not None)
        if nv.superseded_record is not None:
            renders.append(nv.superseded_record)
        if nv.shelved is not None:  # F31-T11: the shelving record the note links
            renders.append(self.shelving_record_path(tv, nv))
        renders.extend(self.literature_renders(nv))  # F04-T38
        # F08-T36: the open claims the page links.
        renders.extend(
            f"targets/{tid}/nodes/{nid}/{c['file']}" for c in nv.open_claims if c.get("file")
        )
        for p in nv.partials:
            renders.append(p.file.path)
            if p.record_path is not None:
                renders.append(p.record_path)

        explainer = self.explainer_block(nv, anchors=self.outline_anchors(tv, nv), fold=True)
        has_explainer = 'data-block="explainer"' in explainer
        sections = []
        if has_explainer:
            sections.append(
                self.node_sec(
                    "explainer",
                    "Explainer",
                    self.in_review_slot("explainer") + explainer,
                    element_id="explainer",
                )
            )
        state = self.node_state(nv)
        sections.append(
            self.node_sec(
                "how",
                "How it was proved" if state == "proved" else "How it is being proved",
                self.node_how(tv, nv),
            )
        )
        known = [
            self.shelved_note(tv, nv),  # F31-T11: the shelving first, since it closes the work
            self.shelve_act(tv, nv),
            *self.known_parts(tv, nv),
            self.literature_act(tv, nv),  # F04-T54
            self.defect_claims_note(nv),
        ]
        if any(known):
            sections.append(self.node_sec("known", "What is known", "".join(known)))
        sections.append(
            self.node_sec("work", "Work on it", self.node_work(tv, nv, explainer, has_explainer))
        )
        sections.append(self.node_sec("record", "Record", self.node_record(tv, nv, has_explainer)))
        body = _template("node.html").substitute(
            node_id=esc(nid),
            target_id=esc(tid),
            target_href=esc(self.target_path(tid)),
            heading=self.node_heading(tv, nv),
            status=self.status_mark(nv.status, nv.cause)
            + self.lit_badge(nv)  # F04-T54
            + self.shelved_badge(nv),  # F31-T11
            role=self.panel_role(tv, nv, page=True),
            revision=self.revision_note(tid, nv, in_page=False),
            tutorial=(
                '<p class="cue">The tutorial node: permanently open and off the ledger (D-27).</p>'
                if nv.tutorial
                else ""
            ),
            claim=self.claim_block(tv, nv, page=True),
            in_review_gloss=self.in_review_slot("gloss"),
            facts=self.node_facts(tv, nv),
            sections="\n".join(sections),
        )
        # F19-T6: KaTeX is loaded only by a page that carries math, so a record page whose prose
        # has none stays script-free (F04-T13's rule for the statement record page).
        has_math = _MATH_CLASS_RE.search(body) is not None
        return self.page(
            nid,
            body,
            renders=list(dict.fromkeys(renders)),  # F20-T8: an explainer is listed once
            path=PROBLEMS_PATH,
            head=MATH_HEAD if has_math else "",
            script=(MATH_SCRIPTS if has_math else "")
            + NODE_SCRIPT
            + self.in_review_script(tid, nid)
            + self.literature_script(tv, nv)
            + self.shelve_script(tv, nv),  # F31-T11
        )

    # --- F04-T50 (Q49): the parts of a statement's page ----------------------------------------

    @staticmethod
    def node_sec(name: str, title: str, inner: str, *, element_id: str = "") -> str:
        """One section of a statement's page, closed by a comment naming it so the page's own
        tests can find where it ends."""
        ident = f' id="{esc(element_id)}"' if element_id else ""
        return (
            f'<section class="node-sec" data-section="{esc(name)}"{ident}>'
            f'<h2 class="kicker">{esc(title)}</h2>{inner}</section><!--/{esc(name)}-->'
        )

    @staticmethod
    def fold(summary: str, inner: str, *, element_id: str = "", cls: str = "fold") -> str:
        """A closed part of a statement's page: ``summary`` is HTML the caller escaped."""
        ident = f' id="{esc(element_id)}"' if element_id else ""
        return (
            f'<details class="{esc(cls)}"{ident}><summary>{summary}</summary>'
            f'<div class="fold-body">{inner}</div></details>'
        )

    @staticmethod
    def checks_words(doc: dict[str, Any]) -> str:
        """An attestation in a few words: its verdict and how many of its checks passed."""
        steps = list(doc.get("steps") or [])
        passed = sum(1 for s in steps if s.get("result") == "pass")
        return f"{doc.get('verdict')}, {passed} of {len(steps)} checks"

    def node_how(self, tv: TargetView, nv: NodeView) -> str:
        """How it was proved: one line naming the proof and its attestation (the merge commit is
        the facts column's), then the outline, the Lean, the split and any alternate proofs, each
        folded. Any other state: the panel's own section, its links going to statements' pages."""
        e = nv.graph_entry
        if nv.status == "proved" and nv.closure is not None and nv.proof_path is None:
            return self.closure_line(tv, nv)
        if nv.status == "proved" and not (e["proof_commit"] and nv.proof_path):
            # Contradictory but valid (R5): the page invents no link to a proof.
            return (
                '<p class="how-line">Proved, by its status on the record. No proof merged yet: '
                "the record names no proof commit, so no proof is shown.</p>"
            )
        if nv.status != "proved" or nv.proof_path is None:
            return self.how_block(tv, nv, page=True, revision=False)
        proof_path = nv.proof_path
        att = (
            " Its attestation, "
            + self.file_link(nv.attestation_path, label=Path(nv.attestation_path).stem)
            + ", records the gate&rsquo;s run."
            if nv.attestation_path
            else ""
        )
        parts = [
            f'<p class="how-line">Proved by {self.file_link(proof_path, label="Proof.lean")}, '
            f"checked by the kernel.{att}</p>"
        ]
        if e.get("trust_base") == "compiler":
            parts.append(
                '<p class="flag">This proof used <code>native_decide</code> under a recorded '
                "waiver: its trust base is the compiler, not the kernel (D-4).</p>"
            )
        if nv.proof is not None and nv.proof.mismatched:
            # Q17: the bytes disagree with the attested hash, so they are not shown at all
            # — a page that prints unverified Lean under a passing verdict is worse than a
            # page that says it cannot. The rest of the record still renders.
            parts.append(
                '<p class="flag">The <code>Proof.lean</code> in this checkout is not the '
                "file the attestation covers: its sha256 is "
                f"<code>{esc(nv.proof.content_hash[:12])}</code> and the attestation names "
                f"<code>{esc(str(nv.proof.attested_hash)[:12])}</code>. Its text is "
                f"withheld here; the file itself is "
                f"{self.file_link(proof_path, commit=self.proof_file_commit(nv))}.</p>"
            )
        elif nv.proof is not None:
            outline, source = self.proof_parts(tv, nv, nv.proof)
            if outline:
                parts.append(self.fold("The proof step by step (outline)", outline))
            parts.append(self.fold("The proof in Lean (<code>Proof.lean</code>)", source))
        split = self.split_blocks(tv, nv, page=True)
        if split:
            n = sum(1 for d in e.get("decompositions") or [] if isinstance(d, dict))
            parts.append(
                self.fold(f"How it was split ({n})" if n > 1 else "How it was split", split)
            )
        if nv.alternates:
            parts.append(
                self.fold(
                    f"Alternate proofs ({len(nv.alternates)})",
                    self.alternates_block(nv, heading=False),
                )
            )
        return "".join(parts)

    def node_work(self, tv: TargetView, nv: NodeView, explainer: str, has_explainer: bool) -> str:
        """Work on it: why a claim cannot take it, the plans and approach records, the one thing
        to do next, and where to go from here."""
        why_not = self.node_not_claimable(nv)
        parts = [why_not, *self.work_parts(tv, nv)]
        state = self.node_state(nv)
        if state == "open" and not why_not:  # a page that says "not claimable" offers no claim
            parts.append(
                f'<p><a class="btn btn-primary" href="{GUIDE_HREF}">'
                "Work on this statement →</a></p>"
            )
        elif state == HARDER:  # F27-T15 (D-25 v3.52): say why there is no claim to make
            parts.append(
                f'<p class="cue">Not offered: every route through this statement is '
                f"{self.term(HARDER)} than another, so a claim on it is refused. A proof of it "
                "is still accepted.</p>"
            )
        elif state == NEEDS_WITNESS:
            parts.append(
                '<p><a class="btn btn-primary" href="#witness">Supply a witness →</a> Its slot '
                "is open; the witness is in the record below.</p>"
            )
        elif nv.status == "proved" and not has_explainer:
            # The invitation stands where the work is; it carries the page's #explainer anchor.
            parts.append(
                f'<div id="explainer">{self.in_review_slot("explainer")}{explainer}</div>'
                f'<p><a class="btn btn-primary" href="{GLOSS_GUIDE_HREF}">Write the explainer →'
                "</a></p>"
            )
        graph = f"{self.target_path(nv.target_id)}#node={nv.node_id}"
        parts.append(
            f'<p class="wayfinding">{self.wayfinding()} · '
            f'<a href="{esc(graph)}">See it in the problem&rsquo;s graph →</a></p>'
        )
        return "".join(parts)

    def node_record(self, tv: TargetView, nv: NodeView, has_explainer: bool) -> str:
        """The record: every part of the statement's record the page shows, each closed and named
        by one line, the empty ones left out."""
        e, nid = nv.graph_entry, nv.node_id
        origin = esc(e["origin"]) + (f" ({esc(e['relation'])})" if e["relation"] else "")
        subject = tv.gloss_subject("statement", node=nid)
        versions = sum(len(c.versions) for c in subject.chains) if subject is not None else 0
        words = (
            f"its words ({versions} version{'s' if versions != 1 else ''})"
            if versions
            else "no words yet"
        )
        parts = [
            self.fold(
                f"Statement: the Lean file and {words}",
                f"{self.statement_label(tv, nv)}"
                f'<pre class="lean statement st-{esc(nv.status)}">'
                f"{esc(nv.statement.rstrip(chr(10)))}</pre>{sorry_note(nv.statement)}"
                + self.gloss_slot(tv, "statement", f"nodes/{nid}/Statement.lean", node=nid)
                + f"<p>Rendered from {self.file_link(nv.statement_path)}. Origin: {origin}.</p>",
                element_id=STATEMENT_WORDS_ID,
                cls="fold rec",
            )
        ]
        if nv.deps or nv.lemmas:
            n = len(nv.deps)
            parts.append(
                self.fold(
                    (f"Depends on ({n}), each in words" if n else "Depends on: none")
                    + (f"; lemmas it may use ({len(nv.lemmas)})" if nv.lemmas else ""),
                    self.deps_list(tv, nv) + self.lemmas_list(tv, nv),
                    cls="fold rec",
                )
            )
        if nv.attestation is not None and nv.attestation_path is not None:
            parts.append(
                self.fold(
                    f"Attestation: {esc(self.checks_words(nv.attestation))}",
                    '<div class="attestation-block" data-block="attestation">'
                    + self.kernel_label(nv, what="the gate&rsquo;s record of the run")
                    + self.attestation_block(nv)
                    + "</div>",
                    element_id="attestation",
                    cls="fold rec",
                )
            )
        elif any(p.attestation_path for p in nv.partials):
            parts.append(
                self.fold(
                    "Attestation: none of a proof",
                    self.attestation_block(nv),
                    element_id="attestation",
                    cls="fold rec",
                )
            )
        if nv.witness is not None:
            slot = " — its slot is open" if nv.witness_open else ""
            parts.append(
                self.fold(
                    f"Witness{slot}", self.witness_block(nv), element_id="witness", cls="fold rec"
                )
            )
        if nv.relation is not None:
            parts.append(
                self.fold(
                    "Relation to the problem&rsquo;s statement",
                    self.relation_block(tv, nv, heading=False),
                    cls="fold rec",
                )
            )
        attempts = nv.attempts
        if attempts.count or nv.partials:
            hist = ", ".join(
                f"{k} {v}" for k, v in sorted(attempts.failure_class_histogram.items())
            )
            refuted = ", ".join(attempts.refuted_route_classes)
            parts.append(
                self.fold(
                    f"Attempts ({attempts.count})",
                    f"<p>{attempts.count} recorded. Routes refuted: {esc(refuted or 'none')}. "
                    f"Failure classes: {esc(hist or 'none')}.</p>{self.partials_block(nv)}",
                    element_id="attempts",
                    cls="fold rec",
                )
            )
        if nv.annexes:
            annexes = "".join(
                self.untrusted_block(
                    "untrusted",
                    a,
                    what="annex (D-31)",
                    math=True,
                    provenance=self.provenance(
                        "untrusted", "an annex (D-31): an informal argument, not a proof."
                    ),
                    block="annex",
                    element_id=annex_anchor(a),
                )
                for a in nv.annexes
            )
            parts.append(
                self.fold(f"Annexes ({len(nv.annexes)}), in full", annexes, cls="fold rec")
            )
        if nv.acknowledgments:
            ack_label = self.provenance(
                "untrusted", "the prover&rsquo;s justification for a finding."
            )
            acks = "".join(
                f'<div class="prose-block untrusted" data-block="acknowledgment">{ack_label}'
                f'<p class="label">Untrusted: acknowledgment '
                f"of a <code>{esc(a.get('checker', ''))}</code> finding at "
                f"<code>{esc(a.get('location', ''))}</code></p>"
                f'<div class="prose">{prose.render(a.get("justification", ""))}</div></div>'
                for a in nv.acknowledgments
            )
            parts.append(
                self.fold(
                    f"Acknowledged findings ({len(nv.acknowledgments)})", acks, cls="fold rec"
                )
            )
        cue = "" if has_explainer or nv.status == "proved" else self.explainer_block(nv)
        reading = (
            f'<div id="explainer">{self.in_review_slot("explainer")}{cue}</div>' if cue else ""
        ) + f'<p><a href="{READING_HREF}">How to read a statement&rsquo;s page →</a></p>'
        parts.append(self.fold("How to read this page", reading, cls="fold rec"))
        return f'<div class="record-list">{"".join(parts)}</div>'

    def node_facts(self, tv: TargetView, nv: NodeView) -> str:
        """The facts column: each fact about the statement once, linked to where it is recorded."""
        e, tid, nid = nv.graph_entry, nv.target_id, nv.node_id
        state = self.node_state(nv)

        def links(ids: list[str]) -> str:
            return ", ".join(self.node_link(tid, x) for x in ids) or "none"

        used_by = [
            other for other, ov in tv.nodes.items() if nid in ov.deps and ov.status != "superseded"
        ]
        rows = [
            ("status", f"{self.dot(self.dot_state(state))}{esc(self.state_label(state))}"),
            ("target", f'<a href="{esc(self.target_path(tid))}">{esc(tid)}</a>'),
            ("depends on", links(list(nv.deps))),
        ]
        if nv.lemmas:
            rows.append(("lemmas", links([lemma.node for lemma in nv.lemmas])))
        rows += [("used by", links(used_by)), ("attempts", esc(self.attempts_words(nv)))]
        doc = nv.attestation
        if nv.status == "proved" and e["proof_commit"] and nv.proof_path:
            rows.append(("proof", self.proof_fact(nv, nv.proof_path)))
        elif doc is None and not any(p.attestation_path for p in nv.partials):
            rows.append(("proof", "none merged"))
        if nv.status == "proved" and doc is None:  # contradictory but valid (R5): say so
            rows.append(("checked", "no attestation on record"))
        if doc is not None and nv.attestation_path is not None:
            rows.append(
                ("checked", self.file_link(nv.attestation_path, label=self.checks_words(doc)))
            )
            who = doc.get("submitter")
            rows.append(("submitter", f"<code>{esc(who)}</code>" if who else "not recorded"))
        origin = esc(e["origin"]) + (f" ({esc(e['relation'])})" if e["relation"] else "")
        rows += [
            ("origin", origin),
            (
                "mathlib",
                esc(str(tv.index_entry.get("mathlib_sha") or "")[:12] or "Lean core only"),
            ),
            ("statement hash", f"<code>{esc(str(e.get('statement_hash', ''))[:12])}</code>"),
        ]
        items = "".join(f"<dt>{k}</dt><dd>{v}</dd>" for k, v in rows)
        return (
            '<aside class="node-facts card"><span class="kicker">Facts</span>'
            f'<dl class="facts-list">{items}</dl></aside>'
        )

    def in_review_slot(self, kind: str) -> str:
        """F22-T19 (request E): an empty, hidden slot the words-in-review script fills with the
        open pull requests carrying ``kind`` (``gloss`` or ``explainer``) for this node; nothing
        when the site has no service address to ask."""
        if not self.api_url:
            return ""
        return f'<div class="in-review" data-in-review="{esc(kind)}" hidden></div>'

    def in_review_script(self, target_id: str, node_id: str) -> str:
        """F22-T19: the script that reads the service's open listing for this node. The address
        is the site's configured one (``config.Settings.api_url``), never a template's; the
        graph repository is passed so a pull request is linked only when it is on it."""
        if not self.api_url:
            return ""
        return (
            f'<script src="/in-review.js" data-api="{esc(self.api_url)}" '
            f'data-target="{esc(target_id)}" data-node="{esc(node_id)}" '
            f'data-repo="{esc(self.repo_url)}"></script>'
        )

    def proof_text(self, tv: TargetView | None, nv: NodeView, lean: LeanFile) -> str:
        """The proof's outline (F19-T7, R9) above its source: the outline of these very bytes,
        when the products carry one; without one, the source alone, as before outlines."""
        return "".join(self.proof_parts(tv, nv, lean))

    def proof_parts(self, tv: TargetView | None, nv: NodeView, lean: LeanFile) -> tuple[str, str]:
        """``proof_text``'s two parts, the outline ("" without one) and the source, so a page can
        fold each on its own (F04-T50)."""
        commit = self.proof_file_commit(nv)
        doc = self.outline_of(tv, nv.node_id, lean) if tv is not None and lean.verified else None
        outline = (
            self.outline_section(
                tv,
                doc,
                lean,
                label=self.kernel_label(nv, what="an outline of the attested proof below"),
                commit=commit,
            )
            if tv is not None and doc is not None
            else ""
        )
        return outline, self.lean_artifact(
            lean,
            what="Proof.lean",
            provenance=(
                "its sha256 is the <code>artifact_hash</code> of the attestation below, "
                "so these are the bytes the gate checked."
                if lean.verified
                else "no attestation names a hash for these bytes."
            ),
            label=(
                self.kernel_label(nv, what="these bytes are the ones its attestation names")
                if lean.verified
                else self.provenance("unchecked", "no attestation names these bytes.")
            ),
            block="proof",
        )

    def explainer_block(
        self, nv: NodeView, *, anchors: frozenset[str] = frozenset(), fold: bool = False
    ) -> str:
        """The explainer, or the cue in its place. T20: the cue invited "an account of this
        proof" on statements with no proof; an explainer needs a merged proof (D-3), so only a
        proved statement is invited, and told how one arrives.

        F20-T8 (R14): every chain ``glosses.json`` lists shows its current version and history; an
        explainer no chain lists (one filed before F20 under a name that is not its hash) renders
        exactly as before. ``anchors`` are the artifact hashes whose outline the page draws."""
        tv = self.site.targets.get(nv.target_id)
        chained, listed = self.explainer_chains(tv, nv, anchors=anchors, fold=fold)
        legacy = nv.explainer is not None and Path(nv.explainer.path).stem not in listed
        if chained and not legacy:
            return chained
        if nv.explainer is not None and legacy:
            unlisted = replace(
                nv, signatures=tuple(s for s in nv.signatures if s.explainer not in listed)
            )
            return (
                chained
                + self.vouched_lines(unlisted)
                + self.untrusted_block(
                    "unverified",
                    nv.explainer,
                    what="explainer",
                    math=True,
                    provenance=self.explainer_label(nv, nv.explainer),
                    block="explainer",
                )
            )
        if nv.status == "proved":
            return (
                '<p class="cue">No explainer yet. This proof written as a journal would print it, '
                "labelled unverified, is the next thing a writer could add, by pull request "
                f'(D-3, D-36; <a href="{GUIDE_HREF}">the guide</a> shows how).</p>'
            )
        return (
            '<p class="cue">No explainer yet. An explainer is a merged proof written as a journal '
            "would print it, so there is nothing to explain until this statement is proved "
            "(D-3).</p>"
        )

    def wayfinding(self) -> str:
        """T20: a statement's page leads to the guide and, where the site knows the service, to
        the pull requests in flight (a link: the policy forbids the page fetching them)."""
        links_ = [f'<a href="{GUIDE_HREF}">How to contribute →</a>']
        if self.api_url:
            links_.append(
                f'<a href="{esc(self.api_url + SUBMISSIONS_PATH)}">Pull requests in flight ↗</a>'
            )
        return " · ".join(links_)

    def node_not_claimable(self, nv: NodeView) -> str:
        """F04-T10: a node a claim could take (F03-Q8) under a target that is not claimable says
        so on its own page, in the target's reasons. A node whose target has no index row (never
        the case for a loaded site) says nothing, since there is no record to state."""
        tv = self.site.targets.get(nv.target_id)
        if tv is None or nv.status not in CLAIMABLE_STATUSES:
            return ""
        if self.open_beneath(tv):
            return ""  # D-33 v3.20: the root's being settled closes nothing beneath it
        block = self.why_not_claimable(tv, detail=False)
        return f"{block}\n" if block else ""

    def claims_note(self) -> str:
        """T9: a claim count on the site is the committed products' snapshot (D-36), not the live
        count the api overlays (F05-R10). Name the commit the products were rendered from, and
        link the service's live claims when the site's config names the service (C6); without
        it, say so and draw no link (C7). Since F04-T12 the Problems page carries it as its
        footer note, beside the sentence naming ``frontier.json``."""
        at = str(self.site.frontier.get("rendered_from") or self.site.commit)
        if self.api_url:
            live = (
                f'the service\'s <a href="{esc(self.api_url + CLAIMS_PATH)}">{esc(CLAIMS_PATH)}</a>'
            )
        else:
            live = f"the service's <code>{esc(CLAIMS_PATH)}</code> (this build names no service)"
        return (
            '<span class="claims-note">Claims are a snapshot from the products at '
            f"<code>{esc(at[:12])}</code>: a claim made or released since then is not counted "
            f"here. The live count is {live}.</span>"
        )

    def contributors(self) -> str:
        """F34-T9 (R10-R12): stewards, then the people who bring agents, then the full ledger,
        folded. Nobody is ranked: people are in order of their newest entry, never of a count
        (D-19, D-25), and every number on the page is read from the record."""
        contributions = ledgermod.contributions(self.site.root)
        renders = [f"ledger/{identity}.json" for identity in sorted(contributions)]
        body = _template("contributors.html").substitute(
            stewards=self.contributors_stewards(),
            people=self.people_section(contributions),
            ledger=self.ledger_section(contributions),
        )
        script = '<script src="/contributors.js"></script>' if contributions else ""
        return self.page(
            "Contributors", body, renders=renders, path="/contributors/", script=script
        )

    def is_test_identity(self, identity: str) -> bool:
        return any(fnmatch.fnmatchcase(identity, p) for p in self.test_identities)

    def contributors_stewards(self) -> str:
        """R10: each steward once, from the records the problem pages read, with every problem they
        hold and its stage mark, and how and when they were admitted to each."""
        held: dict[str, list[tuple[TargetView, dict[str, Any]]]] = {}
        for _tid, tv in sorted(self.site.targets.items()):
            for s in tv.stewards:
                held.setdefault(str(s["login"]), []).append((tv, s))
        cards = []
        for login, rows in sorted(held.items(), key=lambda kv: kv[0].casefold()):
            first = rows[0][1]
            problems = "".join(
                f'<li><a class="mono" href="{esc(self.target_path(tv.target_id))}">'
                f"{esc(tv.target_id)}</a>{self.stage_mark(tv)}"
                f'<span class="muted">{self.admitted(tv, s).strip()}'
                + (f" · since {esc(str(s['since']))}" if s.get("since") else "")
                + "</span></li>"
                for tv, s in rows
            )
            cards.append(
                f'<article class="steward-card" data-steward="{esc(login)}">'
                f"<h3>{self.steward_link(first)}</h3>"
                f'<p class="muted">GitHub · <code>{esc(login)}</code></p>'
                f'<ul class="held">{problems}</ul></article>'
            )
        n = len(self.needs_steward())
        need = (
            '<article class="steward-card need">'
            f"<h3>{n} problem{'' if n == 1 else 's'} need a steward</h3>"
            "<p>No Lean needed. Sign in with GitHub, tick one box, and your name goes on the "
            'problem.</p><p><a href="/steward/">Steward a problem →</a></p></article>'
            if n
            else ""
        )
        if not cards:
            cards.append('<p class="cue">No problem has a steward yet.</p>')
        return f'<div class="steward-cards">{"".join(cards)}{need}</div>'

    def people_section(self, contributions: dict[str, list[dict[str, Any]]]) -> str:
        """R10, R11, R23 (D-19 v3.51 (iii)): one card per operator, newest activity first. An
        identity an operator record names, or whose display name carries a GitHub login another
        identity's also carries, is listed under that person; any other identity stands alone. A
        test run is never folded into a person: it keeps its own card, held back (R12)."""
        named = ledgermod.operators(self.site.root)
        records = namesmod.latest(self.site.root)
        by_github: dict[str, list[str]] = {}
        for pseudonym, rec in sorted(records.items()):
            if rec.github:
                by_github.setdefault(rec.github, []).append(pseudonym)
        groups: dict[str, list[str]] = {}
        for identity in contributions:
            if self.is_test_identity(identity):
                key = identity
            elif identity in named:
                key = named[identity]
            elif records.get(identity) and records[identity].github:
                login = str(records[identity].github)
                key = by_github[login][0] if len(by_github[login]) > 1 else identity
            else:
                key = identity
            groups.setdefault(key, []).append(identity)
        cards = []
        for key, members in groups.items():
            entries = [e for m in members for e in contributions[m]]
            dates = [str(e.get("date", ""))[:10] for e in entries]
            cards.append((max(dates, default=""), key, members, entries))
        cards.sort(key=lambda c: (c[0], c[1]), reverse=True)
        shown = [
            self.person_card(key, entries, last, members=members, record=records.get(key))
            for last, key, members, entries in cards
        ]
        if not shown:
            return (
                "<p>No ledger files exist yet: nothing has been credited. The first merged proof "
                "and the first postmortem will start the ledger.</p>"
            )
        tests = sum(1 for _l, key, _m, _e in cards if self.is_test_identity(key))
        toggle = (
            '<p class="people-tools" data-tools hidden><label><input type="checkbox" '
            f"data-show-tests> Show test runs ({tests})</label></p>"
            if tests
            else ""
        )
        return f'{toggle}<div class="people">{"".join(shown)}</div>'

    def person_card(
        self,
        identity: str,
        entries: list[dict[str, Any]],
        last: str,
        *,
        members: list[str] | None = None,
        record: namesmod.Record | None = None,
    ) -> str:
        """R11, R23: a sentence of counts by ledger line, the tools, the problems, and the
        identities the card holds; the display name and GitHub login the operator published."""
        test = self.is_test_identity(identity)
        live = [e for e in entries if e.get("status") != "revoked"]
        tally = {"proof": 0, "partial": 0, "statement": 0, "attempts": 0, "other": 0}
        for e in live:
            line = str(e.get("line", ""))
            if line == "proof" and str(e.get("artifact", "")).endswith(PARTIAL_SUFFIX):
                tally["partial"] += 1
            elif line in tally:
                tally[line] += 1
            else:
                tally["other"] += 1
        words = []
        for key, one, many in (
            ("proof", "proof", "proofs"),
            ("partial", "partial proof", "partial proofs"),
            ("statement", "statement", "statements"),
            ("attempts", "failed attempt kept", "failed attempts kept"),
            ("other", "other contribution", "other contributions"),
        ):
            if tally[key]:
                words.append(f"{tally[key]} {one if tally[key] == 1 else many}")
        targets = sorted({str(e.get("target", "")) for e in live if e.get("target")})
        sentence = (
            (", ".join(words[:-1]) + " and " + words[-1] if len(words) > 1 else words[0])
            if words
            else "Nothing credited now"
        ) + f", on {len(targets)} problem{'' if len(targets) == 1 else 's'}."
        models: dict[str, int] = {}
        frameworks: dict[str, int] = {}
        for e in live:
            a = e.get("automation") or {}
            for m in a.get("models") or []:
                key = canonical_model(str(m))
                models[key] = models.get(key, 0) + 1
            if a.get("framework"):
                key = canonical_framework(str(a["framework"]))
                frameworks[key] = frameworks.get(key, 0) + 1
        chips = "".join(
            f'<span class="chip-tool">{esc(name)} · {n}</span>'
            for name, n in sorted({**frameworks, **models}.items(), key=lambda kv: kv[0].casefold())
        )
        tools = (
            f'<p class="kicker">Tools used — agents are tools, the person is credited</p>'
            f'<p class="tools">{chips}</p>'
            if chips
            else ""
        )
        worked = " ".join(
            f'<a class="mono" href="{esc(self.target_path(tid))}">{esc(tid)}</a>'
            for tid in targets
            if tid in self.site.targets
        )
        hidden = ' data-test="1" hidden' if test else ""
        others = sorted(m for m in (members or [identity]) if m != identity)
        github = record.github if record is not None else None
        if github is None and others:
            logins = {r.github for m in others if (r := namesmod.latest(self.site.root).get(m))}
            github = next(iter(sorted(x for x in logins if x)), None)
        title = record.name if record is not None and record.name else identity
        who = [f"GitHub · <code>{esc(github)}</code>"] if github else []
        if title != identity:
            who.append(f"<code>{esc(identity)}</code>")
        held = (
            '<details class="identities"><summary>Identities '
            f"({len(others) + 1})</summary><p>"
            + ", ".join(f"<code>{esc(m)}</code>" for m in [identity, *others])
            + "</p></details>"
            if others
            else ""
        )
        return (
            f'<article class="person" data-operator="{esc(identity)}" data-last="{esc(last)}"'
            f"{hidden}><h3>{esc(title)}</h3>"
            + (f'<p class="muted">{" · ".join(who)}</p>' if who else "")
            + f'<p class="muted">active to {esc(last)}'
            + (" · a test run" if test else "")
            + "</p>"
            f'<p class="tally">{esc(sentence)}</p>{tools}'
            + (f'<p class="kicker">Worked on</p><p class="worked">{worked}</p>' if worked else "")
            + held
            + "</article>"
        )

    def ledger_section(self, contributions: dict[str, list[dict[str, Any]]]) -> str:
        """R10: every entry, in a closed fold: date, identity, line, statement, artifact, models;
        a revoked entry stays listed and says so (D-18). The script searches and pages it."""
        rows = []
        for identity, entries in sorted(contributions.items()):
            for e in entries:
                rows.append((str(e.get("date", "")), identity, e))
        rows.sort(key=lambda r: (r[0], r[1]), reverse=True)
        body = "".join(self._ledger_row(identity, e) for _d, identity, e in rows)
        return (
            '<details class="ledger-fold"><summary><span class="ledger-title">The full ledger'
            f'</span> <span class="muted">{len(rows)} entries · one per contribution, each linked '
            "to what earned it · revoked entries stay listed</span></summary>"
            '<p class="ledger-tools"><label>Search the ledger <input class="input" type="search" '
            'name="ledger-q" placeholder="identity, statement, model"></label></p>'
            '<div class="table-wrap"><table class="ledger"><thead><tr><th>Date</th>'
            "<th>Identity</th><th>Line</th><th>Statement</th><th>Artifact</th><th>Models</th>"
            f"</tr></thead><tbody>{body}</tbody></table></div></details>"
        )

    def _ledger_row(self, identity: str, entry: dict[str, Any]) -> str:
        """One ledger entry. A revoked entry stays listed and says so (D-18)."""
        target, node = str(entry.get("target", "")), str(entry.get("node", ""))
        artifact = str(entry.get("artifact", ""))
        path = f"targets/{target}/nodes/{node}/{artifact}"
        revoked = entry.get("status") == "revoked"
        line = esc(str(entry.get("line", "")))
        if artifact.endswith(PARTIAL_SUFFIX):
            # T20: the ledger's *line* is the credit category, and a partial earns on the proof
            # line (ledger.MERGE_LINES); the artifact says what was merged.
            line = "partial proof"
        if revoked:
            line += ' <span class="status status-revoked">revoked</span>'
        models = ", ".join(
            canonical_model(str(m)) for m in ((entry.get("automation") or {}).get("models") or [])
        ) or str(entry.get("tooling", "undeclared"))  # escaped once, in the cell below
        # The post-merge job commits a merge's holes and ledger line before the products that list
        # them, and asks for a deploy of that commit: a node on the record with no page yet is
        # named, not linked. A node that is not on the record keeps its link, which is refused.
        tv = self.site.targets.get(target)
        listed = tv is not None and node in tv.nodes
        pending = (
            not listed
            and (self.site.root / "targets" / target / "nodes" / node / "META.yaml").is_file()
        )
        statement = f"<code>{esc(node)}</code>" if pending else self.node_link(target, node)
        return (
            f'<tr data-identity="{esc(identity)}"><td>{esc(str(entry.get("date", ""))[:10])}</td>'
            f"<td>{esc(identity)}</td><td>{line}</td>"
            f"<td>{statement}</td>"
            f"<td>{self.file_link(path)}</td>"
            f"<td>{esc(models)}</td></tr>"
        )

    def docs(self) -> tuple[str, dict[str, str]]:
        """F34-T6 (R8): Docs as one page per topic, each with the sidebar; ``/docs/`` the landing.

        AGENTS.md is no longer copied into any page (F04-Q6 gives way, F34-Q6): it is served whole
        at ``/AGENTS.md`` and linked. The decisions document and the human-funnel documents keep
        their own pages (R9, Q4; F10-R9)."""
        extra: dict[str, str] = {}
        if self.decisions_doc is not None and self.decisions_doc.is_file():
            raw = self.decisions_doc.read_text(encoding="utf-8")
            styles = "\n".join(m.group(1) for m in _STYLE_RE.finditer(raw))
            page = _STYLE_RE.sub("", _STRIP_RE.sub("", raw))
            page = page.replace(
                "</head>", '<link rel="stylesheet" href="/docs/decisions.css">\n</head>', 1
            )
            extra["docs/architecture-decisions.html"] = page
            extra["docs/decisions.css"] = styles
        agents_md = self.site.root / "AGENTS.md"
        if agents_md.is_file():
            extra["AGENTS.md"] = agents_md.read_text(encoding="utf-8")
        funnel: list[tuple[str, str, str]] = []
        for path in sorted(FUNNEL_DOCS.glob("*.md")):
            title, summary = document_head(path.read_text(encoding="utf-8"))
            rel = f"docs/{path.stem}.html"
            doc = prose.render_document(path.read_text(encoding="utf-8"))
            extra[rel] = self.page(title, doc, renders=[], **self.math_frame(doc))
            funnel.append((f"/{rel}", title, summary))
        bodies = self.docs_bodies(funnel)
        pages = [
            (slug, title, why) for _g, entries in DOCS_GROUPS for slug, title, _f, why in entries
        ]
        internal = [e for e in pages if not e[0].startswith("/")]
        landing = ""
        for i, (slug, title, why) in enumerate(internal):
            prev_ = internal[i - 1] if i > 0 else None
            next_ = internal[i + 1] if i + 1 < len(internal) else None
            html = self.docs_page(slug, title, bodies[slug], why, (prev_, next_))
            if slug:
                extra[f"docs/{slug}/index.html"] = html
            else:
                landing = html
        # F34-T10 (Q13): the search index, written at build — as JSON, and as a same-origin
        # script docs.js loads, since the site's policy lets a page connect only to the service
        index = json.dumps(
            {"pages": [self.docs_index_entry(s, t, bodies[s]) for s, t, _w in internal]},
            ensure_ascii=False,
            separators=(",", ":"),
        )
        extra["docs/search.json"] = index
        extra["docs/search-index.js"] = f"window.OPN_DOCS_INDEX = {index.replace('</', '<\\/')};\n"
        return landing, extra

    def docs_index_entry(self, slug: str, title: str, body: str) -> dict[str, Any]:
        """One Docs page in the search index: its address, title and group, each heading that
        has an anchor, and its text as a reader sees it."""
        group = next(g for g, entries in DOCS_GROUPS if any(e[0] == slug for e in entries))
        headings = [
            {"id": m.group(2), "text": " ".join(unescape(_TAG_RE.sub("", m.group(3))).split())}
            for m in re.finditer(r'<h([23]) id="([^"]+)"[^>]*>(.*?)</h\1>', body, re.S)
        ]
        text = " ".join(unescape(_TAG_RE.sub(" ", body)).split())
        return {
            "href": self.docs_href(slug),
            "title": title,
            "group": group,
            "headings": headings,
            "text": text,
        }

    def docs_listed(self, slug: str) -> bool:
        """A page elsewhere is listed only when this build has it: the decisions document is
        copied only when the build was given it (R9, Q4)."""
        if slug == "/docs/architecture-decisions.html":
            return self.decisions_doc is not None and self.decisions_doc.is_file()
        return True

    def docs_href(self, slug: str) -> str:
        if slug == "/AGENTS.md":
            return self.agents_href
        return slug if slug.startswith("/") else (f"/docs/{slug}/" if slug else "/docs/")

    def docs_side(self, current: str) -> str:
        """The sidebar: every group and page, the current one marked."""
        out = []
        for group, entries in DOCS_GROUPS:
            items = "".join(
                f'<li><a href="{esc(self.docs_href(slug))}"'
                + (' aria-current="page"' if slug == current else "")
                + f">{esc(title)}{' ↗' if slug.startswith('/') else ''}</a></li>"
                for slug, title, _f, _w in entries
                if self.docs_listed(slug)
            )
            out.append(f'<p class="docs-group">{esc(group)}</p><ul>{items}</ul>')
        return "".join(out)

    def docs_page(
        self,
        slug: str,
        title: str,
        body: str,
        why: str,
        around: tuple[tuple[str, str, str] | None, tuple[str, str, str] | None],
    ) -> str:
        """One docs page in the frame: sidebar, breadcrumb, heading, body, previous and next, and
        the decisions it rests on at its foot, once (handoff §3.3)."""
        prev_, next_ = around
        # F34-T7 (R6): the decisions a page rests on are named once, at its foot
        # (the error-code reference shows the catalog verbatim, as /errors.json does: F34-Q23)
        body, moved = move_codes(body) if slug != "errors" else (body, [])
        named = [d.strip() for d in why.split(",") if d.strip()]
        named += [d for d in moved if d not in named]
        why = ", ".join(sorted(named, key=lambda d: int(d.split("-")[1])))
        group = next(g for g, entries in DOCS_GROUPS if any(e[0] == slug for e in entries))
        crumb = "" if not slug else f" / {esc(group)} / {esc(title)}"
        links = []
        if prev_ is not None:
            links.append(
                f'<a class="prev" href="{esc(self.docs_href(prev_[0]))}"><span>Previous</span>'
                f"{esc(prev_[1])}</a>"
            )
        if next_ is not None:
            links.append(
                f'<a class="next" href="{esc(self.docs_href(next_[0]))}"><span>Next</span>'
                f"{esc(next_[1])}</a>"
            )
        prevnext = f'<nav class="prevnext" aria-label="Pages">{"".join(links)}</nav>'
        foot = (
            f'<p class="docs-foot">Protocol: decision{"s" if "," in why else ""} {esc(why)}, in '
            '<a href="/docs/architecture-decisions.html">the architecture decisions</a>.</p>'
            if why
            else ""
        )
        frame = _template("docs-page.html").substitute(
            side=self.docs_side(slug),
            crumb=crumb,
            title=esc(title),
            body=body,
            prevnext=prevnext,
            foot=foot,
        )
        # the graph files the page shows: the licence page its LICENSE and DCO (R9), every page
        # the AGENTS.md it links
        names = ("LICENSE", "DCO") if slug == "licence" else ("AGENTS.md",)
        renders = [n for n in names if (self.site.root / n).is_file()]
        frame_parts = self.math_frame(frame)
        # F34-T10: Docs search, drawn by docs.js; the sidebar is the way round without it
        frame_parts["script"] = frame_parts.get("script", "") + '<script src="/docs.js"></script>'
        return self.page(
            "Docs" if not slug else title,
            frame,
            renders=renders,
            path="/docs/",
            **frame_parts,
        )

    def docs_bodies(self, funnel: list[tuple[str, str, str]]) -> dict[str, str]:
        """Each page's body, from its template or built here."""
        mcp = f"{self.api_url}/mcp" if self.api_url else "$OPN_API/mcp"
        api_sentence = (
            f"for the live network it is <code>{esc(self.api_url)}</code>."
            if self.api_url
            else "this build names no service, so set it to the one you use."
        )
        leiden_rows = "".join(
            f"<tr><td>{esc(objection)}</td><td>{esc(does)}</td><td>{esc(gap)}</td></tr>"
            for objection, does, gap in LEIDEN_ROWS
        )
        glossary_rows = "".join(
            f"<tr><td>{esc(label)}</td><td>{esc(meaning)}</td><td><code>{esc(proto)}</code></td></tr>"
            for _key, label, meaning, proto in self.words["glossary"]
        )
        values = {
            "steward_lead": esc(self.words["docs_steward"]),
            "step_down_consequence": esc(self.words["docs_step_down"]),
            "commitment": esc(steward.COMMITMENT),
            "proposal_url": esc(self.proposal_url),
            "leiden_rows": leiden_rows,
            "glossary_rows": glossary_rows,
            "states": self.states(),
            "reading_labels": "".join(
                f"<tr><td>{esc(PROVENANCE[key])}</td><td>{esc(meaning)}</td></tr>"
                for key, meaning in READING_LABELS
            ),
            "gloss_guide_href": esc(GLOSS_GUIDE_HREF),
            "mcp_command": esc(f"claude mcp add --transport http open-proof-network {mcp}"),
            "api_sentence": api_sentence,
            "index": self.docs_index(funnel),
            "agents_href": esc(self.agents_href),
            "explainer_affirmation": esc(explainers.AFFIRMATION),
        }
        bodies: dict[str, str] = {}
        for _g, entries in DOCS_GROUPS:
            for slug, _title, template, _why in entries:
                if template is not None:
                    bodies[slug] = _template(template).safe_substitute(values)
        bodies["connect"] = self.connectors()
        bodies["routes"] = self.routes_reference()
        bodies["errors"] = self.errors_reference()
        bodies["licence"] = self.licence_words()
        return bodies

    def routes_reference(self) -> str:
        """F34-T8 (R9): every route the service is built from (``opn_api.routes.ROUTES``, a table
        with no dependencies of its own), so the page cannot drift from the service."""
        from opn_api import routes as api_routes  # noqa: PLC0415 — the build's one api import

        rows = "".join(
            f'<tr data-route="{esc(r.method)} {esc(r.path)}" '
            f'data-token="{"yes" if r.authenticated else "no"}">'
            f"<td><code>{esc(r.method)}</code></td><td><code>{esc(r.path)}</code></td>"
            f"<td>{ROUTE_NEEDS.get(r.label, 'a token' if r.authenticated else 'none')}</td></tr>"
            for r in sorted(api_routes.ROUTES, key=lambda r: (r.path, r.method))
        )
        return (
            '<p class="lead">Every route the service answers, generated from the table the '
            "service itself is built from.</p>"
            "<p><code>GET $OPN_API/</code> answers the same list with what each route is for, and "
            "<code>GET $OPN_API/llms.txt</code> is the short form for an agent that knows only the "
            "address. Through MCP the same operations are three tools: <code>search</code> finds "
            "an operation by what it does, <code>read</code> runs a read and <code>write</code> a "
            "write. This list is <code>read</code> with <code>list_routes</code>. "
            "Each identity's writes are rate-limited; a refusal is "
            "<code>429</code> with a <code>Retry-After</code>, and the limits in force are in "
            "<code>GET $OPN_API/info.json</code> (<code>read</code> with "
            "<code>server_info</code>).</p>"
            '<div class="table-wrap"><table class="compare routes-ref"><thead><tr>'
            "<th>Method</th><th>Path</th><th>Needs</th></tr></thead>"
            f"<tbody>{rows}</tbody></table></div>"
        )

    @staticmethod
    def errors_reference() -> str:
        """F34-T8 (R9): every error code the gate and the service answer, from the catalog
        ``GET /errors.json`` serves (``opn_gate.codes``), each with what to do and an id."""
        from opn_gate import codes  # noqa: PLC0415

        by_source = {"gate": "The gate", "api": "The service", "both": "Both"}
        parts = [
            '<p class="lead">Every code a refusal can carry, what it means and what to do, '
            "generated from the catalog the gate and the service read. "
            "<code>GET $OPN_API/errors.json</code> serves the same table; through MCP, "
            "<code>read</code> with <code>list_error_codes</code> answers one code's row when "
            "given its <code>code</code>.</p>"
        ]
        for source, heading in by_source.items():
            rows = "".join(
                f'<tr id="code-{esc(code)}"><td><code>{esc(code)}</code></td>'
                f"<td>{esc(row.meaning)}</td><td>{esc(row.remedy)}</td></tr>"
                for code, row in sorted(codes.CATALOG.items())
                if row.source == source
            )
            parts.append(
                f"<h2>{esc(heading)}</h2>"
                '<div class="table-wrap"><table class="compare errors-ref"><thead><tr>'
                "<th>Code</th><th>What it means</th><th>What to do</th></tr></thead>"
                f"<tbody>{rows}</tbody></table></div>"
            )
        return "".join(parts)

    def docs_index(self, funnel: list[tuple[str, str, str]]) -> str:
        """The landing's list of every page by group. Each old anchor of the single page is the id
        of the link to the page that holds it now (R8, ``DOCS_OLD_ANCHORS``)."""
        ids: dict[str, list[str]] = {}
        for old, slug in DOCS_OLD_ANCHORS.items():
            ids.setdefault(slug, []).append(old)
        groups = []
        if not self.docs_listed("/docs/architecture-decisions.html"):
            groups.append(
                "<p>The architecture decisions document is not available in this build.</p>"
            )
        for group, entries in DOCS_GROUPS:
            items = []
            for slug, title, _f, _w in entries:
                if not slug or not self.docs_listed(slug):
                    continue
                anchors = ids.get(slug, [])
                lead = f' id="{esc(anchors[0])}"' if anchors else ""
                more = "".join(f'<span id="{esc(a)}"></span>' for a in anchors[1:])
                items.append(
                    f'<li{lead}>{more}<a href="{esc(self.docs_href(slug))}">{esc(title)}</a></li>'
                )
            if group == "Reference":
                items.extend(
                    f'<li><a href="{esc(href)}">{esc(title)}</a></li>' for href, title, _s in funnel
                )
            if items:  # the landing does not list itself
                groups.append(f'<h3>{esc(group)}</h3><ul class="docs-index">{"".join(items)}</ul>')
        return "".join(groups)

    def licence_words(self) -> str:
        """F25-R17 (D-23 v3.37): the two licences by name, then whatever text the graph carries."""
        parts = [
            "<p>The code is Apache-2.0 and the non-code record — statements, proofs, prose, "
            "attestations and every other record — is CDLA-Permissive-2.0: "
            "<code>LICENSE</code> at the graph root names the first, <code>NOTICE</code> beside "
            "it the second, and the sign-off text names both. Annex prose carries the licence "
            f"its author chose: {', '.join(esc(x) for x in ANNEX_LICENCES)}.</p>"
        ]
        for name, what in (("LICENSE", "license"), ("DCO", "sign-off (DCO)")):
            path = self.site.root / name
            if path.is_file():
                text = path.read_text(encoding="utf-8")
                parts.append(f'<h3>{esc(name)}</h3><pre class="prose">{esc(text)}</pre>')
            elif name == "LICENSE":
                # The rule above is the decision's; this line says what the build found.
                parts.append(
                    "<p>This build found no <code>LICENSE</code> file in the graph: the licence "
                    "is the decision's until the file lands (D-23).</p>"
                )
            elif self.api_url:
                # T20: the page said no sign-off text existed while the service refused a token
                # without one. The text is the service's, so the page links it, never copies it.
                parts.append(
                    "<p>Sign-off: a token is issued only against the Developer Certificate of "
                    f'Origin the service serves at <a href="{esc(self.api_url + DCO_PATH)}">'
                    "/dco.json ↗</a>, and every commit the service makes for a contributor "
                    "carries their sign-off (D-23). No copy is committed to the graph.</p>"
                )
            else:
                parts.append(
                    f"<p>No {what} text is committed to the graph; the service serves the text a "
                    "token is issued against (D-23).</p>"
                )
        return "".join(parts)

    def connectors(self) -> str:
        """F16-R3, AC6: one card per harness in the connector registry, alphabetical (D-1: no
        order of preference), each snippet filled with this build's service URL. An entry shows a
        version only for a level-2 run that passed (R10); until then it says so."""
        registry = clients.load()
        mcp_url = f"{self.api_url}/mcp" if self.api_url else "$OPN_API/mcp"
        cards = []
        for entry in sorted(registry.entries, key=lambda e: e.name.lower()):
            if entry.verified is not None:
                status = f"Tested with {esc(entry.verified.version)} on {esc(entry.verified.date)}."
            else:
                status = "Not yet verified against the harness itself."
            for rule, why in sorted(entry.profile.known_over.items()):
                status += f" Known limit ({esc(rule)}): {esc(why)}"
            snippets = []
            for r in clients.render(registry, entry, mcp_url):
                where = f" <code>{esc(r.path)}</code> ({esc(r.scope)})" if r.path else ""
                snippets.append(
                    f'<p class="snippet-title">{esc(r.title)}{where}</p>'
                    f'<pre class="snippet"><code>{esc(r.text.rstrip())}</code></pre>'
                )
            headless = clients.render_headless(registry, entry, mcp_url, "…")
            cards.append(
                f'<section class="connector" id="connector-{esc(entry.id)}">'
                f"<h3>{esc(entry.name)} <code>{esc(entry.id)}</code></h3>"
                f'<p class="connector-status">{status}</p>'
                f"<p>{esc(entry.instructions)}</p>"
                + "".join(snippets)
                + '<p class="snippet-title">Headless</p>'
                f'<pre class="snippet"><code>{esc(headless)}</code></pre>'
                f"<p>{esc(entry.approve)}</p></section>"
            )
        prover = (
            '<section class="connector" id="connector-opn-prove"><h3>Your own prover '
            "<code>opn-prove</code></h3><p>For a prover that takes a Lean file with "
            "<code>sorry</code> and returns a proof (an open-weight model you run): "
            "one Python file, standard library only, that exports a node as the self-contained "
            "file the network's fast check sees, runs any command as the prover, turns its answer "
            "into the node's <code>Proof.lean</code> or refuses with the reason, and submits it "
            "(F17). Its harness id is <code>opn-prove/&lt;backend&gt;</code>. Two presets stand in "
            "for the command: <code>whole-file</code> for any OpenAI-compatible endpoint "
            "serving an open-weight prover, and <code>aristotle</code> for Harmonic's hosted "
            "prover, which is out of service: since November 2026 Aristotle no longer takes Lean "
            "written by others.</p>"
            '<p class="snippet-title">Download it from this site and check it (<code>OPN_SITE'
            '</code> is this site\'s address)</p><pre class="snippet"><code>'
            f"curl -fsSO &quot;$OPN_SITE/{PROVE_PATH}&quot;\n"
            f"curl -fsS &quot;$OPN_SITE/{PROVE_SUMS}&quot; | sha256sum -c -</code></pre>"
            '<p class="snippet-title">Hand a node to your prover</p><pre class="snippet"><code>'
            "python3 opn_prove.py export --graph &quot;$GRAPH&quot; --node &lt;node&gt; "
            "--out problem.lean\n"
            "python3 opn_prove.py run --problem problem.lean --answer answer.txt -- "
            "&lt;your prover&gt; {problem} {answer}\n"
            "python3 opn_prove.py import --graph &quot;$GRAPH&quot; --node &lt;node&gt; "
            "answer.txt\n"
            "OPN_TOKEN=… python3 opn_prove.py submit --api &quot;$OPN_API&quot; --graph "
            "&quot;$GRAPH&quot; --node &lt;node&gt; Proof.lean --model &lt;model&gt;</code></pre>"
            f'<p><a href="/{PROVE_PATH}">opn_prove.py</a> · '
            f'<a href="/{PROVE_SUMS}">SHA256SUMS.txt</a></p></section>'
        )
        tools = (
            '<h2 id="tools"><span class="sec">1</span> What the server offers</h2>'
            f"<p>The server at <code>{esc(mcp_url)}</code> has three tools over every operation "
            "the service has. Each operation stands for a route of the service or a file of the "
            "graph, so nothing can be done only through MCP (D-28).</p><ul>"
            "<li><code>search</code> finds operations. With no arguments it lists every one with "
            "its kind (read or write), the arguments it takes and the route it stands for; with a "
            "<code>query</code> it returns the best matches in full; with <code>operations</code> "
            "it returns the ones you name.</li>"
            "<li><code>read</code> runs a read operation. Reads need no token, except the three "
            "that read your own records: <code>list_my_claims</code>, "
            "<code>get_my_submissions</code> and <code>get_check</code>.</li>"
            "<li><code>write</code> runs a write operation, with your token on the connection. "
            "Three need none, because they come before a token: <code>get_token</code>, "
            "<code>check_lean</code>, and <code>precheck_submission</code> on the tutorial "
            "statement.</li></ul>"
            "<p>A call names the operation and its arguments:</p>"
            '<pre class="snippet"><code>search {"query": "claim a statement"}\n'
            'read {"operation": "list_frontier", "arguments": {}}\n'
            'write {"operation": "claim_node", "arguments": {"node_id": "erdos-257--h2"}}'
            "</code></pre>"
            "<p>The large reads answer a page at a time: pass an answer's <code>next</code> back "
            "as <code>cursor</code>, or <code>full: true</code> for the whole document the route "
            "serves.</p><p>A refusal is marked <code>isError</code> and comes in one of two "
            "shapes. When the route itself refused, a write answers the route's own answer as "
            "<code>{status, body}</code>, the error code in <code>body.error</code>. Otherwise the "
            "answer is <code>{error, message, source}</code>, where <code>source</code> says where "
            "the problem lies: <code>graph</code> (a node or file the record does not have yet), "
            "<code>service</code>, or <code>adapter</code> (the call itself, such as an unknown "
            "operation or a missing argument). <code>read</code> with "
            "<code>list_error_codes</code> explains any code.</p>"
            '<p id="permissions"><strong>Permissions.</strong> Let <code>search</code> and '
            "<code>read</code> run without asking: they change nothing and are marked read-only "
            "(<code>readOnlyHint</code>). Keep <code>write</code> asking, or approve it for an "
            "unattended run: every write acts under your pseudonym.</p>"
            "<p>A client built against the earlier named tools, one per operation, finds them at "
            f"<code>{esc(mcp_url)}?surface=v1</code> for a transition window.</p>"
            '<h2 id="harnesses"><span class="sec">2</span> Your harness</h2>'
        )
        return (
            tools
            + "<p>Any MCP client reaches the same tools; these are the harnesses the network tests "
            "a connector for, generated from the tooling repository's "
            "<code>gate/clients/registry.yaml</code>. None is preferred and none is required: "
            "the gate cannot tell them apart (D-1). Writes carry your token as "
            f"<code>Authorization: Bearer ${esc(registry.token_env)}</code>; most harnesses read "
            "headers only when they start, so export the variable after <code>get_token</code> "
            "and restart. Declare the harness's id as <code>tooling.harness</code> when you "
            "submit; it is recorded, never checked (D-23).</p>" + "".join(cards) + prover
        )

    def states(self) -> str:
        """F04-T21 (Q23): the Docs section that draws how a statement and a problem change state
        and names the action behind each arrow. The drawings are inline SVG in the template; the
        two keys are built here so each item is the same hover card the graph key and the
        Problems page use, and a definition keeps its one home (Q14)."""
        statement_key = "".join(self.term(k, dot=True) for k in STATE_MAP_STATEMENT_KEYS)
        problem_key = "".join(
            self.hover(esc(word), esc(self.words["status_defs"][word]), classes="tag")
            for word in STATE_MAP_PROBLEM_KEYS
        )
        return _template("states.html").substitute(
            statement_key=statement_key,
            problem_key=problem_key,
            steward_consequence=esc(self.words["states_steward"]),
        )

    def alternates_block(self, nv: NodeView, *, heading: bool = True) -> str:
        """D-25 v3.13: every later proof of the node, each linked at the commit that merged it.
        Empty when there is none, so a node without alternates renders exactly as before.
        ``heading=False`` leaves the heading to a fold that names them (F04-T50)."""
        if not nv.alternates:
            return ""
        items = []
        for alt in nv.alternates:
            merged = (
                f" merged in <code>{esc(alt.merge_commit[:12])}</code>" if alt.merge_commit else ""
            )
            by = f" by <code>{esc(alt.submitter)}</code>" if alt.submitter else ""
            link = self.file_link(alt.path, commit=alt.merge_commit)
            items.append(f"<li>{link}{merged}{by}</li>")
        return (
            ("\n<h2>Alternate proofs</h2>\n" if heading else "")
            + "<p>Later proofs of the same statement, kept beside the first because a different "
            "proof can carry a different insight (D-25). Each passed the gate as a proof does; "
            "none changes this node's status or credit.</p>\n"
            f"<ul>{''.join(items)}</ul>"
        )

    def attestation_block(self, nv: NodeView) -> str:
        doc = nv.attestation
        if doc is None or nv.attestation_path is None:
            # F04-T35: a merged partial has an attestation of this node that proves nothing
            # (F03-Q7), so "nothing has been merged" would be false beside it.
            merged = [p for p in nv.partials if p.attestation_path is not None]
            if not merged:
                return "<p>No attestation: nothing has been merged for this statement.</p>"
            links = ", ".join(self.file_link(p.attestation_path or "") for p in merged)
            return (
                "<p>No proof of this statement has been merged. "
                f"A partial assembly merged under {links}: it records an attempt, not a proof "
                "(see Attempts below).</p>"
            )
        steps = "".join(
            f"<tr><td>{esc(s['step'])}</td><td>{esc(s['name'])}</td>"
            f'<td class="result-{esc(s["result"])}">{esc(s["result"])}</td></tr>'
            for s in doc["steps"]
        )
        review = doc.get("review") or {}
        reviewer = review.get("reviewer") or (
            f"none needed ({review.get('kind')})" if review.get("kind") else "not recorded"
        )
        # F04-T35: who submitted the proof is the attestation's own fact; an older one says none.
        who = doc.get("submitter")
        return _template("attestation.html").substitute(
            submitter=f"<code>{esc(who)}</code>" if who else "not recorded",
            link=self.file_link(nv.attestation_path),
            verdict=esc(doc["verdict"]),
            mathlib=esc(doc["mathlib_sha"] or "none (Lean core only)"),
            toolchain=esc(doc["lean_toolchain"]),
            toolchain_hash=esc(doc["toolchain_hash"] or "unresolved"),
            reviewer=esc(reviewer),
            steps=steps,
        )

    # -- the mathematics itself (F04-T15; R14) -------------------------------------------------

    def lean_artifact(  # noqa: PLR0913 — one argument per fact the figure states
        self,
        lean: LeanFile,
        *,
        what: str,
        provenance: str,
        label: str = "",
        block: str = "",
        pre_class: str = "",
    ) -> str:
        """A Lean artifact's own text on the page, with what is known about those bytes.

        ``provenance`` is HTML the caller has already escaped. The sentence differs per artifact
        because only a proof's bytes are attested (``artifact_hash``): a witness and a partial
        have no hash anywhere in the protocol, so their callers are unable to claim one. ``label``
        is the block's F19-R11 provenance line and ``block`` its kind, both from the caller;
        ``pre_class`` names a file that takes a gloss (F20-T8), whose slot follows the figure.
        """
        text = esc(lean.text.rstrip("\n"))
        kind = f' data-block="{esc(block)}"' if block else ""
        pre = f"lean {esc(pre_class)}" if pre_class else "lean"
        return (
            f'<figure class="artifact"{kind}>{label}<figcaption class="artifact-cap">'
            f"{esc(what)} — {provenance} Rendered from {self.file_link(lean.path)}, "
            f"sha256 <code>{esc(lean.content_hash[:12])}</code>.</figcaption>"
            f'<pre class="{pre}">{text}</pre></figure>'
        )

    @staticmethod
    def gloss_renders(
        tv: TargetView | None, node: str | None, *, kinds: tuple[str, ...] | None = None
    ) -> list[str]:
        """R2: the gloss and explainer files a page shows for one node (or, ``None``, the
        target's definition modules), their signatures, and the product listing them; ``kinds``
        narrows to the subjects the page prints."""
        if tv is None or not tv.subjects:
            return []
        found = [f"targets/{tv.target_id}/glosses.json"]
        for s in tv.subjects:
            if s.node != node or (kinds is not None and s.kind not in kinds):
                continue
            for c in s.chains:
                for v in c.versions:
                    found.append(v.path)
                    found.extend(path for _s, _d, path in v.signers)
        return found

    def relation_block(self, tv: TargetView | None, nv: NodeView, *, heading: bool = True) -> str:
        """F20-T8 (R13): a variant's ``Relation.lean`` — the implication to or from the root the
        gate checked when the variant was admitted (D-30) — with its gloss."""
        if nv.relation is None:
            return ""
        return (
            ("\n<h2>Relation</h2>\n" if heading else "")
            + self.lean_artifact(
                nv.relation,
                what="Relation.lean",
                provenance="the implication between this variant and the problem&rsquo;s "
                "statement, checked by the gate when the variant was admitted and immutable "
                "after (D-30).",
                label=self.provenance(
                    "kernel", "checked at admission (D-30); no proof of the node is implied."
                ),
                block="relation",
                pre_class="relation",
            )
            + self.gloss_slot(tv, "relation", f"nodes/{nv.node_id}/Relation.lean", node=nv.node_id)
        )

    # -- provenance labels (F19-R11) and proof outlines (F19-R9) -------------------------------

    @staticmethod
    def provenance(kind: str, detail: str = "") -> str:
        """A block's provenance line: the kind's words in text, then ``detail`` (HTML the caller
        escaped). Never colour alone (R11, requirement B)."""
        rest = f" — {detail}" if detail else ""
        return (
            f'<p class="block-label" data-provenance="{esc(kind)}">'
            f"<strong>{esc(PROVENANCE[kind])}</strong>{rest}</p>"
        )

    def proof_file_commit(self, nv: NodeView) -> str | None:
        """The commit a link to the node's ``Proof.lean`` names (F32-Q13): its proof's merge
        commit, which brought the file — except for a hole born proved (its record's
        ``carried_by`` is set, F32-R5), whose merge commit holds only the parent's assembly and
        the carried ``.proof`` file; the bot commit after it writes the hole's ``Proof.lean``,
        and the products cannot name that commit, being rendered into it. Such a link names the
        page's own rendered commit: the products read the hole proved from that tree, so the
        file is there (F03-Q7), with the bytes it was born with, since no submission may modify
        a ``Proof.lean``. ``None`` (the rendered commit too) when the record names no merge."""
        if nv.carried_from is not None:
            return self.site.commit
        return str(nv.graph_entry.get("proof_commit") or "") or None

    def proof_fact(self, nv: NodeView, proof_path: str) -> str:
        """The facts column's ``proof`` row: ``Proof.lean`` at the commit that merged it,
        labelled by that commit; for a hole born proved, the file at the rendered commit and the
        merge that proved it beside the parent whose partial carried the proof (F32-Q13)."""
        commit = str(nv.graph_entry["proof_commit"])
        link_at = self.proof_file_commit(nv)
        if nv.carried_from is None:
            return self.file_link(proof_path, commit=link_at, label=commit[:12])
        return (
            f"{self.file_link(proof_path, commit=link_at, label='Proof.lean')}, carried by a "
            f"partial of {self.node_link(nv.target_id, nv.carried_from)} merged in "
            f"<code>{esc(commit[:12])}</code>"
        )

    def kernel_label(self, nv: NodeView, *, what: str) -> str:
        """The kernel's label for a node's proof: its attestation and the merge it covers."""
        att = self.file_link(nv.attestation_path) if nv.attestation_path else "its attestation"
        commit = str(nv.graph_entry.get("proof_commit") or "")
        merged = f", merge commit <code>{esc(commit[:12])}</code>" if commit else ""
        return self.provenance("kernel", f"{what}: {att}{merged}.")

    def statement_label(self, tv: TargetView | None, nv: NodeView) -> str:
        """R11: a root statement says its statement-QA state and signers; any other statement
        says that only a problem's root is audited for fidelity (D-9), so its words are its Lean.
        "Audited" is said only once a pass is complete or someone has signed."""
        if tv is None or nv.node_id != tv.root:
            return self.provenance(
                "unaudited",
                "only a problem&rsquo;s root statement is audited for fidelity (D-9); the kernel "
                "checks a proof against this Lean as written.",
            )
        subjects = list(tv.index_entry.get("subjects") or [])
        grade = str(tv.index_entry.get("fidelity") or "not graded")
        if not subjects:
            return self.provenance(
                "unaudited", f"fidelity {esc(grade)}; no statement-QA record for this problem."
            )
        s = next((x for x in subjects if x.get("subject") == "root"), subjects[0])
        qa = s.get("qa") or {}
        signers = [str(n) for n in s.get("signers") or []]
        state = "complete" if qa.get("complete") else "incomplete"
        if qa.get("stale"):
            state += ", stale"
        words = f"fidelity {esc(str(s.get('grade') or grade))}; QA pass {esc(state)}; " + (
            f"signed by {esc(', '.join(signers))}." if signers else "no signer yet."
        )
        audited = bool(qa.get("complete")) or bool(signers)
        return self.provenance("audited" if audited else "unaudited", words)

    def explainer_label(self, nv: NodeView, explainer: Prose) -> str:
        """R11 (D-3): an explainer's author, drafting model and signer, as text."""
        # F22-T17 (14): the drafting model is named once, on the block's own label line.
        parts = [f"by {esc(explainer.author)}" if explainer.author else "author not recorded"]
        stem = Path(explainer.path).stem  # an explainer's file name is its hash (F15-R8)
        signed = [v for v in nv.signatures if v.explainer == stem]
        parts.append(
            "signed by " + ", ".join(f"{esc(v.signer)} ({esc(v.date)})" for v in signed)
            if signed
            else "no one has signed it"
        )
        return self.provenance("unverified", "; ".join(parts) + ".")

    def outline_of(
        self, tv: TargetView, node_id: str, lean: LeanFile | None
    ) -> dict[str, Any] | None:
        """F19-T7: the outline of exactly these bytes of this node, when the products carry one.

        Keyed by the bytes' own hash, so an outline of any other version of the file — an older
        proof, a different alternate — can never stand beside these lines."""
        if lean is None:
            return None
        doc = tv.outlines.get(lean.content_hash)
        return doc if doc is not None and doc.get("node") == node_id else None

    def outline_section(  # noqa: PLR0913 — one argument per fact the section states
        self,
        tv: TargetView,
        doc: dict[str, Any],
        lean: LeanFile,
        *,
        label: str,
        commit: str | None,
        folded: bool = False,
    ) -> str:
        """R9: the outline as a tree of native ``<details>``, above the source it outlines.

        ``label`` is the block's provenance line (R11). Unfolded, a top-level step is open unless
        automation closed it; ``folded`` (the reading view, R8) leaves every step closed, so the
        page shows the top-level steps alone."""
        steps = list(doc["steps"])
        key = str(doc["artifact"]["hash"])[:12]
        lines = lean.text.splitlines()
        items = "".join(
            self.outline_step(tv, s, lines, lean.path, commit, key=key, depth=0, folded=folded)
            for s in steps
        )
        single = (
            '<p class="cue">The proof is a single term: its outline is that one step.</p>'
            # F22-T14: ``close`` is a tactic proof's closing tactics, a term step of its own;
            # an outline of that step alone is not a proof that is one term.
            if len(steps) == 1 and steps[0]["kind"] == "term" and steps[0]["id"] != "close"
            else ""
        )
        gate = esc(str(doc["gate"])[:12])
        return (
            f'<section class="proof-outline" data-block="outline" data-artifact="{esc(key)}">'
            f'{label}<p class="cue">Outline of <code>{esc(lean.path.rsplit("/", 1)[-1])}</code>, '
            f"extracted by the gate at <code>{gate}</code> from the proof&rsquo;s elaboration: "
            "each step is a claim the proof establishes and the goal it leaves. Open a step for "
            "what it uses and its Lean lines.</p>"
            f'{single}<ol class="po-steps">{items}</ol></section>'
        )

    @staticmethod
    def step_unreliable(step: dict[str, Any]) -> bool:
        """R3: a step any of whose printed texts did not read back is shown as its lines only."""
        texts = [step.get("claim")]
        goal = step.get("goal")
        if goal:
            texts.append(goal["target"])
            texts.extend(h["type"] for h in goal["hypotheses"])
        return any(t is not None and t["printed"] == "unreliable" for t in texts)

    @staticmethod
    def printed(t: dict[str, Any]) -> str:
        cut = ' <span class="po-cut">(truncated)</span>' if t.get("truncated") else ""
        return esc(t["text"]) + cut

    def outline_step(  # noqa: PLR0913 — the step and where it sits
        self,
        tv: TargetView,
        step: dict[str, Any],
        lines: list[str],
        path: str,
        commit: str | None,
        *,
        key: str,
        depth: int,
        folded: bool,
    ) -> str:
        """One step: its id, kind and claim in the summary; its goal, what it uses, its hole's
        node and its Lean lines in the body; its children nested beneath."""
        sid, kind = str(step["id"]), str(step["kind"])
        closed = step["closed_by"]
        routine = closed["kind"] == "automation"
        unreliable = self.step_unreliable(step)
        children = "".join(
            self.outline_step(tv, c, lines, path, commit, key=key, depth=depth + 1, folded=folded)
            for c in step["children"]
        )
        nested = f'<ol class="po-steps">{children}</ol>' if children else ""
        head = (
            f'<code class="po-id">{esc(sid)}</code>{lean_name(sid, step)} '
            f'<span class="po-kind">{esc(kind)}</span>'
        )
        source = self.step_source(step["span"], lines, path, commit)
        if unreliable:
            summary = (
                f'{head} <span class="po-note">printed form did not read back: shown as its '
                "Lean lines only</span>"
            )
            body = source + nested
        else:
            claim = step.get("claim")
            if claim is not None:
                summary = f'{head} <code class="po-claim">{self.printed(claim)}</code>'
            elif step.get("name"):
                summary = f'{head} <code class="po-claim">{esc(step["name"])}</code>'
            else:
                summary = head
            if routine:
                tactics = ", ".join(str(t) for t in closed["tactics"])
                summary += (
                    f' <span class="po-routine">routine: {esc(tactics or "automation")}</span>'
                )
            if closed["kind"] == "hole":
                summary += ' <span class="po-note">hole</span>'
            body = (
                self.step_goal(step)
                + self.step_uses(tv, step)
                + self.step_hole(tv, step)
                + f'<details class="po-lean"><summary>Lean, {self.span_words(step["span"])}'
                f"</summary>{source}</details>" + nested
            )
        opened = not folded and depth == 0 and not routine
        classes = f"po-step po-{kind}" + (" po-is-routine" if routine else "")
        classes += " po-is-unreliable" if unreliable else ""
        return (
            f'<li class="{esc(classes)}" id="po-{esc(key)}-{esc(sid)}" data-step="{esc(sid)}">'
            f"<details{' open' if opened else ''}><summary>{summary}</summary>"
            f'<div class="po-body">{body}</div></details></li>'
        )

    @staticmethod
    def span_words(span: dict[str, Any]) -> str:
        start, end = int(span["start_line"]), int(span["end_line"])
        return f"line {start}" if start == end else f"lines {start}&ndash;{end}"

    def step_source(
        self, span: dict[str, Any], lines: list[str], path: str, commit: str | None
    ) -> str:
        """A step's own lines from the file on the page, and the same lines at the merge commit.
        A span the file does not hold is said, not guessed at (C7)."""
        start, end = int(span["start_line"]), int(span["end_line"])
        at = commit or self.site.commit
        url = f"{self.repo_url}/blob/{at}/{path}#L{start}-L{end}"
        link = (
            f'<p class="po-at"><a class="file" href="{esc(url)}">{esc(path)}, '
            f"{self.span_words(span)} at <code>{esc(at[:12])}</code> ↗</a></p>"
        )
        if not 1 <= start <= end <= len(lines):
            return (
                f'<p class="flag">The outline places this step at {self.span_words(span)}, '
                f"which the file does not hold.</p>{link}"
            )
        text = "\n".join(lines[start - 1 : end])
        return f'<pre class="lean">{esc(text)}</pre>{link}'

    def step_goal(self, step: dict[str, Any]) -> str:
        goal = step.get("goal")
        if goal is None:
            return '<p class="po-goal">Closes the goal.</p>'
        hyps = ", ".join(
            f"<code>{esc(h['name'])} : {self.printed(h['type'])}</code>" for h in goal["hypotheses"]
        )
        added = f", with {hyps}" if hyps else ""
        return (
            f'<p class="po-goal">Leaves <code class="po-claim">{self.printed(goal["target"])}'
            f"</code>{added}.</p>"
        )

    def step_uses(self, tv: TargetView, step: dict[str, Any]) -> str:
        """What a step uses: statements of this problem (linked), definitions, and Mathlib or
        core constants — each with its docstring sentence as a card a keyboard reaches and its
        Stacks or Kerodon tag as text, never a link off the site (F19-Q6)."""
        uses = step["uses"]
        parts: list[str] = []
        if uses["nodes"]:
            parts.append(
                "statements "
                + ", ".join(
                    self.node_link(tv.target_id, str(n)) if str(n) in tv.nodes else esc(n)
                    for n in uses["nodes"]
                )
            )
        if uses["defs"]:
            parts.append("definitions " + ", ".join(f"<code>{esc(d)}</code>" for d in uses["defs"]))
        consts = []
        for c in uses["mathlib"]:
            name = f"<code>{esc(c['name'])}</code>"
            # F22-T17 (15): a docstring is Markdown; its code spans and emphasis render.
            doc = prose.words_inline(str(c["doc"])) if c.get("doc") else ""
            shown = self.hover(name, doc, classes="const") if doc else name
            tags = "".join(
                f' <span class="po-tag">{esc(str(t["database"]).capitalize())} {esc(t["tag"])}'
                "</span>"
                for t in c["tags"]
            )
            consts.append(shown + tags)
        if consts:
            parts.append("library " + ", ".join(consts))
        return f'<p class="po-uses">Uses {"; ".join(parts)}.</p>' if parts else ""

    def step_hole(self, tv: TargetView, step: dict[str, Any]) -> str:
        """A partial's ``sorry`` step: the node it became (F18's decompositions), linked."""
        if step["closed_by"]["kind"] != "hole":
            return ""
        child = step.get("child_node")
        nv = tv.nodes.get(str(child)) if child else None
        if nv is None:
            return '<p class="po-hole">Left open as a hole; no statement on the record for it.</p>'
        state = self.node_state(nv)
        return (
            '<p class="po-hole">Left open as a hole; its statement is '
            f"{self.node_link(tv.target_id, nv.node_id)} "
            f"({self.dot(self.dot_state(state))}{esc(self.state_label(state))}).</p>"
        )

    # -- the reading view (F19-T8; R8, R10, R11) ------------------------------------------------

    @staticmethod
    def reading_path(target_id: str, entry: dict[str, Any]) -> str:
        """A proof's reading view, named by its artifact hash so its address survives the record
        gaining another proof (the list's index would shift)."""
        return f"{PROBLEMS_PATH}{target_id}/proofs/{str(entry['artifact_hash'])[:12]}/"

    @staticmethod
    def proof_record(tv: TargetView, node_id: str, digest: str | None) -> dict[str, Any] | None:
        """A node's merged proof as ``graph.json`` lists it: the one with ``digest`` when given
        and listed, else its first (``Proof.lean``), as F18's drawing reads a closure."""
        row = next((n for n in tv.graph["nodes"] if n["node_id"] == node_id), None)
        records = list((row or {}).get("proofs") or [])
        own = [r for r in records if digest is not None and r["artifact_hash"] == digest]
        found = (own or records or [None])[0]
        return dict(found) if isinstance(found, dict) else None

    def reading_order(self, tv: TargetView, entry: dict[str, Any]) -> list[str]:
        """R8: the closure with dependencies before dependents, ties in record order.

        An edge runs from ``d`` to ``n`` when both are in the closure and ``d`` is among what
        ``n``'s proof used (this proof's own record at its node, else ``n``'s first), or, where
        nothing measured that, among what ``n`` declared and uses — the edges F18 draws. A cycle
        the record should never hold is laid out in record order rather than refused (C7)."""
        closure = {str(c) for c in entry["closure"]}
        record = [str(n["node_id"]) for n in tv.graph["nodes"] if str(n["node_id"]) in closure]
        rows = {str(n["node_id"]): n for n in tv.graph["nodes"]}
        before: dict[str, set[str]] = {n: set() for n in record}
        for n in record:
            digest = entry["artifact_hash"] if n == entry["node_id"] else None
            proof = self.proof_record(tv, n, digest)
            used = proof.get("used") if proof else None
            rests = used if used is not None else [*rows[n]["deps"], *(rows[n].get("uses") or [])]
            before[n] = {str(d) for d in rests if str(d) in closure and str(d) != n}
        order: list[str] = []
        while len(order) < len(record):
            ready = [n for n in record if n not in order and before[n] <= set(order)]
            order.append(ready[0] if ready else next(n for n in record if n not in order))
        return order

    def artifact_of(
        self, tv: TargetView, nv: NodeView, entry: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, LeanFile | None]:
        """The proof this reading view shows at ``nv``: the entry's own artifact at its node, the
        node's first proof elsewhere — its record and its file, when the bytes are the ones the
        record names."""
        digest = str(entry["artifact_hash"]) if nv.node_id == entry["node_id"] else None
        record = self.proof_record(tv, nv.node_id, digest)
        if record is None:
            return None, None
        files = [nv.proof, *(a.file for a in nv.alternates)]
        lean = next(
            (f for f in files if f is not None and f.content_hash == record["artifact_hash"]), None
        )
        return record, lean

    def lines_link(self, nv: NodeView, record: dict[str, Any], lean: LeanFile | None) -> str:
        """The proof's file at the commit that merged it, with its lines when the file is here."""
        node_dir = Path(nv.statement_path).parent.as_posix()
        rel, commit = f"{node_dir}/{record['path']}", str(record["merge_commit"])
        span = f"#L1-L{len(lean.text.splitlines())}" if lean is not None else ""
        words = f"lines 1&ndash;{len(lean.text.splitlines())}" if lean is not None else "the file"
        url = f"{self.repo_url}/blob/{commit}/{rel}{span}"
        return (
            f'<a class="file" href="{esc(url)}">{esc(rel)}</a>, {words} at '
            f"<code>{esc(commit[:12])}</code>"
        )

    def explainer_state(self, nv: NodeView) -> str:
        """The correspondence table's explainer column: none, unsigned, or signed and by whom.
        F20-T8: the current version of the node's first explainer chain, where one exists."""
        tv = self.site.targets.get(nv.target_id)
        subjects = tv.explainer_subjects(nv.node_id) if tv is not None else []
        chain = next((c for s in subjects for c in s.chains if c.current_version), None)
        current = chain.current_version if chain is not None else None
        if chain is not None and chain.sectioned and chain.shown:
            # F21-R14: the words shown are section by section; an edit awaiting review is not.
            counts = [
                f"{n} {state}"
                for state in ("drafted", "written", "verified")
                if (n := sum(1 for p in chain.shown if p.state == state))
            ]
            many = len(chain.shown) != 1
            waiting = len(chain.pending)
            pending = (
                f"; {waiting} edit{'s' if waiting != 1 else ''} awaiting review" if waiting else ""
            )
            return (
                f"unverified, {len(chain.shown)} section{'s' if many else ''}: "
                f"{', '.join(counts)}{pending}"
            )
        if current is not None:
            names = ", ".join(esc(s) for s, _d, _p in current.signers)
            state = f"signed by {names}" if names else "not signed"
            return f"unverified, {self.who_wrote(current)}; {state}"
        if nv.explainer is None:
            return "none yet"
        stem = Path(nv.explainer.path).stem
        signers = [v.signer for v in nv.signatures if v.explainer == stem]
        by = f" by {esc(nv.explainer.author)}" if nv.explainer.author else ""
        if signers:
            return f"unverified{by}; signed by {esc(', '.join(signers))}"
        return f"unverified{by}; not signed"

    def reading_node(self, tv: TargetView, nv: NodeView, entry: dict[str, Any]) -> str:
        """One node of the proof: its Lean statement and gloss slot, its explainer slot, its
        outline folded to top-level steps, and its proof's lines at the merged commit."""
        record, lean = self.artifact_of(tv, nv, entry)
        doc = self.outline_of(tv, nv.node_id, lean)
        if record is not None and lean is not None and doc is not None:
            outline = self.outline_section(
                tv,
                doc,
                lean,
                label=self.provenance(
                    "kernel",
                    f"an outline of the proof attested in "
                    f"{self.file_link('attestations/' + str(record['attestation']))}, merge "
                    f"commit <code>{esc(str(record['merge_commit'])[:12])}</code>.",
                ),
                commit=str(record["merge_commit"]),
                folded=True,
            )
        else:
            outline = '<p class="cue">No outline of this proof yet; its Lean is linked below.</p>'
        lines = (
            f'<p class="rv-lines">Proof: {self.lines_link(nv, record, lean)}.</p>' if record else ""
        )
        # F20-T8 (R13): the slot F19 left is the statement's gloss now, or the cue.
        slot = self.gloss_slot(
            tv,
            "statement",
            f"nodes/{nv.node_id}/Statement.lean",
            node=nv.node_id,
            ids=f"rv-{nv.node_id}-",
        )
        anchors = frozenset({lean.content_hash}) if lean is not None and doc is not None else None
        state = self.node_state(nv)
        return (
            f'<li class="rv-node" id="rv-{esc(nv.node_id)}" data-node="{esc(nv.node_id)}">'
            f"<h3>{self.node_link(tv.target_id, nv.node_id)} "
            f'<span class="rv-state">{self.dot(self.dot_state(state))}'
            f"{esc(self.state_label(state))}</span></h3>"
            f'<div class="statement-block" data-block="statement">{self.statement_label(tv, nv)}'
            f'<pre class="lean statement st-{esc(nv.status)}">'
            f"{esc(declaration_only(nv.statement))}</pre>{sorry_note(nv.statement)}{slot}</div>"
            # D-36: the proof and its attestation sit above the explainer, never below.
            f'{outline}{lines}<div class="rv-explainer">'
            f"{self.explainer_block(nv, anchors=anchors or frozenset())}</div></li>"
        )

    def correspondence(self, tv: TargetView, order: list[str], entry: dict[str, Any]) -> str:
        """R10: one row per node of the closure — declaration, artifact and lines, attestation,
        explainer state — under a label saying which columns are the kernel's record."""
        rows = []
        for node_id in order:
            nv = tv.nodes[node_id]
            record, lean = self.artifact_of(tv, nv, entry)
            m = re.search(r"^\s*(?:theorem|lemma)\s+(\S+)", nv.statement, re.M)
            decl = f"<code>{esc(m.group(1))}</code>" if m else "not found"
            if record is not None:
                artifact = self.lines_link(nv, record, lean)
                att = self.file_link(f"attestations/{record['attestation']}")
            else:
                artifact, att = "no merged proof", "none"
            rows.append(
                f'<tr data-node="{esc(node_id)}">'
                f'<td data-label="Statement">{self.node_link(tv.target_id, node_id)}</td>'
                f'<td data-label="Declaration">{decl}</td>'
                f'<td data-label="Proof file and lines">{artifact}</td>'
                f'<td data-label="Attestation">{att}</td>'
                f'<td data-label="Explainer">{self.explainer_state(nv)}</td></tr>'
            )
        label = self.provenance(
            "kernel",
            "each row&rsquo;s declaration, file, lines and attestation are the attested record; "
            "the explainer column says only whether unverified prose exists and who signed it.",
        )
        return (
            f'<div class="correspondence-block" data-block="correspondence">{label}'
            '<div class="table-wrap"><table class="correspondence"><thead><tr><th>Statement</th>'
            "<th>Declaration</th><th>Proof file and lines</th><th>Attestation</th>"
            f"<th>Explainer</th></tr></thead><tbody>{''.join(rows)}</tbody></table></div></div>"
        )

    def reading_view(self, tv: TargetView, k: int, entry: dict[str, Any]) -> str:
        """R8: one way the problem is proved, read top-down — the problem's statement and its
        QA state first, then each node of the proof's closure, dependencies first, then the
        correspondence table (R10). Every block carries its provenance in words (R11)."""
        proofs = target_proofs(tv)
        root = tv.nodes[tv.root]
        order = self.reading_order(tv, entry)
        head = str(entry["node_id"])
        # F04-T55: the head's relation names its role (resolves, or refutes, D-30 v3.46).
        role = RELATION_ROLES.get(str(entry.get("relation")), "a variant")
        variant = (
            f" This proof proves {self.node_link(tv.target_id, head)}, {role} (D-30)."
            if head != tv.root
            else ""
        )
        n = len(order)
        body = _template("proof.html").substitute(
            target_id=esc(tv.target_id),
            target_href=esc(self.target_path(tv.target_id)),
            number=k + 1,
            count=len(proofs),
            lead=esc(self.proof_label(k, entry))
            + f", merged in <code>{esc(str(entry['merge_commit'])[:12])}</code>.",
            statement_label=self.statement_label(tv, root),
            # F20-T8 (R13, Q11): the curated words first, any gloss of the root after them.
            root_slot=self.gloss_slot(
                tv, "statement", f"nodes/{tv.root}/Statement.lean", node=tv.root, ids="top-"
            ),
            root_status=esc(root.status),
            root_lean=esc(declaration_only(root.statement)),
            sorry_note=sorry_note(root.statement),
            reading_href=READING_HREF,
            toc="".join(
                f'<li><a href="#rv-{esc(nid)}">{esc(nid)}</a>{self.thm_label(tv.target_id, nid)}'
                "</li>"
                for nid in order
            ),
            fidelity=self.fidelity_tag(tv),
            root_link=self.file_link(root.statement_path),
            variant=variant,
            order_words=esc(f"{n} statement{'' if n == 1 else 's'} on this proof."),
            nodes="\n".join(self.reading_node(tv, tv.nodes[nid], entry) for nid in order),
            table=self.correspondence(tv, order, entry),
        )
        renders = [f"targets/{tv.target_id}/graph.json"]
        for nid in order:
            nv = tv.nodes[nid]
            renders.append(nv.statement_path)
            _, lean = self.artifact_of(tv, nv, entry)
            if lean is not None and self.outline_of(tv, nid, lean) is not None:
                renders.append(f"targets/{tv.target_id}/outlines/{lean.content_hash}.json")
            renders.extend(self.gloss_renders(tv, nid, kinds=("statement", *ARTIFACT_WORDS)))
        renders = list(dict.fromkeys(renders))
        return self.page(
            f"{tv.target_id} · proof {k + 1}",
            body,
            renders=renders,
            path=PROBLEMS_PATH,
            head=MATH_HEAD,
            script=MATH_SCRIPTS + '<script src="/reading.js"></script>',
        )

    def witness_block(self, nv: NodeView) -> str:
        """The non-vacuity witness (D-4 step 7), shown rather than linked.

        Nothing in the protocol hashes a witness, so the page says what the gate *checked* — the
        step's own result in this node's attestation — and never that the bytes were attested.
        """
        if nv.witness is None:
            return '<p class="cue">No witness file: this node carries no step 7 obligation.</p>'
        if nv.witness_open:
            # The invitation is withheld only from a statement nobody owes work on: six of the
            # twelve live nodes with an unfilled slot are superseded by a D-8 revision, and
            # telling a reader to witness one of those is asking for wasted work. Same shape as
            # the frontier's own membership rule (F03-T10), one day earlier.
            words = (
                f"its slot was never filled, and this statement is {esc(nv.status)}, so no "
                "witness is owed here — the node that replaced it carries the obligation "
                "(D-8, D-29)."
                if nv.status in NO_WITNESS_OWED
                else (
                    "its slot is still open, so step 7 cannot pass and the node stays blocked "
                    "until someone fills it (D-29); propose one through "
                    "<code>/proposals/witness</code>."
                )
            )
            return self.lean_artifact(
                nv.witness,
                what="Witness.lean",
                provenance=words,
                label=self.provenance("unchecked", "the witness slot is open."),
                block="witness",
                pre_class="witness",
            ) + self.witness_slot(nv)
        result = next(
            (
                str(s.get("result"))
                for s in (nv.attestation or {}).get("steps", [])
                if s.get("name") == "witness"
            ),
            None,
        )
        words = (
            "filled; the gate checks it at step 7 of every submission against this statement."
            if result is None
            else (
                "checked at step 7 of the run recorded below: "
                f'<span class="result-{esc(result)}">{esc(result)}</span>.'
            )
        )
        label = (
            self.kernel_label(nv, what="step 7 passed in the run its attestation records")
            if result == "pass"
            else self.provenance(
                "unchecked",
                "no run on this page records step 7 passing for it."
                if result is None
                else f"step 7 recorded <code>{esc(result)}</code>.",
            )
        )
        return self.lean_artifact(
            nv.witness,
            what="Witness.lean",
            provenance=words,
            label=label,
            block="witness",
            pre_class="witness",
        ) + self.witness_slot(nv)

    def witness_slot(self, nv: NodeView) -> str:
        tv = self.site.targets.get(nv.target_id)
        return self.gloss_slot(tv, "witness", f"nodes/{nv.node_id}/Witness.lean", node=nv.node_id)

    def partials_block(self, nv: NodeView) -> str:
        """Each partial assembly filed under ``attempts/`` (D-3, D-12 #5), as text.

        No hash in the record binds a partial's bytes, so each is untrusted contributor content
        (R4), beside the records naming it — a postmortem, and for a partial that merged, the
        attestation whose step 2 took it, which names its submitter and merge (F04-T35) — or
        beside the fact that none does, which the live graph carries and
        ``records.count_attempts`` already counts as an attempt in its own right. A merged
        partial's attestation is a pass against the parent's statement and proves nothing
        (F03-Q7), so the block says so in words either way.
        """
        blocks = []
        tv = self.site.targets.get(nv.target_id)
        for p in nv.partials:
            who = p.submitter or p.contributor
            facts = [f"by {esc(who)}" if who else "author not recorded"]
            if p.model:  # postmortem/v2: as the operator declared it (D-23), never verified
                facts[0] += f", drafted with {esc(p.model)}"
            if p.submitter and p.contributor and p.contributor != p.submitter:
                facts.append(f"the postmortem names {esc(p.contributor)}")
            if p.outcome:
                facts.append(f"outcome <strong>{esc(p.outcome)}</strong>")
            if p.route_class:
                facts.append(f"route class {esc(p.route_class)}")
            if p.failure_class:
                facts.append(f"failure class {esc(p.failure_class)}")
            if p.route:
                facts.append(f"route &ldquo;{esc(p.route)}&rdquo;")
            records = []
            if p.record_path:
                records.append(f"recorded in {self.file_link(p.record_path)}")
            if p.attestation_path:
                merged = f" in <code>{esc(p.merge_commit[:12])}</code>" if p.merge_commit else ""
                records.append(
                    f"merged{merged} under {self.file_link(p.attestation_path)}, whose step 2 "
                    "took this file as a partial"
                )
            named = "; ".join(records) or "no postmortem record names this file"
            if p.attestation_path:
                words = (
                    "a partial assembly: it records an attempt, not a proof; its attestation "
                    "names the file, and no hash in the record binds these bytes."
                )
                closing = (
                    "A partial records an attempt, not a proof: the gate replayed it with its "
                    "holes left as <code>sorry</code>."
                )
                outline_words = (
                    "an outline the gate extracted from this partial assembly; its holes are "
                    "<code>sorry</code> steps, and it records an attempt, not a proof."
                )
            else:
                words = "a partial assembly: it records an attempt, and no attestation covers it."
                closing = "No attestation covers a partial — it records an attempt, not a proof."
                outline_words = (
                    "an outline the gate extracted from this partial assembly; its holes are "
                    "<code>sorry</code> steps, and no attestation covers it."
                )
            text = esc(p.file.text.rstrip("\n"))
            doc = self.outline_of(tv, nv.node_id, p.file) if tv is not None else None
            outline = (
                self.outline_section(
                    tv,
                    doc,
                    p.file,
                    label=self.provenance("untrusted", outline_words),
                    commit=None,
                )
                if tv is not None and doc is not None
                else ""
            )
            blocks.append(
                '<div class="prose-block untrusted" data-block="partial">'
                f'{self.provenance("untrusted", words)}<p class="label">'
                f"Untrusted: partial assembly (D-12 #5), {', '.join(facts)}; {named}. "
                f"{closing} Rendered from {self.file_link(p.file.path)}.</p>"
                f'{outline}<pre class="lean">{text}</pre></div>'
            )
        return "".join(blocks) or '<p class="cue">No partial assembly filed.</p>'

    # -- glosses and explainer versions (F20-T8; R13, R14) ---------------------------------------

    @staticmethod
    def who_wrote(v: VersionView) -> str:
        """A version's provenance in words: the model that drafted it, or the person who wrote it
        (D-23); a pre-F20 explainer that names no one says so."""
        if v.drafter is not None:
            name = esc(str(v.drafter.get("name") or "the drafter"))
            return f"machine-drafted by {esc(v.model or 'an unnamed model')} ({name})"
        # F21-R7: a contributor whose agent drafted their words says so (D-23).
        model = f"drafted with {esc(v.drafted_with)}" if v.drafted_with else ""
        if v.author:
            return f"written by {esc(v.author)}" + (f", {model}" if model else "")
        return model or "author not recorded"

    @staticmethod
    def words_state(placed: Placed, v: VersionView) -> str:
        """F21-R14: a shown section's state, in text — "drafted" (the model is named once, on the
        provenance line above: F22-T17), "written by <author>" or "read against the Lean by
        <signer>" — never by colour alone. A verified
        section is not called "verified" on the page, where it sits under the fixed "unverified"
        label of D-3: the signer read the words against the Lean, which is what the label leaves
        open (F21-Q17)."""
        if placed.state == "verified":
            names = v.verified_by(placed.key)
            dates = {s: d for s, d, _ in v.signers}
            words = (
                "read against the Lean by "
                + ", ".join(esc(n) + (f" ({esc(dates[n])})" if dates.get(n) else "") for n in names)
                if names
                else "read against the Lean"
            )
        elif placed.state == "drafted":
            # F22-T17 (14): the model is named once per version, on its provenance line.
            words = "drafted, by the model named above"
        elif placed.state == "written":
            words = f"written by {esc(v.author or 'an author not recorded')}"
        else:
            words = esc(placed.state)
        # F23-R12: the three cases in one word first — Final (approved), Draft (not yet).
        word = WORDS_STATE_WORD.get(placed.state)
        lead = f'<span class="words-word">{esc(word)}</span> · ' if word else ""
        return f'<p class="words-state" data-state="{esc(placed.state)}">{lead}{words}</p>'

    def pending_block(self, chain: ChainView, placed: Placed, *, ctl: str = "") -> str:
        """F21-R14: one edit awaiting review, beneath the words it would change — its author, the
        words "awaiting review", and a diff against the section's shown words. Never shown as the
        section's words (R11)."""
        v = chain.version(placed.version)
        if v is None:
            return ""
        shown = chain.shown_version(placed.key)
        base = shown.part(placed.key) if shown is not None else None
        edit = v.part(placed.key)
        diff = self.diff_html(
            base.canonical if base is not None else "", edit.canonical if edit is not None else ""
        )
        when = f", {esc(v.date)}" if v.date else ""
        return (
            f'<div class="pending-edit" data-pending="{esc(placed.key)}" '
            f'data-version="{esc(v.hash)}"><p class="pending-head">'
            '<span class="words-word">Pending</span> · <strong>Awaiting review</strong>'
            f": an edit {self.who_wrote(v)}{when}. It is not shown as these words until a steward "
            "of the problem or a curator signs it (D-3 v3.31). The change, against the words "
            f"shown above (rendered from {self.version_link(v)}):</p>"
            f'<pre class="diff">{diff}</pre>'
            f"{self.approve_slot(ctl, placed.key, v.hash, 'pending')}</div>"
        )

    def version_link(self, v: VersionView) -> str:
        """A version's file at the rendered commit, labelled by its directory and the first
        twelve characters of its hash: the full 64-character path is in the link, not the text."""
        directory = Path(v.path).parent.name
        return self.file_link(v.path, label=f"{directory}/{v.hash[:12]}….md")

    def gloss_slot(  # noqa: PLR0913 — the file and where the slot sits
        self,
        tv: TargetView | None,
        kind: str,
        file: str,
        *,
        node: str | None = None,
        module: str | None = None,
        ids: str = "",
    ) -> str:
        """R13: the words beside one Lean file — each chain's current version that describes the
        file as it stands, in record order (F20-Q4), or the cue; for a root's statement the curated
        informal statement first (Q11). Then the history of every version on the file, including
        any gloss of since-changed text, which is shown nowhere else (R3). ``file`` is relative to
        the target directory; ``ids`` prefixes the history's element ids on a page that shows the
        same file twice."""
        tid = tv.target_id if tv is not None else ""
        subject = tv.gloss_subject(kind, node=node, module=module) if tv is not None else None
        is_root = tv is not None and kind == "statement" and node == tv.root
        # F23-R12: what the words controls need, as data (the script draws them).
        gloss_subject: dict[str, Any] = (
            {"kind": kind, "target_id": tid, "module": module}
            if kind == "definition"
            else {"kind": kind, "node_id": node}
        )
        ctl = self.words_attrs(tid, node, "gloss") if tv is not None else ""
        parts: list[str] = []
        informal = self.informal_block(tv) if is_root and tv is not None else ""
        parts.append(informal)
        current = subject.describing() if subject is not None else []
        chains = subject.chains if subject is not None else ()
        for chain in chains:
            v = chain.words()
            if v is not None and v.describes_current is not False:
                if chain.sectioned and chain.shown:
                    first = chain.shown[0]
                    state = self.words_state(first, v) + self.approve_slot(
                        ctl, first.key, v.hash, first.state
                    )
                else:  # a glosses/v1 product: the whole version, approved once signed
                    state = self.approve_slot(
                        ctl, "", v.hash, "verified" if v.signers else "written"
                    )
                edit = self.edit_slot(
                    ctl,
                    gloss_subject,
                    head=chain.current or v.hash,
                    path=v.path,
                    text=v.body,
                    label=v.label or "",
                )
                parts.append(self.gloss_block(v, kind, root=is_root, state=state, ctl=edit))
            # F21-R14: each edit awaiting review sits beneath the words it would change.
            parts.extend(self.pending_block(chain, p, ctl=ctl) for p in chain.pending)
        if is_root and not informal:
            parts.append(
                '<p class="cue">No informal statement is recorded for this problem yet '
                "(D-6 intake, F11).</p>"
            )
        if not current and not informal:
            what = GLOSS_KIND_WORDS.get(kind, kind)
            earlier = (
                " A gloss of an earlier version of this file is in its history below."
                if subject is not None and subject.chains
                else ""
            )
            parts.append(
                f'<p class="cue">No gloss yet: no one has written in words what this {esc(what)} '
                f"says (D-3 v3.30); the Lean above is the {esc(what)}.{earlier} "
                f'<a href="{GLOSS_GUIDE_HREF}">How to write one →</a></p>'
            )
        shown = len(current)
        if subject is not None and sum(len(c.versions) for c in subject.chains) > shown:
            parts.append(self.history(subject, ids=ids))
        return (
            f'<div class="gloss-slot" data-gloss-slot="{esc(f"{tid}/{file}")}">'
            f"{''.join(parts)}</div>"
        )

    def informal_block(self, tv: TargetView) -> str:
        """Q11: a root's words of record — its curated informal statement (or the paraphrase that
        stands in for an unlicensed source) and its fidelity grade. Empty when the target has no
        curated words, so the slot shows the cue."""
        record = tv.record or {}
        if not (record.get("informal") or record.get("paraphrase")):
            return ""
        grade = str(tv.index_entry.get("fidelity") or "not graded")
        label = self.provenance(
            "informal",
            f"the problem&rsquo;s words of record, against which its fidelity was graded "
            f"(D-6, D-9): fidelity {esc(grade)}.",
        )
        return (
            f'<div class="informal-block" data-block="informal">{label}'
            f'<p class="informal">{self.informal_line(tv)}</p></div>'
        )

    def gloss_block(
        self, v: VersionView, kind: str, *, root: bool = False, state: str = "", ctl: str = ""
    ) -> str:
        """One current gloss under its fixed label, with its provenance line (R13): who wrote it
        and, when validly signed, who read it against the Lean. A root's gloss says it is not the
        root's words of record (Q11)."""
        what = GLOSS_KIND_WORDS.get(kind, kind)
        signed = (
            "read against the Lean by "
            + ", ".join(f"{esc(s)} ({esc(d)})" for s, d, _ in v.signers)
            + " (F20-R8; it changes no status or grade)"
            if v.signers
            else "no one has read it against the Lean and signed it"
        )
        detail = f"what this {esc(what)} says; {self.who_wrote(v)}"
        if v.date:
            detail += f", {esc(v.date)}"
        detail += f"; {signed}."
        if root:
            detail += (
                " A gloss of a root is not its words of record: the curated statement above is "
                "(D-9)."
            )
        return (
            f'<div class="gloss" data-block="gloss" data-gloss="{esc(v.hash)}">'
            f"{self.provenance('gloss', detail)}{state}"
            f'<div class="prose gloss-prose">{breakable_opening(prose.render(v.body, math=True))}'
            "</div>"
            f'<p class="gloss-foot">Rendered from {self.version_link(v)} · '
            f'<a href="{GLOSS_GUIDE_HREF}">Improve these words →</a></p>{ctl}</div>'
        )

    # -- F23-T9: the words controls' slots (R12, R15) -------------------------------------------

    def words_attrs(self, tid: str, node: str | None, kind: str) -> str:
        """The problem, node and record kind a control acts on, as data attributes; "" with no
        service configured, so a build without one carries no slot at all (C7)."""
        if not self.api_url:
            return ""
        return f'data-target="{esc(tid)}" data-node="{esc(node or "")}" data-kind="{esc(kind)}"'

    @staticmethod
    def approve_slot(attrs: str, key: str, version: str, state: str) -> str:
        """An empty, hidden slot where words.js draws Approve on one section that is not final,
        for a steward of the problem or a curator (R12). ``key`` "" approves the whole version."""
        if not attrs:
            return ""
        return (
            f'<div class="words-approve" {attrs} data-section="{esc(key)}" '
            f'data-version="{esc(version)}" data-state="{esc(state)}" hidden></div>'
        )

    @staticmethod
    def edit_slot(  # noqa: PLR0913 — one attribute of the slot per argument (F29-T13)
        attrs: str, subject: dict[str, Any], *, head: str, path: str, text: str, label: str = ""
    ) -> str:
        """An empty, hidden slot where words.js draws Edit (anyone signed in) and Withdraw (a
        curator): the subject ``POST /glosses`` takes, the head a new version supersedes, the
        version's graph path a withdrawal names, the current words to start from and, for a
        statement, the short name they carry (F29-T13), which an edit must send back."""
        if not attrs:
            return ""
        return (
            f'<div class="words-ctl" {attrs} data-subject="{esc(json.dumps(subject))}" '
            f'data-head="{esc(head)}" data-path="{esc(path)}" data-text="{esc(text)}" '
            f'data-label="{esc(label)}" hidden></div>'
        )

    def gloss_line(self, tv: TargetView, node: str) -> str:
        """R13: the first sentence of a statement's current gloss, for a row or a list; "" when
        it has none. The first chain in record order speaks for the row (Q4 ranks nothing; the
        node page shows every chain)."""
        subject = tv.gloss_subject("statement", node=node)
        current = subject.describing() if subject is not None else []
        if not current:
            return ""
        sentence = prose.first_sentence(current[0].body)
        return f'<span class="gloss-line">{prose.inline_math(sentence)}</span>' if sentence else ""

    def deps_list(self, tv: TargetView | None, nv: NodeView) -> str:
        """R13: a node's dependencies, each with its statement's words — the first sentence of
        its gloss, the curated statement for the root, or the cue."""
        if not nv.deps:
            return '<p class="deps">Depends on: none.</p>'
        # F22-T18 (O): which declared dependencies the proof's term uses (F18), when measured.
        record = self.proof_record(tv, nv.node_id, None) if tv is not None else None
        used = record.get("used") if record is not None and nv.status == "proved" else None
        items = []
        for dep in nv.deps:
            link = self.node_link(nv.target_id, dep)
            words = self.gloss_line(tv, dep) if tv is not None else ""
            if not words and tv is not None and dep == tv.root and tv.record:
                text = tv.record.get("informal") or tv.record.get("paraphrase")
                words = f'<span class="gloss-line">{math(str(text))}</span>' if text else ""
            if not words:
                words = '<span class="cue">no gloss of it yet</span>'
            if used is not None:
                words += (
                    ' <span class="dep-use">· used by the proof</span>'
                    if dep in used
                    else ' <span class="dep-use dep-unused">· declared; the proof does not use '
                    "it</span>"
                )
            items.append(f"<li>{link}: {words}</li>")
        return (
            '<div class="deps"><p>Depends on, each in words where someone has written them:</p>'
            f"<ul>{''.join(items)}</ul></div>"
        )

    def lemmas_list(self, tv: TargetView | None, nv: NodeView) -> str:
        """F04-T39 (D-12 v3.38): the node's lemmas — nodes under other branches a merged partial
        of it restated as holes — each linked with its state's dot and the hole it answered.
        Nothing for a node with none (every node rendered before ``graph/v8``)."""
        if not nv.lemmas:
            return ""
        items = []
        for lemma in nv.lemmas:
            other = tv.nodes.get(lemma.node) if tv is not None else None
            if other is None:
                state = f"{self.dot('blocked')}no statement on the record"
            else:
                word = self.node_state(other)
                state = f"{self.dot(self.dot_state(word))}{esc(self.state_label(word))}"
            hole = f" — hole <code>{esc(lemma.hole)}</code>" if lemma.hole else ""
            items.append(
                f'<li>{self.node_link(nv.target_id, lemma.node)} <span class="lemma-state">'
                f"({state})</span>{hole}</li>"
            )
        return (
            '<div class="lemmas"><p>Lemmas it may use: statements under other branches that a '
            "merged decomposition of this one restated as holes. The proof may draw on each "
            "once it is proved; this statement never waits on one (D-12 v3.38).</p>"
            f"<ul>{''.join(items)}</ul></div>"
        )

    def history(self, subject: SubjectView, *, ids: str = "") -> str:
        """R14: every version of every chain on a subject, in record order (Q4) and chain order:
        its date, who wrote it, whether it is signed, withdrawn (listed, never hidden) or of an
        earlier text, its words, and a diff to its predecessor."""
        total = sum(len(c.versions) for c in subject.chains)
        withdrawn = sum(1 for c in subject.chains for v in c.versions if v.withdrawn)
        noun = "version" if total == 1 else "versions"
        summary = f"History: {total} {noun} on record" + (
            f", {withdrawn} withdrawn" if withdrawn else ""
        )
        many = len(subject.chains) > 1
        blocks: list[str] = []
        for i, chain in enumerate(subject.chains, start=1):
            items: list[str] = []
            diffs: list[str] = []
            by_hash = {v.hash: v for v in chain.versions}
            for k, v in enumerate(chain.versions):
                before = by_hash.get(v.supersedes or "") or (chain.versions[k - 1] if k else None)
                items.append(self.history_item(subject, chain, v, before, ids=ids))
                if before is not None:
                    diffs.append(self.diff_block(before, v, ids=ids))
            head = f'<p class="chain-head">Chain {i} of {len(subject.chains)}</p>' if many else ""
            blocks.append(f'{head}<ol class="versions">{"".join(items)}</ol>{"".join(diffs)}')
        return (
            f'<details class="history" data-history="{esc(subject.record)}">'
            f"<summary>{esc(summary)}</summary>{''.join(blocks)}"
            f'<p class="history-foot"><a href="{GLOSS_GUIDE_HREF}">Improve these words →</a> '
            "Nothing is edited: a correction is a new version, and every version stays on the "
            "record (D-3 v3.30).</p></details>"
        )

    def history_item(
        self,
        subject: SubjectView,
        chain: ChainView,
        v: VersionView,
        before: VersionView | None,
        *,
        ids: str,
    ) -> str:
        states: list[str] = []
        if v.hash == chain.current:
            states.append("current")
        if v.withdrawn:
            states.append('<strong class="withdrawn">withdrawn</strong>')
        if subject.record == "gloss" and v.describes_current is False:
            states.append(
                '<strong class="earlier">describes an earlier version of this file</strong>'
            )
        signed = (
            "signed by " + ", ".join(f"{esc(s)} ({esc(d)})" for s, d, _ in v.signers)
            if v.signers
            else "not signed"
        )
        facts = [esc(v.date or "undated"), self.who_wrote(v), signed, *states]
        diff = (
            f' · <a href="#{esc(ids)}diff-{esc(v.hash[:12])}">diff to its predecessor</a>'
            if before is not None
            else " · the first version of its chain"
        )
        return (
            f'<li class="version" data-version="{esc(v.hash)}">'
            f'<p class="version-facts">{" · ".join(facts)} · {self.version_link(v)}{diff}</p>'
            f'<details class="version-text"><summary>Read this version</summary>'
            f'<div class="prose">{self.version_words(v)}</div></details></li>'
        )

    @staticmethod
    def version_words(v: VersionView) -> str:
        """A version's words as prose: an explainer's sections under their headings, anchors
        named in text; a gloss or a pre-F20 explainer as paragraphs, its opening formula as
        KaTeX can break it (T51)."""
        if not v.sections:
            return breakable_opening(prose.render(v.body, math=True))
        out = []
        for sec in v.sections:
            steps = f' <span class="po-id">({esc(" ".join(sec.steps))})</span>' if sec.steps else ""
            out.append(f"<h4>{prose.inline_math(sec.heading)}{steps}</h4>")
            out.append(prose.render(sec.text, math=True))
        return "".join(out)

    @classmethod
    def diff_block(cls, before: VersionView, v: VersionView, *, ids: str) -> str:
        """R14: a line diff of a version's words against its predecessor's, rendered here with the
        standard library (difflib) into escaped HTML; front matter left out, since only the words
        changed by hand."""
        body = cls.diff_html(before.body, v.body)
        return (
            f'<details class="diff" id="{esc(ids)}diff-{esc(v.hash[:12])}">'
            f"<summary>Diff of <code>{esc(v.hash[:12])}</code> against "
            f"<code>{esc(before.hash[:12])}</code></summary>"
            f'<pre class="diff">{body}</pre></details>'
        )

    @staticmethod
    def diff_html(before: str, after: str) -> str:
        """A line diff of two texts (difflib), every line escaped, added and removed lines marked
        by class and by their ``+`` and ``-`` in text."""
        lines = difflib.unified_diff(before.splitlines(), after.splitlines(), lineterm="", n=2)
        out = []
        for line in lines:
            if line.startswith(("---", "+++")):
                continue
            cls = (
                "diff-add"
                if line.startswith("+")
                else "diff-del"
                if line.startswith("-")
                else "diff-hunk"
                if line.startswith("@@")
                else ""
            )
            text = esc(line)
            out.append(f'<span class="{cls}">{text}</span>' if cls else text)
        return "\n".join(out) or "(the words are the same)"

    def outline_anchors(self, tv: TargetView | None, nv: NodeView) -> frozenset[str]:
        """The artifact hashes whose outline the node page draws, so an explainer section links
        only steps that are on the page: the proof's when its bytes are attested, and each
        partial's."""
        if tv is None:
            return frozenset()
        found = set()
        if nv.proof is not None and nv.proof.verified and self.outline_of(tv, nv.node_id, nv.proof):
            found.add(nv.proof.content_hash)
        found.update(
            p.file.content_hash for p in nv.partials if self.outline_of(tv, nv.node_id, p.file)
        )
        return frozenset(found)

    def explainer_chains(
        self, tv: TargetView | None, nv: NodeView, *, anchors: frozenset[str], fold: bool = False
    ) -> tuple[str, frozenset[str]]:
        """R14: each explainer chain's current version on each of the node's merged artifacts,
        then the chain's history; and the hashes of every version shown, so the caller can tell
        an explainer no chain lists (one filed before F20 under another name) and keep showing it
        as before."""
        subjects = tv.explainer_subjects(nv.node_id) if tv is not None else []
        listed = frozenset(v.hash for s in subjects for c in s.chains for v in c.versions)
        parts: list[str] = []
        for s in subjects:
            if len(subjects) > 1 or s.kind != "proof":
                where = self.file_link(f"targets/{nv.target_id}/{s.file}") if s.file else ""
                parts.append(
                    f'<p class="explainer-of">On {esc(ARTIFACT_WORDS.get(s.kind, s.kind))}'
                    f"{' ' + where if where else ''}:</p>"
                )
            # F22-T16: the live chains first; a chain whose every version is withdrawn is one
            # line beneath them, so no sentence about one chain reads as about the explainer.
            live = [c for c in s.chains if c.current_version is not None or c.shown]
            for chain in live:
                current = chain.current_version
                if chain.sectioned and chain.shown:
                    parts.append(self.explainer_shown(tv, s, chain, anchors=anchors, fold=fold))
                elif current is not None:
                    parts.append(self.explainer_version(tv, s, current, anchors=anchors, fold=fold))
            parts.extend(
                self.withdrawn_chain(chain, earlier=bool(live))
                for chain in s.chains
                if chain not in live
            )
            parts.append(self.history(s))
        return "".join(parts), listed

    @staticmethod
    def withdrawn_chain(chain: ChainView, *, earlier: bool) -> str:
        """F22-T16: an explainer chain whose every version is withdrawn, as one line: how many
        versions it had and who wrote them, and where they are (D-3 v3.30: listed, never
        hidden)."""
        n = len(chain.versions)
        authors = list(
            dict.fromkeys(
                v.author or str((v.drafter or {}).get("name") or "") for v in chain.versions
            )
        )
        named = ", ".join(esc(a) for a in authors if a)
        what = f"{n} version{'s' if n != 1 else ''}" + (f", by {named}" if named else "")
        lead = "An earlier explainer" if earlier else "An explainer"
        return (
            f'<p class="cue withdrawn-chain">{lead} ({what}) was withdrawn; it is in the '
            "history below (D-3 v3.30).</p>"
        )

    def explainer_version(
        self,
        tv: TargetView | None,
        subject: SubjectView,
        v: VersionView,
        *,
        anchors: frozenset[str],
        fold: bool = False,
    ) -> str:
        """R14: one current explainer version under D-36's fixed label, with its provenance line
        and the F15 signatures on it above the label; each anchored section beside the outline
        steps it names, linked to them where the page draws that outline."""
        vouched = "".join(
            f'<p class="vouched">Explained and vouched for by <strong>{esc(s)}</strong>, '
            f"{esc(d)} (<em>I can explain this proof without the tool that produced it</em>; "
            f"D-3 v3.17). Rendered from {self.file_link(path)}.</p>"
            for s, d, path in v.signers
        )
        signed = (
            "signed by " + ", ".join(f"{esc(s)} ({esc(d)})" for s, d, _ in v.signers)
            if v.signers
            else "no one has signed it"
        )
        detail = f"{EXPLAINER_LABEL}; {self.who_wrote(v)}; {signed}."
        by = []
        if v.author:
            by.append(f"by {esc(v.author)}")
        if v.date:  # F22-T17 (14): the model is on the provenance line (who_wrote), once
            by.append(esc(v.date))
        who = ", ".join(by) or "author not recorded"
        if v.sections:
            outline = (
                tv.outlines.get(subject.lean_hash) if tv is not None and subject.lean_hash else None
            )
            steps = explainers.outline_steps(outline) if outline is not None else {}
            linked = subject.lean_hash in anchors
            key = (subject.lean_hash or "")[:12]
            body = self.fold_rest(
                [self.explainer_section(sec, steps, key=key, linked=linked) for sec in v.sections],
                fold=fold,
            )
        else:
            first, _, rest = v.body.strip().partition("\n\n")
            parts = [first, rest] if fold and rest.strip() else [v.body]
            body = self.fold_rest(
                [f'<div class="prose">{prose.render(t, math=True)}</div>' for t in parts],
                fold=fold,
                summary="Read the rest",
            )
        ctl = self.explainer_ctl(tv, subject, head=v.hash, path=v.path, text=v.body)
        approve = self.approve_slot(
            self.words_attrs(tv.target_id, subject.node, "explainer") if tv is not None else "",
            "",
            v.hash,
            "verified" if v.signers else "written",
        )
        return (
            f'{vouched}<div class="prose-block unverified explainer-version" '
            f'data-block="explainer" data-explainer="{esc(v.hash)}">'
            f"{self.provenance('unverified', detail)}"
            f'<p class="label">Unverified: explainer, {who}. '
            f"Rendered from {self.version_link(v)}.</p>{body}{approve}"
            f'<p class="gloss-foot"><a href="{GLOSS_GUIDE_HREF}">Improve these words →</a></p>'
            f"{ctl}</div>"
        )

    def explainer_ctl(
        self, tv: TargetView | None, subject: SubjectView, *, head: str, path: str, text: str
    ) -> str:
        """F23-R12: an explainer's Edit and Withdraw slot. Its subject is the merged artifact it
        describes, by hash, as ``POST /glosses`` takes it."""
        if tv is None or subject.node is None or not subject.lean_hash:
            return ""
        return self.edit_slot(
            self.words_attrs(tv.target_id, subject.node, "explainer"),
            {"kind": "proof", "node_id": subject.node, "proof": subject.lean_hash},
            head=head,
            path=path,
            text=text,
        )

    def explainer_shown(
        self,
        tv: TargetView | None,
        subject: SubjectView,
        chain: ChainView,
        *,
        anchors: frozenset[str],
        fold: bool = False,
    ) -> str:
        """F21-R14: the words an explainer chain shows, section by section — each from the version
        the product names, under a label saying its state in text, still beside the outline steps
        it names — and beneath each section any edit of it awaiting review, with its diff. The
        F15 vouching line is a signature on a whole version (a v1 signature), so only those are
        shown as one; a signature naming sections verifies those sections, and says so on them."""
        versions: list[VersionView] = []
        for placed in chain.shown:
            v = chain.version(placed.version)
            if v is not None and v not in versions:
                versions.append(v)
        vouched = "".join(
            f'<p class="vouched">Explained and vouched for by <strong>{esc(s)}</strong>, '
            f"{esc(d)} (<em>I can explain this proof without the tool that produced it</em>; "
            f"D-3 v3.17). Rendered from {self.file_link(path)}.</p>"
            for v in versions
            for (s, d, path), (_s, keys) in zip(v.signers, v.approvals, strict=True)
            if keys is None
        )
        detail = (
            f"{EXPLAINER_LABEL}; shown section by section, each labelled with who drafted, wrote "
            "or verified it (D-3 v3.31)."
        )
        sources = "; ".join(
            f"{self.version_link(v)}, {self.who_wrote(v)}" + (f", {esc(v.date)}" if v.date else "")
            for v in versions
        )
        outline = (
            tv.outlines.get(subject.lean_hash) if tv is not None and subject.lean_hash else None
        )
        steps = explainers.outline_steps(outline) if outline is not None else {}
        linked = subject.lean_hash in anchors
        prefix = (subject.lean_hash or "")[:12]
        body: list[str] = []
        shown_keys = {p.key for p in chain.shown}
        attrs = self.words_attrs(tv.target_id, subject.node, "explainer") if tv is not None else ""
        for placed in chain.shown:
            v = chain.version(placed.version)
            part = v.part(placed.key) if v is not None else None
            if v is None or part is None:
                continue
            body.append(
                self.explainer_section(
                    part,
                    steps,
                    key=prefix,
                    linked=linked,
                    words_key=placed.key,
                    state=self.words_state(placed, v)
                    + self.approve_slot(attrs, placed.key, v.hash, placed.state),
                )
            )
            body.extend(
                self.pending_block(chain, p, ctl=attrs)
                for p in chain.pending
                if p.key == placed.key
            )
        body.extend(
            self.pending_block(chain, p, ctl=attrs)
            for p in chain.pending
            if p.key not in shown_keys
        )
        head = chain.current_version or (versions[-1] if versions else None)
        ctl = (
            self.explainer_ctl(tv, subject, head=head.hash, path=head.path, text=head.body)
            if head is not None
            else ""
        )
        return (
            f'{vouched}<div class="prose-block unverified explainer-version" '
            f'data-block="explainer" data-explainer="{esc(chain.current or "")}">'
            f"{self.provenance('unverified', detail)}"
            f'<p class="label">Unverified: explainer, its words from {sources}.</p>'
            f"{self.fold_rest(body, fold=fold)}"
            f'<p class="gloss-foot"><a href="{GLOSS_GUIDE_HREF}">Improve these words →</a></p>'
            f"{ctl}</div>"
        )

    @staticmethod
    def fold_rest(parts: list[str], *, fold: bool, summary: str = "Read it step by step") -> str:
        """F04-T50: on a statement's page the explainer leads, so its first section (the
        overview) stands open and the rest fold beneath it; anywhere else, every part in turn."""
        if not fold or len(parts) < 2:
            return "".join(parts)
        n = len(parts) - 1
        more = f" ({n} more section{'s' if n != 1 else ''})" if summary.endswith("step") else ""
        return (
            f'{parts[0]}<details class="ex-more"><summary>{esc(summary)}{more}</summary>'
            f"{''.join(parts[1:])}</details>"
        )

    def explainer_section(  # noqa: PLR0913 — the section, its outline, and where it is shown
        self,
        sec: explainers.Section | WordsSection,
        steps: dict[str, dict[str, Any]],
        *,
        key: str,
        linked: bool,
        words_key: str | None = None,
        state: str = "",
    ) -> str:
        """One section of an ``explainer/v1`` or ``v2``: the steps it names beside its words
        (stacked on a phone, steps first), each step's id, kind and claim from the outline. Under
        ``glosses/v2`` (F21-R14) the section carries its key and its state label; a section with no
        heading (an explainer that names no step) is its words alone."""
        named = []
        for sid in sec.steps:
            step = steps.get(sid)
            ident = f"<code>{esc(sid)}</code>"
            if linked and step is not None:
                ident = f'<a href="#po-{esc(key)}-{esc(sid)}">{ident}</a>'
            ident += lean_name(sid, step)
            if step is None:
                named.append(f'<li>{ident} <span class="po-note">not in the outline</span></li>')
                continue
            claim = step.get("claim")
            shown = (
                f' <code class="po-claim">{self.printed(claim)}</code>'
                if claim is not None and claim.get("printed") != "unreliable"
                else ""
            )
            named.append(
                f'<li>{ident} <span class="po-kind">{esc(str(step["kind"]))}</span>{shown}</li>'
            )
        listed = f"<ul>{''.join(named)}</ul>"
        if len(named) > STEPS_FOLD_AT:  # F22-T18 (I): a long column folds; the words come first
            listed = (
                f'<details class="ex-steps-fold"><summary>{len(named)} steps</summary>'
                f"{listed}</details>"
            )
        aside = (
            '<aside class="ex-steps" aria-label="Outline steps this section describes">'
            f'<span class="kicker">Steps</span>{listed}</aside>'
            if named
            else ""
        )
        data_key = f' data-key="{esc(words_key)}"' if words_key is not None else ""
        heading = f"<h3>{prose.inline_math(sec.heading)}</h3>" if sec.heading is not None else ""
        return (
            f'<section class="ex-section"{data_key} data-steps="{esc(" ".join(sec.steps))}">'
            f'{aside}<div class="ex-prose">{heading}{state}'
            f"{prose.render(sec.text, math=True)}</div></section>"
        )

    def untrusted_block(  # noqa: PLR0913 — the F19 label and block kind ride beside the rest
        self,
        label: str,
        prose_: Prose,
        *,
        what: str,
        document: bool = False,
        math: bool = False,
        provenance: str = "",
        block: str = "",
        anchors: str | None = None,
        element_id: str = "",
    ) -> str:
        """R4: contributor text in a labelled block, with author and model when recorded. A
        document (the graph's AGENTS.md) goes through the document renderer, its level-2
        headings given ids under the ``anchors`` prefix when one is passed; all else is prose.
        ``provenance`` (F19-R11) opens the block and ``block`` names its kind, from the caller."""
        body = (
            prose.render_document(prose_.text, anchors=anchors)
            if document
            else prose.render(prose_.text, math=math)
        )
        by = []
        if prose_.author:
            by.append(f"by {esc(prose_.author)}")
        if prose_.model:
            by.append(f"drafted with {esc(prose_.model)}")
        if prose_.date:
            by.append(esc(prose_.date))
        if prose_.licence:
            by.append(f"licence {esc(prose_.licence)}")
        who = ", ".join(by) or "author not recorded"
        kind = f' data-block="{esc(block)}"' if block else ""
        if element_id:  # F04-T45: a statement panel's annex item links here
            kind += f' id="{esc(element_id)}"'
        return (
            f'<div class="prose-block {esc(label)}"{kind}>{provenance}<p class="label">'
            f"{esc(label.capitalize())}: {esc(what)}, {who}. "
            f"Rendered from {self.file_link(prose_.path)}.</p>"
            f'<div class="prose">{body}</div></div>'
        )


def target_proofs(tv: TargetView) -> list[dict[str, Any]]:
    """F18-T1's list, or nothing for a graph rendered before ``graph/v4``."""
    return list(tv.graph.get("target_proofs") or [])


def stored_media(site: Site) -> frozenset[str]:
    """F39-R8: the paths in the media store a page may link: the clip of each answer shown, named
    by the hash its merged record carries (D-36 v3.54). No other link into the store resolves."""
    return frozenset(
        "/" + shown.answer.media_path("video")
        for tv in site.targets.values()
        if tv.answers is not None
        for shown in tv.answers.at
    )


def cited_urls(site: Site) -> frozenset[str]:
    """Every off-site url a validated record names (F11-R1): a target's sources and its D-10
    posting, and since F15 each active steward's identity link and each valid write-up's url —
    both from records the gate checked. Nothing else on the site may point off-origin (R13)."""
    urls: set[str] = set()
    for tv in site.targets.values():
        urls.update(str(s["link"]) for s in tv.stewards if s.get("link"))
        urls.update(str(w["url"]) for w in tv.writeups)
        # F24-R9: the v9 index's write-ups (validated records) and the links built from their
        # arXiv ids and DOIs by fixed templates.
        for item in Renderer.writeup_items(tv):
            urls.add(str(item["url"]))
            for built in (Renderer.arxiv_url(item.get("arxiv")), Renderer.doi_url(item.get("doi"))):
                if built:
                    urls.add(built)
        # F04-T38: a reference a validated literature record names (literature/v1, D-25 v3.35).
        for nv in tv.nodes.values():
            for lit in (nv.literature, nv.literature_proposed):
                if lit is not None:
                    urls.update(r.url for r in lit.references if r.url)
        # F25-R17 (D-10 v3.37): a registry entry the target's validated registration records
        # name, and only once registered — a submission's url is not an entry and is not linked.
        urls.update(
            str(reg["url"])
            for reg in tv.registrations
            if reg.get("status") == "registered" and reg.get("url")
        )
        # F35-T9 (D-37 v3.53): a document the shown grouping anchors to, from the record the
        # loader held to its schema and its hash; no other grouping's urls, and none invented.
        if tv.groupings is not None and tv.groupings.shown is not None:
            urls.update(str(d["url"]) for d in tv.groupings.shown["documents"])
        # F04-T64: the page a validated drift record cites for a problem settled elsewhere
        # (drift/v1, F12-R12). Until the first notice was written nothing had needed it.
        cited = (tv.index_entry.get("drift") or {}).get("citation") or {}
        urls.update(str(cited[key]) for key in ("url",) if cited.get(key))
        if tv.record is None:
            continue
        urls.update(str(s["url"]) for s in tv.record.get("sources") or [])
        posting = tv.record.get("posting")
        if posting:
            urls.add(str(posting["url"]))
        source = tv.record.get("source") or {}
        if source.get("url"):
            urls.add(str(source["url"]))
        forum = (tv.record.get("prior_art") or {}).get("forum_url")  # F04-T12: the source line
        if forum:
            urls.add(str(forum))
    return frozenset(urls)


def live_urls(api_url: str | None) -> frozenset[str]:
    """T9: the one off-site url the site's own config admits, the service's live claims. An
    exact url, like ``cited_urls``, so a page cannot link anywhere else on the service."""
    if not api_url:
        return frozenset()
    base = api_url.rstrip("/")
    return frozenset({base + CLAIMS_PATH, base + SUBMISSIONS_PATH, base + DCO_PATH})


#: F17-R9: the prover client, served from the site because contributors clone only the graph.
#: The file is read from the tooling repository at build time, never copied into the site tree,
#: and ships with its checksum.
PROVE_CLIENT = Path(__file__).resolve().parents[2] / "gate" / "clients" / "prove" / "opn_prove.py"
PROVE_PATH = "tools/opn_prove.py"
#: With an extension: the CDN maps a bare path to a directory index (F17-Q12).
PROVE_SUMS = "tools/SHA256SUMS.txt"


def prove_files() -> dict[str, str]:
    text = PROVE_CLIENT.read_text(encoding="utf-8")
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    return {PROVE_PATH: text, PROVE_SUMS: f"{digest}  opn_prove.py\n"}


# --- F04-T30 (audit 2026-10-04, owner-approved): llms.txt and robots.txt ------------------------

#: Crawlers are welcome everywhere, and no path is named: a disallow list is only a map.
ROBOTS_TXT = "User-agent: *\nAllow: /\n"


def llms_txt(r: Renderer) -> str:
    """Where an agent starts (the llmstxt.org shape): the guide on this site and in the graph
    repository at the rendered commit, then the service's index, info.json, error codes and MCP
    endpoint, every off-site url built from config. With no service configured the file says
    so and names none (C7), since nothing here knows a hostname."""
    links = [
        ("Contributor guide", GUIDE_HREF, "how to claim, prove, precheck and submit"),
        (
            "AGENTS.md",
            f"{r.repo_url}/blob/{r.site.commit}/AGENTS.md",
            "the same guide, in the graph repository at the commit this site shows",
        ),
    ]
    if r.api_url:
        links += [
            ("Service index", f"{r.api_url}/", "every route, whether it needs a token, and why"),
            ("info.json", r.api_url + INFO_PATH, "protocol version, schema index, rate limits"),
            ("Error codes", r.api_url + ERRORS_PATH, "every error code and what to do about it"),
            ("MCP endpoint", r.api_url + MCP_PATH, "streamable HTTP; the same calls as tools"),
        ]
    lines = [
        "# Open Proof Network",
        "",
        "> A crowdsourced Lean 4 proof network for open mathematical problems. The graph "
        "repository is the record; this site and the service are lenses over it.",
        "",
        "Read the guide first. Reads need no token; the tutorial node's precheck earns one "
        "without an account.",
        "",
        "## Start here",
        "",
        *(f"- [{name}]({url}): {what}" for name, url, what in links),
    ]
    if not r.api_url:
        lines += ["", "The service's address is not configured in this build."]
    return "\n".join(lines) + "\n"


def render_site(  # noqa: PLR0913 — one keyword per configured part of the site (C6)
    site: Site,
    *,
    repo_url: str,
    decisions_doc: Path | None = DECISIONS_DOC,
    api_url: str | None = None,
    featured_target: str | None = None,
    test_identities: tuple[str, ...] = DEFAULT_TEST_IDENTITIES,
) -> dict[str, str]:
    """Every output file (path relative to the site root -> content)."""
    r = Renderer(
        site,
        repo_url=repo_url,
        decisions_doc=decisions_doc,
        api_url=api_url,
        featured_target=featured_target,
        test_identities=test_identities,
    )
    docs_page, extra = r.docs()
    files: dict[str, str] = {
        "index.html": r.home(),
        "problems/index.html": r.problems(),
        "about/index.html": r.about(),
        "contributors/index.html": r.contributors(),
        "docs/index.html": docs_page,
        "steward/index.html": r.steward_index(),  # F23-R5
        "me/index.html": r.me(),  # F23-R13
        "rules/index.html": r.rules(),  # F24-R9
        **static_files()[0],
        **prove_files(),
        **extra,
        "llms.txt": llms_txt(r),  # F04-T30
        "robots.txt": ROBOTS_TXT,
        "404.html": r.not_found(),  # testers 2026-10-27 (B-F3): the distribution's error page
    }
    for old, to in REDIRECTS:  # Q14: the old paths keep resolving, to the merged page
        files[old] = r.redirect(to)
    for tid, tv in site.targets.items():
        files[f"problems/{tid}/index.html"] = r.target(tv)
        files[f"targets/{tid}/index.html"] = r.redirect(r.target_path(tid))
        files[f"steward/{tid}/index.html"] = r.steward_page(tv)  # F23-R7
        if tv.groupings is not None:  # F36-T5: the proof beside its paper
            files[f"problems/{tid}/paper/index.html"] = (
                r.redirect(r.target_path(tid)) if r.is_settled(tv) else r.paper_page(tv)
            )
        if tv.review_records is not None:  # F26-R16: one review page per target with one
            files[f"problems/{tid}/review/index.html"] = r.review_page(tv)
        if tv.explanation is not None:  # F40-R11: the Steward Studio, where a video plays
            files[f"problems/{tid}/studio/index.html"] = studio_page.page(r, tv)
        for nid, nv in tv.nodes.items():
            files[f"nodes/{tid}/{nid}/index.html"] = r.node(nv)
        for k, entry in enumerate(target_proofs(tv)):  # F19-T8: one reading view per proof
            files[r.reading_path(tid, entry).lstrip("/") + "index.html"] = r.reading_view(
                tv, k, entry
            )
    # Testers 2026-10-27 (B-F3): the guide and the MCP name a statement by its id, so a reader
    # guesses /problems/<problem>/<id>/; that path sends them to the statement's panel. Written
    # after every page of the problem, so a guessed path never displaces one (review/, proofs/).
    for tid, tv in site.targets.items():
        for nid in tv.nodes:
            guessed = f"problems/{tid}/{nid}/index.html"
            if guessed not in files:
                files[guessed] = r.redirect(
                    f"{r.target_path(tid)}#node={nid}",
                    words="This statement is shown on its problem's page, at",
                )
    problems = links.check(
        files,
        repo_url=r.repo_url,
        foreign=frozenset(extra),
        cited=cited_urls(site) | live_urls(r.api_url) | COPY_LINKS,
        stored=stored_media(site),
    )
    if problems:  # R13: a link that would not resolve is a build failure, not a 404
        msg = "rendered site has broken links: " + "; ".join(problems[:5])
        raise SiteError(msg)
    return files


def write(files: dict[str, str], out_dir: Path) -> list[Path]:
    """Write every rendered file, and the static tree's binary files (the vendored fonts)
    beside them; called only once all of them rendered (R13)."""
    written: list[Path] = []
    for rel, content in sorted(files.items()):
        path = out_dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        written.append(path)
    for rel, data in sorted(static_files()[1].items()):
        path = out_dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        written.append(path)
    return written
