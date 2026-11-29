"""A paper's source text held beside its target (F35-R11, R14; D-37 v3.53).

``targets/<id>/sources/<sha256>/`` holds a document's LaTeX, as fetched from arXiv at a named
version or as its author supplied it, with a ``source.yaml`` (``source/v1``) saying where it came
from and under what licence or recorded permission. A grouping's anchors name labels and lines
of the record's ``main`` file (``opn_gate.groupings``). The directory is named for ``sha256``,
the hash of the archive or the single file as received; it is added whole by a listed curator
(the ``source`` mode, ``opn_gate.modes``) and never changed.

What the gate can check of a merged directory is what the tree holds: the record, the name, the
licence or permission, the kinds and sizes of the files. The hash of a *single supplied file* is
recomputed, since the file is what was received. The hash of an *archive* (every arXiv e-print,
and a supplied source of several files) is of bytes the unpacked tree cannot give back, so it is
recorded and not re-derived; ``opn-gate source fetch-arxiv`` (``opn_gate.source_fetch``) is the
command that reproduces it, from the same URL at the same version.

The network never runs TeX. An archive is untrusted data: read member by member in memory, no
path outside the directory, no links or devices, size limits before and after decompression,
and only text kinds kept.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any

import yaml

from opn_gate import intake, paths, schemas
from opn_gate.diagnostic import Diagnostic

log = logging.getLogger(__name__)

SCHEMA = "source/v1"
SOURCES_DIR = paths.SOURCES_DIR
RECORD_FILE = paths.SOURCE_RECORD_FILE
ORIGIN_ARXIV = "arxiv"
ORIGIN_SUPPLIED = "author-supplied"
#: The kinds of file a source directory holds: text a reader can open, nothing that runs.
TEXT_SUFFIXES: tuple[str, ...] = (".tex", ".bbl", ".bib", ".sty", ".cls", ".txt")
MAIN_SUFFIX = ".tex"
#: The whole directory, record aside. F35 §6 names no cap for a source; this one is T7's.
MAX_BYTES = 2 * 1024 * 1024
MAX_FILES = 200
#: Intake's rule for statements (F11-Q24), applied to prose: one allowlist, not two.
LICENCE_ALLOWLIST: frozenset[str] = intake.LICENCE_ALLOWLIST
ARXIV_HOST = "https://arxiv.org"
_HASH_RE = re.compile(r"^[0-9a-f]{64}$")


def source_dir(target_dir: Path, sha256: str) -> Path:
    return target_dir / SOURCES_DIR / sha256


def holdable(doc: dict[str, Any]) -> bool:
    """R11: a document's text is held, and may be quoted, only under a listed licence or with a
    recorded permission from the rights holder."""
    return doc.get("licence") in LICENCE_ALLOWLIST or doc.get("permission") is not None


def load(target_dir: Path, sha256: str) -> dict[str, Any] | None:
    """The record of the source held at ``sources/<sha256>/``, or ``None`` when there is none or
    it does not validate — logged, never raised: one bad record decides nothing (C7)."""
    if not _HASH_RE.match(sha256):
        return None
    path = source_dir(target_dir, sha256) / RECORD_FILE
    if not path.is_file():
        return None
    try:
        doc = schemas.load_yaml(path, SCHEMA)
    except schemas.SchemaError as exc:
        log.warning("%s is not a source record and is read as absent: %s", path, exc)
        return None
    return dict(doc)


def main_text(target_dir: Path, sha256: str, doc: dict[str, Any]) -> str | None:
    """The text of the source's ``main`` file, or ``None`` when it cannot be read. Old TeX is
    not always UTF-8; a byte that is not is replaced, so a line count never depends on it."""
    path = source_dir(target_dir, sha256) / str(doc["main"])
    try:
        return path.read_bytes().decode("utf-8", errors="replace")
    except OSError:
        return None


# --- the gate's check of an added directory (R11) -------------------------------------------------


def refuse(code: str, path: str, why: str, **details: Any) -> Diagnostic:
    return Diagnostic(code, f"{path}: {why} (F35-R11)", {"path": path, **details})


def _files(directory: Path) -> list[Path]:
    return sorted(p for p in directory.rglob("*") if p.is_file() or p.is_symlink())


def check_record(  # noqa: PLR0911, PLR0912 — one return per rule that stops the rest
    graph_root: Path, path: str, target_id: str, *, author: str | None
) -> list[Diagnostic]:
    """Everything asked of an added source directory, read through its record at ``path``.

    The record validates and sits under the target and the hash it names; an arXiv source names
    its version and listing, a supplied one no version; the curator it names opened the pull
    request; it is held under a listed licence or a recorded permission; its files are text
    kinds within the size limit; ``main`` is a TeX file among them; and a single supplied file
    hashes to the directory's name. An archive's hash is not recomputed (see the module's
    docstring)."""
    record = graph_root / path
    directory = record.parent
    try:
        doc = yaml.safe_load(record.read_bytes().decode("utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        return [refuse("source-invalid", path, f"not a readable record: {type(exc).__name__}")]
    if not isinstance(doc, dict) or doc.get("schema") != SCHEMA:
        return [refuse("source-invalid", path, f"a source record declares {SCHEMA}")]
    violations = schemas.violations(doc, SCHEMA)
    if violations:
        return [
            refuse("source-invalid", path, f"{v.path}: {v.message}", field=v.path)
            for v in violations[:5]
        ]
    if doc["target"] != target_id:
        why = f"the record is of target {doc['target']} and sits under {target_id}"
        return [refuse("source-invalid", path, why)]
    if doc["sha256"] != directory.name:
        return [
            refuse(
                "source-hash",
                path,
                f"the directory is named {directory.name[:12]}… and the record's sha256 is "
                f"{str(doc['sha256'])[:12]}…; a source directory is named for the hash of the "
                "archive or file as received",
                expected=doc["sha256"],
                got=directory.name,
            )
        ]
    found: list[Diagnostic] = []
    arxiv = doc["origin"] == ORIGIN_ARXIV
    if arxiv and (doc["version"] is None or not str(doc["url"]).startswith(f"{ARXIV_HOST}/abs/")):
        why = f"an arXiv source names the version fetched and its listing under {ARXIV_HOST}/abs/"
        found.append(refuse("source-invalid", path, why))
    if not arxiv and doc["version"] is not None:
        found.append(refuse("source-invalid", path, "an author-supplied source has no version"))
    if author is not None and doc["curator"] != author:
        why = f"the record names curator {doc['curator']} and {author} opened the pull request"
        found.append(refuse("source-invalid", path, why))
    if not holdable(doc):
        found.append(
            refuse(
                "source-unlicensed",
                path,
                "the text is held only under a listed licence ("
                + ", ".join(sorted(LICENCE_ALLOWLIST))
                + ") or with the rights holder's recorded permission; otherwise cite the document "
                "by URL in the grouping (source: null) and anchor by section and page",
                licence=doc["licence"],
            )
        )
    files = [p for p in _files(directory) if p != record]
    wrong = [
        p.relative_to(directory).as_posix()
        for p in files
        if p.is_symlink() or p.suffix not in TEXT_SUFFIXES
    ]
    if wrong:
        why = (
            f"{', '.join(wrong[:5])}: a source directory holds text files only "
            f"({', '.join(TEXT_SUFFIXES)}), and no links"
        )
        found.append(refuse("source-file-kind", path, why, files=wrong))
        return found
    total = sum(p.stat().st_size for p in files)
    if total > MAX_BYTES or len(files) > MAX_FILES:
        why = (
            f"{len(files)} files, {total} bytes; a source is capped at {MAX_FILES} files and "
            f"{MAX_BYTES} bytes"
        )
        found.append(refuse("source-too-large", path, why, bytes=total, files=len(files)))
        return found
    main = directory / str(doc["main"])
    if main not in files or main.suffix != MAIN_SUFFIX:
        why = f"main is {doc['main']}, which is not a {MAIN_SUFFIX} file of the directory"
        found.append(refuse("source-invalid", path, why))
        return found
    if not arxiv and files == [main]:
        digest = schemas.content_hash(main.read_bytes())
        if digest != doc["sha256"]:
            why = (
                f"{doc['main']} hashes to {digest[:12]}… and the record says "
                f"{str(doc['sha256'])[:12]}…; a single supplied file is held byte for byte"
            )
            found.append(refuse("source-hash", path, why, expected=doc["sha256"], got=digest))
    return found
