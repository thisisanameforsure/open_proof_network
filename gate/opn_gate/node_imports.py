"""A node that names an import (D-38, D-4 v3.53; F35-R6): what the gate asks of it.

An imported development is the Lean its authors wrote, vendored under
``targets/<id>/imports/<name>/``, built and kernel-replayed once by the import build
(``opn_gate.import_build``), which leaves a signed ``attestation.json`` naming the tree, the
pin and every module's compiled hash, and publishes the oleans to the olean cache. A node whose
``META.yaml`` lists the import (``meta/v8`` ``imports``) may then prove its statement by naming
a theorem of it. This module is everything a node's own gate run knows about that:

* **step 2** (``developments``, ``listed``, ``roots_for``, ``statement_problem``,
  ``proof_problem``, ``artifact_problem``): which modules belong to which development, read
  from the records on the tree; a statement, witness, context, relation or definition never
  imports one (``statement-imports-import``); a proof, alternate or partial assembly imports
  only modules of the developments its node lists (``proof-import-undeclared``). Where the
  lines stand in the file is ``layout.split_uses``'s question, asked beside the use lines.
* **steps 3 and 4** (``hold``, ``stage``): each listed import must carry an attestation of the
  tree on the record at the node's pin (``import-unattested``); its oleans are fetched from the
  cache (``import-cache-missing`` when it holds no copy: a node's run never rebuilds an
  import), each held to the hash the attestation names (``import-olean-mismatch``), into a
  directory beside the work directory that no call is ever handed. From there they are copied
  by name into the build directory, which is what the compile is given and what the step-3
  sandbox copies in, and after the compile into the judging directory, never from the build
  directory the contributor's compile could write. The kernel replay is unchanged: with
  Mathlib pinned it covers the graph's own modules and takes the import's as attested, the
  standing Mathlib's compiled modules have.
* **step 8** (``split_constants``) **and the record** (``attested``): a constant of the proof
  term whose module the attestation names is a use of that import, and the node's attestation
  names each import attestation the run rested on.

Nothing here builds, elaborates or replays a module of an import.
"""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import shutil
import tarfile
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from opn_gate import cache, layout, schemas
from opn_gate.diagnostic import Diagnostic
from opn_gate.objectstore import ObjectStoreError
from opn_gate.toolchain import module_output_path

IMPORTS_DIR = "imports"
RECORD_FILE = "import.yaml"
RECORD_SCHEMA = "import/v1"
SOURCE_DIR = "src"
ATTESTATION_FILE = "attestation.json"
ATTESTATION_SCHEMA = "import-attestation/v1"
#: Beside the work directory, never inside it: ``<work>.imports/<name>/`` holds the oleans as
#: fetched and verified. No toolchain call is handed it writable.
SUFFIX = ".imports"
#: ``ctx.data`` key: the imports step 4 held, a ``list[Held]``.
KEY = "node_imports"

#: A development's files, by where the rule about them is checked (for the messages).
STATEMENT_FILES = "a statement, witness, context, relation or definition"


# --- what the tree says (step 2) ----------------------------------------------------------------


def developments(target_dir: Path) -> dict[str, tuple[str, ...]]:
    """Each imported development of the target with its module roots, by name, read from the
    records on the tree. A directory whose record does not read is left out here; a node that
    lists it is refused at step 4, where the record is required."""
    base = target_dir / IMPORTS_DIR
    if not base.is_dir():
        return {}
    found: dict[str, tuple[str, ...]] = {}
    for directory in sorted(p for p in base.iterdir() if p.is_dir()):
        try:
            record = schemas.load_yaml(directory / RECORD_FILE, RECORD_SCHEMA)
        except (OSError, schemas.SchemaError):
            continue
        found[directory.name] = tuple(str(root) for root in record["module_roots"])
    return found


def listed(node_dir: Path) -> tuple[str, ...]:
    """The imports the node's ``META.yaml`` lists; none when the file does not say or does not
    read (the layout's own checks say that)."""
    try:
        meta = schemas.load_yaml(node_dir / "META.yaml")
    except (OSError, schemas.SchemaError):
        return ()
    return names(meta)


def names(meta: Mapping[str, object]) -> tuple[str, ...]:
    raw = meta.get("imports")
    return tuple(str(n) for n in raw) if isinstance(raw, (list, tuple)) else ()


def roots_for(node_dir: Path) -> tuple[str, ...]:
    """The module roots a proof of this node may import: those of the developments it lists
    that are on the tree. ``()`` for every node of a target with no ``imports/``, without
    reading anything else."""
    found = developments(node_dir.parent.parent)
    if not found:
        return ()
    return tuple(root for name in listed(node_dir) for root in found.get(name, ()))


def owner(module: str, found: Mapping[str, Sequence[str]]) -> str | None:
    """The development ``module`` belongs to, by its module roots; ``None`` when none holds it."""
    for name, roots in found.items():
        if layout.under(module, roots):
            return name
    return None


def statement_problem(
    file: str, module: str, found: Mapping[str, Sequence[str]]
) -> Diagnostic | None:
    """D-38: the refusal of ``file`` (a statement, witness, context, relation or definition)
    importing ``module``, when that is a module of any import of the target."""
    name = owner(module, found)
    if name is None:
        return None
    return Diagnostic(
        "statement-imports-import",
        f"{file} imports {module}, a module of the imported development {name!r}; "
        f"{STATEMENT_FILES} stands on the library and the target's defs/ alone, and only a "
        "proof may name an import (D-38)",
        {"file": file, "module": module, "import": name},
    )


def proof_problem(
    file: str, module: str, found: Mapping[str, Sequence[str]], declared_by_node: Sequence[str]
) -> Diagnostic | None:
    """D-4 v3.53: the refusal of a proof, alternate or assembly importing ``module``, a module
    that is neither the library's nor the graph's own: one of a development the node does not
    list, or, for a node that lists any, one of no development at all. ``None`` when the module
    is of a listed development, and for a node that lists none importing a module of none (the
    layout's older refusal stands there)."""
    name = owner(module, found)
    if name is not None and name in declared_by_node:
        return None
    if name is None and not declared_by_node:
        return None
    what = (
        f"a module of the imported development {name!r}, which this node's META.yaml does not list"
        if name is not None
        else "a module of no imported development of this target"
    )
    return Diagnostic(
        "proof-import-undeclared",
        f"{file} imports {module}, {what}; a proof may import modules of the developments its "
        "node lists under `imports` and of no other (D-4 v3.53). The list is written at intake "
        "and is not a submission path",
        {
            "file": file,
            "module": module,
            "import": name,
            "listed": list(declared_by_node),
        },
    )


def artifact_problem(node_dir: Path, file: str, text: str) -> Diagnostic | None:
    """``proof_problem`` over every import line of an artifact that is not the node's
    ``Proof.lean`` on the tree (an alternate, a partial's assembly): the first one refused."""
    found = developments(node_dir.parent.parent)
    declared_by_node = listed(node_dir) if found else ()
    if not found and not declared_by_node:
        return None
    for module in layout.imports_of(text):
        if layout.module_origin(module)[0] != "other":
            continue
        problem = proof_problem(file, module, found, declared_by_node)
        if problem is not None:
            return problem
    return None


# --- holding a listed import to its attestation (steps 3 and 4) ---------------------------------


@dataclass(frozen=True)
class Held:
    """One import a run rests on: the attestation it was held to and where its verified oleans
    are (``directory``, laid out by module path)."""

    name: str
    tree_sha256: str
    attestation_sha256: str
    modules: dict[str, str]  # module -> the olean's attested sha256
    directory: Path


def area(workdir: Path) -> Path:
    return workdir.parent / f"{workdir.name}{SUFFIX}"


def _unattested(name: str, why: str, field: str, **details: Any) -> Diagnostic:
    return Diagnostic(
        "import-unattested",
        f"import {name!r}: {why}; a node's proof may rest on an import only while an "
        "attestation of the tree on the record, at the node's pin, is on the graph (D-4 v3.53). "
        "The import build writes it (opn-gate import-build)",
        {"import": name, "field": field, **details},
    )


def read_attestation(  # noqa: PLR0911 — one return per way an attestation fails to serve
    target_dir: Path, name: str, spec: Mapping[str, Any]
) -> tuple[dict[str, Any], str] | Diagnostic:
    """The import's attestation and the sha256 of its file, once it is shown to be of the tree
    on the record at ``spec``'s pin; else why it is not (``import-unattested``, naming the
    field).

    The signature is not verified here: no gate step verifies one on a record it reads from the
    tree. ``attestation.json`` is a path no submission may write (``paths.IMPORT_JOB_FILES``),
    so what the tree holds is what the import build's key step committed."""
    from opn_gate import imports  # noqa: PLC0415 — imports reads intake, which reads the modes

    directory = target_dir / IMPORTS_DIR / name
    try:
        record = schemas.load_yaml(directory / RECORD_FILE, RECORD_SCHEMA)
    except (OSError, schemas.SchemaError) as exc:
        why = f"its record {RECORD_FILE} is not on the tree ({exc})"
        return _unattested(name, why, RECORD_FILE)
    path = directory / ATTESTATION_FILE
    try:
        raw = path.read_bytes()
        doc = schemas.validate(json.loads(raw), ATTESTATION_SCHEMA)
    except (OSError, ValueError, schemas.SchemaError) as exc:
        return _unattested(name, f"it has no readable {ATTESTATION_FILE} ({exc})", ATTESTATION_FILE)
    if doc["target"] != target_dir.name or doc["import"] != name:
        return _unattested(
            name,
            f"its attestation is of {doc['target']}/{doc['import']}",
            "import",
        )
    src = directory / SOURCE_DIR
    tree = imports.tree_hash(src) if src.is_dir() and not src.is_symlink() else None
    if not doc["tree_sha256"] == record["tree_sha256"] == tree:
        return _unattested(
            name,
            "its attestation is of another tree than the one on the record",
            "tree_sha256",
            attested=doc["tree_sha256"],
            recorded=record["tree_sha256"],
            computed=tree,
        )
    for field in ("lean_toolchain", "mathlib_sha"):
        if doc[field] != spec[field]:
            return _unattested(
                name,
                f"its attestation is for another pin ({field} {doc[field]!r}, and the node's "
                f"gate-spec pins {spec[field]!r})",
                field,
                attested=doc[field],
                pinned=spec[field],
            )
    roots = [str(root) for root in record["module_roots"]]
    stray = [m["module"] for m in doc["modules"] if not layout.under(m["module"], roots)]
    if stray:
        return _unattested(
            name,
            f"its attestation names {stray[0]}, a module outside the record's module roots",
            "modules",
            modules=stray[:20],
        )
    return doc, hashlib.sha256(raw).hexdigest()


def _cache_missing(name: str, why: str, **details: Any) -> Diagnostic:
    return Diagnostic(
        "import-cache-missing",
        f"import {name!r}: {why}. A node's gate run never rebuilds an import; its compiled "
        "modules are published by the import build (opn-gate import-build --upload)",
        {"import": name, **details},
    )


def fetch(  # noqa: PLR0911 — one return per way the cache fails to serve
    name: str, attestation: Mapping[str, Any], url: object, dest: Path
) -> Diagnostic | None:
    """The import's attested oleans, from the cache into ``dest`` by module path, each held to
    the hash the attestation names. Only a regular member whose path is an attested module's is
    written; whatever else an archive carries is never on disk. ``dest`` is removed on any
    refusal, so nothing unverified stays."""
    from opn_gate import import_build  # noqa: PLC0415 — the build's cache layout, read only here

    prefix = import_build.cache_prefix(dict(attestation))
    wanted = {
        module_output_path(str(row["module"]), ".olean").as_posix(): str(row["module"])
        for row in attestation["modules"]
    }
    attested_hash = {str(row["module"]): str(row["olean_sha256"]) for row in attestation["modules"]}
    if not isinstance(url, str) or not url:
        return _cache_missing(name, "the graph's gate-spec names no olean cache", key=prefix)
    got: dict[str, str] = {}
    try:
        store = cache.open_store(url)
        manifest_raw = store.get(f"{prefix}/{import_build.CACHE_MANIFEST}")
        if manifest_raw is None:
            return _cache_missing(name, "the olean cache holds no copy of it", key=prefix)
        manifest = json.loads(manifest_raw)
        parts = [str(a["name"]) for a in manifest["archives"]]
        if any("/" in part or part.startswith(".") for part in parts):
            return _cache_missing(name, "its cache manifest names an archive elsewhere", key=prefix)
        if dest.exists():
            shutil.rmtree(dest)
        dest.mkdir(parents=True)
        for part in parts:
            data = store.get(f"{prefix}/{part}")
            if data is None:
                shutil.rmtree(dest, ignore_errors=True)
                return _cache_missing(
                    name, f"the olean cache lacks {part}, which its manifest names", key=prefix
                )
            with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
                for member in tar:
                    module = wanted.get(member.name)
                    fh = tar.extractfile(member) if module and member.isfile() else None
                    if module is None or fh is None:
                        continue
                    content = fh.read()
                    path = dest / member.name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(content)
                    got[module] = hashlib.sha256(content).hexdigest()
    except ObjectStoreError as exc:
        shutil.rmtree(dest, ignore_errors=True)
        return _cache_missing(name, f"the olean cache did not answer ({exc})", key=prefix)
    except (ValueError, KeyError, TypeError, tarfile.TarError, gzip.BadGzipFile, EOFError) as exc:
        shutil.rmtree(dest, ignore_errors=True)
        return _cache_missing(
            name, f"the olean cache's copy of it cannot be read ({exc})", key=prefix
        )
    for module in sorted(attested_hash):
        if got.get(module) != attested_hash[module]:
            shutil.rmtree(dest, ignore_errors=True)
            return Diagnostic(
                "import-olean-mismatch",
                f"import {name!r}: the cached compiled module of {module} "
                + (
                    "does not hash to what the import's attestation names"
                    if module in got
                    else "is missing from the cache"
                )
                + "; a cached olean is taken only at the attested hash (D-4 v3.53)",
                {
                    "import": name,
                    "module": module,
                    "attested": attested_hash[module],
                    "got": got.get(module),
                },
            )
    return None


def hold(
    target_dir: Path, meta: Mapping[str, object], spec: Mapping[str, Any], workdir: Path
) -> list[Held] | Diagnostic:
    """Steps 3 and 4 for the imports a node lists: each held to its attestation and fetched
    (``read_attestation``, ``fetch``), or the first refusal. ``[]``, with nothing read or
    written, for a node that lists none. Every attestation is checked before anything is
    fetched."""
    wanted = names(meta)
    if not wanted:
        return []
    base = area(workdir)
    if base.exists():
        shutil.rmtree(base)
    read: list[tuple[str, dict[str, Any], str]] = []
    for name in wanted:
        found = read_attestation(target_dir, name, spec)
        if isinstance(found, Diagnostic):
            return found
        read.append((name, *found))
    held: list[Held] = []
    for name, doc, digest in read:
        problem = fetch(name, doc, spec.get("olean_cache_url"), base / name)
        if problem is not None:
            shutil.rmtree(base, ignore_errors=True)
            return problem
        held.append(
            Held(
                name=name,
                tree_sha256=str(doc["tree_sha256"]),
                attestation_sha256=digest,
                modules={str(m["module"]): str(m["olean_sha256"]) for m in doc["modules"]},
                directory=base / name,
            )
        )
    return held


def stage(held: Iterable[Held], into: Path) -> None:
    """Copy every held olean, by module path, from its verified directory into ``into``: the
    node's build directory before the compile, the judging directory's modules after it."""
    for item in held:
        for module in item.modules:
            rel = module_output_path(module, ".olean")
            dest = into / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(item.directory / rel, dest, follow_symlinks=False)


def held_in(data: Mapping[str, Any]) -> list[Held]:
    found = data.get(KEY)
    return [h for h in found if isinstance(h, Held)] if isinstance(found, list) else []


# --- step 8 and the record ----------------------------------------------------------------------


def split_constants(
    constants: Sequence[dict[str, object]], held: Sequence[Held]
) -> tuple[dict[str, list[str]], list[dict[str, object]]]:
    """Step 8: the proof term's constants that live in a held import's attested modules, by
    import and in name order, and every other constant for the step's own classification. A
    constant of a module no attestation names is not an import's, wherever its name points."""
    used: dict[str, set[str]] = {item.name: set() for item in held}
    rest: list[dict[str, object]] = []
    for constant in constants:
        module = constant.get("module")
        home = next((h.name for h in held if module is not None and str(module) in h.modules), None)
        if home is None:
            rest.append(constant)
        else:
            used[home].add(str(constant.get("name")))
    return {name: sorted(found) for name, found in used.items()}, rest


def attested(data: Mapping[str, Any], *, measured: bool) -> list[dict[str, Any]] | None:
    """The attestation's ``imports`` (``attestation/v9``): each import attestation the run
    rested on, by name, tree and the hash of its file, with the import's constants the proof
    term uses as step 8 read them (``None`` when step 8 did not pass: not measured, never
    empty). ``None`` when step 4 held none, which leaves the field out of the record."""
    held = held_in(data)
    if not held:
        return None
    deps = data.get("deps")
    used = deps.get("imports") if measured and isinstance(deps, dict) else None
    return [
        {
            "name": item.name,
            "tree_sha256": item.tree_sha256,
            "attestation_sha256": item.attestation_sha256,
            "used": list(used.get(item.name, [])) if isinstance(used, dict) else None,
        }
        for item in sorted(held, key=lambda h: h.name)
    ]
