"""D-4 step 2: permitted paths, statement hash, proof-is-statement (F00-R2, R3, R19).

The submission is a set of changes against the graph. Before any build, every change must be one
of: create or modify the claimed node's ``Proof.lean``; add a file under its ``attempts/`` or
``annex/``; add or update ``waivers/native_decide.yaml`` when the proof uses ``native_decide``
(F02-R8). Anything else — another node, ``Statement.lean``, ``META.yaml``, ``defs/``, a rewrite
of an existing attempt — is rejected naming the path. The claimed node is an input, never
inferred from the diff: a diff that touches two nodes is a rejection, not a subgraph.
"""

from __future__ import annotations

import re
import subprocess
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Literal

from opn_gate import carried, layout, schemas
from opn_gate.diagnostic import Diagnostic
from opn_gate.layout import Statement

Status = Literal["A", "M", "D", "R"]


@dataclass(frozen=True)
class Change:
    status: Status
    path: str  # relative to the graph root, POSIX separators
    old_path: str | None = None


@dataclass(frozen=True)
class Claim:
    target_id: str
    node_id: str

    @property
    def node_prefix(self) -> str:
        return f"targets/{self.target_id}/nodes/{self.node_id}/"


APPEND_ONLY_DIRS: tuple[str, ...] = ("attempts/", "annex/")
#: D-25 v3.13: a proof of a node whose Proof.lean has merged lands beside it under attempts/,
#: named for this suffix; any other flat .lean there is a partial assembly (D-12 #5).
ALTERNATE_SUFFIX = "-alternate.lean"
WAIVER_PATH = "waivers/native_decide.yaml"  # F02-R8: permitted only when the proof needs it


def mentions_native_decide(proof_text: str) -> bool:
    """The textual half of F02-R8's gate on ``waivers/``: step 2 lets the waiver path through
    only when Proof.lean names ``native_decide`` at all; step 5 decides on the real axioms."""
    return "native_decide" in proof_text


def check_paths(
    changes: Iterable[Change], claim: Claim, *, waiver_allowed: bool = False
) -> list[Diagnostic]:
    """R2: every offending change, or ``[]`` when the diff is a permitted submission."""
    found: list[Diagnostic] = []
    for c in changes:
        for p in (c.path, c.old_path):
            if p is None:
                continue
            problem = _offence(c.status, p, claim, waiver_allowed=waiver_allowed)
            if problem:
                found.append(Diagnostic("path-forbidden", problem, {"path": p, "status": c.status}))
    return found


def _offence(  # noqa: PLR0911 — one return per rule
    status: Status, path: str, claim: Claim, *, waiver_allowed: bool
) -> str | None:
    if not path.startswith(claim.node_prefix):
        return f"{path} is outside the claimed node {claim.node_prefix}"
    rest = path[len(claim.node_prefix) :]
    if rest == "Proof.lean":
        return None if status in ("A", "M") else f"{path}: Proof.lean may not be {_verb(status)}"
    if rest == WAIVER_PATH:
        if not waiver_allowed:
            return f"{path}: {WAIVER_PATH} is permitted only when Proof.lean uses native_decide"
        return None if status in ("A", "M") else f"{path}: the waiver may not be {_verb(status)}"
    for d in APPEND_ONLY_DIRS:
        if rest.startswith(d):
            if "/" in rest[len(d) :] and not rest.startswith("attempts/precheck/"):
                return f"{path}: nested directories are not allowed under {d}"
            if status != "A":
                return f"{path}: {d} is append-only; a file there may not be {_verb(status)}"
            return None
    return (
        f"{path} is not Proof.lean, the native_decide waiver, or an append under attempts/ or "
        "annex/"
    )


def _verb(status: Status) -> str:
    return {"A": "added", "M": "modified", "D": "deleted", "R": "renamed"}[status]


def check_statement_hash(statement: Statement, meta: dict[str, object]) -> Diagnostic | None:
    """R3: Statement.lean recomputed against META's pin, both hashes in the diagnostic."""
    expected = str(meta.get("statement-hash"))
    actual = statement.statement_hash
    if actual != expected:
        return Diagnostic(
            "statement-hash",
            "Statement.lean hash differs from META.yaml statement-hash",
            {"meta": expected, "computed": actual},
        )
    return None


def check_proof_is_statement(
    statement: Statement,
    proof_text: str,
    *,
    node_id: str | None = None,
    import_roots: Sequence[str] = (),
) -> Diagnostic | None:
    """R19: Proof.lean is Statement.lean with only the sorry body replaced.

    F00-T10: with one allowance, for the caller that names the node. A statement written before
    2026-09-20 does not import its own ``Context``, so a proof of it could never name the holes a
    merged skeleton had put there, and a statement is immutable (D-3). Such a proof may carry
    that one line, exactly where ``layout.with_own_context`` puts it; any other header is refused
    as before. Sound because step 4 stages only proved dependencies: a name that is not proved
    is not there to be used.

    F08-R16: and with its *use lines* (``opn_gate.uses``), which declare what the proof draws on
    beyond the statement's header. They are removed before the comparison, so everything else
    in the file is held to the statement exactly as before; what they may name is
    ``uses.check``'s question, and step 2 asks it of the same text.

    F35-R6 (D-4 v3.53): ``import_roots`` are the module roots of the imported developments the
    node's ``META.yaml`` lists; an import line under one stands beside the use lines and is
    removed with them (``layout.split_uses``). Which development a line may name is
    ``node_imports.artifact_problem``'s question."""
    from opn_gate import uses  # noqa: PLC0415 — uses reads layout, as this module does

    prefix = statement.prefix
    # F08-R16: use lines are the artifact's declaration, not part of the statement's text; with
    # them taken out, the rule below is the one it always was.
    written = proof_text
    proof_text, _declared = uses.split(prefix, proof_text, node_id, import_roots)
    if node_id is not None and not proof_text.startswith(prefix):
        allowed = layout.with_own_context(prefix, node_id)
        if allowed != prefix and _without_helpers(allowed, proof_text)[0].startswith(allowed):
            prefix = allowed
    # F00-T11: private helpers directly before the declaration are the artifact's own; with the
    # block taken out, the rule below is again the one it always was.
    proof_text, helpers = _without_helpers(prefix, proof_text)
    if helpers is not None:
        shift = written.count("\n") - proof_text.count("\n") - helpers[1].count("\n")
        problem = helper_problem(helpers[1], first_line=helpers[0] + shift)
        if problem is not None:
            return problem
    if not proof_text.startswith(prefix):
        line = _first_divergent_line(prefix, proof_text)
        return Diagnostic(
            "proof-not-statement",
            f"Proof.lean diverges from Statement.lean at line {line} (header or signature)",
            {"line": line, "expected": _line(prefix, line), "got": _line(proof_text, line)},
        )
    suffix = statement.suffix.rstrip()
    body_and_suffix = proof_text[len(prefix) :].rstrip()
    if suffix and not body_and_suffix.endswith(suffix):
        line = proof_text.count("\n") + 1
        return Diagnostic(
            "proof-not-statement",
            f"Proof.lean does not end with Statement.lean's trailing text (near line {line})",
            {"line": line, "expected": suffix.strip().splitlines()[-1]},
        )
    body = body_and_suffix[: len(body_and_suffix) - len(suffix)] if suffix else body_and_suffix
    if not body.strip():
        return Diagnostic("proof-empty", "Proof.lean has no body after `:=`")
    return None


#: F00-T11: what a helper block may not hold, as whole tokens outside comments and strings —
#: anything that could raise the heartbeat cap, add to the environment beyond private
#: declarations, change how the statement after it parses, or leave an unextracted ``sorry``.
HELPER_FORBIDDEN_RE = re.compile(
    r"(?<![\w.'!?])(?P<word>set_option|axiom|instance|notation|infix|infixl|infixr|prefix|"
    r"postfix|macro|macro_rules|syntax|declare_syntax_cat|elab|elab_rules|attribute|open|"
    r"export|variable|universe|namespace|section|end|initialize|builtin_initialize|run_cmd|"
    r"run_elab|run_meta|unsafe|opaque|structure|inductive|class|mutual|local|scoped|deriving|"
    r"sorry|admit)(?![\w'!?])"
    r"|(?P<attr>@\[)|(?P<hash>#[A-Za-z_]\w*)"
)
#: A declaration keyword in a helper block, and the modifiers it may carry.
HELPER_DECL_RE = re.compile(
    r"(?<![\w.'!?])(?P<mods>(?:(?:private|noncomputable|protected)\s+)*)"
    r"(?P<kind>theorem|lemma|def|abbrev)(?![\w'!?])"
)


def _without_helpers(prefix: str, text: str) -> tuple[str, tuple[int, str] | None]:
    """``text`` with a helper block taken out, and the block with its first line number: the
    lines between the statement's preamble and its declaration (``layout.declaration_start``).
    ``None`` when ``text`` has no such block, so the caller's comparison is the old one."""
    at = layout.declaration_start(prefix)
    preamble, declaration = prefix[:at], prefix[at:]
    if not text.startswith(preamble) or text.startswith(prefix):
        return text, None
    rest = text[len(preamble) :]
    found = rest.find(declaration)
    if found <= 0 or rest[found - 1] != "\n":
        return text, None
    return preamble + rest[found:], (preamble.count("\n") + 1, rest[:found])


def helper_problem(block: str, *, first_line: int) -> Diagnostic | None:
    """F00-T11: a helper block holds private ``theorem``/``lemma``/``def``/``abbrev``
    declarations and nothing in ``HELPER_FORBIDDEN_RE``."""
    code = layout.strip_comments(block)

    def refusal(offset: int, token: str, reason: str) -> Diagnostic:
        line = first_line + code.count("\n", 0, offset)
        return Diagnostic(
            "helper-forbidden",
            f"Proof.lean's helper block may not hold `{token}` (line {line}): {reason}",
            {"line": line, "token": token, "got": block.splitlines()[line - first_line]},
        )

    bad = HELPER_FORBIDDEN_RE.search(code)
    decls = [m for m in HELPER_DECL_RE.finditer(code) if "private" not in m.group("mods")]
    if decls and (bad is None or decls[0].start("kind") < bad.start()):
        m = decls[0]
        return refusal(
            m.start("kind"),
            m.group("kind"),
            "a helper is declared `private`, so its name never reaches an importer",
        )
    if bad is not None:
        token = bad.group("word") or bad.group("attr") or bad.group("hash")
        return refusal(
            bad.start(),
            token,
            "helpers are private theorem, lemma, def or abbrev declarations, and nothing that "
            "sets an option, adds to the environment or changes how the statement parses",
        )
    return None


def _first_divergent_line(expected: str, got: str) -> int:
    exp_lines = expected.splitlines()
    got_lines = got.splitlines()
    for i, e in enumerate(exp_lines):
        g = got_lines[i] if i < len(got_lines) else ""
        is_last = i == len(exp_lines) - 1
        if (g != e) if not is_last else (not g.startswith(e)):
            return i + 1
    return len(exp_lines)


def _line(text: str, n: int) -> str:
    lines = text.splitlines()
    return lines[n - 1] if 0 < n <= len(lines) else ""


# --- what a path is (F07-R3, R9, R10; F08-R2, R5, R8) --------------------------------------------
#
# Every path a submission may touch has exactly one role. ``locate`` is the whole grammar in one
# place, so the modes (``opn_gate.modes``) classify a diff by asking what each path is rather than
# by matching prefixes of their own.

Role = Literal[
    "proof",  # the node's Proof.lean (D-3): a proof, counterexample or vacuity certificate
    "waiver",  # waivers/native_decide.yaml (F02-R8)
    "partial",  # a .lean assembly under attempts/ (D-12 #5): the node stays open
    "alternate",  # attempts/<ts>-<pseudonym>-alternate.lean: a later proof of a proved node (D-25)
    "hole-witness",  # attempts/<assembly>.<n>.witness: a witness a partial carries (F07-R23)
    "hole-proof",  # attempts/<assembly>.<n>.proof: a proof a partial carries (F32-R1)
    "postmortem",  # attempts/<ts>-<contributor>.yaml (D-13)
    "precheck-record",  # attempts/precheck/<name>.json (D-34)
    "annex",  # annex/<hash>.md (D-31)
    "explainer",  # explainer/<hash>.md (D-3, D-36)
    "explainer-signature",  # explainer/signed/<hash>-<n>.yaml: a comprehension claim (F15-R8)
    "gloss",  # nodes/<id>/gloss/<hash>.md or targets/<id>/gloss/<hash>.md (F20-R1, D-3 v3.30)
    "gloss-signature",  # gloss/signed/<hash>-<n>.yaml beside its gloss (F20-R8)
    "approach-record",  # targets/<id>/approaches/<name>.yaml (D-14 mechanism 3)
    "node",  # META.yaml, Statement.lean, Context.lean: the node's definition, added once (D-3)
    "witness",  # Witness.lean: added with the node, or filled in on a hole's slot (F08-R5)
    "relation",  # Relation.lean: a variant's D-30 label and proof, added with the node
    "keep",  # <dir>/.gitkeep: D-3's required empty directories, added with the node
    "node-status",  # nodes/<id>/status/<name>.yaml: a curator record (F03-Q3, F08-R8)
    "target-status",  # targets/<id>/status/<name>.yaml: a curator declaration (D-33)
    "revision-request",  # nodes/<id>/revisions/<name>.yaml (D-8, F08-R6)
    "defect-claim",  # nodes/<id>/defects/ or targets/<id>/defs/defects/<name>.yaml (D-16, F08-R7)
    "target-record",  # targets/<id>/target.yaml: D-6's five artifacts (F11-R1, R2)
    "gate-spec",  # targets/<id>/gate-spec.json: the pins the target runs under (D-35, F11-R2)
    "definition",  # targets/<id>/defs/<Name>.lean: an object the statements are stated over
    "fidelity",  # targets/<id>/fidelity/<subject>-<n>.yaml: a D-9 certificate (F11-R3)
    "qa-record",  # targets/<id>/qa/<subject>-<n>.yaml: one run of the QA pass (F12-R1)
    "qa-file",  # targets/<id>/qa/{exhibits,consequences,briefs,backtranslation}/<name> (F12)
    "attempts-ledger",  # targets/<id>/attempts.yaml: D-9's documented attempts (F12-R10)
    "drift-record",  # targets/<id>/drift/<name>.yaml: the watcher's flag (F12-R11, R12)
    "relevance",  # nodes/<id>/relevance.yaml: a related variant's one signature (F12-R13)
    "statement-evidence",  # targets/<id>/evidence/root-<n>.yaml: catalog evidence (F14-R3)
    "formalization",  # targets/<id>/formalizations/<name>/formalization.yaml (F14-R7)
    "formalization-statement",  # targets/<id>/formalizations/<name>/Statement.lean (F14-R7)
    "steward",  # targets/<id>/stewards/<n>.yaml: a signed commitment or step-down (F15-R1)
    "policy",  # policy.json at the graph root: the steward rule's switch (F15-R3, Q2)
    "writeup",  # targets/<id>/writeup/<n>.yaml: a signed paper or note record (F15-R6)
    "motion",  # targets/<id>/motions/<n>.yaml: a question put to the panel (F24-R2)
    "vote",  # targets/<id>/votes/<n>.yaml: a panel member's vote on a motion (F24-R3)
    "proposed-for",  # nodes/<id>/proposed-for/<ts>-<pseudonym>.yaml: a pointer (F18-R8, D-14)
    "withdrawal",  # nodes/<id>/withdrawals/<ts>-<curator>.yaml: a record withdrawn (F08-T31)
    "credit-correction",  # targets/<id>/credit-corrections/<ts>-<curator>.yaml (F07-T66)
    "literature",  # nodes/<id>/literature/<ts>-<contributor>.yaml: a literature status (D-25 v3.35)
    "shelving",  # nodes/<id>/shelving/<ts>-<login>.yaml: a shelving (D-14 v3.47, F31-R1)
    "explanation",  # targets/<id>/explanation/<hash>.yaml: a video's script (D-3 v3.54, F38-R1)
    "explanation-signature",  # targets/<id>/explanation/signed/<hash>-<n>.yaml (F38-R4)
    "explanation-answer",  # targets/<id>/explanation/answers/<hash>.yaml (D-3 v3.56, F39-R1)
    # targets/<id>/explanation/answers/signed/<hash>-<n>.yaml (D-3 v3.57, F40-R19)
    "explanation-answer-signature",
    "registration",  # targets/<id>/registrations/<date>-<n>.yaml: a registry record (D-10 v3.37)
    "display-name",  # names/<pseudonym>.yaml at the graph root: an opt-in display name (D-3 v3.37)
    "operator-record",  # operators/<pseudonym>/<ts>-<curator>.yaml: whose identities (D-19 v3.51)
    # F26-R1 (D-9 v3.39): the formalization review's records under targets/<id>/review/.
    "review",  # review/review.yaml: the opening, the words, the cases, the concepts
    "candidate",  # review/candidates/<id>.yaml beside <id>.lean: one formalization
    "intent-test",  # review/tests/<id>.yaml beside <id>.lean: a test with its expected result
    "review-question",  # review/questions/<id>.yaml: a question to the intent signer
    "review-answer",  # review/answers/<id>.yaml: the intent signer's signed answer
    "pair",  # review/pairs/<a>--<b>.yaml: two directions, each proved, refuted or open
    "review-exhibit",  # review/exhibits/<id>.json beside <id>.lean: a kernel-checked result
    "pair-proof",  # review/pair-proofs/<a>--<b>--<direction>--<stamp>-<author>.yaml (F26-T16)
    "review-signature",  # review/signatures/<role>-<date>-<n>.yaml: a signer's decision
    # F35-R1 (D-38 v3.53): an imported development under targets/<id>/imports/<name>/.
    "import-record",  # imports/<name>/import.yaml: where each vendored file came from
    "import-source",  # imports/<name>/src/<path>: the authors' Lean, byte for byte
    # F35-T7 (D-37 v3.53): a grouping, its signatures, and a paper's source held beside them.
    "grouping",  # targets/<id>/groupings/<sha256>.yaml: a reading of the Lean against a paper
    "grouping-signature",  # groupings/signed/<hash>-<n>.yaml: a steward's or curator's signature
    "source-record",  # targets/<id>/sources/<sha256>/source.yaml: where a paper's text came from
    "source-file",  # targets/<id>/sources/<sha256>/<path>: the text itself, as received
]

#: Roles that claim nothing and merge on schema and path checks alone (F07-R9).
APPEND_ROLES: tuple[Role, ...] = (
    "postmortem",
    "precheck-record",
    "annex",
    "approach-record",
    "revision-request",
    "defect-claim",
    # F08-T40 (D-25 v3.35): unsigned, anyone's proposal; signed, a steward's or curator's
    # confirmation, checked as a steward record is (``modes.check_literature_record``).
    "literature",
    # F31-R1 (D-14 v3.47): always signed, a steward's or curator's judgment; checked as a
    # literature confirmation is (``modes.check_shelving_record``).
    "shelving",
    # F38-R1, R4 (D-3 v3.54): an explanation and a signature on one claim nothing a verdict
    # reads; each has a check of its own (``modes.check_explanation``,
    # ``modes.check_explanation_signature``). Not the words family: no model lock, no drafts.
    "explanation",
    "explanation-signature",
    # F39-R1 (D-3 v3.56): an answer to a question on an explanation, from anyone; commentary,
    # with a check of its own (``modes.check_explanation_answer``).
    "explanation-answer",
    # F40-R19 (D-3 v3.57): a steward's or curator's signature on an answer, which may arrive in
    # the pull request that files the answer (F40-Q5); checked as an explanation's signature is
    # (``modes.check_explanation_answer_signature``). It claims nothing a verdict reads.
    "explanation-answer-signature",
)

#: Appends that may carry a Lean exhibit, which the gate elaborates in the sandbox (F08-R6, R7).
EXHIBIT_ROLES: tuple[Role, ...] = ("revision-request", "defect-claim")

#: The files a new node directory is made of (F08-R2): a proposal adds these and nothing else.
NODE_ROLES: tuple[Role, ...] = ("node", "witness", "relation", "keep")

#: The records only a listed curator may add (F08-R8; D-8, D-29, D-33) — and, since F12, the
#: QA record and its files: the pass is the curator's act and a grade rests on it (F12-R9).
CURATOR_ROLES: tuple[Role, ...] = (
    "node-status",
    "target-status",
    "qa-record",
    "qa-file",
    "attempts-ledger",
    "drift-record",
    "relevance",
    "statement-evidence",  # F14-R4: a curator records the catalog's evidence for a root
    "formalization",  # F14-R7: a curator adds a second formalization, never a node
    "formalization-statement",
    "policy",  # F15-R3: the steward rule is switched by a curator, in the open
    "withdrawal",  # F08-T31 (D-18 v3.27): a status record or defect claim withdrawn, by a curator
    "credit-correction",  # F07-T66 (D-19 v3.27): a ledger line corrected, by a curator
    "operator-record",  # F34-T13 (D-19 v3.51): identities named as one operator's, by a curator
)

#: What a curated intake adds beside the root node (F11-R2; D-6): the target's own files. A pull
#: request carrying any of these is an intake, and an intake is a curator's act.
INTAKE_ROLES: tuple[Role, ...] = ("target-record", "gate-spec", "definition", "fidelity")

#: Roles that may be modified as well as added: a proof is resubmittable, a waiver follows it, and
#: a hole's witness slot is filled in place (F08-R5) — everything else is append-only.
#: The attempts ledger is one file that grows (F12-R10): modified in place, entries only added.
#: The target record takes its D-10 posting in place (F11-R5): ``modes.check_posting`` holds the
#: modification to that one field, null to a posting, and a target record is never deleted.
#: The policy file is the one switch that flips both ways (F15-Q2), by a curator's pull request.
#: A display name is one file per pseudonym (F25-R6): a later record replaces it, a null name
#: withdraws it, and the history is the trail (F25-Q6).
MODIFIABLE_ROLES: tuple[Role, ...] = (
    "proof",
    "waiver",
    "witness",
    "attempts-ledger",
    "target-record",
    "policy",
    "display-name",
)

#: The schema versions each record may declare; an annex validates its YAML front matter.
#: A role carries a *set* because D-34 versions rather than edits: `target-status` gained v2
#: when D-9 v3.12 renamed the second rung (F11-R12), and v1 records stay valid forever.
SCHEMAS_FOR_ROLE: dict[Role, tuple[str, ...]] = {
    "postmortem": ("postmortem/v1", "postmortem/v2"),  # v2: model_and_tooling (D-23)
    "precheck-record": ("precheck-record/v1",),
    "annex": ("annex/v1", "annex/v2"),  # v2: a stepped outline (F18-R6, D-31 v3.26)
    "approach-record": ("approach-record/v1",),
    "node-status": ("node-status/v1",),
    "target-status": ("target-status/v1", "target-status/v2"),
    "revision-request": ("revision-request/v1", "revision-request/v2"),
    "defect-claim": ("defect-claim/v1", "defect-claim/v2", "defect-claim/v3"),  # v3: F08-T17
    "qa-record": ("qa/v1", "qa/v2"),  # v2: a row names what it compared against (F14-R8)
    "attempts-ledger": ("attempts/v1",),
    "drift-record": ("drift/v1",),
    "relevance": ("relevance/v1",),
    "statement-evidence": ("statement-evidence/v1",),
    "formalization": ("formalization/v1",),
    # v2: via and admitted_by (F23-R9); v3: admitted_by may be motion:<n> (F24-R4)
    "steward": ("steward/v1", "steward/v2", "steward/v3"),
    # v2: steward_admission (F23-R9); v3: the panel's settings (F24-R1)
    "policy": ("policy/v1", "policy/v2", "policy/v3", "policy/v4"),  # v4: review_openers (F26-R2)
    "explainer-signature": (
        "explainer-signature/v1",
        "explainer-signature/v2",
        "explainer-signature/v3",
    ),  # v2: the sections approved (F21-R13); v3: via (F23-R11)
    "gloss-signature": (
        "gloss-signature/v1",
        "gloss-signature/v2",
        "gloss-signature/v3",
    ),  # v2: the sections approved (F21-R13); v3: via (F23-R11)
    "writeup": ("writeup/v1", "writeup/v2"),  # v2: a write-up's life (F24-R5)
    "motion": ("motion/v1",),
    "vote": ("vote/v1",),
    "proposed-for": ("proposed-for/v1",),
    "withdrawal": ("withdrawal/v1", "withdrawal/v2"),  # v2: gloss and explainer versions (F20)
    "credit-correction": ("credit-correction/v1",),
    # F08-T40 (D-25 v3.35); v2: disputes (F08-T43, D-25 v3.45).
    "literature": ("literature/v1", "literature/v2"),
    "shelving": ("shelving/v1",),  # F31-R1 (D-14 v3.47)
    "explanation": ("explanation/v1",),  # F38-R1 (D-3 v3.54)
    "explanation-signature": ("explanation-signature/v1",),  # F38-R4
    "explanation-answer": ("explanation-answer/v1",),  # F39-R1 (D-3 v3.56)
    "explanation-answer-signature": ("explanation-answer-signature/v1",),  # F40-R19 (v3.57)
    "registration": ("registration/v1",),  # F25-R5 (D-10 v3.37)
    # F26-R1 (D-9 v3.39): the review's records.
    "review": ("review/v1",),
    "candidate": ("candidate/v1",),
    "intent-test": ("intent-test/v1",),
    "review-question": ("review-question/v1",),
    "review-answer": ("review-answer/v1",),
    "pair": ("pair/v1",),
    "review-exhibit": ("exhibit/v1",),
    "pair-proof": ("pair-proof/v1",),  # F26-T16 (R8): a contributor's settled direction
    "review-signature": ("review-signature/v1",),
    "display-name": ("display-name/v1", "display-name/v2"),  # v2: the GitHub login (v3.51)
    "operator-record": ("operator/v1",),  # F34-T13 (D-19 v3.51)  # F25-R6 (D-3 v3.37)
    "import-record": ("import/v1",),  # F35-R1 (D-38 v3.53)
    # F35-T7 (D-37 v3.53)
    "grouping": ("grouping/v2",),
    "grouping-signature": ("grouping-signature/v1",),
    "source-record": ("source/v1",),
}

#: Roles whose file name is the SHA-256 of the file (D-31 annexes; D-3 explainers and glosses;
#: D-3 v3.54 explanations, whose files are YAML rather than Markdown, and v3.56 their answers).
CONTENT_HASHED_ROLES: tuple[Role, ...] = (
    "annex",
    "explainer",
    "gloss",
    "explanation",
    "explanation-answer",
)

ANNEX_MAX_BYTES = 64 * 1024  # F07 §6
YAML_SUFFIXES: tuple[str, ...] = (".yaml", ".yml")
KEEP_FILE = ".gitkeep"
NODE_DEFINITION_FILES: tuple[str, ...] = ("META.yaml", "Statement.lean", "Context.lean")
WITNESS_FILE = "Witness.lean"
RELATION_FILE = "Relation.lean"
RELEVANCE_FILE = "relevance.yaml"
KEEP_DIRS: tuple[str, ...] = ("attempts", "annex", "explainer", "gloss")  # gloss/: v3.30
#: What a QA run leaves under ``targets/<id>/qa/`` (F12-R1, R6, R7), each directory flat.
QA_SUBDIRS: dict[str, tuple[str, ...]] = {
    "exhibits": (".lean",),
    "consequences": (".lean",),
    "briefs": (".md",),
    "backtranslation": (".md",),
}

#: The node directories that hold flat YAML records, and the role of a record there.
RECORD_DIRS: dict[str, Role] = {
    "status/": "node-status",
    "revisions/": "revision-request",
    "defects/": "defect-claim",
    # F18-R8 (D-14 v3.26): which node of the target this one was proposed for. Its own role and
    # its own mode, never an append: only the proposer or a curator writes one (F18-T6).
    "proposed-for/": "proposed-for",
    # F08-T31 (D-14, D-18 v3.27): a curator's withdrawal of one of this node's status records or
    # defect claims. Under the node whose record it names, so every reader that takes a node
    # directory finds it beside what it withdraws, and a record of another node or target cannot
    # be named at all.
    "withdrawals/": "withdrawal",
    # F08-T40 (D-3, D-25 v3.35): what the literature says of the statement, a proposal until a
    # steward of the target or a curator confirms it by a signed record of their own.
    "literature/": "literature",
    # F31-R1 (D-14 v3.47): a steward's or curator's shelving of the statement or retirement of
    # one of its decompositions, and the record that lifts one; derived, never a status.
    "shelving/": "shelving",
}

_NODE_PATH_RE = re.compile(r"^targets/(?P<target>[^/]+)/nodes/(?P<node>[^/]+)/(?P<rest>.+)$")
_TARGET_PATH_RE = re.compile(r"^targets/(?P<target>[^/]+)/(?P<rest>.+)$")
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
#: D-8's revision of ``<slug>`` is ``<slug>-v<n>`` (F08-Q16: the document writes ``@v<n>``, and the
#: version rides inside the id's own alphabet so no id pattern changes). The suffix is reserved:
#: a proposal may not end in one, and only a curator adds a directory that does.
_NODE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
VERSION_RE = re.compile(r"^(?P<base>[a-z0-9][a-z0-9-]*?)-v(?P<n>[1-9][0-9]*)$")


def is_versioned(node_id: str) -> bool:
    """Whether ``node_id`` is a D-8 revision (``<slug>-v<n>``), which only a curator may add."""
    return VERSION_RE.match(node_id) is not None


@dataclass(frozen=True)
class Located:
    """A path that is part of some submission, and what it is."""

    role: Role
    path: str
    target_id: str
    node_id: str | None  # None for the target-scoped approach record


#: The target id a graph-scoped file is located under: no target's id can be empty, so the
#: one graph-root file a pull request may touch (``policy.json``, F15-R3) sits under it alone,
#: and a pull request mixing it with any target's files is refused as touching two targets.
GRAPH_SCOPE = ""
POLICY_FILE = "policy.json"
#: F25-R6 (D-3 v3.37): ``names/<pseudonym>.yaml``, the other graph-root file a pull request may
#: touch, scoped like ``policy.json`` so it never rides with a target's files. The stem is the
#: pseudonym, in the service's own grammar for one (``opn_api.identity.PSEUDONYM_RE``).
NAMES_DIR = "names"
#: F34-T13 (D-19 v3.51): ``operators/<operator>/<timestamp>-<curator>.yaml``, a curator's record
#: that ledger identities are one operator's, graph-scoped like ``names/``; the directory is named
#: for the operator, in the pseudonym grammar.
OPERATORS_DIR = "operators"
PSEUDONYM_RE = re.compile(r"^[A-Za-z0-9-]{1,39}$")
#: F25-R5 (D-10 v3.37): a target's registry records, target-scoped like its approach records.
REGISTRATIONS_DIR = "registrations"
#: F26-R1 (D-9 v3.39): a target's formalization review, its records under one directory.
REVIEW_DIR = "review"
#: The review's sub-directories, each one role; review.yaml itself is the opening.
REVIEW_ROLES_BY_DIR: dict[str, Role] = {
    "candidates": "candidate",
    "tests": "intent-test",
    "questions": "review-question",
    "answers": "review-answer",
    "pairs": "pair",
    "exhibits": "review-exhibit",
    "pair-proofs": "pair-proof",
    "signatures": "review-signature",
}
#: The review records that carry a Lean file beside the YAML (or JSON), named for the record.
REVIEW_LEAN_ROLES: tuple[Role, ...] = ("candidate", "intent-test", "review-exhibit")
#: F35-R1 (D-38 v3.53): a target's imported developments, ``imports/<name>/`` each: the record
#: and the vendored tree under ``src/``, which may nest as the authors' modules do.
IMPORTS_DIR = "imports"
IMPORT_RECORD_FILE = "import.yaml"
IMPORT_SRC_DIR = "src"
#: F35-R4, R5: what the import build writes beside the record. A job's files, never a pull
#: request's: ``locate`` gives them no role, so a submission touching one is refused by path.
IMPORT_JOB_FILES: tuple[str, ...] = ("attestation.json", "declarations.json")
#: The roles of an import pull request (mode ``import``), and nothing else's.
IMPORT_ROLES: tuple[Role, ...] = ("import-record", "import-source")
#: A path under ``src/``, in ``import/v1``'s own grammar for one (its ``src_path``), with no
#: empty segment and no trailing slash: what a file of the tree can be called.
_IMPORT_SRC_PATH_RE = re.compile(r"^(?!/)(?!.*(^|/)\.\.?(/|$))(?!.*//)[A-Za-z0-9._/+-]+(?<!/)$")


def import_parts(path: str) -> tuple[str, str, str] | None:
    """``(target, name, rest)`` for a path inside ``targets/<target>/imports/<name>/``, whatever
    ``rest`` is; ``None`` for any other path. The import mode asks it of a path ``locate`` gave
    no role, to say the file is outside the import's two places (F35-R2)."""
    m = _TARGET_PATH_RE.match(path)
    if m is None or not _ID_RE.match(m.group("target")):
        return None
    head, _, tail = m.group("rest").partition("/")
    name, _, rest = tail.partition("/")
    if head != IMPORTS_DIR or not rest or not _ID_RE.match(name):
        return None
    return m.group("target"), name, rest


#: F35-T7 (D-37 v3.53; F35-R8, R10, R11): a target's groupings and their signatures, flat, and
#: the source text of the papers they anchor to, one directory per source named for its hash.
GROUPINGS_DIR = "groupings"
SOURCES_DIR = "sources"
SOURCE_RECORD_FILE = "source.yaml"
#: A source directory is added whole and never changed: these roles are in no mode but `source`.
SOURCE_ROLES: tuple[Role, ...] = ("source-record", "source-file")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
#: One segment of a file's path below a source directory: no dot-file, nothing that climbs.
_SOURCE_SEGMENT_RE = re.compile(r"^[A-Za-z0-9_+-][A-Za-z0-9._+-]*$")


def is_source_path(rest: str) -> bool:
    """Whether ``rest``, a path below ``sources/<sha256>/``, may be a file of a source: every
    segment plain. What kinds of file a source holds is its check's question, with a code of
    its own (``sources.check_record``)."""
    return bool(rest) and all(_SOURCE_SEGMENT_RE.match(part) for part in rest.split("/"))


def _f35_role(head: str, name: str) -> Role | None:  # noqa: PLR0911 — one per path
    """F35-T7: the role of ``targets/<id>/<head>/<name>`` under ``groupings/`` or ``sources/``."""
    if head == GROUPINGS_DIR:
        if _is_flat(name, YAML_SUFFIXES):
            return "grouping"
        if name.startswith("signed/") and _is_flat(name[7:], YAML_SUFFIXES):
            return "grouping-signature"
        return None
    if head == SOURCES_DIR:
        directory, _, leaf = name.partition("/")
        if not _SHA256_RE.match(directory):
            return None
        if leaf == SOURCE_RECORD_FILE:
            return "source-record"
        return "source-file" if is_source_path(leaf) else None
    return None


def locate(path: str) -> Located | None:  # noqa: PLR0911, PLR0912, PLR0915 — one per D-3 entry
    """The role of ``path``, or ``None`` when no mode may touch it (F07-R3's rejection)."""
    if path == POLICY_FILE:
        return Located("policy", path, GRAPH_SCOPE, None)
    head, _, leaf = path.partition("/")
    if head == NAMES_DIR and _is_flat(leaf, YAML_SUFFIXES):
        # F25-R6: one file per pseudonym, named for it; anything else under names/ is nobody's.
        if PSEUDONYM_RE.match(PurePosixPath(leaf).stem):
            return Located("display-name", path, GRAPH_SCOPE, None)
        return None
    if head == OPERATORS_DIR:
        # F34-T13: one directory per operator, its records flat inside it; nothing else is anyone's
        operator, _, name = leaf.partition("/")
        if PSEUDONYM_RE.match(operator) and _is_flat(name, YAML_SUFFIXES):
            return Located("operator-record", path, GRAPH_SCOPE, None)
        return None
    node_match = _NODE_PATH_RE.match(path)
    if node_match is not None:
        target, node = node_match.group("target"), node_match.group("node")
        if not (_ID_RE.match(target) and _NODE_ID_RE.match(node)):
            return None
        role = _node_role(node_match.group("rest"))
        return None if role is None else Located(role, path, target, node)
    target_match = _TARGET_PATH_RE.match(path)
    if target_match is not None and _ID_RE.match(target_match.group("target")):
        rest = target_match.group("rest")
        head, _, name = rest.partition("/")
        if head == "approaches" and _is_flat(name, YAML_SUFFIXES):
            return Located("approach-record", path, target_match.group("target"), None)
        # F35-T7 (D-37 v3.53): groupings, their signatures, and held source text.
        if head in (GROUPINGS_DIR, SOURCES_DIR):
            f35 = _f35_role(head, name)
            return None if f35 is None else Located(f35, path, target_match.group("target"), None)
        # F25-R5 (D-10 v3.37): a registry record, by a curator or a steward of the target.
        if head == REGISTRATIONS_DIR and _is_flat(name, YAML_SUFFIXES):
            return Located("registration", path, target_match.group("target"), None)
        # F26-R1 (D-9 v3.39): the review's records; a Lean file beside a candidate, a test or an
        # exhibit takes that record's role, so one pull request carries both or neither.
        if head == REVIEW_DIR:
            if _is_flat(name, YAML_SUFFIXES) and PurePosixPath(name).stem == "review":
                return Located("review", path, target_match.group("target"), None)
            sub, _, leaf = name.partition("/")
            role = REVIEW_ROLES_BY_DIR.get(sub)
            if role is None or not leaf or "/" in leaf:
                return None
            suffixes = (
                (*YAML_SUFFIXES, ".json", ".lean") if role in REVIEW_LEAN_ROLES else YAML_SUFFIXES
            )
            if role == "review-exhibit":
                suffixes = (".json", ".lean")
            if _is_flat(leaf, suffixes):
                return Located(role, path, target_match.group("target"), None)
            return None
        # F35-R1 (D-38 v3.53): an imported development's record and its vendored files. The
        # attestation and the declaration index beside them are the import build's (R4, R5).
        if head == IMPORTS_DIR:
            directory, _, leaf = name.partition("/")
            if not _ID_RE.match(directory):
                return None
            if leaf == IMPORT_RECORD_FILE:
                return Located("import-record", path, target_match.group("target"), None)
            inside = leaf.removeprefix(IMPORT_SRC_DIR + "/")
            if inside != leaf and _IMPORT_SRC_PATH_RE.match(inside):
                return Located("import-source", path, target_match.group("target"), None)
            return None
        if head == "status" and _is_flat(name, YAML_SUFFIXES):
            return Located("target-status", path, target_match.group("target"), None)
        if head == "defs" and name.startswith("defects/") and _is_flat(name[8:], YAML_SUFFIXES):
            return Located("defect-claim", path, target_match.group("target"), None)
        # F11-R2: the files a curated intake adds beside the root node.
        if rest == "target.yaml":
            return Located("target-record", path, target_match.group("target"), None)
        if rest == "gate-spec.json":
            return Located("gate-spec", path, target_match.group("target"), None)
        if rest == "attempts.yaml":
            return Located("attempts-ledger", path, target_match.group("target"), None)
        # F07-T66 (D-19 v3.27): a curator's correction of a ledger line of this target. Under the
        # target the line names, since a submission reaches only targets/** and policy.json and
        # the bot-owned ledger/ stays no submission's path (D-35).
        if head == "credit-corrections" and _is_flat(name, YAML_SUFFIXES):
            return Located("credit-correction", path, target_match.group("target"), None)
        if head == "drift" and _is_flat(name, YAML_SUFFIXES):
            return Located("drift-record", path, target_match.group("target"), None)
        if head == "defs" and _is_flat(name, (".lean",)):
            return Located("definition", path, target_match.group("target"), None)
        if head == "fidelity" and _is_flat(name, YAML_SUFFIXES):
            return Located("fidelity", path, target_match.group("target"), None)
        # F14-R3: the root's catalog evidence, beside the certificates it does not replace.
        if head == "evidence" and _is_flat(name, YAML_SUFFIXES):
            return Located("statement-evidence", path, target_match.group("target"), None)
        # F15-R1: a steward's signed commitment or step-down, append-only.
        if head == "stewards" and _is_flat(name, YAML_SUFFIXES):
            return Located("steward", path, target_match.group("target"), None)
        # F20-R1 (D-3 v3.30): a definition module's gloss, beside the defs/ it describes; its
        # signatures (R8) under gloss/signed/; and a withdrawal of one of its versions (R7).
        if head == "gloss" and _is_flat(name, (".md",)):
            return Located("gloss", path, target_match.group("target"), None)
        if head == "gloss" and name.startswith("signed/") and _is_flat(name[7:], YAML_SUFFIXES):
            return Located("gloss-signature", path, target_match.group("target"), None)
        if head == "withdrawals" and _is_flat(name, YAML_SUFFIXES):
            return Located("withdrawal", path, target_match.group("target"), None)
        # F38-R1, R4 (D-3 v3.54): a settled target's explanation, named for its bytes, and a
        # steward's or curator's signature on one under explanation/signed/.
        if head == "explanation" and _is_flat(name, YAML_SUFFIXES):
            return Located("explanation", path, target_match.group("target"), None)
        if (
            head == "explanation"
            and name.startswith("signed/")
            and _is_flat(name[7:], YAML_SUFFIXES)
        ):
            return Located("explanation-signature", path, target_match.group("target"), None)
        # F39-R1 (D-3 v3.56): an answer to a question on the explanation, named for its bytes,
        # under explanation/answers/. The two patterns above take flat files and signed/ alone,
        # so neither claims this path.
        if (
            head == "explanation"
            and name.startswith("answers/")
            and _is_flat(name[8:], YAML_SUFFIXES)
        ):
            return Located("explanation-answer", path, target_match.group("target"), None)
        # F40-R19 (D-3 v3.57): a steward's or curator's signature on an answer, under
        # explanation/answers/signed/. The answer's pattern takes flat files alone, so it does
        # not claim this path, and this one takes nothing nested deeper.
        if (
            head == "explanation"
            and name.startswith("answers/signed/")
            and _is_flat(name[15:], YAML_SUFFIXES)
        ):
            return Located("explanation-answer-signature", path, target_match.group("target"), None)
        # F15-R6: a signed write-up record, append-only; the note's text stays note.md.
        if head == "writeup" and _is_flat(name, YAML_SUFFIXES):
            return Located("writeup", path, target_match.group("target"), None)
        # F24-R2, R3: the panel's motions and votes, append-only and numbered.
        if head == "motions" and _is_flat(name, YAML_SUFFIXES):
            return Located("motion", path, target_match.group("target"), None)
        if head == "votes" and _is_flat(name, YAML_SUFFIXES):
            return Located("vote", path, target_match.group("target"), None)
        # F14-R7: a second formalization, outside nodes/, so never a node.
        if head == "formalizations":
            directory, _, leaf = name.partition("/")
            if _ID_RE.match(directory) and leaf == "formalization.yaml":
                return Located("formalization", path, target_match.group("target"), None)
            if _ID_RE.match(directory) and leaf == "Statement.lean":
                return Located("formalization-statement", path, target_match.group("target"), None)
        # F12-R1: the QA record beside the certificates, and the files a run leaves.
        if head == "qa" and _is_flat(name, YAML_SUFFIXES):
            return Located("qa-record", path, target_match.group("target"), None)
        if head == "qa":
            sub, _, leaf = name.partition("/")
            if sub in QA_SUBDIRS and _is_flat(leaf, QA_SUBDIRS[sub]):
                return Located("qa-file", path, target_match.group("target"), None)
    return None


def _node_role(rest: str) -> Role | None:  # noqa: PLR0911, PLR0912 — one branch per D-3 entry
    if rest == "Proof.lean":
        return "proof"
    if rest == WAIVER_PATH:
        return "waiver"
    if rest in NODE_DEFINITION_FILES:
        return "node"
    if rest == WITNESS_FILE:
        return "witness"
    if rest == RELATION_FILE:
        return "relation"
    if rest == RELEVANCE_FILE:
        return "relevance"
    if any(rest == f"{d}/{KEEP_FILE}" for d in KEEP_DIRS):
        return "keep"
    for directory, role in RECORD_DIRS.items():
        if rest.startswith(directory):
            return role if _is_flat(rest[len(directory) :], YAML_SUFFIXES) else None
    if rest.startswith("attempts/precheck/"):
        name = rest[len("attempts/precheck/") :]
        return "precheck-record" if _is_flat(name, (".json",)) else None
    if rest.startswith("attempts/"):
        name = rest[len("attempts/") :]
        # F07-R23 (D-29 v3.24): a witness a partial carries for one of its holes. Not `.lean`,
        # so nothing that reads attempts/*.lean for assemblies takes it for one.
        if _is_flat(name, (carried.SUFFIX,)) and carried.is_carried(name):
            return "hole-witness"
        # F32-R1 (D-29 v3.49): a proof a partial carries for one of its holes; not `.lean`, for
        # the same reason (F32-Q2).
        if _is_flat(name, (carried.PROOF_SUFFIX,)) and carried.is_carried_proof(name):
            return "hole-proof"
        if _is_flat(name, (".lean",)):
            return "alternate" if name.endswith(ALTERNATE_SUFFIX) else "partial"
        return "postmortem" if _is_flat(name, YAML_SUFFIXES) else None
    if rest.startswith("annex/"):
        return "annex" if _is_flat(rest[len("annex/") :], (".md",)) else None
    if rest.startswith("explainer/signed/"):
        name = rest[len("explainer/signed/") :]
        return "explainer-signature" if _is_flat(name, YAML_SUFFIXES) else None
    if rest.startswith("explainer/"):
        return "explainer" if _is_flat(rest[len("explainer/") :], (".md",)) else None
    if rest.startswith("gloss/signed/"):  # F20-R8: a steward's or curator's signature on one
        name = rest[len("gloss/signed/") :]
        return "gloss-signature" if _is_flat(name, YAML_SUFFIXES) else None
    if rest.startswith("gloss/"):  # F20-R1: prose about one of the node's Lean files
        return "gloss" if _is_flat(rest[len("gloss/") :], (".md",)) else None
    return None


def _is_flat(name: str, suffixes: tuple[str, ...]) -> bool:
    """A file directly in the directory, with one of these suffixes — never a nested tree."""
    return "/" not in name and name != "" and PurePosixPath(name).suffix in suffixes


def check_content_hash_name(located: Located, data: bytes) -> Diagnostic | None:
    """R9: an annex is named for its own content, so a citation is mechanical (D-31) and a
    correction is a new file rather than an edit — which is also D-3's rule for explainers."""
    stem = PurePosixPath(located.path).stem
    digest = schemas.content_hash(data)
    if stem == digest:
        return None
    return Diagnostic(
        "content-hash-name",
        f"{located.path}: a {located.role} is named for the SHA-256 of its content",
        {
            "path": located.path,
            "expected": f"{digest}{PurePosixPath(located.path).suffix}",
            "role": located.role,
        },
    )


# --- producing a change list -------------------------------------------------------------------


def changes_from_name_status(text: str) -> list[Change]:
    """Parse ``git diff --name-status`` output (tab-separated; renames carry two paths)."""
    out: list[Change] = []
    for raw in text.splitlines():
        if not raw.strip():
            continue
        parts = raw.split("\t")
        code = parts[0][0]
        if code == "R" and len(parts) >= 3:
            out.append(Change("R", parts[2], parts[1]))
        elif code in ("A", "M", "D"):
            out.append(Change(code, parts[1]))  # type: ignore[arg-type]
        else:  # copies, type changes, unmerged: treat as a modification of the named path
            out.append(Change("M", parts[-1]))
    return out


def changes_from_git(repo: Path, base: str, head: str = "HEAD") -> list[Change]:
    proc = subprocess.run(
        ["git", "-C", str(repo), "diff", "--name-status", "--no-renames", f"{base}...{head}"],
        capture_output=True,
        text=True,
        check=True,
    )
    return changes_from_name_status(proc.stdout)


def changes_from_worktree(repo: Path, base: str = "HEAD") -> list[Change]:
    """Working tree (tracked and untracked) against ``base`` — what pregate.sh checks locally."""
    subprocess.run(["git", "-C", str(repo), "add", "-N", "--all"], check=True)
    proc = subprocess.run(
        ["git", "-C", str(repo), "diff", "--name-status", "--no-renames", base],
        capture_output=True,
        text=True,
        check=True,
    )
    return changes_from_name_status(proc.stdout)


def changes_from_trees(base: Path, head: Path) -> list[Change]:
    """Compare two directory trees (tests and reproduce.sh); paths relative to each root."""

    def files(root: Path) -> dict[str, bytes]:
        return {
            p.relative_to(root).as_posix(): p.read_bytes()
            for p in root.rglob("*")
            if p.is_file() and ".git" not in p.parts
        }

    before, after = files(base), files(head)
    out: list[Change] = []
    for path in sorted(set(before) | set(after)):
        if path not in before:
            out.append(Change("A", path))
        elif path not in after:
            out.append(Change("D", path))
        elif before[path] != after[path]:
            out.append(Change("M", path))
    return out
