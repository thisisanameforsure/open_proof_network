"""An imported development: its vendored tree, its record, its licences (F35-R1 to R3; D-38
v3.53).

A theorem already proved elsewhere enters with the Lean its authors wrote, vendored verbatim at
``targets/<id>/imports/<name>/src/`` beside a record ``import.yaml`` (``import/v1``) of where
each file came from and under what licence. This module is what the pull-request gate knows
about such a directory, and all of it is reading bytes: the tree's hash, what kind of file each
one is, which source supplied it, and whether every source may be republished. Nothing here
builds or elaborates the development; that is the import build's (R4), in the sandboxed image.

The mode that calls this is ``opn_gate.modes`` (``import``), which decides who may open such a
pull request and that a merged import never changes.
"""

from __future__ import annotations

import hashlib
import os
import stat
import struct
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from opn_gate import intake
from opn_gate.diagnostic import Diagnostic

#: F35 §6: a vendored tree is at most 16 MiB and 2,000 files.
MAX_TREE_BYTES = 16 * 1024 * 1024
MAX_TREE_FILES = 2000
#: R2: what a file under ``src/`` may be — Lean source, or the licence and notice texts a source
#: ships, which its licence usually requires to travel with the code.
LEAN_SUFFIX = ".lean"
LICENCE_TEXT_NAMES: frozenset[str] = frozenset({"LICENSE", "LICENSE.txt", "NOTICE", "NOTICE.txt"})


@dataclass(frozen=True)
class TreeFile:
    """One entry under ``src/``: its path relative to ``src/`` (POSIX), its size, and whether
    it is a regular file (a link or a device is listed, and refused, never followed)."""

    rel: str
    size: int
    regular: bool


def tree_files(src: Path) -> list[TreeFile]:
    """Every non-directory entry under ``src``, sorted by relative POSIX path. Links are not
    followed: a linked file or directory is one entry that is not regular."""
    out: list[TreeFile] = []
    for directory, dirnames, filenames in os.walk(src, followlinks=False):
        here = Path(directory)
        for name in [*filenames, *(d for d in dirnames if (here / d).is_symlink())]:
            path = here / name
            info = path.lstat()
            regular = stat.S_ISREG(info.st_mode)
            out.append(TreeFile(path.relative_to(src).as_posix(), info.st_size, regular))
    return sorted(out, key=lambda f: f.rel)


def tree_hash(src: Path) -> str:
    """The sha256 of a vendored tree: the ``tree_sha256`` of ``import/v1`` and of the import
    attestation that names the tree (F35-R1, R4).

    The recipe, exactly: one SHA-256 over, for each regular file under ``src`` in sorted order
    of its path relative to ``src`` (POSIX separators, e.g. ``ErdosProblems/Erdos753.lean``;
    sorted as strings, which is also the order of their UTF-8 bytes):

    1. the path's UTF-8 bytes,
    2. one NUL byte,
    3. the file's length in bytes as 8 bytes, big-endian,
    4. the file's bytes.

    Directories contribute nothing beyond their files' paths; file modes and times are not
    read; a link is not a file of the tree (the mode refuses one, ``import-file-kind``). The
    length before the bytes is what keeps a byte from moving across a file boundary unseen.
    The import build computes the same value by the same recipe.
    """
    digest = hashlib.sha256()
    for entry in tree_files(src):
        if not entry.regular:
            continue
        data = (src / entry.rel).read_bytes()
        digest.update(entry.rel.encode("utf-8"))
        digest.update(b"\0")
        digest.update(struct.pack(">Q", len(data)))
        digest.update(data)
    return digest.hexdigest()


def is_allowed_kind(rel: str) -> bool:
    """R2: Lean source, or a licence or notice text by its exact name."""
    path = PurePosixPath(rel)
    return path.suffix == LEAN_SUFFIX or path.name in LICENCE_TEXT_NAMES


def suppliers(doc: dict[str, Any], rel: str) -> list[str]:
    """The ids of the sources whose ``dest`` covers ``rel`` (a path relative to ``src/``): an
    entry ending in ``/`` covers everything beneath that directory, any other entry one file."""
    out: set[str] = set()
    for source in doc["sources"]:
        for dest in source["dest"]:
            covered = rel.startswith(dest) if dest.endswith("/") else rel == dest
            if covered:
                out.add(str(source["id"]))
    return sorted(out)


def licence_problems(doc: dict[str, Any], record_path: str) -> list[Diagnostic]:
    """R3: every source states a licence on intake's allowlist (``intake.check_licence``, which
    also holds its denylist of repositories) or carries a recorded grant under one; neither is
    a refusal. Silence is not permission (F11-Q24)."""
    found: list[Diagnostic] = []
    for index, source in enumerate(doc["sources"]):
        licence, grant = source.get("licence"), source.get("grant")
        details = {"path": record_path, "source": source["id"], "field": f"sources[{index}]"}
        if licence is not None:
            try:
                intake.check_licence(str(licence), str(source["url"]))
            except intake.IntakeError as exc:
                found.append(Diagnostic("import-unlicensed", f"{record_path}: {exc}", details))
        elif not (isinstance(grant, dict) and grant.get("licence") in intake.LICENCE_ALLOWLIST):
            found.append(
                Diagnostic(
                    "import-unlicensed",
                    f"{record_path}: source {source['id']!r} ({source['url']}) states no "
                    "licence and the record carries no grant for it; vendoring copies its files "
                    "into a published repository, and silence is not permission (F35-R3)",
                    details,
                )
            )
    return found


def check_tree(import_dir: Path, rel_dir: str, doc: dict[str, Any]) -> list[Diagnostic]:
    """R2, R3 over one import directory whose record ``doc`` already satisfies ``import/v1``:
    the budget, each file's kind, each file's one source, each source's licence, and last the
    tree's hash against the record's. ``rel_dir`` is the directory's path in the graph, for the
    messages. The hash is compared only when the tree is otherwise in order, so a refusal names
    the file at fault and not merely that the tree differs."""
    src_rel = f"{rel_dir}/src"
    record_path = f"{rel_dir}/import.yaml"
    src = import_dir / "src"
    files = tree_files(src) if src.is_dir() and not src.is_symlink() else []
    if not files:
        return [
            Diagnostic(
                "import-path",
                f"{src_rel}/ holds no file; an import is its record and the vendored tree "
                "beside it (F35-R1)",
                {"path": src_rel},
            )
        ]
    total = sum(f.size for f in files)
    if len(files) > MAX_TREE_FILES or total > MAX_TREE_BYTES:
        return [
            Diagnostic(
                "import-too-large",
                f"{src_rel}/ holds {len(files)} files and {total} bytes; a vendored tree is at "
                f"most {MAX_TREE_FILES} files and {MAX_TREE_BYTES} bytes (F35 §6)",
                {"path": src_rel, "files": len(files), "bytes": total},
            )
        ]
    found: list[Diagnostic] = []
    for entry in files:
        path = f"{src_rel}/{entry.rel}"
        if not entry.regular:
            found.append(
                Diagnostic(
                    "import-file-kind",
                    f"{path} is a link or a special file; a vendored tree holds regular files "
                    "only (F35-R2)",
                    {"path": path},
                )
            )
            continue
        if not is_allowed_kind(entry.rel):
            found.append(
                Diagnostic(
                    "import-file-kind",
                    f"{path} is neither Lean source (.lean) nor a licence text "
                    f"({', '.join(sorted(LICENCE_TEXT_NAMES))}) (F35-R2)",
                    {"path": path},
                )
            )
        supplied = suppliers(doc, entry.rel)
        if len(supplied) != 1:
            said = (
                "more than one source's (" + ", ".join(supplied) + ")"
                if supplied
                else "no source's"
            )
            found.append(
                Diagnostic(
                    "import-path",
                    f"{path} falls under {said} `dest`; every file of src/ is supplied by "
                    "exactly one source of the record (F35-R1)",
                    {"path": path, "sources": supplied, "field": "sources"},
                )
            )
    found.extend(licence_problems(doc, record_path))
    if found:
        return found
    computed, recorded = tree_hash(src), str(doc["tree_sha256"])
    if computed != recorded:
        return [
            Diagnostic(
                "import-tree-mismatch",
                f"{record_path} records tree_sha256 {recorded}, and {src_rel}/ hashes to "
                f"{computed} (opn_gate.imports.tree_hash); the record names the bytes it "
                "vendors (F35-R2)",
                {
                    "path": record_path,
                    "recorded": recorded,
                    "computed": computed,
                    "field": "tree_sha256",
                },
            )
        ]
    return []
