"""Answers: a short clip that answers one question about a line of an explanation (F39-R1 to
R3; D-3 v3.56).

A target with an explanation may carry ``targets/<id>/explanation/answers/<hash>.yaml``: an
``explanation-answer/v1`` record naming the version, part and row of the explanation the
question is pinned to, the question as answered, whether anyone asked it (``viewers``) or the
drafter expected it (``drafter``), the answer in prose, and the SHA-256 of the rendered clip,
its manifest and its captions, which the site serves from ``media/<sha256>.<ext>`` as it serves
the explanation's own (D-36 v3.54). Each answer is named for its bytes and may supersede one
earlier answer that nothing else has superseded.

A steward of the target or a curator signs an answer as
``explanation/answers/signed/<hash>-<n>.yaml`` (``explanation-answer-signature/v1``; F40-R19,
D-3 v3.57), repeating its video and manifest hashes: they watched that clip and read its script,
and it answers the question.

This module is the shared reader: the gate's checks, the service and the site read answers and
their signatures through it. What a viewer asks on the page is the service's soft state and is
never here; an answer is commentary, and nothing here changes a status.
"""

from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

import yaml

from opn_gate import explanations, schemas, signed
from opn_gate.diagnostic import Diagnostic
from opn_gate.signer import Signer

log = logging.getLogger(__name__)

ANSWERS_DIR = "answers"
SCHEMA = "explanation-answer/v1"
SCHEMAS: frozenset[str] = frozenset({SCHEMA})
#: F40-R19 (D-3 v3.57): a steward's or curator's signature on an answer, under
#: ``explanation/answers/signed/<hash>-<n>.yaml``, and the one sentence it affirms.
SIGNED_DIR = "signed"
SIGNATURE_SCHEMA = "explanation-answer-signature/v1"
SIGNATURE_SCHEMAS: frozenset[str] = frozenset({SIGNATURE_SCHEMA})
AFFIRMATION = "I watched this clip and read its script, and it answers the question."
#: ``asked_by``: nobody asked it and the drafter expected it, or viewers asked it on the page.
DRAFTER = "drafter"
VIEWERS = "viewers"

HELD_ABSENT = "it names a version of the explanation that is not on the record"
HELD_GONE = "the line it answers is not in the current version of the explanation"
HELD_CHANGED = "the line it answers was changed in a later version of the explanation"

_SIGNATURE_RE = re.compile(r"^(?P<hash>[0-9a-f]{64})-(?P<n>[1-9][0-9]*)\.ya?ml$")


@dataclass(frozen=True)
class Answer:
    hash: str
    path: Path
    doc: dict[str, Any]

    @property
    def supersedes(self) -> str | None:
        s = self.doc.get("supersedes")
        return str(s) if s else None

    @property
    def date(self) -> str:
        return str(self.doc.get("date", ""))

    @property
    def at(self) -> dict[str, str]:
        at = self.doc.get("at")
        return {k: str(v) for k, v in at.items()} if isinstance(at, dict) else {}

    @property
    def media(self) -> dict[str, Any]:
        m = self.doc.get("media")
        return m if isinstance(m, dict) else {}

    def media_path(self, kind: str) -> str:
        """The site path of one media file: ``media/<sha256>.<ext>``."""
        return f"{explanations.MEDIA_PREFIX}/{self.media[kind]}.{explanations.MEDIA_EXT[kind]}"


@dataclass(frozen=True)
class Signature:
    """One signature on an answer, as its file reads: which answer, whose, when and how made."""

    answer: str
    signer: str
    date: str
    via: str
    path: Path
    doc: dict[str, Any]


@dataclass(frozen=True)
class Shown:
    """An answer the page shows, and the row of the current explanation it is shown at."""

    answer: Answer
    part: str
    row: str


@dataclass(frozen=True)
class Held:
    """An answer the page does not show at a row, and why, in words for the record's list."""

    answer: Answer
    why: str


@dataclass(frozen=True)
class Showing:
    at: list[Shown] = field(default_factory=list)
    held: list[Held] = field(default_factory=list)


def directory(target_dir: Path) -> Path:
    return explanations.directory(target_dir) / ANSWERS_DIR


def signed_dir(target_dir: Path) -> Path:
    return directory(target_dir) / SIGNED_DIR


def document(data: bytes) -> dict[str, Any]:
    """The record validated against the schema it declares; ``SchemaError`` otherwise."""
    try:
        doc = yaml.safe_load(data.decode("utf-8"))
    except (UnicodeDecodeError, yaml.YAMLError) as exc:
        msg = f"not YAML: {exc}"
        raise schemas.SchemaError(msg) from exc
    if not isinstance(doc, dict) or doc.get("schema") not in SCHEMAS:
        msg = f"declares {doc.get('schema') if isinstance(doc, dict) else None!r}, not {SCHEMA}"
        raise schemas.SchemaError(msg)
    return schemas.validate(doc, str(doc["schema"]))


def load(target_dir: Path) -> list[Answer]:
    """Every answer under ``explanation/answers/`` that is named for its bytes and validates; one
    that is not is logged and passed over (it counts for nothing)."""
    d = directory(target_dir)
    if not d.is_dir():
        return []
    out: list[Answer] = []
    for path in sorted(p for p in d.iterdir() if p.is_file() and p.suffix in (".yaml", ".yml")):
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != path.stem:
            log.warning("%s counts for nothing: not named for its bytes", path)
            continue
        try:
            doc = document(data)
        except schemas.SchemaError as exc:
            log.warning("%s counts for nothing: %s", path, exc)
            continue
        out.append(Answer(path.stem, path, doc))
    return out


def current(found: list[Answer]) -> list[Answer]:
    """The answers nothing supersedes, oldest first then by hash (an order for reading)."""
    superseded = {a.supersedes for a in found if a.supersedes}
    return sorted((a for a in found if a.hash not in superseded), key=lambda a: (a.date, a.hash))


def _rows(doc: dict[str, Any]) -> dict[str, tuple[str, str]]:
    """Row id -> (its part's id, its narration), for an ``explanation/v1`` record."""
    return {
        str(row["id"]): (str(part["id"]), str(row["narration"]))
        for part in doc.get("parts") or []
        for row in part.get("rows") or []
    }


def shown(target_dir: Path) -> Showing:
    """R3: which current answers the page shows at a row of the explanation that is current now.
    An answer is pinned to a row of one version. It is shown there while the current version
    still has that row, in that part, with the same narration; otherwise it is held back with
    the reason, because the line it answered is no longer what the video says."""
    versions = {v.hash: v for v in explanations.load_versions(target_dir)}
    head = explanations.head(list(versions.values()))
    out = Showing()
    if head is None:
        return out
    now = _rows(head.doc)
    for a in current(load(target_dir)):
        at = a.at
        pinned = versions.get(at.get("explanation", ""))
        if pinned is None:
            out.held.append(Held(a, HELD_ABSENT))
            continue
        row = at.get("row", "")
        then = _rows(pinned.doc).get(row)
        if then is None or row not in now or now[row][0] != at.get("part"):
            out.held.append(Held(a, HELD_GONE))
        elif now[row][1] != then[1]:
            out.held.append(Held(a, HELD_CHANGED))
        else:
            out.at.append(Shown(a, now[row][0], row))
    return out


def signature_problems(
    path: str,
    doc: dict[str, Any],
    target_dir: Path,
    signer: Signer,
    *,
    among: list[Answer] | None = None,
) -> list[Diagnostic]:
    """F40-R19: why a signature on an answer is not valid, by name; empty when it is: the answer
    is in the tree, its video and manifest are the ones repeated, the sentence is the fixed one,
    the signature verifies under the record's own key and the file is named for the answer.
    ``among`` is the tree's answers, when the caller has read them already (the gate: the
    merge's parent tree plus the pull request's own files); every answer under ``target_dir``
    otherwise. Who signed, and whether a later answer supersedes this one, are the caller's
    questions."""
    found: list[Diagnostic] = []
    details = {"path": path, "signer": doc.get("signer")}
    digest = str(doc.get("answer"))
    known = load(target_dir) if among is None else among
    answer = next((a for a in known if a.hash == digest), None)
    if answer is None:
        found.append(
            Diagnostic(
                "answer-absent",
                f"{path} signs answer {digest[:12]}…, which is not under "
                f"{explanations.EXPLANATION_DIR}/{ANSWERS_DIR}/ of its target: a signature is on "
                "an answer on the record, or one filed in the same pull request (F40-R19)",
                {**details, "answer": digest},
            )
        )
    else:
        for kind in ("video", "manifest"):
            if doc.get(kind) != answer.media.get(kind):
                found.append(
                    Diagnostic(
                        "answer-media-differs",
                        f"{path} names {kind} {str(doc.get(kind))[:12]}…, and the answer it "
                        f"signs names {str(answer.media.get(kind))[:12]}…: a signature names "
                        "the clip its signer watched (D-3 v3.57)",
                        {**details, "kind": kind, "expected": answer.media.get(kind)},
                    )
                )
    if doc.get("affirmation") != AFFIRMATION:
        found.append(
            Diagnostic(
                "affirmation-differs",
                f"{path}: the sentence is not the fixed one (F40-R19)",
                details,
            )
        )
    if not signed.verifies(doc, signer):
        found.append(
            Diagnostic(
                "signature-invalid",
                f"{path}: the signature does not verify under the record's key",
                details,
            )
        )
    m = _SIGNATURE_RE.match(PurePosixPath(path).name)
    if m is None or m.group("hash") != digest:
        found.append(
            Diagnostic(
                "signature-name",
                f"{path}: a signature on an answer is {explanations.EXPLANATION_DIR}/"
                f"{ANSWERS_DIR}/{SIGNED_DIR}/<hash>-<n>.yaml, named for the answer it signs "
                "(F40-R19)",
                details,
            )
        )
    return found


def load_signatures(target_dir: Path) -> list[Signature]:
    """Every file under ``explanation/answers/signed/`` that validates as a signature, in name
    order; one that does not is logged and passed over (it counts for nothing)."""
    d = signed_dir(target_dir)
    if not d.is_dir():
        return []
    out: list[Signature] = []
    for path in sorted(p for p in d.iterdir() if p.is_file()):
        try:
            doc = schemas.load_yaml(path)
            if doc.get("schema") not in SIGNATURE_SCHEMAS:
                msg = f"declares {doc.get('schema')!r}, not {SIGNATURE_SCHEMA}"
                raise schemas.SchemaError(msg)
        except schemas.SchemaError as exc:
            log.warning("%s counts for nothing: %s", path, exc)
            continue
        out.append(
            Signature(
                str(doc["answer"]),
                str(doc["signer"]),
                str(doc["date"]),
                str(doc[signed.VIA_FIELD]),
                path,
                doc,
            )
        )
    return out


def valid_signatures(target_dir: Path, signer: Signer) -> dict[str, list[Signature]]:
    """The signatures that count, by the answer they sign, each answer's in the order of their
    numbers. Who may sign is the gate's check at merge; a reader takes what merged and
    re-verifies the signature itself."""
    known = load(target_dir)
    out: dict[str, list[Signature]] = {}
    for sig in load_signatures(target_dir):
        problems = signature_problems(str(sig.path), sig.doc, target_dir, signer, among=known)
        if problems:
            log.warning("%s counts for nothing: %s", sig.path, problems[0].message)
            continue
        out.setdefault(sig.answer, []).append(sig)
    for found in out.values():
        found.sort(key=_number)
    return out


def _number(sig: Signature) -> int:
    """The ``<n>`` of a valid signature's ``<hash>-<n>.yaml`` (its name has been checked)."""
    m = _SIGNATURE_RE.match(sig.path.name)
    return int(m.group("n")) if m is not None else 0


def signatures(target_dir: Path, signer: Signer) -> dict[str, list[str]]:
    """F40-R20: who signed each answer of a target's tree: the answer's hash to the logins whose
    signature on it is valid (``valid_signatures``), each once, in the order they signed. An
    answer nobody validly signed is not a key. The site and the service read signers through
    this, over the checkout or over a scratch tree of the host's files, as they read the
    explanation's (``explanations.valid_signatures``)."""
    return {
        digest: list(dict.fromkeys(sig.signer for sig in found))
        for digest, found in valid_signatures(target_dir, signer).items()
    }


def structure_problems(path: str, doc: dict[str, Any]) -> list[Diagnostic]:
    """R2's rules about the record alone, which JSON Schema cannot say: row ids are unique, and
    the pinned row's id begins with the pinned part's id. Empty when the record keeps them."""
    found: list[str] = []
    seen: set[str] = set()
    for row in doc.get("rows") or []:
        rid = str(row.get("id"))
        if rid in seen:
            found.append(f"row id {rid} repeats")
        seen.add(rid)
    at = doc.get("at") or {}
    part, row_id = str(at.get("part")), str(at.get("row"))
    if not row_id.startswith(f"{part}r"):
        found.append(f"{row_id} is not a row of part {part}")
    return [
        Diagnostic(
            "answer-structure",
            f"{path}: {'; '.join(found)} (F39-R2)",
            {"path": path, "problems": found},
        )
    ] if found else []  # fmt: skip


def pin_problems(
    path: str,
    doc: dict[str, Any],
    target_dir: Path,
    *,
    versions: list[explanations.Version] | None = None,
) -> list[Diagnostic]:
    """R2: the answer names a version of the target's explanation that is in the tree, and a row
    of that version in the part it names. ``versions`` is the tree's, when the caller has read
    them already (the gate: the merge's parent tree plus the pull request's own files); every
    version under ``target_dir`` otherwise."""
    at = doc.get("at") or {}
    digest, part, row = str(at.get("explanation")), str(at.get("part")), str(at.get("row"))
    details = {"path": path, "explanation": digest, "part": part, "row": row}
    known = explanations.load_versions(target_dir) if versions is None else versions
    version = next((v for v in known if v.hash == digest), None)
    if version is None:
        return [
            Diagnostic(
                "answer-explanation-absent",
                f"{path} answers a question on explanation {digest[:12]}…, which is not under "
                f"{explanations.EXPLANATION_DIR}/ of its target: an answer is pinned to a version "
                "of the explanation on the record (F39-R2)",
                details,
            )
        ]
    found = _rows(version.doc).get(row)
    if found is None or found[0] != part:
        return [
            Diagnostic(
                "answer-row-unknown",
                f"{path} is pinned to row {row} of part {part}, and explanation {digest[:12]}… "
                "has no such row: a question is pinned to a line the video speaks (F39-R2)",
                details,
            )
        ]
    return []


def chain_problems(
    path: str,
    doc: dict[str, Any],
    target_dir: Path,
    *,
    among: list[Answer] | None = None,
) -> list[Diagnostic]:
    """R2: ``supersedes`` is null, or an answer in the tree that no other answer supersedes.
    ``target_dir`` holds what the answer merges into, without the answer itself. ``among`` is
    those answers, when the caller has read them already (the gate, whose checkout holds the
    answer under check too); every answer under ``target_dir`` otherwise."""
    wanted = doc.get("supersedes")
    if wanted is None:
        return []
    found = load(target_dir) if among is None else among
    details = {"path": path, "supersedes": wanted}
    if not any(a.hash == wanted for a in found):
        return [
            Diagnostic(
                "answer-supersedes-unknown",
                f"{path} supersedes answer {str(wanted)[:12]}…, which is not under "
                f"{explanations.EXPLANATION_DIR}/{ANSWERS_DIR}/ of its target (F39-R2)",
                details,
            )
        ]
    rival = next((a for a in found if a.supersedes == wanted), None)
    if rival is not None:
        return [
            Diagnostic(
                "answer-fork",
                f"{path} supersedes answer {str(wanted)[:12]}…, which {rival.hash[:12]}… already "
                "supersedes: an answer is replaced once, so supersede the newer one (F39-R2)",
                {**details, "rival": rival.hash},
            )
        ]
    return []
