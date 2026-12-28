"""What the site renders: a graph checkout at a commit plus F03's products (F04-T1; R1, R13).

Everything here is loaded once, validated at the boundary (products against their schemas,
node files by the gate's own layout rules) and handed to the renderer as plain data. A product
that fails validation is a ``SiteError``: the generator writes nothing (R13, C7). No string from
the graph is trusted here — escaping is the renderer's job, and it escapes everything.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field, replace
from pathlib import Path, PurePosixPath
from typing import Any

import yaml

from opn_gate import (
    annex,
    evidence,
    explainers,
    explanations,
    glosses,
    groupings,
    import_build,
    intake,
    layout,
    literature,
    paths,
    records,
    routes,
    schemas,
    sections,
    signed,
    sources,
    watch,
)
from opn_gate import answers as answersmod
from opn_gate import graph as graphmod
from opn_gate import writeup as writeupmod
from opn_gate.signer import Signer

#: The product schema versions this generator can render. A consumer parses by version and old
#: snapshots keep rendering (D-34), so this is a set per product, not a pin: `targets-index/v2`
#: and `graph/v2` add F07-R8's two statuses, which the site shows without needing to know them.
PRODUCT_SCHEMAS: dict[str, tuple[str, ...]] = {
    "frontier.json": (
        "frontier/v1",
        "frontier/v2",
        "frontier/v3",
        "frontier/v4",  # F03-T16: status, cause, needs
        "frontier/v5",  # F03-T18 (D-12 v3.35): circular, literature, literature_proposed
        "frontier/v6",  # F08-T42 (D-12 v3.43): circular retired; the site ignores it on v5
        "frontier/v7",  # F03-T21 (D-25 v3.45): literature.disputes
        "frontier/v8",  # F08-T44 (D-30 v3.46): relation refutes
    ),
    "info.json": ("info/v1", "info/v2"),  # v2: F05-T25
    "targets/index.json": (
        "targets-index/v1",
        "targets-index/v2",
        "targets-index/v3",
        "targets-index/v4",
        "targets-index/v5",  # F14: evidence, step 9 basis, formalizations
        "targets-index/v6",  # F15: policy, stewards, digestion, calibration
        "targets-index/v7",  # F07-T24: step9 may be `calibration`
        "targets-index/v8",  # F23-R14: stewards carry admitted_by and via; link may be null
        "targets-index/v9",  # F24-R6, R7: panel settings, lapse, motions, write-ups
        "targets-index/v10",  # F25-R7: registrations
        "targets-index/v11",  # F26-R17 (D-9 v3.39): the review's state
    ),
    "graph.json": (
        "graph/v1",
        "graph/v2",
        "graph/v3",
        "graph/v4",
        "graph/v5",  # F08-T36: every defect claim
        "graph/v6",  # F08-T39 (D-12 v3.35): circular is a label; literature (D-25 v3.35)
        "graph/v7",  # F25-R7: registrations
        "graph/v8",  # F04-T39 (D-12 v3.38): each row's lemmas, restated nodes under other branches
        "graph/v9",  # F26-R17 (D-9 v3.39): the review's state and the open pair directions
        "graph/v10",  # F28-T8 (D-12 v3.42): each node's closure
        "graph/v11",  # F08-T42 (D-12 v3.43): circular retired; the site ignores it on v6-v10
        "graph/v12",  # F29-T1 (D-25 v3.44): label, label_source, claim; approach
        "graph/v13",  # F08-T43 (D-25 v3.45): literature.disputes
        "graph/v14",  # F08-T44 (D-30 v3.46): relation refutes; target_proofs refutations
        "graph/v15",  # F31-T1 (D-14 v3.47): each row's shelved
        "graph/v16",  # F32-T6 (D-12 v3.49): a proof's record may be a born-proved hole's
    ),
}
log = logging.getLogger(__name__)
KEEP_FILE = ".gitkeep"
_FRONT_MATTER_RE = re.compile(r"\A---\n(?P<head>.*?)\n---\n(?P<body>.*)\Z", re.S)


class SiteError(ValueError):
    """The checkout or its products cannot be rendered faithfully."""


@dataclass(frozen=True)
class Prose:
    """A piece of contributor text with what the record says about its author (R4)."""

    path: str  # relative to the graph root
    text: str
    author: str | None = None
    model: str | None = None
    date: str | None = None
    licence: str | None = None  # F18-R10: annex/v1 records one
    #: F04-T45 (Q44): the front matter's ``schema``, and an ``annex/v2`` annex's step ids
    #: (``annex.steps_of``); ``None`` for an annex that names no steps — a note, not an outline.
    schema: str | None = None
    steps: tuple[str, ...] | None = None

    @property
    def stepped(self) -> bool:
        """F04-T45: an outline (D-31 v3.26) is an annex that names its steps."""
        return bool(self.steps)


#: F18-T3 (R10): the front-matter keys each field is read from. Explainers write ``author`` and
#: ``model``; ``annex/v1`` writes ``contributor`` and ``model_and_tooling`` (and a licence), and
#: until 2026-10-03 every annex on the site read "author not recorded".
PROSE_KEYS: dict[str, tuple[str, ...]] = {
    "author": ("author", "contributor"),
    "model": ("model", "model_and_tooling"),
    "date": ("date",),
    "licence": ("licence",),
}
#: YAML's spellings of nothing: ``model_and_tooling: null`` is no model, not one called "null".
_YAML_NULLS = frozenset({"", "null", "~", "Null", "NULL"})


@dataclass(frozen=True)
class LeanFile:
    """One Lean artifact from the checkout, shown on the site rather than only linked (R14).

    ``attested_hash`` is the ``artifact_hash`` of the attestation naming this file, when one
    does. Only ``Proof.lean`` has one: nothing in the protocol hashes a witness or a partial, so
    those carry ``None`` and the page says what *was* checked instead of claiming a match.
    """

    path: str  # relative to the graph root
    text: str
    content_hash: str  # sha256 of the bytes in the checkout
    attested_hash: str | None = None

    @property
    def verified(self) -> bool:
        """The bytes on the page are the bytes the gate attested."""
        return self.attested_hash is not None and self.attested_hash == self.content_hash

    @property
    def mismatched(self) -> bool:
        """An attestation names a hash for this file and the checkout's bytes are not it.

        Told apart from "no hash anywhere", because they are different facts: a witness has no
        hash by design, while a proof whose hash disagrees is a defect. The renderer withholds
        the text in this case and says why — one node's defect must not decide whether the
        whole graph has a site (the rule the products learned on 2026-09-17).
        """
        return self.attested_hash is not None and self.attested_hash != self.content_hash


@dataclass(frozen=True)
class PartialView:
    """One ``attempts/*.lean`` partial assembly (D-3, D-12 #5) and the records naming it.

    A partial is contributor text no hash in the record binds, so it renders untrusted (R4).
    Two records can name it, both optional: a postmortem, ``v1`` or ``v2`` (``record_path``,
    its ``contributor``, typed fields and v2's declared model), and — for a partial that
    merged — the passing attestation whose step 2 took the file (``graph.partials_of``;
    F04-T35). That attestation is a pass
    against the parent's statement hash and proves nothing (F03-Q7); what it records is who
    submitted the file and the merge that filed it. The live graph carries partials neither
    names, and ``records.count_attempts`` already counts those as attempts in their own right.
    """

    file: LeanFile
    contributor: str | None = None
    route: str | None = None
    route_class: str | None = None
    outcome: str | None = None
    failure_class: str | None = None
    record_path: str | None = None
    #: F04-T35: from the merged attestation that took this file as a partial, when one did.
    attestation_path: str | None = None
    merge_commit: str | None = None
    submitter: str | None = None
    #: the postmortem's declared ``model_and_tooling`` (``postmortem/v2``, D-23), when it names one
    model: str | None = None


@dataclass(frozen=True)
class AlternateView:
    """One alternate proof (D-25 v3.13): its file, and what its attestation records."""

    path: str
    merge_commit: str | None  # None only when no attestation names the file's hash
    submitter: str | None
    #: F19-T8: the file's text and hash, for its outline's Lean lines on the reading view.
    file: LeanFile | None = None


@dataclass(frozen=True)
class SignatureView:
    """One valid explainer signature (F15-R8): who vouched, when, for which explainer."""

    signer: str
    date: str
    explainer: str
    path: str


@dataclass(frozen=True)
class ExplanationView:
    """F38-R6, R7: the head of a target's explanation chain (D-3 v3.54), as the problem page
    plays it: the record, its hash, and the logins whose signature on it re-verified at render
    (``explanations.valid_signatures``: only a valid signature is a claim)."""

    hash: str
    doc: dict[str, Any]
    signers: tuple[str, ...]

    def media_path(self, kind: str) -> str:
        """The served path of one media file, ``/media/<sha256>.<ext>`` (D-36 v3.54)."""
        return "/" + explanations.Version(self.hash, Path(), self.doc).media_path(kind)


@dataclass(frozen=True)
class WordsSection:
    """F21-R11: one section of a gloss or explainer version as the site prints it — its key (the
    gate's, from ``opn_gate.sections``), its heading and the outline steps it names (an explainer's
    level-2 section; ``None`` and none for a gloss or an unanchored explainer), its words, and the
    gate's normalised text of the section, which is what a pending edit is diffed against."""

    key: str
    heading: str | None
    steps: tuple[str, ...]
    text: str
    canonical: str


@dataclass(frozen=True)
class VersionView:
    """F20-R9, R13, R14: one version of a gloss or explainer chain, as ``glosses.json`` lists it,
    with its prose read from the tree and its signatures re-verified at render (F15's seam): only
    a valid signature is a claim, so the site never takes the product's word for one."""

    hash: str
    path: str  # relative to the graph root
    schema: str | None  # gloss/v1, explainer/v1, or None for an explainer filed before F20
    supersedes: str | None
    author: str | None
    drafter: dict[str, Any] | None
    date: str | None
    withdrawn: bool
    #: A gloss's: whether it describes its file as the checkout holds it (F20-R3); None for an
    #: explainer.
    describes_current: bool | None
    signers: tuple[tuple[str, str, str], ...]  # (signer, date, file), valid signatures only
    body: str  # the prose after the front matter
    #: An ``explainer/v1``'s sections, each with the outline steps it names (F20-Q2).
    sections: tuple[explainers.Section, ...] = ()
    #: F21-R6: the model and tooling a contributor says drafted this version (``gloss/v2``,
    #: ``explainer/v2``); contributor text, escaped and demarcated wherever shown (C9).
    drafted_with: str | None = None
    #: F29-R1: a statement gloss's label, the statement's short name; ``None`` on every other.
    label: str | None = None
    #: F21-R13: each valid signature's signer and the section keys it approves (``None``: every
    #: section of the version, a v1 signature), re-verified at render like ``signers``.
    approvals: tuple[tuple[str, frozenset[str] | None], ...] = ()
    #: F21-R11: the version's sections, keyed as the gate keys them.
    parts: tuple[WordsSection, ...] = ()

    def part(self, key: str) -> WordsSection | None:
        return next((p for p in self.parts if p.key == key), None)

    def verified_by(self, key: str) -> list[str]:
        """The signers whose valid signature approves this version's section ``key``."""
        found = [s for s, keys in self.approvals if keys is None or key in keys]
        return list(dict.fromkeys(found))

    @property
    def model(self) -> str | None:
        """The model a draft names (D-23), or ``None`` for a person's version."""
        return str(self.drafter["model"]) if self.drafter and self.drafter.get("model") else None


@dataclass(frozen=True)
class Placed:
    """F21-R14: one section a chain shows, or one awaiting review — its key, the version its words
    come from, and its state (drafted, written, verified; pending for one awaiting review)."""

    key: str
    version: str
    state: str


@dataclass(frozen=True)
class ChainView:
    versions: tuple[VersionView, ...]
    current: str | None  # the latest version not withdrawn (D-3 v3.30), or None
    #: F21-R14 (``glosses/v2``): the chain is read section by section — ``shown`` is what it
    #: shows, ``pending`` what awaits review. False for a ``glosses/v1`` product, which the site
    #: renders as whole versions, as before.
    sectioned: bool = False
    shown: tuple[Placed, ...] = ()
    pending: tuple[Placed, ...] = ()

    @property
    def current_version(self) -> VersionView | None:
        return next((v for v in self.versions if v.hash == self.current), None)

    def version(self, digest: str) -> VersionView | None:
        return next((v for v in self.versions if v.hash == digest), None)

    def shown_version(self, key: str) -> VersionView | None:
        """The version whose words the chain shows for section ``key`` (``glosses/v2``)."""
        placed = next((p for p in self.shown if p.key == key), None)
        return self.version(placed.version) if placed is not None else None

    def words(self) -> VersionView | None:
        """The version a gloss chain shows: under ``glosses/v2`` the one its ``whole`` section
        comes from — never an edit awaiting review (F21-R11) — and under v1 the current one."""
        return self.shown_version(sections.WHOLE) if self.sectioned else self.current_version


@dataclass(frozen=True)
class SubjectView:
    """One Lean file or merged proof artifact with the chains filed on it (``glosses/v1`` or
    ``glosses/v2``)."""

    kind: str  # statement, witness, relation, definition; proof, alternate, partial, absent
    record: str  # gloss or explainer
    node: str | None
    module: str | None
    file: str | None  # relative to the target directory
    lean_hash: str | None
    chains: tuple[ChainView, ...]

    def describing(self) -> list[VersionView]:
        """R13: each chain's current version that describes the file as it stands, in record
        order (F20-Q4) — what the site prints beside the Lean."""
        found = [c.words() for c in self.chains]
        return [v for v in found if v is not None and v.describes_current is not False]


@dataclass(frozen=True)
class Reference:
    """One reference a literature record names: a title, a url the site links only through its
    allowlist (F11-Q11; ``None`` when the record gives none) and a one-sentence note."""

    title: str
    url: str | None = None
    note: str | None = None


@dataclass(frozen=True)
class DisputedProposal:
    """F04-T54 (D-25 v3.45): the proposal a signed literature record rejected, as the products
    publish it beside the signer's reading (``graph/v13`` ``literature.disputes``): what it
    said, its record (relative to the graph root) and who filed it."""

    status: str
    record: str
    contributor: str


@dataclass(frozen=True)
class LiteratureView:
    """F04-T38 (D-25, D-32 v3.35): what the literature says of a statement, as the products
    publish it (status, record, contributor; the confirming steward or curator and their record
    when confirmed) plus what the record file itself carries (date, references, summary, the
    model declared). ``readable`` is false when the row names a record the tree lacks or that
    does not validate: the page then shows the products' facts and says the record could not be
    read (C7), and the graph still has a site."""

    status: str
    record: str  # relative to the graph root
    contributor: str
    confirmed_by: str | None = None
    confirmation: str | None = None  # relative to the graph root
    date: str | None = None
    references: tuple[Reference, ...] = ()
    summary: str | None = None
    model: str | None = None
    readable: bool = True
    #: F04-T54 (v3.45): the proposal this confirmed reading rejected; ``None`` when the signer
    #: confirmed a proposal or stated the status unprompted, and for every proposal.
    disputes: DisputedProposal | None = None

    @property
    def confirmed(self) -> bool:
        return self.confirmed_by is not None


@dataclass(frozen=True)
class LemmaRef:
    """F04-T39 (D-12 v3.38): one entry of a row's ``lemmas`` — the hole's name in the merged
    partial and the node under another branch it restated."""

    hole: str
    node: str


#: F26-R4: the exhibit kinds whose ``fail`` discards a candidate (a mutant's ``fail`` means the
#: tests caught it; a pair's results are directions, never a candidate's standing).
DISCARDING_KINDS = frozenset({"compile", "screen", "intent-test"})


@dataclass(frozen=True)
class ReviewView:
    """F26-R16 (D-9 v3.39): a target's formalization review as its records say it, read from
    ``targets/<t>/review/`` and validated against the eight record schemas. Everything the page
    says is derived here from the records, in whatever order they were written: a candidate's
    stage-3 result from the exhibits about it, the clusters from the pairs proved both ways, the
    mutants caught from the mutant exhibits. Nothing is a verdict: the grade is what was signed."""

    opening: dict[str, Any]
    candidates: tuple[dict[str, Any], ...]
    tests: tuple[dict[str, Any], ...]
    questions: tuple[dict[str, Any], ...]
    answers: tuple[dict[str, Any], ...]
    pairs: tuple[dict[str, Any], ...]
    exhibits: tuple[dict[str, Any], ...]
    signatures: tuple[dict[str, Any], ...]
    #: record id -> the Lean file beside the record, for candidates, tests and exhibits that
    #: carry one (a returned or error exhibit carries none).
    lean: dict[str, LeanFile] = field(default_factory=dict)

    def exhibit(self, eid: str | None) -> dict[str, Any] | None:
        return next((e for e in self.exhibits if e["id"] == eid), None) if eid else None

    def exhibits_about(self, candidate: str, *kinds: str) -> list[dict[str, Any]]:
        return [
            e
            for e in self.exhibits
            if e["candidate"] == candidate and (not kinds or e["kind"] in kinds)
        ]

    def result_of(self, candidate: str) -> tuple[str, str | None]:
        """The candidate's stage-3 result and the exhibit that decided it: ``returned`` by the
        format rule (R5), ``discarded`` by a failing compile, screen or intent test (R4),
        ``surviving`` once the job's compile has passed, else ``pending`` (F26-T14: the gate's
        ``review.derive`` rule; stage 3 is the job's). An ``error`` exhibit decides nothing."""
        for e in self.exhibits_about(candidate, "format"):
            if e["result"] == "returned":
                return "returned", str(e["id"])
        for e in self.exhibits_about(candidate, *DISCARDING_KINDS):
            if e["result"] == "fail":
                return "discarded", str(e["id"])
        if any(e["result"] == "pass" for e in self.exhibits_about(candidate, "compile")):
            return "surviving", None
        return "pending", None

    @property
    def surviving(self) -> list[str]:
        return [
            str(c["id"]) for c in self.candidates if self.result_of(str(c["id"]))[0] == "surviving"
        ]

    def clusters(self) -> list[list[str]]:
        """The surviving candidates grouped by pairs proved in both directions (R7), each
        cluster sorted, the clusters in the order of their first member."""
        alive = self.surviving
        parent = {c: c for c in alive}

        def find(x: str) -> str:
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        for pr in self.pairs:
            a, b = str(pr["a"]), str(pr["b"])
            if (
                a in parent
                and b in parent
                and all(pr[d]["state"] == "proved" for d in ("forward", "backward"))
            ):
                parent[find(a)] = find(b)
        groups: dict[str, list[str]] = {}
        for c in alive:
            groups.setdefault(find(c), []).append(c)
        return [sorted(g) for g in groups.values()]

    def mutants_caught(self) -> tuple[int, int]:
        """(caught, tried): a mutant exhibit the tests failed is caught; one every test passed is
        the question the page shows (R8); an error decides nothing and is not tried."""
        tried = [
            e for e in self.exhibits if e["kind"] == "mutant" and e["result"] in ("pass", "fail")
        ]
        return sum(1 for e in tried if e["result"] == "fail"), len(tried)

    def answer_to(self, question: str) -> dict[str, Any] | None:
        return next((a for a in self.answers if a["question"] == question), None)

    def test_from(self, answer: str) -> dict[str, Any] | None:
        """The intent test an answer became (its expectation names the answer record)."""
        return next(
            (
                t
                for t in self.tests
                if t["expected"]["source"] == "answer" and t["expected"]["ref"] == answer
            ),
            None,
        )

    def cell(self, candidate: str, test: str) -> dict[str, Any] | None:
        """The intent-test exhibit of one candidate against one test, if the job ran it."""
        return next(
            (
                e
                for e in self.exhibits
                if e["kind"] == "intent-test" and e["candidate"] == candidate and e["test"] == test
            ),
            None,
        )

    def accepted(self, role: str) -> dict[str, Any] | None:
        """The role's accept signature, the latest by date and file order."""
        return next(
            (
                s
                for s in reversed(self.signatures)
                if s["role"] == role and s["decision"] == "accept"
            ),
            None,
        )


@dataclass(frozen=True)
class NodeView:
    target_id: str
    node_id: str
    graph_entry: dict[str, Any]  # the node's row in graph.json
    statement: str
    statement_path: str
    proof_path: str | None  # present when Proof.lean exists in the checkout
    attestation: dict[str, Any] | None  # the proving attestation, when proved
    attestation_path: str | None
    attempts: records.AttemptSummary
    explainer: Prose | None
    annexes: tuple[Prose, ...]
    acknowledgments: tuple[dict[str, str], ...]
    tutorial: bool
    #: D-25 v3.13: later proofs of this node, in the order their files are stamped.
    alternates: tuple[AlternateView, ...] = ()
    #: F15-R10: the valid signatures on the node's explainers — verified at render, since only
    #: a valid one is a comprehension claim (D-3 v3.17).
    signatures: tuple[SignatureView, ...] = ()
    #: F04-T15 (R14): the mathematics itself, so the site shows it rather than sending a reader
    #: to the record host. The proof is present only when its bytes are the attested ones; the
    #: witness is whatever the gate checked at step 7, open when its slot is unfilled.
    proof: LeanFile | None = None
    witness: LeanFile | None = None
    witness_open: bool = False
    partials: tuple[PartialView, ...] = ()
    #: F04-T18 (Q20): both ends of a D-8 revision, read from where the curator's command wrote
    #: them — the old node's ``superseded`` status record (``reference`` names the successor,
    #: ``cause`` is the curator's sentence naming the request and its defect class) and the
    #: successor's ``META.yaml``. The page had said one word, "superseded".
    superseded_by: str | None = None
    superseded_cause: str | None = None
    superseded_record: str | None = None
    supersedes: str | None = None
    #: F04-T38 (D-25 v3.35): the latest confirmed literature status and the latest proposal no
    #: confirmed record covers (``graph/v6`` ``literature``, ``literature_proposed``); ``None``
    #: on an older graph or when the row carries none.
    literature: LiteratureView | None = None
    literature_proposed: LiteratureView | None = None
    #: F20-T8 (R13): a variant's ``Relation.lean``, shown with its gloss.
    relation: LeanFile | None = None
    #: F27-T15 (R14, D-25 v3.52): only strictly harder routes reach the statement, so the
    #: frontier does not offer it and the site does not invite work on it. Derived from the
    #: target's ``graph.json`` by the gate's own ``routes.dominated``; never recorded.
    harder: bool = False

    @property
    def status(self) -> str:
        return str(self.graph_entry["status"])

    @property
    def deps(self) -> list[str]:
        return [str(d) for d in self.graph_entry["deps"]]

    @property
    def carried_from(self) -> str | None:
        """F32-R5: the parent whose merged partial carried this node's proof — its proving
        record's ``carried_by.node_id`` (``attestation/v8``) — or ``None`` for a proof merged by
        its own pull request and for any record older than v8, which has no such field."""
        doc = self.attestation or {}
        carried = doc.get("carried_by")
        if isinstance(carried, dict) and carried.get("node_id"):
            return str(carried["node_id"])
        return None

    @property
    def closure(self) -> dict[str, Any] | None:
        """F28-T8 (D-12 v3.42): how the node is proved by closure (``graph/v10``): the link the
        gate joined, its inputs and the record's path, or None (and None on an older graph)."""
        raw = self.graph_entry.get("closure")
        return raw if isinstance(raw, dict) else None

    @property
    def lemmas(self) -> list[LemmaRef]:
        """F04-T39 (D-12 v3.38): the nodes under other branches a merged partial of this node
        restated as holes (``graph/v8`` ``lemmas``), each with the hole's name — drawn on once
        proved, never waited on, and never among ``deps``. A row older than ``graph/v8`` has no
        such key and reads as none (D-34)."""
        raw = self.graph_entry.get("lemmas")
        if not isinstance(raw, list):
            return []
        return [
            LemmaRef(hole=str(e.get("hole") or ""), node=str(e["node"]))
            for e in raw
            if isinstance(e, dict) and e.get("node")
        ]

    @property
    def cause(self) -> str | None:
        """Why a blocked node is blocked (``graph/v2`` on; absent before, read as ``None``)."""
        cause = self.graph_entry.get("cause")
        return None if cause is None else str(cause)

    @property
    def shelved(self) -> dict[str, Any] | None:
        """F31-T10 (D-14 v3.47, ``graph/v15``): a steward's or curator's judgment that the
        statement does not serve the root — ``cause``, ``by``, ``date``, ``record``, ``scope``
        and ``via`` (the node whose record reaches it) — or ``None``. Not a status: ``status``
        is unchanged by it (F31-Q7). An older row has no such key and reads as ``None`` (D-34)."""
        raw = self.graph_entry.get("shelved")
        return dict(raw) if isinstance(raw, dict) else None

    @property
    def open_claims(self) -> list[dict[str, Any]]:
        """F08-T36 (D-16 v3.28): the defect claims against the node that stand, oldest first, as
        ``graph/v5`` lists them; none on an older graph, which did not list them."""
        return [c for c in self._standing_claims() if not _retired(c)]

    @property
    def retired_claims(self) -> list[dict[str, Any]]:
        """F04-T53 (D-12 v3.43): the merged claims of the retired circularity class, which say
        nothing about the statement and are listed as history; one a curator accepted for
        adjudication stays among the open claims, since the record says it is disputed."""
        return [c for c in self._standing_claims() if _retired(c)]

    def _standing_claims(self) -> list[dict[str, Any]]:
        raw = self.graph_entry.get("defect_claims")
        if not isinstance(raw, list):
            return []
        return [dict(c) for c in raw if isinstance(c, dict) and c.get("state") == "standing"]


#: D-16 v3.43: the class retired with the circularity label (F08-T42).
RETIRED_CLAIM_CLASS = "circular-decomposition"


def _retired(claim: dict[str, Any]) -> bool:
    return claim.get("class") == RETIRED_CLAIM_CLASS and not claim.get("accepted")


@dataclass(frozen=True)
class ImportView:
    """F36-T5: one import's record (``import/v1``) and the attestation of its build, each ``None``
    when it is absent or does not read; the paths are relative to the graph root."""

    record: dict[str, Any] | None = None
    record_path: str | None = None
    attestation: dict[str, Any] | None = None
    attestation_path: str | None = None


@dataclass(frozen=True)
class GroupingsView:
    """F35-T9, F36-T5 (D-37): a target's ``groupings.json`` and the one grouping it shows.

    ``product`` is the validated product. ``shown`` is the shown grouping's own record
    (``grouping/v2``), read from the tree and held to its content hash, or ``None`` when the
    product shows none or the file does not read. The rest is what the pages show and link: each
    valid signature's file, each held document's main file and its text, the imports, the
    declarations the record names, and how many each module member covers (``None`` where the
    import has no index)."""

    product: dict[str, Any]
    shown: dict[str, Any] | None = None
    shown_path: str | None = None  # relative to the graph root
    #: (grouping hash, signer, date) -> the signature's file, relative to the graph root
    signature_paths: dict[tuple[str, str, str], str] = field(default_factory=dict)
    #: document id -> its held source's main file, relative to the graph root
    held: dict[str, str] = field(default_factory=dict)
    #: document id -> (the main file's text, the ``.bbl`` beside it), for a source that may be held
    texts: dict[str, tuple[str, str | None]] = field(default_factory=dict)
    #: document id -> its held source's record (``source/v1``): the licence and the permission
    sources: dict[str, dict[str, Any]] = field(default_factory=dict)
    imports: dict[str, ImportView] = field(default_factory=dict)
    #: (import, declaration) -> its row in the import's index, for the members the record names
    declared: dict[tuple[str, str], dict[str, Any]] = field(default_factory=dict)
    #: (import, module prefixes) -> the declarations under them, each counted once
    under: dict[tuple[str, tuple[str, ...]], int | None] = field(default_factory=dict)


@dataclass(frozen=True)
class TargetView:
    target_id: str
    graph: dict[str, Any]
    index_entry: dict[str, Any]
    spec: dict[str, Any]
    nodes: dict[str, NodeView]
    approaches: tuple[str, ...]  # file names under approaches/ (D-14; records are F08's)
    note: str | None  # the D-32 note, when targets/<id>/note.md exists
    record: dict[str, Any] | None = None  # targets/<id>/target.yaml (F11-R1), when curated
    drift: tuple[watch.DriftRecord, ...] = ()  # targets/<id>/drift/*.yaml (F12-R11, R12)
    #: F14-R10: the root's newest statement-evidence record, for the reasons behind its score.
    evidence: dict[str, Any] | None = None
    #: F15-R10: the valid write-up records — a paper or a note, with where it lives (R6).
    writeups: tuple[dict[str, Any], ...] = ()
    #: F19-R1, T7: the target's ``outline/v1`` products, keyed by the artifact hash they outline.
    outlines: dict[str, dict[str, Any]] = field(default_factory=dict)
    #: F20-T8 (R13, R14): every subject ``glosses.json`` lists, in its order; empty when the
    #: products predate F20 (every slot then shows the cue).
    subjects: tuple[SubjectView, ...] = ()
    #: F20-T8 (R13): each definition module under ``defs/``, shown with its gloss.
    definitions: tuple[LeanFile, ...] = ()
    #: F21-T7 (R9): the subjects that lack words, by ``glosses.needed`` over the committed
    #: ``glosses.json`` and ``target.yaml`` (the rows ``list_words_needed`` serves); ``None``
    #: when the product is absent or unreadable, so the page claims no count it cannot know.
    words_needed: tuple[dict[str, Any], ...] | None = None
    #: F23-R14: login -> how its steward was admitted (``_steward_admissions``).
    admissions: dict[str, str] = field(default_factory=dict)
    #: F26-R17 (D-9 v3.39): the review's derived state as ``graph/v9`` publishes it (state,
    #: counts, the signers by role); ``None`` on an older graph, which did not carry it.
    review: dict[str, Any] | None = None
    #: F26-R8: the pair directions left open, as ``graph/v9`` lists them; none on an older graph.
    open_pairs: list[dict[str, Any]] = field(default_factory=list)
    #: F26-R16: the review's records under ``targets/<t>/review/``; ``None`` for a target with
    #: no review (no ``review.yaml``).
    review_records: ReviewView | None = None
    #: F35-T9 (D-37 v3.53): ``groupings.json`` and the grouping it names as shown; ``None`` for
    #: a target with no such product, whose page is then what it was before groupings existed.
    groupings: GroupingsView | None = None
    #: F38-R6: the explanation the problem page plays, ``None`` unless the root is proved and the
    #: target has one.
    explanation: ExplanationView | None = None
    #: F39-R3, R8: the answers to questions on that explanation, as the shared reader sorts them:
    #: those shown at a row of the version the page plays, and those held back with the reason.
    #: ``None`` when the page plays no explanation.
    answers: answersmod.Showing | None = None
    #: F40-R20: who signed each of those answers: the answer's hash to the logins whose signature
    #: on it is valid, re-verified at render; an answer nobody validly signed is not a key.
    answer_signers: dict[str, list[str]] = field(default_factory=dict)

    @property
    def root(self) -> str:
        return str(self.graph["root"])

    @property
    def imported(self) -> bool:
        """F35-T9 (D-6 v3.53): the record marks the target's proof as entered with its authors'
        Lean (``origin: imported``, ``target/v4``); absent on every other target."""
        return (self.record or {}).get("origin") == "imported"

    def gloss_subject(
        self, kind: str, *, node: str | None = None, module: str | None = None
    ) -> SubjectView | None:
        """The gloss subject of one file: a node's statement, witness or relation, or a module."""
        return next(
            (
                s
                for s in self.subjects
                if s.record == "gloss" and s.kind == kind and s.node == node and s.module == module
            ),
            None,
        )

    def explainer_subjects(self, node: str) -> list[SubjectView]:
        """The node's merged proof artifacts that carry an explainer chain, in product order."""
        return [s for s in self.subjects if s.record == "explainer" and s.node == node and s.chains]

    @property
    def all_stewards(self) -> list[dict[str, Any]]:
        """Every steward row the index publishes (``targets-index/v6``), lapsed or not."""
        raw = self.index_entry.get("stewards")
        return [dict(s) for s in raw] if isinstance(raw, list) else []

    @property
    def stewards(self) -> list[dict[str, Any]]:
        """The stewards who count: every row before v9, and from v9 those who have not lapsed
        (F24-R4: a lapsed steward is off the panel and not a steward for claimability)."""
        return [s for s in self.all_stewards if not s.get("lapsed")]

    @property
    def panel(self) -> dict[str, Any] | None:
        """F24-R2, R3: the panel's members and every motion put to it (``targets-index/v9``), or
        ``None`` on an older index, which did not publish them."""
        raw = self.index_entry.get("panel")
        return dict(raw) if isinstance(raw, dict) else None

    @property
    def index_writeups(self) -> dict[str, Any] | None:
        """F24-R5, R7: every write-up with its derived stage, and the official one's number
        (``targets-index/v9``); ``None`` on an older index."""
        raw = self.index_entry.get("writeups")
        return dict(raw) if isinstance(raw, dict) else None

    @property
    def digestion(self) -> dict[str, Any] | None:
        """The digestion state and its counts (v6), or ``None`` on an older index."""
        raw = self.index_entry.get("digestion")
        return dict(raw) if isinstance(raw, dict) else None

    @property
    def calibration(self) -> bool:
        return bool(self.index_entry.get("calibration", False))

    @property
    def registrations(self) -> list[dict[str, Any]]:
        """F25-R17 (D-10 v3.37): the target's registrations in public registries as the row
        publishes them (``targets-index/v10``: registry, id, version, status, url), derived by the
        gate from the validated registration records; an older index, which has no key, reads as
        none."""
        raw = self.index_entry.get("registrations")
        return [dict(r) for r in raw if isinstance(r, dict)] if isinstance(raw, list) else []


@dataclass(frozen=True)
class Site:
    root: Path
    commit: str
    info: dict[str, Any]
    frontier: dict[str, Any]
    index: dict[str, Any]
    targets: dict[str, TargetView] = field(default_factory=dict)

    @property
    def nodes(self) -> list[NodeView]:
        return [n for t in self.targets.values() for n in t.nodes.values()]

    @property
    def steward_rule_enforced(self) -> bool:
        """F15-R3, F04-T27: whether the graph's ``policy.json`` enforces the steward rule, as the
        index publishes it; ``False`` when the index predates the policy block (not enforced)."""
        policy = self.index.get("policy") or {}
        rule = policy.get("steward_rule") or {} if isinstance(policy, dict) else {}
        return bool(rule.get("enforced", False)) if isinstance(rule, dict) else False

    @property
    def panel_settings(self) -> dict[str, Any] | None:
        """F24-R1, R9: the panel settings in force as the index publishes them (v9), each
        ``{value, since, reason}``; ``None`` on an older index."""
        policy = self.index.get("policy")
        raw = policy.get("panel") if isinstance(policy, dict) else None
        return dict(raw) if isinstance(raw, dict) else None


def _load_product(root: Path, rel: str, accepted: tuple[str, ...]) -> dict[str, Any]:
    """Load a product and validate it against the version it declares, if that is one we render."""
    path = root / rel
    if not path.is_file():
        msg = f"product {rel} is missing; run `opn-gate products` first (F03)"
        raise SiteError(msg)
    try:
        declared = schemas.load_json(path)
    except schemas.SchemaError as exc:
        msg = f"product {rel} does not validate: {exc}"
        raise SiteError(msg) from exc
    schema_id = str(declared.get("schema"))
    if schema_id not in accepted:
        msg = (
            f"product {rel} is {schema_id}, which this generator does not render; "
            f"it renders {', '.join(accepted)}"
        )
        raise SiteError(msg)
    return declared


def _load_record(target_dir: Path) -> dict[str, Any] | None:
    """The curator's ``target.yaml`` (F11-R1), or ``None`` for a target that predates F11.

    A malformed one is a ``SiteError`` like any other invalid graph file: the Targets page says
    why a target is not claimable and under whose licence its source is quoted, and rendering
    that from a record nobody validated is how a page states something the graph does not.
    """
    try:
        return intake.load_doc(target_dir)
    except schemas.SchemaError as exc:
        msg = f"targets/{target_dir.name}/{intake.TARGET_FILE} does not validate: {exc}"
        raise SiteError(msg) from exc


#: F21-T7: the ``glosses.json`` versions ``glosses.needed`` reads (the live graph holds v1 until
#: its re-pin).
WORDS_GLOSSES_SCHEMAS = frozenset({"glosses/v1", "glosses/v2", "glosses/v3"})


def _load_words_needed(target_dir: Path, root: str) -> tuple[dict[str, Any], ...] | None:
    """F21-R9: the target's subjects without words, computed as the MCP's
    ``list_words_needed`` computes them (F21-Q6): ``glosses.needed`` over the committed
    product and the curated words of ``target.yaml``. A product that is absent, of another
    version or invalid is warned about and gives ``None``: no count rather than a false zero."""
    path = target_dir / GLOSSES_FILE
    if not path.is_file():
        return None
    try:
        doc = schemas.load_json(path)
        if doc.get("schema") not in WORDS_GLOSSES_SCHEMAS or doc.get("target") != target_dir.name:
            log.warning("%s: no words count from %s", path, doc.get("schema"))
            return None
        schemas.validate(doc, str(doc["schema"]))
    except schemas.SchemaError as exc:
        log.warning("%s: no words count, it does not validate: %s", path, exc)
        return None
    curated = glosses.curated_words(_load_record(target_dir))
    return tuple(glosses.needed(doc, root=root, curated=curated))


def _load_drift(target_dir: Path) -> tuple[watch.DriftRecord, ...]:
    """The watcher's records (F12-R11, R12), for the diff excerpt and the citation the target
    page shows escaped (R14); a malformed one is a ``SiteError`` like any invalid graph file."""
    try:
        return tuple(watch.load_drift(target_dir))
    except schemas.SchemaError as exc:
        msg = f"targets/{target_dir.name}/drift does not validate: {exc}"
        raise SiteError(msg) from exc


def _front_matter_strings(head: str) -> dict[str, str]:
    """The front matter's top-level string values, each as the text it is written as.

    F04-T36: the head is YAML (``annex/v2`` folds a long ``model_and_tooling`` over several
    lines), so it is read as YAML — with ``BaseLoader``, which builds only strings, lists and
    mappings, so a timestamp stays the text the contributor wrote rather than a datetime printed
    back differently, and ``null`` stays the word (``_YAML_NULLS`` reads it as nothing). A head
    that is not YAML (``model: tool: v2``) is read line by line as before, so one contributor's
    malformed head neither takes a page down nor loses the fields it does state.
    """
    try:
        doc = yaml.load(head, Loader=yaml.BaseLoader)  # noqa: S506 — BaseLoader builds strings only
    except yaml.YAMLError:
        doc = None
    if isinstance(doc, dict):
        return {str(k): v.strip() for k, v in doc.items() if isinstance(v, str)}
    raw: dict[str, str] = {}
    for line in head.splitlines():
        key, sep, value = line.partition(":")
        if sep:
            raw[key.strip()] = value.strip().strip("\"'")
    return raw


def parse_prose(path: Path, root: Path) -> Prose:
    """A text file with optional YAML-style front matter naming author, model, date and licence
    (``PROSE_KEYS``: an explainer's names and an annex's)."""
    text = path.read_text(encoding="utf-8")
    found = annex.steps_of(text)
    raw: dict[str, str] = {}
    m = _FRONT_MATTER_RE.match(text)
    if m:
        raw = _front_matter_strings(m.group("head"))
        text = m.group("body")
    meta = {
        field: next((raw[k] for k in keys if raw.get(k, "") not in _YAML_NULLS), None)
        for field, keys in PROSE_KEYS.items()
    }
    return Prose(
        path=path.relative_to(root).as_posix(),
        text=text,
        author=meta["author"],
        model=meta["model"],
        date=meta["date"],
        licence=meta["licence"],
        schema=raw.get("schema") or None,
        steps=tuple(st.id for st in found) if found is not None else None,
    )


def _prose_files(directory: Path, root: Path) -> tuple[Prose, ...]:
    if not directory.is_dir():
        return ()
    return tuple(
        parse_prose(p, root)
        for p in sorted(directory.iterdir())
        if p.is_file() and p.name != KEEP_FILE
    )


def _attestation_for(
    root: Path, node_id: str, statement_hash: str, proof_commit: str | None
) -> tuple[dict[str, Any] | None, str | None]:
    att_dir = root / "attestations"
    if proof_commit is None or not att_dir.is_dir():
        return None, None
    for path in sorted(p for p in att_dir.iterdir() if p.suffix == ".json"):
        rel = path.relative_to(root).as_posix()
        try:
            doc = schemas.load_json(path)  # by its own schema field: four versions are live
        except schemas.SchemaError as exc:
            msg = f"attestation {rel} does not validate: {exc}"
            raise SiteError(msg) from exc
        if not str(doc["schema"]).startswith("attestation/"):
            msg = f"attestation {rel} declares {doc['schema']!r}, not an attestation schema"
            raise SiteError(msg)
        if (
            doc.get("node_id") == node_id
            and doc.get("statement_hash") == statement_hash
            and doc.get("merge_commit") == proof_commit
        ):
            return doc, path.relative_to(root).as_posix()
    return None, None


def _alternates_for(
    root: Path, node_dir: Path, node_id: str, statement_hash: str
) -> tuple[AlternateView, ...]:
    """R7, R15: each ``attempts/*-alternate.lean`` with the merged attestation whose
    ``artifact_hash`` is that file's — how an alternate is told from the node's own proof."""
    attempts = node_dir / "attempts"
    if not attempts.is_dir():
        return ()
    files = sorted(p for p in attempts.glob(f"*{paths.ALTERNATE_SUFFIX}") if p.is_file())
    if not files:
        return ()
    by_hash: dict[str, dict[str, Any]] = {}
    att_dir = root / "attestations"
    for path in (
        sorted(p for p in att_dir.iterdir() if p.suffix == ".json") if att_dir.is_dir() else ()
    ):
        try:
            doc = schemas.load_json(path)
        except schemas.SchemaError as exc:
            msg = f"attestation {path.relative_to(root).as_posix()} does not validate: {exc}"
            raise SiteError(msg) from exc
        digest = doc.get("artifact_hash")
        if (
            isinstance(digest, str)
            and doc.get("node_id") == node_id
            and doc.get("statement_hash") == statement_hash
            and doc.get("merge_commit")
        ):
            by_hash.setdefault(digest, doc)
    views: list[AlternateView] = []
    for f in files:
        digest = schemas.content_hash(f.read_bytes())
        found = by_hash.get(digest)
        views.append(
            AlternateView(
                path=f.relative_to(root).as_posix(),
                merge_commit=str(found["merge_commit"]) if found else None,
                submitter=str(found["submitter"]) if found and found.get("submitter") else None,
                file=_lean_file(root, f, attested_hash=digest if found else None),
            )
        )
    return tuple(views)


def _lean_file(root: Path, path: Path, *, attested_hash: str | None = None) -> LeanFile | None:
    """A Lean artifact's text and the hash of its bytes, or ``None`` when it is not here.

    A file that is not UTF-8 is a ``SiteError`` like any other unrenderable graph file: the page
    would otherwise show replacement characters where the mathematics is (R13, C7).
    """
    if not path.is_file():
        return None
    rel = path.relative_to(root).as_posix()
    data = path.read_bytes()
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        msg = f"{rel} is not valid UTF-8, so its text cannot be rendered: {exc}"
        raise SiteError(msg) from exc
    return LeanFile(
        path=rel, text=text, content_hash=schemas.content_hash(data), attested_hash=attested_hash
    )


def _merged_partials(
    root: Path, node_id: str, statement_hash: str
) -> dict[str, tuple[dict[str, Any], str]]:
    """F04-T35: each partial of the node that merged, by its path under the node directory, with
    the attestation that took it — the gate's own reading (``graph.partials_of``: passing,
    merged, this node and its current statement, step 2's ``partial-submission`` path). The
    first attestation naming a path is the one that filed it."""
    try:
        attestations = graphmod.load_attestations(root)
    except graphmod.GraphError as exc:
        raise SiteError(str(exc)) from exc
    docs = dict(attestations)
    out: dict[str, tuple[dict[str, Any], str]] = {}
    for rec in graphmod.partials_of(node_id, statement_hash, attestations):
        out.setdefault(rec.path, (docs[rec.attestation], f"attestations/{rec.attestation}"))
    return out


def _partials_for(
    root: Path, node_dir: Path, node_id: str, statement_hash: str
) -> tuple[PartialView, ...]:
    """Every partial assembly under ``attempts/``, with the records naming it when any do.

    An alternate is a proof, not an attempt (D-25 v3.13), and has its own view. A postmortem
    that does not validate is skipped rather than refused: ``records.load_attempts`` already
    counts it as invalid and the page says so, and one contributor's malformed yaml must not
    take down every page on the site.
    """
    attempts = node_dir / "attempts"
    if not attempts.is_dir():
        return ()
    lean_files = [
        p for p in sorted(attempts.glob("*.lean")) if not p.name.endswith(paths.ALTERNATE_SUFFIX)
    ]
    if not lean_files:
        return ()
    merged = _merged_partials(root, node_id, statement_hash)
    named: dict[str, tuple[dict[str, Any], str]] = {}
    for path in sorted(p for p in attempts.iterdir() if p.suffix in records.ATTEMPT_SUFFIXES):
        try:
            doc = records.load_postmortem(path)
        except schemas.SchemaError:
            continue
        partial = (doc.get("artifacts") or {}).get("partial_proof")
        if isinstance(partial, str):
            named[PurePosixPath(partial).name] = (doc, path.relative_to(root).as_posix())
    views: list[PartialView] = []
    for path in lean_files:
        lean = _lean_file(root, path)
        if lean is None:  # pragma: no cover — glob yields only files
            continue
        doc, record_path = named.get(path.name, ({}, ""))
        att, att_path = merged.get(f"attempts/{path.name}", ({}, ""))

        def field(key: str, doc: dict[str, Any] = doc) -> str | None:
            value = doc.get(key)
            return str(value) if value else None

        views.append(
            PartialView(
                file=lean,
                contributor=field("contributor"),
                route=field("route"),
                route_class=field("route_class"),
                outcome=field("outcome"),
                failure_class=field("failure_class"),
                record_path=record_path or None,
                attestation_path=att_path or None,
                merge_commit=field("merge_commit", att),
                submitter=field("submitter", att),
                model=field("model_and_tooling"),
            )
        )
    return tuple(views)


def load_node(
    root: Path, target_id: str, entry: dict[str, Any], *, harder: bool = False
) -> NodeView:
    node_id = str(entry["node_id"])
    node_dir = layout.graph_nodes_dir(root, target_id) / node_id
    loaded = layout.load_node(node_dir, target_id)
    if isinstance(loaded, list):
        msg = f"node {node_id}: " + "; ".join(d.message for d in loaded)
        raise SiteError(msg)
    if loaded.statement.statement_hash != entry["statement_hash"]:
        msg = f"node {node_id}: graph.json is stale (statement hash differs from the checkout)"
        raise SiteError(msg)
    proof = node_dir / "Proof.lean"
    attestation, att_path = _attestation_for(
        root, node_id, loaded.statement.statement_hash, entry.get("proof_commit")
    )
    # R14: the proof is shown, not just linked, so the bytes on the page must be the bytes the
    # gate attested. A difference is carried, not raised: the renderer withholds that one
    # proof's text and says why, and every other page still renders (Q17, Mike 2026-09-18).
    raw_hash = attestation.get("artifact_hash") if attestation else None
    attested = str(raw_hash) if raw_hash else None
    proof_file = _lean_file(root, proof, attested_hash=attested)
    if proof_file is not None and proof_file.mismatched:
        log.warning(
            "%s: Proof.lean is not the file attestation %s covers (attested %s, found %s); "
            "its text is withheld from the page",
            node_id,
            att_path,
            attested,
            proof_file.content_hash,
        )
    explainer_files = _prose_files(node_dir / "explainer", root)
    override = records.load_node_status(node_dir)
    replaced = override if override is not None and override.status == "superseded" else None
    successor = replaced.doc.get("reference") if replaced is not None else None
    why = replaced.doc.get("cause") if replaced is not None else None
    predecessor = loaded.meta.get("supersedes")
    raw_acks = loaded.meta.get("acknowledged_hazards")
    acks = tuple(
        {str(k): str(v) for k, v in a.items()}
        for a in (raw_acks if isinstance(raw_acks, list) else [])
        if isinstance(a, dict)
    )
    return NodeView(
        target_id=target_id,
        node_id=node_id,
        graph_entry=entry,
        statement=loaded.statement.text,
        statement_path=(node_dir / "Statement.lean").relative_to(root).as_posix(),
        proof_path=proof.relative_to(root).as_posix() if proof.is_file() else None,
        attestation=attestation,
        attestation_path=att_path,
        attempts=records.load_attempts(node_dir),
        explainer=explainer_files[0] if explainer_files else None,
        annexes=_prose_files(node_dir / "annex", root),
        acknowledgments=acks,
        tutorial=bool(entry.get("tutorial")),
        alternates=_alternates_for(root, node_dir, node_id, loaded.statement.statement_hash),
        signatures=_signatures_for(root, node_dir),
        proof=proof_file,
        witness=_lean_file(root, node_dir / paths.WITNESS_FILE),
        witness_open=graphmod.witness_is_stub(node_dir),
        relation=_lean_file(root, node_dir / paths.RELATION_FILE),
        partials=_partials_for(root, node_dir, node_id, loaded.statement.statement_hash),
        superseded_by=str(successor) if successor else None,
        superseded_cause=str(why) if why else None,
        superseded_record=replaced.path.relative_to(root).as_posix() if replaced else None,
        supersedes=str(predecessor) if predecessor else None,
        literature=_literature_for(root, node_dir, entry.get("literature")),
        literature_proposed=_literature_for(root, node_dir, entry.get("literature_proposed")),
        harder=harder,
    )


def _literature_for(root: Path, node_dir: Path, raw: object) -> LiteratureView | None:
    """F04-T38: one of the row's literature fields as a view: the products' facts, then the
    record file read by the schema it declares (``literature/v1`` or ``v2``) for the date,
    references, summary and model. A record that is missing or does not validate is logged and
    carried unreadable, never raised on: one node's defect must not decide whether the graph has
    a site."""
    if not isinstance(raw, dict):
        return None
    rel = str(raw.get("record") or "")
    prefix = node_dir.relative_to(root).as_posix()
    confirmation = raw.get("confirmation")
    rejected = raw.get("disputes")  # graph/v13 (F08-T43); absent or null before
    view = LiteratureView(
        status=str(raw.get("status") or ""),
        record=f"{prefix}/{rel}",
        contributor=str(raw.get("contributor") or ""),
        confirmed_by=str(raw["confirmed_by"]) if raw.get("confirmed_by") else None,
        confirmation=f"{prefix}/{confirmation}" if confirmation else None,
        disputes=DisputedProposal(
            status=str(rejected.get("status") or ""),
            record=f"{prefix}/{rejected.get('record') or ''}",
            contributor=str(rejected.get("contributor") or ""),
        )
        if isinstance(rejected, dict)
        else None,
    )
    try:
        # F04-T56: by the schema the record declares, among those the gate accepts (v2 since
        # F08-T43); validating every record as v1 carried each v2 record as unreadable.
        doc = schemas.load_yaml(node_dir / rel)
        declared = doc.get("schema") if isinstance(doc, dict) else None
        if declared not in literature.SCHEMAS:
            msg = f"schema {declared!r} is not a literature record this site reads"
            raise schemas.SchemaError(msg)
        doc = schemas.validate(doc, str(declared))
    except schemas.SchemaError as exc:
        log.warning("%s: literature record %s could not be read: %s", node_dir.name, rel, exc)
        return replace(view, readable=False)
    references = tuple(
        Reference(
            title=str(r.get("title") or ""),
            url=str(r["url"]) if r.get("url") else None,
            note=str(r["note"]) if r.get("note") else None,
        )
        for r in doc.get("references") or []
        if isinstance(r, dict)
    )
    model_ = doc.get("model_and_tooling")
    return replace(
        view,
        date=str(doc.get("date") or "") or None,
        references=references,
        summary=str(doc.get("summary") or ""),
        model=str(model_) if model_ else None,
    )


def _signatures_for(root: Path, node_dir: Path) -> tuple[SignatureView, ...]:
    """F15-R10: the node's valid explainer signatures, verified through the gate's own seam
    (ssh-keygen, which the site build has where the gate has it). A signature file that does not
    read is a ``SiteError`` like any other invalid graph file."""
    try:
        valid = explainers.valid(node_dir, signed.default_signer())
    except schemas.SchemaError as exc:
        msg = f"{node_dir.name}: an explainer signature does not validate: {exc}"
        raise SiteError(msg) from exc
    return tuple(
        SignatureView(
            signer=sig.signer,
            date=sig.date,
            explainer=sig.explainer,
            path=sig.path.relative_to(root).as_posix(),
        )
        for sig in valid
    )


#: F23-R14: what a v1 steward record says of how its steward came in — a curator merged it, and
#: the record does not say which.
ADMITTED_BY_CURATOR = "curator"
_STEWARD_FILE_RE = re.compile(r"^(?P<n>[1-9][0-9]*)\.ya?ml$")


def _steward_admissions(target_dir: Path) -> dict[str, str]:
    """F23-R14 (D-32 v3.33): for each login, how the commit it is active under was admitted —
    ``self``, a curator's login, or ``curator`` for a ``steward/v1`` record — read from the
    latest ``commit`` record with that login. Who is *active* is the index's (the gate's rule,
    signatures checked); this only labels them, so an unreadable record is skipped, never
    raised on, and a login with no record found gets no label."""
    directory = target_dir / "stewards"
    if not directory.is_dir():
        return {}
    numbered = []
    for p in directory.iterdir():
        m = _STEWARD_FILE_RE.match(p.name)
        if m and p.is_file():
            numbered.append((int(m.group("n")), p))
    found: dict[str, str] = {}
    for _n, path in sorted(numbered):
        try:
            doc = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError):
            continue
        if not isinstance(doc, dict) or doc.get("action") != "commit":
            continue
        login = str(doc.get("login") or "")
        if doc.get("schema") == "steward/v2":
            admitted = str(doc.get("admitted_by") or "")
            if admitted:
                found[login] = admitted
        elif doc.get("schema") == "steward/v1":
            found[login] = ADMITTED_BY_CURATOR
    return found


def _writeups_for(target_dir: Path) -> tuple[dict[str, Any], ...]:
    """F15-R10: the target's valid write-up records (R6), verified through the gate's seam."""
    try:
        valid = writeupmod.valid(target_dir, signed.default_signer())
    except schemas.SchemaError as exc:
        msg = f"targets/{target_dir.name}: a write-up record does not validate: {exc}"
        raise SiteError(msg) from exc
    return tuple(record.as_dict() for record in valid)


def _check_graph_rows(target_id: str, graph: dict[str, Any]) -> None:
    """What the schema does not say about ``graph.json``: at least one node, ids unique, and
    the root among them. Each is a refusal, since the renderer indexes nodes by id and renders
    the root's statement (R13, C7)."""
    ids = [str(e["node_id"]) for e in graph["nodes"]]
    if not ids:
        msg = f"target {target_id}: graph.json lists no nodes, so there is no root to render"
        raise SiteError(msg)
    seen: set[str] = set()
    for node_id in ids:
        if node_id in seen:
            msg = f"target {target_id}: graph.json lists node {node_id!r} more than once"
            raise SiteError(msg)
        seen.add(node_id)
    root_id = str(graph["root"])
    if root_id not in seen:
        msg = f"target {target_id}: graph.json root {root_id!r} is not one of its nodes"
        raise SiteError(msg)


#: F26-R1: the review's sub-directories, each one record schema (``paths.REVIEW_ROLES_BY_DIR``
#: names the roles; the schemas are the mode table's, ``paths.ROLE_SCHEMAS``).
REVIEW_SCHEMAS: dict[str, str] = {
    "candidates": "candidate/v1",
    "tests": "intent-test/v1",
    "questions": "review-question/v1",
    "answers": "review-answer/v1",
    "pairs": "pair/v1",
    "exhibits": "exhibit/v1",
    "signatures": "review-signature/v1",
}


def _review_record(root: Path, path: Path, schema: str) -> dict[str, Any]:
    rel = path.relative_to(root).as_posix()
    try:
        doc = (
            schemas.load_json(path, schema)
            if path.suffix == ".json"
            else schemas.validate(yaml.safe_load(path.read_text(encoding="utf-8")), schema)
        )
    except (schemas.SchemaError, yaml.YAMLError, OSError) as exc:
        msg = f"{rel} does not validate against {schema}: {exc}"
        raise SiteError(msg) from exc
    return dict(doc)


def _load_review(root: Path, target_dir: Path) -> ReviewView | None:
    """F26-R16: the review's records, each validated against its schema (a malformed one is a
    ``SiteError``, as any other graph record the page would state something from), with the
    Lean beside the records that carry one; ``None`` for a target with no ``review.yaml``."""
    base = target_dir / paths.REVIEW_DIR
    head = base / "review.yaml"
    if not head.is_file():
        return None
    opening = _review_record(root, head, "review/v1")
    folders: dict[str, list[dict[str, Any]]] = {}
    lean: dict[str, LeanFile] = {}
    for folder, schema in REVIEW_SCHEMAS.items():
        directory = base / folder
        docs: list[dict[str, Any]] = []
        if directory.is_dir():
            for path in sorted(
                p for p in directory.iterdir() if p.suffix in (".yaml", ".yml", ".json")
            ):
                doc = _review_record(root, path, schema)
                docs.append(doc)
                named = doc.get("lean_file")
                if isinstance(named, str) and named:
                    file = _lean_file(root, directory / named)
                    if file is None:
                        msg = (
                            f"{path.relative_to(root).as_posix()} names {named}, which is not there"
                        )
                        raise SiteError(msg)
                    lean[str(doc["id"])] = file
        folders[folder] = docs
    return ReviewView(
        opening=opening,
        candidates=tuple(folders["candidates"]),
        tests=tuple(folders["tests"]),
        questions=tuple(folders["questions"]),
        answers=tuple(folders["answers"]),
        pairs=tuple(folders["pairs"]),
        exhibits=tuple(folders["exhibits"]),
        signatures=tuple(folders["signatures"]),
        lean=lean,
    )


def _load_evidence(target_dir: Path) -> dict[str, Any] | None:
    """F14-R10: the root's newest statement-evidence record, whose reasons the index does not
    carry. A record that does not read is unrenderable, like any other graph defect (R13)."""
    try:
        record = evidence.newest(target_dir)
    except (ValueError, OSError) as exc:  # SchemaError, EvidenceError
        msg = f"target {target_dir.name}: an evidence record does not read: {exc}"
        raise SiteError(msg) from exc
    return record.doc if record is not None else None


#: F19-R1: where a target's outlines live, and the one schema version this generator renders.
OUTLINES_DIR = "outlines"
OUTLINE_SCHEMA = "outline/v1"


def _load_outlines(target_dir: Path) -> dict[str, dict[str, Any]]:
    """F19-T7: the target's ``outline/v1`` products, keyed by the artifact hash each outlines.

    An outline is a display aid over a proof the page already shows, so one that does not read —
    malformed, another version, filed under a name that is not its artifact's hash, or naming
    another target — is skipped with a warning naming the file, and the page shows the proof as
    it did before outlines existed (C7; the 2026-09-17 rule that one product's defect does not
    decide whether the graph has a site). Which bytes an outline may stand beside is the
    renderer's check: it shows one only over the very artifact it names.
    """
    directory = target_dir / OUTLINES_DIR
    if not directory.is_dir():
        return {}
    out: dict[str, dict[str, Any]] = {}
    for path in sorted(p for p in directory.iterdir() if p.suffix == ".json"):
        try:
            doc = schemas.load_json(path)
        except schemas.SchemaError as exc:
            log.warning("outline %s skipped: it does not validate: %s", path.name, exc)
            continue
        problem = (
            f"it is {doc.get('schema')}, and this generator renders {OUTLINE_SCHEMA}"
            if doc.get("schema") != OUTLINE_SCHEMA
            else "its file name is not its artifact's hash"
            if doc["artifact"]["hash"] != path.stem
            else f"it names target {doc['target']}"
            if doc["target"] != target_dir.name
            else None
        )
        if problem is not None:
            log.warning("outline %s skipped: %s", path.name, problem)
            continue
        out[path.stem] = dict(doc)
    return out


#: F20-R9: the gloss and explainer chains per subject, and the versions this generator renders:
#: v1 as whole versions (the live graph until its re-pin), v2 section by section (F21-R14).
GLOSSES_FILE = "glosses.json"
GLOSSES_SCHEMAS: tuple[str, ...] = ("glosses/v1", "glosses/v2", "glosses/v3")
#: A signer, the signature's date, its file, and the section keys it approves (None: all).
_Sig = tuple[str, str, str, frozenset[str] | None]


def _load_glosses(target_dir: Path) -> tuple[SubjectView, ...]:
    """F20-T8: the target's ``glosses.json``, each version's prose read from the tree and each
    signature verified at render through the gate's own seam (as F15's explainer signatures are).

    The product is new with F20, so a graph rendered by an older gate has none: that is said in
    a warning and every slot shows its cue. One that does not read is skipped the same way — a
    display aid's defect never decides whether the graph has a site (C7; the 2026-09-17 rule).
    Whether a gloss describes its file is re-derived from the checkout, so the page states what
    the tree holds even when the products lag it."""
    path = target_dir / GLOSSES_FILE
    if not path.is_file():
        log.warning("%s has no %s; every gloss slot shows its cue", target_dir.name, GLOSSES_FILE)
        return ()
    try:
        doc = schemas.load_json(path)
    except schemas.SchemaError as exc:
        log.warning("%s skipped: it does not validate: %s", path, exc)
        return ()
    if doc.get("schema") not in GLOSSES_SCHEMAS or doc.get("target") != target_dir.name:
        log.warning("%s skipped: it is %s for %s", path, doc.get("schema"), doc.get("target"))
        return ()
    signer = signed.default_signer()
    gloss_sigs: dict[str, list[_Sig]] = {}
    explainer_sigs: dict[str, list[_Sig]] = {}
    root = target_dir.parents[1]
    parents = {target_dir, *(p for p in (target_dir / "nodes").glob("*") if p.is_dir())}
    try:
        for parent in sorted(parents):
            for digest, found in glosses.valid_signatures(parent, signer).items():
                gloss_sigs.setdefault(digest, []).extend(
                    (s.signer, s.date, s.path.relative_to(root).as_posix(), _keys(s.sections))
                    for s in found
                )
            if parent != target_dir:
                for sig in explainers.valid(parent, signer):
                    explainer_sigs.setdefault(sig.explainer, []).append(
                        (
                            sig.signer,
                            sig.date,
                            sig.path.relative_to(root).as_posix(),
                            _keys(sig.sections),
                        )
                    )
    except schemas.SchemaError as exc:
        msg = f"targets/{target_dir.name}: a gloss or explainer signature does not validate: {exc}"
        raise SiteError(msg) from exc
    out: list[SubjectView] = []
    for s in doc["subjects"]:
        file = target_dir / s["file"] if s.get("file") else None
        now = (
            schemas.content_hash(file.read_bytes()) if file is not None and file.is_file() else None
        )
        sigs = gloss_sigs if s["record"] == "gloss" else explainer_sigs
        sectioned = doc["schema"] != "glosses/v1"
        chains = tuple(
            ChainView(
                versions=tuple(
                    _version(target_dir, v, now=now, record=s["record"], sigs=sigs)
                    for v in c["versions"]
                ),
                current=c["current"],
                sectioned=sectioned,
                shown=tuple(_placed(p) for p in c.get("shown", ())),
                pending=tuple(_placed(p) for p in c.get("pending", ())),
            )
            for c in s["chains"]
        )
        out.append(
            SubjectView(
                kind=str(s["kind"]),
                record=str(s["record"]),
                node=s["node"],
                module=s["module"],
                file=s["file"],
                lean_hash=s["lean_hash"],
                chains=chains,
            )
        )
    return tuple(out)


def _keys(named: list[str] | None) -> frozenset[str] | None:
    return None if named is None else frozenset(named)


def _placed(p: dict[str, Any]) -> Placed:
    return Placed(key=str(p["key"]), version=str(p["version"]), state=str(p["state"]))


def _parts(
    record: str, text: str, body: str, found: tuple[explainers.Section, ...]
) -> tuple[WordsSection, ...]:
    """F21-R11: a version's sections, keyed by the gate's own reading (``sections.parts_of_text``,
    ``sections.key_of``) so the site's keys are the product's. An explainer whose sections name
    no step is one ``overview`` of its whole body, as the gate reads it; a section key carried
    twice (refused at the gate today) is shown once, its words joined, as the gate joins them."""
    canonical = {
        p.key: p.text for p in sections.keyed(sections.parts_of_text(text, gloss=record == "gloss"))
    }
    if record == "gloss" or not any(sec.steps for sec in found):
        key = sections.WHOLE if record == "gloss" else sections.OVERVIEW
        return (WordsSection(key, None, (), body, canonical.get(key, "")),)
    out: dict[str, WordsSection] = {}
    for sec in found:
        key = sections.key_of(sec.steps)
        if key in out:
            prior = out[key]
            out[key] = replace(prior, text=f"{prior.text}\n\n{sec.text}")
            continue
        out[key] = WordsSection(key, sec.heading, sec.steps, sec.text, canonical.get(key, ""))
    return tuple(out.values())


def _version(
    target_dir: Path,
    v: dict[str, Any],
    *,
    now: str | None,
    record: str,
    sigs: dict[str, list[_Sig]],
) -> VersionView:
    """One version as the product lists it, its words read from the tree. ``now`` is the hash of
    the subject's file as the checkout holds it, from which a gloss's ``describes_current`` is
    re-derived."""
    root = target_dir.parents[1]
    path = target_dir / str(v["path"])
    text = ""
    try:
        text = path.read_text(encoding="utf-8")
        _doc, body = glosses.split_front_matter(text)
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        log.warning("%s does not read; shown without its words: %s", path, exc)
        body = ""
    found: tuple[explainers.Section, ...] = ()
    # F21-R6: an explainer/v2 is sectioned as a v1 is.
    if record == "explainer" and v["schema"] in explainers.RECORD_SCHEMAS:
        try:
            found = tuple(explainers.sections(body))
        except ValueError:
            found = ()
    signatures = sigs.get(str(v["hash"]), [])
    describes = v["describes_current"]
    if record == "gloss" and now is not None and v.get("lean_hash"):
        describes = v["lean_hash"] == now
    return VersionView(
        hash=str(v["hash"]),
        path=path.relative_to(root).as_posix(),
        schema=v["schema"],
        supersedes=v["supersedes"],
        author=v["author"],
        drafter=dict(v["drafter"]) if v["drafter"] else None,
        date=v["date"],
        withdrawn=bool(v["withdrawn"]),
        describes_current=describes,
        signers=tuple((s, d, p) for s, d, p, _k in signatures),
        body=body,
        sections=found,
        drafted_with=str(v["drafted_with"]) if v.get("drafted_with") else None,
        label=str(v["label"]) if v.get("label") else None,
        approvals=tuple((s, k) for s, _d, _p, k in signatures),
        parts=_parts(record, text, body, found),
    )


#: F35-T9: the ``groupings.json`` versions this generator renders, and the record versions it
#: reads for the shown grouping. Sets, never a pin (D-34; the 2026-10-18 rule): name every
#: version the live graph may still carry.
GROUPINGS_FILE = groupings.PRODUCT_FILE
GROUPINGS_SCHEMAS: tuple[str, ...] = ("groupings/v1",)
GROUPING_SCHEMAS: tuple[str, ...] = ("grouping/v2",)  # v1 was never on a graph (F36-T1)


def _readable(path: Path, schema: str) -> dict[str, Any] | None:
    """A display aid's document, or ``None`` when it is absent or does not validate (C7)."""
    if not path.is_file():
        return None
    load = schemas.load_yaml if path.suffix == ".yaml" else schemas.load_json
    try:
        return dict(load(path, schema))
    except (schemas.SchemaError, ValueError) as exc:
        log.warning("%s is not shown: it does not validate: %s", path, exc)
        return None


def _import_view(root: Path, directory: Path) -> ImportView:
    record = directory / import_build.RECORD_FILE
    attestation = directory / import_build.ATTESTATION_FILE
    return ImportView(
        record=_readable(record, import_build.RECORD_SCHEMA),
        record_path=record.relative_to(root).as_posix(),
        attestation=_readable(attestation, import_build.SCHEMA),
        attestation_path=attestation.relative_to(root).as_posix(),
    )


def _source_text(target_dir: Path, sha: str, record: dict[str, Any]) -> tuple[str, str | None]:
    """A held source's main file, and the one ``.bbl`` its bibliography can come from: the file of
    the same name, else the only one beside it."""
    main = sources.main_text(target_dir, sha, record) or ""
    path = sources.source_dir(target_dir, sha) / str(record["main"])
    beside = path.with_suffix(".bbl")
    found = [beside] if beside.is_file() else sorted(path.parent.glob("*.bbl"))
    bbl = found[0].read_bytes().decode("utf-8", "replace") if len(found) == 1 else None
    return main, bbl


def _load_groupings(  # noqa: PLR0912 — one branch per thing a page may lack
    root: Path, target_dir: Path
) -> GroupingsView | None:
    """F35-T9 (D-37 v3.53): the target's ``groupings.json`` and the grouping it shows.

    No product, no view: a target without groupings renders as it always did. The section is a
    display aid, so a product that does not read — malformed, another version, naming another
    target — is skipped with a warning and the page goes without it (C7; the 2026-09-17 rule).
    The shown grouping is read from the tree through the gate's own loader, which holds each
    file to its schema and to the hash it is named for; one that does not pass is not shown as
    the grouping the product names, and none of its urls is allowed on a page."""
    path = target_dir / GROUPINGS_FILE
    if not path.is_file():
        return None
    try:
        doc = schemas.load_json(path)
    except schemas.SchemaError as exc:
        log.warning("%s skipped: it does not validate: %s", path, exc)
        return None
    if doc.get("schema") not in GROUPINGS_SCHEMAS or doc.get("target") != target_dir.name:
        log.warning("%s skipped: it is %s for %s", path, doc.get("schema"), doc.get("target"))
        return None
    shown = next(
        (
            g
            for g in groupings.load(target_dir)
            if g.hash == doc["shown"] and g.doc.get("schema") in GROUPING_SCHEMAS
        ),
        None,
    )
    if shown is None and doc["shown"] is not None:
        log.warning("%s: the shown grouping %s does not read", path, str(doc["shown"])[:12])
    signature_paths = {
        (s.grouping, s.signer, s.date): s.path.relative_to(root).as_posix()
        for s in reversed(groupings.load_signatures(target_dir))  # the first file wins
    }
    held: dict[str, str] = {}
    texts: dict[str, tuple[str, str | None]] = {}
    records: dict[str, dict[str, Any]] = {}
    declared: dict[tuple[str, str], dict[str, Any]] = {}
    under: dict[tuple[str, tuple[str, ...]], int | None] = {}
    imports: dict[str, ImportView] = {}
    if shown is not None:
        for document in shown.doc["documents"]:
            sha = document["source"]
            record = sources.load(target_dir, str(sha)) if sha is not None else None
            if record is None:
                continue
            main = sources.source_dir(target_dir, str(sha)) / str(record["main"])
            if main.is_file():
                held[str(document["id"])] = main.relative_to(root).as_posix()
                records[str(document["id"])] = dict(record)
                if sources.holdable(record):  # its text is shown only where it may be (R11)
                    texts[str(document["id"])] = _source_text(target_dir, str(sha), record)
        rows: dict[str, dict[str, Any]] = {}
        for name in groupings.import_names(target_dir):
            directory = target_dir / groupings.IMPORTS_DIR / name
            imports[name] = _import_view(root, directory)
            index_doc = _readable(
                directory / groupings.DECLARATIONS_FILE, groupings.DECLARATIONS_SCHEMA
            )
            rows[name] = {str(d["name"]): d for d in (index_doc or {}).get("declarations", [])}
        for group in shown.doc["groups"]:
            for member in group["members"]:
                name = str(member.get("import"))
                if "declaration" in member and str(member["declaration"]) in rows.get(name, {}):
                    declaration = str(member["declaration"])
                    declared[name, declaration] = rows[name][declaration]
                if "modules" in member:
                    prefixes = tuple(str(p) for p in member["modules"])
                    index = groupings.load_index(target_dir, name)
                    under[name, prefixes] = (
                        len({d for p in prefixes for d in index.under(p)})
                        if index is not None
                        else None
                    )
    return GroupingsView(
        product=dict(doc),
        shown=dict(shown.doc) if shown is not None else None,
        shown_path=shown.path.relative_to(root).as_posix() if shown is not None else None,
        signature_paths=signature_paths,
        held=held,
        texts=texts,
        sources=records,
        imports=imports,
        declared=declared,
        under=under,
    )


def _load_definitions(root: Path, target_dir: Path) -> tuple[LeanFile, ...]:
    """F20-T8 (R13): each definition module under ``defs/``, by path, as the products list them."""
    defs = target_dir / glosses.DEFS_DIR
    if not defs.is_dir():
        return ()
    found = (_lean_file(root, p) for p in sorted(defs.rglob("*.lean")) if p.is_file())
    return tuple(f for f in found if f is not None)


def _load_explanation(target_dir: Path, graph: dict[str, Any]) -> ExplanationView | None:
    """F38-R6: the head of the explanation chain, with its re-verified signers, or ``None`` when
    the root is not proved in ``graph.json`` or the target has no explanation. Who may sign is the
    gate's check at merge; the site re-verifies each signature on the head version, as it does a
    gloss's, and counts only those. A display aid's defect never decides whether the graph has a
    site (C7), so a record that does not read is passed over by the reader with a warning."""
    root_row = next((n for n in graph["nodes"] if n["node_id"] == graph["root"]), None)
    if root_row is None or root_row.get("status") != "proved":
        return None
    head = explanations.head_of(target_dir)
    if head is None:
        return None
    try:
        valid = explanations.valid_signatures(target_dir, signed.default_signer())
    except schemas.SchemaError as exc:
        log.warning("%s: an explanation signature does not read: %s", target_dir.name, exc)
        valid = {}
    signers = tuple(dict.fromkeys(s.signer for s in valid.get(head.hash, [])))
    return ExplanationView(hash=head.hash, doc=head.doc, signers=signers)


def _load_answers(
    target_dir: Path, explanation: ExplanationView | None
) -> answersmod.Showing | None:
    """F39-R3, R8: the answers to questions on the explanation the page plays, through the one
    reader the gate and the service use: which are shown at which row of that version, and which
    are held back and why. ``None`` when the page plays no explanation; a record that does not
    read is passed over by the reader with a warning (C7)."""
    return answersmod.shown(target_dir) if explanation is not None else None


def answer_signers(target_dir: Path, signer: Signer) -> dict[str, list[str]]:
    """F40-R20: who signed each answer of a target: the answer's hash to the logins whose
    signature on it is valid, in the order they signed. An answer nobody validly signed is not a
    key, so a caller reads ``.get(hash, [])``.

    This is the gate's reader (``answers.signatures``) and nothing of the site's own: who may sign
    is the gate's check at merge, and the site re-verifies each signature at render, as it does
    the explanation's. A display aid's defect never decides whether the graph has a site (C7), so
    a signature that does not read leaves every answer unsigned, with a warning."""
    try:
        return answersmod.signatures(target_dir, signer)
    except schemas.SchemaError as exc:
        log.warning("%s: an answer's signature does not read: %s", target_dir.name, exc)
        return {}


def load_site(root: Path, commit: str) -> Site:
    """Load a checkout and its products; raise ``SiteError`` on anything unrenderable."""
    root = root.resolve()
    info = _load_product(root, "info.json", PRODUCT_SCHEMAS["info.json"])
    frontier = _load_product(root, "frontier.json", PRODUCT_SCHEMAS["frontier.json"])
    index = _load_product(root, "targets/index.json", PRODUCT_SCHEMAS["targets/index.json"])
    site = Site(root=root, commit=commit, info=info, frontier=frontier, index=index)
    for index_entry in index["targets"]:
        target_id = str(index_entry["target_id"])
        target_dir = root / "targets" / target_id
        graph = _load_product(
            root, f"targets/{target_id}/graph.json", PRODUCT_SCHEMAS["graph.json"]
        )
        spec = schemas.load_json(layout.gate_spec_path(root, target_id), "gate-spec/v1")
        _check_graph_rows(target_id, graph)
        harder = routes.dominated(graph).statements  # F27-T15: what the frontier leaves off
        nodes = {
            str(e["node_id"]): load_node(root, target_id, e, harder=str(e["node_id"]) in harder)
            for e in graph["nodes"]
        }
        approaches_dir = target_dir / "approaches"
        approaches = (
            tuple(
                p.name
                for p in sorted(approaches_dir.iterdir())
                if approaches_dir.is_dir() and p.is_file() and p.name != KEEP_FILE
            )
            if approaches_dir.is_dir()
            else ()
        )
        note_path = target_dir / "note.md"
        explanation = _load_explanation(target_dir, graph)
        site.targets[target_id] = TargetView(
            target_id=target_id,
            graph=graph,
            index_entry=index_entry,
            spec=spec,
            nodes=nodes,
            approaches=approaches,
            note=note_path.read_text(encoding="utf-8") if note_path.is_file() else None,
            record=_load_record(target_dir),
            drift=_load_drift(target_dir),
            evidence=_load_evidence(target_dir),
            writeups=_writeups_for(target_dir),
            admissions=_steward_admissions(target_dir),
            outlines=_load_outlines(target_dir),
            subjects=_load_glosses(target_dir),
            definitions=_load_definitions(root, target_dir),
            words_needed=_load_words_needed(target_dir, str(graph["root"])),
            review=dict(graph["review"]) if isinstance(graph.get("review"), dict) else None,
            open_pairs=[dict(p) for p in graph.get("open_pairs") or []],
            review_records=_load_review(root, target_dir),
            groupings=_load_groupings(root, target_dir),
            explanation=explanation,
            answers=_load_answers(target_dir, explanation),
            answer_signers=(
                answer_signers(target_dir, signed.default_signer())
                if explanation is not None
                else {}
            ),
        )
    return site
