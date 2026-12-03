"""F35-T13 (R1; D-38 v3.53; Q25): stage an imported development from pinned commits.

    uv run python gate/tools/vendor_import.py --plan plan.yaml --out staged/ \
        [--checkout <source id>=<directory> ...] [--date YYYY-MM-DD]

``intake import-proof --import <dir>`` reads a directory that holds an ``import.yaml`` and the
vendored tree ``src/`` beside it, and until this tool that directory was made by hand. Given a
plan that names each source repository at a commit, this tool

1. takes each source as a checkout at exactly that commit (cloned here, or handed in with
   ``--checkout`` when it is already on disk: a test, a runner that fetched it in an earlier
   step), refusing a checkout at any other commit or with local changes;
2. applies the plan's patches with ``git apply``, each to the source it names, and records the
   sha256 of each patch file and where it came from;
3. follows the import lines from the plan's entry modules and copies **only that closure**, file
   for file, to ``<out>/<name>/src/``. ``import-build`` compiles every module under the record's
   module roots, so a module of the repository that the entry theorems do not rest on, and which
   nobody has built at the graph's pin, would refuse the whole import (F35-Q30);
4. copies each source's licence texts, where the plan names them, beside its modules;
5. writes ``import.yaml`` (``import/v1``) with the tree's hash, and holds the staged directory
   to the import mode's own checks (``opn_gate.imports.check_tree``), printing every refusal.

The files are read as bytes and never elaborated. Exit 0 when the staged import would pass its
mode's checks, 1 when it is staged and would be refused (the report says by which code: an
unlicensed source with no grant is ``import-unlicensed``), 2 on an input error.

The plan (YAML)::

    target: erdos-964
    name: eberhard-gpy
    title: ...
    curator: <login>
    entry_modules: [ErdosProblems.Erdos964]
    module_roots: [ErdosProblems, BoundedGaps]
    options: {maxSynthPendingDepth: 3}
    entry_theorems: [Erdos964.erdos_964]
    formal_authors: [{name: ..., kind: person}]
    informal_authors: [...]
    sources:
      - id: lean-proofs
        url: https://github.com/plby/lean-proofs
        commit: <40 hex>
        path: src/latest            # the directory of the repository the modules sit under
        roots: [ErdosProblems]      # the module roots this source supplies, and/or
        modules: []                 # modules it supplies by name, out of another source's root
                                    # (one repository under two grants is two sources, F35-Q3)
        licence: null               # or an SPDX id on intake's allowlist
        grant: null                 # or {grantor, date, licence, scope, kept}
        notice: ...                 # optional
        licence_files: []           # paths in the repository, copied under the first root
    patches:
      - source: boundedgaps         # the source the patch changes
        from: lean-proofs           # the source whose checkout holds the patch file
        file: src/latest/patches/x.patch
        description: ...
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # gate/ on the path for opn_gate

from opn_gate import config, imports, judging, schemas

RECORD_FILE = "import.yaml"
SOURCE_DIR = "src"
RECORD_SCHEMA = "import/v1"


class VendorError(Exception):
    """The plan or a source cannot be vendored as asked; the message says which and why."""


@dataclass(frozen=True)
class Staged:
    """What was staged: the directory, the record written, and what the import mode says."""

    directory: Path
    record: dict[str, Any]
    modules: dict[str, int]
    files: int
    size: int
    patches: list[dict[str, Any]]
    problems: list[dict[str, Any]]

    def as_dict(self) -> dict[str, Any]:
        return {
            "ok": not self.problems,
            "staged": str(self.directory),
            "target": self.record["target"],
            "name": self.record["name"],
            "tree_sha256": self.record["tree_sha256"],
            "files": self.files,
            "bytes": self.size,
            "modules": self.modules,
            "patches": self.patches,
            "problems": self.problems,
        }


def _git(directory: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """``git -C <directory>``, with the repository variables a hook exports dropped (F08-Q18)."""
    return subprocess.run(
        ["git", "-C", str(directory), *args],
        capture_output=True,
        text=True,
        check=False,
        env=config.child_environment(drop=config.GIT_REPO_VARIABLES),
    )


def _field(doc: dict[str, Any], key: str, where: str) -> Any:
    if key not in doc:
        msg = f"{where}: `{key}` is missing"
        raise VendorError(msg)
    return doc[key]


def load_plan(path: Path) -> dict[str, Any]:  # noqa: PLR0912, PLR0915 — a refusal per branch
    try:
        loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        msg = f"cannot read the plan {path}: {exc}"
        raise VendorError(msg) from exc
    if not isinstance(loaded, dict):
        msg = f"the plan {path} is not a YAML mapping"
        raise VendorError(msg)
    for key in ("target", "name", "entry_modules", "module_roots", "sources"):
        _field(loaded, key, "the plan")
    sources = loaded["sources"]
    if not isinstance(sources, list) or not sources:
        msg = "the plan names no source"
        raise VendorError(msg)
    seen: set[str] = set()
    claimed: dict[str, str] = {}
    named: dict[str, str] = {}
    for source in sources:
        if not isinstance(source, dict):
            msg = "the plan: each source is a mapping"
            raise VendorError(msg)
        sid = str(_field(source, "id", "a source"))
        if sid in seen:
            msg = f"the plan names the source {sid!r} twice"
            raise VendorError(msg)
        seen.add(sid)
        for key in ("url", "commit"):
            _field(source, key, f"source {sid!r}")
        source.setdefault("roots", [])
        source.setdefault("modules", [])
        if not source["roots"] and not source["modules"]:
            msg = f"source {sid!r} supplies nothing: it names no `roots` and no `modules`"
            raise VendorError(msg)
        for module in source["modules"]:
            if module in named:
                msg = f"the module {module} is supplied by both {named[module]!r} and {sid!r}"
                raise VendorError(msg)
            if not any(
                module == r or str(module).startswith(f"{r}.") for r in loaded["module_roots"]
            ):
                msg = f"source {sid!r} supplies {module}, which is under none of the module_roots"
                raise VendorError(msg)
            named[str(module)] = sid
        for root in source["roots"]:
            if root in claimed:
                msg = f"the module root {root} is supplied by both {claimed[root]!r} and {sid!r}"
                raise VendorError(msg)
            if root not in loaded["module_roots"]:
                msg = f"source {sid!r} supplies {root}, which is not one of the plan's module_roots"
                raise VendorError(msg)
            claimed[str(root)] = sid
    missing = [
        r
        for r in loaded["module_roots"]
        if r not in claimed and not any(m == r or m.startswith(f"{r}.") for m in named)
    ]
    if missing:
        msg = f"no source supplies the module root(s) {', '.join(missing)}"
        raise VendorError(msg)
    for patch in loaded.get("patches") or []:
        for key in ("source", "from", "file", "description"):
            _field(patch, key, "a patch")
        for key in ("source", "from"):
            if patch[key] not in seen:
                msg = f"a patch names the source {patch[key]!r}, which the plan does not list"
                raise VendorError(msg)
    return loaded


def sparse_patterns(plan: dict[str, Any], source: dict[str, Any]) -> list[str]:
    """What of a source's repository this tool reads: the files and directories of its module
    roots, its licence texts, and the patch files the plan takes from it. Everything else of
    the commit stays unfetched."""
    base = str(source.get("path") or "").strip("/")
    prefix = f"/{base}/" if base else "/"
    patterns: list[str] = []
    for root in source.get("roots") or []:
        patterns += [f"{prefix}{root}.lean", f"{prefix}{root}/**"]
    patterns += [f"{prefix}{module_file(str(m))}" for m in source.get("modules") or []]
    patterns += [f"/{str(rel).lstrip('/')}" for rel in source.get("licence_files") or []]
    patterns += [
        f"/{str(patch['file']).lstrip('/')}"
        for patch in plan.get("patches") or []
        if patch["from"] == source["id"]
    ]
    return patterns


def clone(url: str, commit: str, dest: Path, patterns: list[str]) -> Path:
    """A blobless, sparse clone of ``url`` checked out at ``commit``: only the blobs under
    ``patterns`` are fetched, so a large repository costs what the import takes from it."""
    env = config.child_environment(drop=config.GIT_REPO_VARIABLES)
    done = subprocess.run(
        ["git", "clone", "--quiet", "--filter=blob:none", "--no-checkout", url, str(dest)],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    if done.returncode != 0:
        msg = f"git clone {url} failed: {done.stderr.strip()[-500:]}"
        raise VendorError(msg)
    sparse = _git(dest, "sparse-checkout", "set", "--no-cone", *patterns)
    if sparse.returncode != 0:
        msg = f"git sparse-checkout in {dest} failed: {sparse.stderr.strip()[-500:]}"
        raise VendorError(msg)
    out = _git(dest, "checkout", "--quiet", "--detach", commit)
    if out.returncode != 0:
        msg = f"{url} has no commit {commit}: {out.stderr.strip()[-500:]}"
        raise VendorError(msg)
    return dest


def held_checkout(source: dict[str, Any], directory: Path) -> Path:
    """A checkout handed in: at the plan's commit, and with nothing changed in it. A source is
    vendored byte for byte as fetched (R1), so local edits are refused, never carried."""
    sid, commit = str(source["id"]), str(source["commit"])
    head = _git(directory, "rev-parse", "HEAD")
    if head.returncode != 0:
        msg = f"--checkout {sid}={directory}: not a git checkout"
        raise VendorError(msg)
    if head.stdout.strip() != commit:
        msg = (
            f"--checkout {sid}={directory} is at {head.stdout.strip()}, and the plan names {commit}"
        )
        raise VendorError(msg)
    dirty = _git(directory, "status", "--porcelain", "--untracked-files=no")
    if dirty.stdout.strip():
        msg = (
            f"--checkout {sid}={directory} has local changes; a source is vendored as fetched, "
            "and its patches are applied here from the plan"
        )
        raise VendorError(msg)
    return directory


def apply_patches(
    plan: dict[str, Any], checkouts: dict[str, Path], applied: list[tuple[Path, Path]]
) -> list[dict[str, Any]]:
    """Each patch applied to its source's checkout with ``git apply``, in the plan's order, and
    what the record says of it: the source, where the patch file came from, its sha256. Every
    patch that applied is appended to ``applied`` as (checkout, patch file), for ``unapply``."""
    by_id = {str(s["id"]): s for s in plan["sources"]}
    out: list[dict[str, Any]] = []
    for patch in plan.get("patches") or []:
        holder = by_id[str(patch["from"])]
        path = (checkouts[str(patch["from"])] / str(patch["file"])).resolve()
        if path.is_symlink() or not path.is_file():
            msg = f"the patch {patch['file']} is not a file of {patch['from']} at its commit"
            raise VendorError(msg)
        target = checkouts[str(patch["source"])]
        done = _git(target, "apply", "--whitespace=nowarn", str(path))
        if done.returncode != 0:
            msg = (
                f"the patch {patch['file']} does not apply to {patch['source']}: "
                f"{done.stderr.strip()[-500:]}"
            )
            raise VendorError(msg)
        applied.append((target, path))
        origin = f"{str(holder['url']).rstrip('/')}/blob/{holder['commit']}/{patch['file']}"
        out.append(
            {
                "source": str(patch["source"]),
                "origin": origin,
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "description": str(patch["description"]),
            }
        )
    return out


def unapply(applied: list[tuple[Path, Path]]) -> None:
    """Take the patches back out, newest first, so a checkout handed in is left as it was
    fetched whether the staging passed or not."""
    for target, path in reversed(applied):
        _git(target, "apply", "-R", "--whitespace=nowarn", str(path))


def module_file(module: str) -> PurePosixPath:
    return PurePosixPath(*module.split(".")).with_suffix(".lean")


def closure(plan: dict[str, Any], checkouts: dict[str, Path]) -> dict[str, tuple[str, Path]]:
    """Every module under the plan's roots that an entry module imports, directly or through
    another: module name to (the source that supplies it, its file). A module a source names
    is that source's; any other is the source's that supplies its root. An import under a root
    that no file answers is refused by name; an import outside the roots is a library's and is
    not followed."""
    home: dict[str, tuple[str, Path]] = {}
    named: dict[str, tuple[str, Path]] = {}
    for source in plan["sources"]:
        base = checkouts[str(source["id"])] / str(source.get("path") or "")
        for root in source.get("roots") or []:
            home[str(root)] = (str(source["id"]), base)
        for module in source.get("modules") or []:
            named[str(module)] = (str(source["id"]), base)
    roots = [str(r) for r in plan["module_roots"]]
    found: dict[str, tuple[str, Path]] = {}
    todo = [str(m) for m in plan["entry_modules"]]
    while todo:
        module = todo.pop()
        if module in found:
            continue
        root = next((r for r in roots if module == r or module.startswith(r + ".")), None)
        if root is None:
            if module in plan["entry_modules"]:
                msg = f"the entry module {module} is under none of the plan's module roots"
                raise VendorError(msg)
            continue
        owner = named.get(module) or home.get(root)
        if owner is None:
            msg = f"{module} is imported, and no source of the plan supplies it"
            raise VendorError(msg)
        sid, base = owner
        path = base / module_file(module)
        if path.is_symlink() or not path.is_file():
            msg = f"{module} is imported, and {sid} has no file {module_file(module)} at its commit"
            raise VendorError(msg)
        found[module] = (sid, path)
        text = path.read_text(encoding="utf-8", errors="replace")
        todo.extend(judging.header_imports(text))
    return dict(sorted(found.items()))


def covering(mine: set[str], everything: set[str]) -> list[str]:
    """The shortest ``dest`` list that covers exactly ``mine`` among ``everything`` (paths
    relative to ``src/``): a directory, written with its trailing slash, wherever every file
    beneath it is this source's, and single files elsewhere. Each file of the tree then falls
    under one source's ``dest`` and no other's (F35-R1)."""
    out: list[str] = []

    def walk(prefix: str) -> None:
        under = {f for f in everything if f.startswith(prefix)}
        if not under & mine:
            return
        if prefix and under <= mine:
            out.append(prefix)
            return
        heads = {f[len(prefix) :].split("/", 1)[0] for f in under}
        for head in sorted(heads):
            path = prefix + head
            if path in everything:
                if path in mine:
                    out.append(path)
            else:
                walk(path + "/")

    walk("")
    return sorted(out)


def stage(plan: dict[str, Any], checkouts: dict[str, Path], out: Path, *, date: str) -> Staged:
    """Apply the patches, copy the closure and the licence texts, write the record, and ask the
    import mode what it would say of the result."""
    name = str(plan["name"])
    directory = out / name
    if directory.exists():
        msg = f"{directory} is already there; remove what an earlier run staged"
        raise VendorError(msg)
    applied: list[tuple[Path, Path]] = []
    try:
        patches = apply_patches(plan, checkouts, applied)
        return _stage_patched(plan, checkouts, directory, patches, date=date)
    except VendorError:
        shutil.rmtree(directory, ignore_errors=True)
        raise
    finally:
        unapply(applied)


def _stage_patched(
    plan: dict[str, Any],
    checkouts: dict[str, Path],
    directory: Path,
    patches: list[dict[str, Any]],
    *,
    date: str,
) -> Staged:
    """``stage`` once the patches are in: the copy, the record, the mode's checks."""
    name = str(plan["name"])
    modules = closure(plan, checkouts)
    src = directory / SOURCE_DIR
    counts: dict[str, int] = {str(r): 0 for r in plan["module_roots"]}
    supplied: dict[str, set[str]] = {str(source["id"]): set() for source in plan["sources"]}
    first_root: dict[str, str] = {}
    for module, (sid, path) in modules.items():
        rel = module_file(module)
        dest = src / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, dest, follow_symlinks=False)
        root = next(r for r in counts if module == r or module.startswith(r + "."))
        counts[root] += 1
        supplied[sid].add(rel.as_posix())
        first_root.setdefault(sid, root)
    for source in plan["sources"]:
        sid = str(source["id"])
        if not supplied[sid]:
            msg = f"nothing of source {sid!r} is in the closure; leave it out of the plan"
            raise VendorError(msg)
        for rel_text in source.get("licence_files") or []:
            text = checkouts[sid] / str(rel_text)
            if text.is_symlink() or not text.is_file():
                msg = f"source {sid!r} has no licence file {rel_text} at its commit"
                raise VendorError(msg)
            placed = PurePosixPath(first_root[sid]) / PurePosixPath(str(rel_text)).name
            (src / placed).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(text, src / placed)
            supplied[sid].add(placed.as_posix())
    everything = set().union(*supplied.values())
    sources: list[dict[str, Any]] = []
    for source in plan["sources"]:
        sid = str(source["id"])
        entry: dict[str, Any] = {
            "id": sid,
            "url": str(source["url"]),
            "commit": str(source["commit"]),
            "path": str(source.get("path") or ""),
            "dest": covering(supplied[sid], everything),
            "licence": source.get("licence"),
            "grant": source.get("grant"),
        }
        if source.get("notice"):
            entry["notice"] = str(source["notice"])
        sources.append(entry)
    record: dict[str, Any] = {
        "schema": RECORD_SCHEMA,
        "target": str(plan["target"]),
        "name": name,
        "title": str(_field(plan, "title", "the plan")),
        "sources": sources,
        "patches": patches,
        "module_roots": [str(r) for r in plan["module_roots"]],
        "options": dict(plan.get("options") or {}),
        "entry_theorems": [str(t) for t in _field(plan, "entry_theorems", "the plan")],
        "formal_authors": list(_field(plan, "formal_authors", "the plan")),
        "informal_authors": [str(a) for a in _field(plan, "informal_authors", "the plan")],
        "tree_sha256": imports.tree_hash(src),
        "curator": str(_field(plan, "curator", "the plan")),
        "date": date,
    }
    try:
        schemas.validate(record, RECORD_SCHEMA)
    except schemas.SchemaError as exc:
        shutil.rmtree(directory, ignore_errors=True)
        msg = f"the record the plan gives is not {RECORD_SCHEMA}: {exc}"
        raise VendorError(msg) from exc
    (directory / RECORD_FILE).write_text(
        yaml.safe_dump(record, sort_keys=False, allow_unicode=True, width=100), encoding="utf-8"
    )
    rel_dir = f"targets/{record['target']}/imports/{name}"
    found = imports.check_tree(directory, rel_dir, record)
    files = imports.tree_files(src)
    return Staged(
        directory=directory,
        record=record,
        modules=counts,
        files=len(files),
        size=sum(f.size for f in files),
        patches=patches,
        problems=[{"code": d.code, "message": d.message} for d in found],
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--plan", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path, help="the staging directory")
    parser.add_argument(
        "--checkout",
        action="append",
        default=[],
        metavar="ID=DIR",
        help="a source already on disk, at the plan's commit and unchanged (repeatable)",
    )
    parser.add_argument(
        "--work",
        type=Path,
        help="where to clone, and keep the clones (default: a temp dir, removed)",
    )
    parser.add_argument("--date", help="the record's date (default: today, UTC)")
    args = parser.parse_args(argv)
    try:
        plan = load_plan(args.plan)
        given: dict[str, Path] = {}
        for item in args.checkout:
            sid, sep, where = str(item).partition("=")
            if not sep or not where:
                msg = f"--checkout takes <source id>=<directory>, not {item!r}"
                raise VendorError(msg)
            given[sid] = Path(where).resolve()
        scratch = None if args.work else Path(tempfile.mkdtemp(prefix="opn-vendor-"))
        work = (args.work or scratch or Path()).resolve()
        try:
            checkouts: dict[str, Path] = {}
            for source in plan["sources"]:
                sid = str(source["id"])
                if sid in given:
                    checkouts[sid] = held_checkout(source, given[sid])
                else:
                    work.mkdir(parents=True, exist_ok=True)
                    checkouts[sid] = clone(
                        str(source["url"]),
                        str(source["commit"]),
                        work / sid,
                        sparse_patterns(plan, source),
                    )
            date = args.date or datetime.now(tz=UTC).strftime("%Y-%m-%d")
            staged = stage(plan, checkouts, args.out.resolve(), date=date)
        finally:
            if scratch is not None:  # the clones are scratch; the staged tree is what is kept
                shutil.rmtree(scratch, ignore_errors=True)
    except VendorError as exc:
        sys.stderr.write(f"vendor-import: {exc}\n")
        return 2
    sys.stdout.write(json.dumps(staged.as_dict(), indent=2, ensure_ascii=False) + "\n")
    return 0 if not staged.problems else 1


if __name__ == "__main__":
    sys.exit(main())
