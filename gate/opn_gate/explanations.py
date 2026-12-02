"""Explanations: the script of a narrated video of a settled proof (F38-R1 to R4; D-3 v3.54).

A target whose root is proved may carry ``targets/<id>/explanation/<hash>.yaml``: an
``explanation/v1`` record naming the graph commit it was drafted from, each part's statements
with their hashes, the model and voice, and the SHA-256 of the rendered video, its manifest and
its captions, which the site serves from ``media/<sha256>.<ext>`` and which are never on the
graph (D-36 v3.54). Each version is named for its own bytes, like a gloss, and may supersede the
head of the target's one chain. A steward of the target or a curator signs a version as
``explanation/signed/<hash>-<n>.yaml`` (``explanation-signature/v1``), repeating its video and
manifest hashes: they watched that video and it says what the record proves.

This module is the shared reader: the gate's checks, the service and the site read the chain
and its signatures through it. An explanation is commentary; nothing here changes a status.
"""

from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

import yaml

from opn_gate import schemas, signed
from opn_gate.diagnostic import Diagnostic
from opn_gate.signer import Signer

log = logging.getLogger(__name__)

EXPLANATION_DIR = "explanation"
SIGNED_DIR = "signed"
SCHEMA = "explanation/v1"
SCHEMAS: frozenset[str] = frozenset({SCHEMA})
SIGNATURE_SCHEMA = "explanation-signature/v1"
SIGNATURE_SCHEMAS: frozenset[str] = frozenset({SIGNATURE_SCHEMA})
AFFIRMATION = "I watched this video, and it says what the record proves."
#: The media store's prefix on the site's origin, and each file's extension there (D-36 v3.54).
MEDIA_PREFIX = "media"
MEDIA_EXT = {"video": "mp4", "manifest": "json", "captions": "vtt"}

_HASH_RE = re.compile(r"^[0-9a-f]{64}$")
_SIGNATURE_RE = re.compile(r"^(?P<hash>[0-9a-f]{64})-(?P<n>[1-9][0-9]*)\.ya?ml$")


class ExplanationError(Exception):
    pass


@dataclass(frozen=True)
class Version:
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
    def media(self) -> dict[str, Any]:
        m = self.doc.get("media")
        return m if isinstance(m, dict) else {}

    def media_path(self, kind: str) -> str:
        """The site path of one media file: ``media/<sha256>.<ext>``."""
        return f"{MEDIA_PREFIX}/{self.media[kind]}.{MEDIA_EXT[kind]}"


@dataclass(frozen=True)
class Signature:
    explanation: str
    signer: str
    date: str
    via: str
    path: Path
    doc: dict[str, Any]


def directory(target_dir: Path) -> Path:
    return target_dir / EXPLANATION_DIR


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


def load_versions(target_dir: Path) -> list[Version]:
    """Every version under ``explanation/`` that is named for its bytes and validates; one that
    is not is logged and passed over (it counts for nothing)."""
    d = directory(target_dir)
    if not d.is_dir():
        return []
    out: list[Version] = []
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
        out.append(Version(path.stem, path, doc))
    return out


def head(versions: list[Version]) -> Version | None:
    """The head of the chain: the version nothing supersedes. The gate admits one chain, so
    there is one; were there several, the latest by date then hash is read (an order for
    reading, which ranks nothing)."""
    superseded = {v.supersedes for v in versions if v.supersedes}
    tips = [v for v in versions if v.hash not in superseded]
    return max(tips, key=lambda v: (v.date, v.hash)) if tips else None


def head_of(target_dir: Path) -> Version | None:
    return head(load_versions(target_dir))


def signature_problems(
    path: str, doc: dict[str, Any], target_dir: Path, signer: Signer
) -> list[Diagnostic]:
    """R4: why a signature is not valid, by name; empty when it is: the version is in the tree,
    its video and manifest are the ones repeated, the sentence is the fixed one, the signature
    verifies under the record's own key and the file is named for the version. Who signed, and
    whether the version is the head, are the caller's questions."""
    found: list[Diagnostic] = []
    details = {"path": path, "signer": doc.get("signer")}
    digest = str(doc.get("explanation"))
    version = next((v for v in load_versions(target_dir) if v.hash == digest), None)
    if version is None:
        found.append(
            Diagnostic(
                "explanation-absent",
                f"{path} signs explanation {digest[:12]}…, which is not under "
                f"{EXPLANATION_DIR}/ beside it",
                details,
            )
        )
    else:
        for kind in ("video", "manifest"):
            if doc.get(kind) != version.media.get(kind):
                found.append(
                    Diagnostic(
                        "explanation-media-differs",
                        f"{path} names {kind} {str(doc.get(kind))[:12]}…, and the version it "
                        f"signs names {str(version.media.get(kind))[:12]}…: a signature names "
                        "the video its signer watched (D-3 v3.54)",
                        {**details, "kind": kind, "version": version.media.get(kind)},
                    )
                )
    if doc.get("affirmation") != AFFIRMATION:
        found.append(
            Diagnostic(
                "affirmation-differs",
                f"{path}: the sentence is not the fixed one (F38-R4)",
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
                f"{path}: an explanation signature is explanation/signed/<hash>-<n>.yaml, named "
                "for the version it signs (F38-R4)",
                details,
            )
        )
    return found


def structure_problems(path: str, doc: dict[str, Any]) -> list[Diagnostic]:
    """R3's rules about the record alone, which JSON Schema cannot say of a list of objects:
    part ids and row ids are each unique, a row's id begins with its part's id and ``r``, a
    ``part`` names at least one statement and a ``steward-words`` part names none. Empty when
    the record keeps them; the tree's rules (the root, the hashes, the chain) are the gate's."""
    found: list[str] = []
    part_ids: set[str] = set()
    row_ids: set[str] = set()
    for part in doc.get("parts") or []:
        pid = str(part.get("id"))
        if pid in part_ids:
            found.append(f"part id {pid} repeats")
        part_ids.add(pid)
        named = part.get("statements") or []
        if part.get("kind") == "part" and not named:
            found.append(f"part {pid} is about no statement; a part names what it explains")
        if part.get("kind") == "steward-words" and named:
            found.append(f"part {pid} is a steward's own words and names a statement")
        for row in part.get("rows") or []:
            rid = str(row.get("id"))
            if rid in row_ids:
                found.append(f"row id {rid} repeats")
            row_ids.add(rid)
            if not rid.startswith(f"{pid}r"):
                found.append(f"row {rid} sits in part {pid}, and a row's id begins with {pid}r")
    return [
        Diagnostic(
            "explanation-structure",
            f"{path}: {'; '.join(found)} (F38-R3)",
            {"path": path, "problems": found},
        )
    ] if found else []  # fmt: skip


def load_signatures(target_dir: Path) -> list[Signature]:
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
            schemas.validate(doc, str(doc["schema"]))
        except schemas.SchemaError as exc:
            log.warning("%s counts for nothing: %s", path, exc)
            continue
        out.append(
            Signature(
                str(doc["explanation"]),
                str(doc["signer"]),
                str(doc["date"]),
                str(doc.get(signed.VIA_FIELD, signed.VIA_SSH)),
                path,
                doc,
            )
        )
    return out


def valid_signatures(target_dir: Path, signer: Signer) -> dict[str, list[Signature]]:
    """The signatures that count, by the version they sign. Who may sign is the gate's check
    at merge; a reader takes what merged and re-verifies the signature itself."""
    out: dict[str, list[Signature]] = {}
    for sig in load_signatures(target_dir):
        problems = signature_problems(str(sig.path), sig.doc, target_dir, signer)
        if problems:
            log.warning("%s counts for nothing: %s", sig.path, problems[0].message)
            continue
        out.setdefault(sig.explanation, []).append(sig)
    return out


def next_signature_path(target_dir: Path, digest: str) -> Path:
    d = signed_dir(target_dir)
    taken = {
        int(m.group("n"))
        for p in (d.iterdir() if d.is_dir() else ())
        if (m := _SIGNATURE_RE.match(p.name)) is not None and m.group("hash") == digest
    }
    return d / f"{digest}-{max(taken, default=0) + 1}.yaml"


def signature_document(
    *,
    target_id: str,
    version: Version,
    signer_login: str,
    date: str,
    via: str = signed.VIA_APPROVAL_KEY,
) -> dict[str, Any]:
    """The unsigned ``explanation-signature/v1`` record; ``signed.sign`` (with the signer's
    key) or the service (with the approval key) completes it."""
    return {
        "schema": SIGNATURE_SCHEMA,
        "target": target_id,
        "explanation": version.hash,
        "video": version.media["video"],
        "manifest": version.media["manifest"],
        "affirmation": AFFIRMATION,
        "signer": signer_login,
        "date": date[:10],
        signed.VIA_FIELD: via,
    }


def sign(  # noqa: PLR0913 — one argument per fact the record carries
    target_dir: Path,
    digest: str,
    *,
    target_id: str,
    signer_login: str,
    date: str,
    key_path: Path,
    signer: Signer,
) -> Path:
    """Write one SSH signature on a version, or refuse by name with nothing written."""
    if not _HASH_RE.match(digest):
        msg = f"{digest!r} is not an explanation hash (64 lowercase hex characters)"
        raise ExplanationError(msg)
    version = next((v for v in load_versions(target_dir) if v.hash == digest), None)
    if version is None:
        msg = f"no explanation {digest[:12]}… is under {EXPLANATION_DIR}/; nothing to sign"
        raise ExplanationError(msg)
    doc = signature_document(
        target_id=target_id, version=version, signer_login=signer_login, date=date,
        via=signed.VIA_SSH,
    )  # fmt: skip
    doc = schemas.validate(signed.sign(doc, key_path, signer), SIGNATURE_SCHEMA)
    path = next_signature_path(target_dir, digest)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(doc, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return path
