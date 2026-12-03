"""The import build (D-38 v3.53; F35-R4, R5): one imported development, built and judged once.

An import is the Lean its authors wrote, vendored under ``targets/<id>/imports/<name>/src/``
beside its record ``import.yaml``. It is contributor Lean (D-4): nothing here reads it as
anything but bytes outside the step-3 sandbox. ``run`` does, in order:

1. **the tree**: recompute the hash of ``src/`` and hold it to the record
   (``import-tree-mismatch``); a link under ``src/`` is refused unread (``import-file-kind``);
2. **the build**: every module under the record's module roots, compiled at the target's pinned
   toolchain and Mathlib with the options the record names and no other, in one sandbox call
   that can write only the build directory (``Toolchain.build_tree``);
3. **the judging directory** (F02-T10): each module's olean copied by name, regular files only,
   to ``<work>.judge/modules``, which no call that ran the development's code was ever handed.
   Everything below reads that directory and writes nothing to it (the replay writes its
   checkers' answers to a directory of its own, F35-T17);
4. **the kernel replay**: ``leanchecker`` once per module, one process each (F02-T7), as many
   at a time as the build's jobs;
5. **the declaration index** (R5): ``opn-declarations``, which reads the oleans as data;
6. **the entry theorems**: each one's axioms, walked by ``opn-axioms`` with initializers off
   (F02-T11). ``sorryAx`` anywhere in an entry theorem's closure is ``import-sorry``; any other
   axiom outside the gate-spec's allowlist is ``import-axiom-foreign``;
7. **the record**: ``attestation.json`` (``import-attestation/v1``), unsigned here and signed by
   the gate key in the one key step (``opn-gate sign``, C8), and ``declarations.json``;
8. **the cache**: the oleans packed under the tree hash and the pin, for a node that names the
   import to fetch and hold to the attested hashes (F35-R6, T5).

The job is not bound by a target's ``step3_caps`` (R4): its caps are the caller's.
"""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import logging
import re
import shutil
import subprocess
import tarfile
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from opn_gate import judging, layout, sandbox, schemas
from opn_gate.bounce import TIMESTAMP_FORMAT
from opn_gate.diagnostic import Diagnostic
from opn_gate.objectstore import ObjectStore
from opn_gate.toolchain import (
    AxiomResult,
    MetaprogramResult,
    ResolvedToolchain,
    TreeBuild,
    TreeReplay,
    is_native_decide_axiom,
    module_output_path,
)

log = logging.getLogger("opn_gate")

RECORD_SCHEMA = "import/v1"
SCHEMA = "import-attestation/v1"
DECLARATIONS_SCHEMA = "declarations/v1"
RECORD_FILE = "import.yaml"
SOURCE_DIR = "src"
ATTESTATION_FILE = "attestation.json"
DECLARATIONS_FILE = "declarations.json"

SORRY_AXIOM = "sorryAx"
_SIGKILL = 137  # a process killed inside the build call; the call itself went on
#: §6: the job's own caps when the caller names none — five hours of the hosted runner's six,
#: 14 of its 16 GiB, its four cores.
DEFAULT_WALLCLOCK_S = 5 * 60 * 60
DEFAULT_MEMORY_MIB = 14 * 1024
DEFAULT_CPU = 4.0
#: declarations/v1 caps a statement at 20000 characters.
STATEMENT_MAX = 20000
TRUNCATED = " …[truncated]"

#: Top-level module names an import may not take: the libraries the judging calls trust as built
#: (a vendored ``Mathlib.Foo`` would stand in front of the image's on ``LEAN_PATH``), the graph's
#: own prefixes and the gate's package.
RESERVED_ROOTS: frozenset[str] = frozenset(
    {
        *layout.LIBRARY_PREFIXES,
        layout.NODES_PREFIX,
        layout.DEFS_PREFIX,
        "Lake",
        "LeanChecker",
        "Qq",
        "ProofWidgets",
        "Plausible",
        "LeanSearchClient",
        "ImportGraph",
        "Cli",
        "OpnGate",
    }
)
_MODULE_PART_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_']*$")

# --- the cache (F10's store; a node that names the import fetches from here, T5) -----------------

CACHE_MANIFEST = "manifest.json"
CACHE_VERSION = 1
#: Each archive part is closed once it holds this much olean, so no object nears the store's
#: 512 MiB read cap (``objectstore.MAX_OBJECT_BYTES``): Erdős 964 is 1.2 GiB of oleans (§6).
PART_BYTES = 192 * 1024 * 1024

Clock = Callable[[], datetime]


class ImportBuildError(Exception):
    """The import is refused; ``diagnostic`` names the rule (D-34)."""

    def __init__(self, diagnostic: Diagnostic) -> None:
        super().__init__(diagnostic.message)
        self.diagnostic = diagnostic


class ImportSeam(Protocol):
    """What the build needs of the ``Toolchain`` seam (``LocalToolchain`` and the sandbox have
    all of it; a test's fake supplies the same five calls)."""

    def resolve(
        self, toolchain: str, *, install: bool = False, mathlib_sha: str | None = None
    ) -> ResolvedToolchain: ...

    def build_tree(  # noqa: PLR0913
        self,
        tc: ResolvedToolchain,
        root: Path,
        levels: Sequence[Sequence[str]],
        out_dir: Path,
        *,
        plan: Path,
        logs: Path,
        options: dict[str, Any],
        jobs: int,
        timeout_s: float | None = None,
    ) -> TreeBuild: ...

    def replay_each(  # noqa: PLR0913
        self,
        tc: ResolvedToolchain,
        modules: Sequence[str],
        search_path: Sequence[Path],
        plan: Path,
        *,
        fresh: bool,
        jobs: int = 1,
        scratch: Path | None = None,
        timeout_s: float | None = None,
    ) -> TreeReplay: ...

    def declarations(
        self,
        tc: ResolvedToolchain,
        modules: Sequence[str],
        directory: Path,
        *,
        timeout_s: float | None = None,
    ) -> MetaprogramResult: ...

    def axioms(  # noqa: PLR0913
        self,
        tc: ResolvedToolchain,
        module: str,
        decl: str,
        search_path: Sequence[Path],
        scratch: Path,
        *,
        timeout_s: float | None = None,
    ) -> AxiomResult: ...


# --- the record and the tree --------------------------------------------------------------------
# merged with opn_gate.imports at integration: the record's loading and the tree hash are T3's
# (``imports.py``); these are the minimum the build needs, to the same recipe.


def import_dir(graph_root: Path, target_id: str, name: str) -> Path:
    return graph_root / "targets" / target_id / "imports" / name


def load_record(directory: Path) -> dict[str, Any]:
    """``import.yaml`` held to ``import/v1``; ``SchemaError`` says which field."""
    return schemas.load_yaml(directory / RECORD_FILE, RECORD_SCHEMA)


def tree_files(src: Path) -> list[tuple[str, Path]]:
    """Every regular file under ``src`` as ``(relative POSIX path, path)``, in path order. A link
    is refused and never followed or read: the gate's import mode refuses one as a file that is
    not Lean source (``import-file-kind``), and the hash covers regular files only."""
    if src.is_symlink() or not src.is_dir():
        raise ImportBuildError(
            Diagnostic("import-file-kind", f"{src} is not a directory of vendored files")
        )
    out: list[tuple[str, Path]] = []
    for path in sorted(src.rglob("*")):
        rel = path.relative_to(src).as_posix()
        if path.is_symlink():
            raise ImportBuildError(
                Diagnostic(
                    "import-file-kind",
                    f"{SOURCE_DIR}/{rel} is a link; an import holds regular files only",
                    {"path": f"{SOURCE_DIR}/{rel}"},
                )
            )
        if path.is_file():
            out.append((rel, path))
    return sorted(out)


def tree_hash(src: Path) -> str:
    """sha256 over, for each regular file under ``src`` in sorted relative POSIX path order: the
    path's UTF-8 bytes, a NUL byte, the file's length as eight big-endian bytes, the file."""
    digest = hashlib.sha256()
    for rel, path in tree_files(src):
        data = path.read_bytes()
        digest.update(rel.encode("utf-8"))
        digest.update(b"\x00")
        digest.update(len(data).to_bytes(8, "big"))
        digest.update(data)
    return digest.hexdigest()


def modules_of(src: Path, roots: Sequence[str]) -> dict[str, Path]:
    """The Lean modules the record's roots name: ``<Root>.lean`` and every ``.lean`` under
    ``<Root>/``, by module name, each with its path relative to ``src``. A file outside the roots
    (a lakefile, a script) is vendored and hashed but not built."""
    for root in roots:
        if root.split(".")[0] in RESERVED_ROOTS:
            raise ImportBuildError(
                Diagnostic(
                    "import-module-reserved",
                    f"module root {root} is a name the gate keeps for a library or for the "
                    "graph's own modules; an import may not stand in front of one",
                    {"root": root},
                )
            )
    found: dict[str, Path] = {}
    for rel, _path in tree_files(src):
        if not rel.endswith(".lean"):
            continue
        parts = rel[: -len(".lean")].split("/")
        module = ".".join(parts)
        if not any(module == r or module.startswith(r + ".") for r in roots):
            continue
        if not all(_MODULE_PART_RE.match(part) for part in parts):
            raise ImportBuildError(
                Diagnostic(
                    "import-build-failed",
                    f"{SOURCE_DIR}/{rel} does not name a Lean module",
                    {"path": f"{SOURCE_DIR}/{rel}"},
                )
            )
        found[module] = Path(rel)
    if not found:
        raise ImportBuildError(
            Diagnostic(
                "import-build-failed",
                f"no Lean module under the module roots {', '.join(roots)}",
                {"module_roots": list(roots)},
            )
        )
    return dict(sorted(found.items()))


def module_imports(src: Path, modules: dict[str, Path]) -> dict[str, set[str]]:
    """For each module, the modules of the import its header imports."""
    imports: dict[str, set[str]] = {}
    for module, rel in modules.items():
        text = (src / rel).read_text(encoding="utf-8", errors="replace")
        imports[module] = {m for m in judging.header_imports(text) if m in modules and m != module}
    return imports


def replay_targets(order: Sequence[str], imports: dict[str, set[str]], *, fresh: bool) -> list[str]:
    """The modules ``leanchecker`` is run on, one process each. With Mathlib pinned, every
    module: each has its own declarations replayed against its imports' oleans (F02-T7).
    Without it the replay is ``--fresh``, which re-checks a module and everything it imports
    from an empty environment, so the modules no other module of the import imports cover every
    module, and replaying the rest again would check nothing new."""
    if not fresh:
        return list(order)
    imported = {m for needs in imports.values() for m in needs}
    return [m for m in order if m not in imported]


def build_levels(src: Path, modules: dict[str, Path]) -> list[list[str]]:
    """The modules in build order, as levels: a module is in the first level after every module
    of the import its header imports. A cycle, which no build can satisfy, is refused."""
    imports = module_imports(src, modules)
    depth: dict[str, int] = {}
    left = dict(imports)
    while left:
        ready = sorted(m for m, needs in left.items() if all(n in depth for n in needs))
        if not ready:
            cycle = sorted(left)[:5]
            raise ImportBuildError(
                Diagnostic(
                    "import-build-failed",
                    f"the import's modules import each other in a cycle: {', '.join(cycle)}",
                    {"modules": cycle},
                )
            )
        for module in ready:
            depth[module] = 1 + max((depth[n] for n in left[module]), default=-1)
            del left[module]
    levels: list[list[str]] = [[] for _ in range(max(depth.values()) + 1)]
    for module in sorted(depth):
        levels[depth[module]].append(module)
    return levels


# --- the run ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Outcome:
    """What a passing build wrote and measured."""

    attestation: dict[str, Any]
    declarations: dict[str, Any]
    manifest: bytes
    archives: dict[str, bytes]
    peak_memory_source: str
    unprinted: int = 0

    @property
    def cache_prefix(self) -> str:
        return cache_prefix(self.attestation)


@dataclass
class _Budget:
    """One wall-clock budget shared by every call of the run."""

    wallclock_s: float
    started: float = field(default_factory=time.monotonic)

    def left(self) -> float:
        remaining = self.wallclock_s - (time.monotonic() - self.started)
        if remaining <= 0:
            raise subprocess.TimeoutExpired(["import-build"], self.wallclock_s)
        return remaining

    def elapsed(self) -> int:
        return int(time.monotonic() - self.started)


def _refuse(diagnostic: Diagnostic) -> ImportBuildError:
    return ImportBuildError(diagnostic)


def _confined(
    seam: ImportSeam, *, read_only: Sequence[Path] = (), read_write: Sequence[Path] = ()
) -> ImportSeam:
    """The seam with exactly these directories mounted, when it mounts any (the sandbox's
    ``scoped``, as ``judging.confined`` asks it); any other seam as it is."""
    scoped = getattr(seam, "scoped", None)
    if not callable(scoped):
        return seam
    result: ImportSeam = scoped(read_only=read_only, read_write=read_write)
    return result


def image_digest(image: str | None) -> str | None:
    """The ``sha256:…`` of the image the build ran in, when it ran in one named by digest."""
    if image is None or not sandbox.is_digest_ref(image):
        return None
    return image.rsplit("@", 1)[1]


def run(  # noqa: PLR0913, PLR0915 — one argument per fact, one statement per act
    graph_root: Path,
    target_id: str,
    name: str,
    seam: ImportSeam,
    workdir: Path,
    *,
    spec: dict[str, Any],
    graph_commit: str,
    runner: str,
    caps: sandbox.Caps,
    image: str | None = None,
    install: bool = False,
    clock: Clock = lambda: datetime.now(tz=UTC),
) -> Outcome:
    """Build, judge and record one import; ``ImportBuildError`` names the first rule it breaks.
    Nothing is written to the graph here (``write`` does that, after a pass)."""
    budget = _Budget(float(caps.wallclock_s))
    directory = import_dir(graph_root, target_id, name)
    record = load_record(directory)
    if record["target"] != target_id or record["name"] != name:
        raise _refuse(
            Diagnostic(
                "import-tree-mismatch",
                f"{RECORD_FILE} names {record['target']}/{record['name']}, not {target_id}/{name}",
            )
        )
    src = directory / SOURCE_DIR
    tree = tree_hash(src)
    if tree != record["tree_sha256"]:
        raise _refuse(
            Diagnostic(
                "import-tree-mismatch",
                f"{SOURCE_DIR}/ hashes to {tree}, and {RECORD_FILE} says {record['tree_sha256']}",
                {"computed": tree, "recorded": record["tree_sha256"]},
            )
        )
    modules = modules_of(src, [str(r) for r in record["module_roots"]])
    levels = build_levels(src, modules)
    order = [m for level in levels for m in level]

    # The build's own copy of the tree: the only thing of the graph a build call is handed.
    for sub in ("src", "build", "plan", "logs", "replay"):
        if (workdir / sub).exists():
            shutil.rmtree(workdir / sub)
    shutil.copytree(src, workdir / "src", symlinks=False)
    build_dir, plan = workdir / "build", workdir / "plan"
    build_dir.mkdir(parents=True)
    raw_sha = spec["mathlib_sha"]
    mathlib_sha = str(raw_sha) if raw_sha is not None else None
    tc = seam.resolve(str(spec["lean_toolchain"]), install=install, mathlib_sha=mathlib_sha)
    builder = _confined(
        seam, read_only=[workdir / "src", plan], read_write=[build_dir, workdir / "logs"]
    )
    try:
        built = builder.build_tree(
            tc,
            workdir / "src",
            levels,
            build_dir,
            plan=plan,
            logs=workdir / "logs",
            options=dict(record["options"]),
            jobs=max(1, int(caps.cpu)),
            timeout_s=budget.left(),
        )
        _require_built(built)
        log.info(
            "import-build: %d modules compiled at %d s (peak %s MiB, %s)",
            len(order),
            budget.elapsed(),
            built.peak_memory_bytes // (1024 * 1024) if built.peak_memory_bytes else "?",
            built.peak_memory_source,
        )
        judge = judging.fresh(workdir)
        hashes = _collect(judge, build_dir, order)
        fresh = mathlib_sha is None
        targets = replay_targets(order, module_imports(src, modules), fresh=fresh)
        # F35-T17: the replay keeps each checker's answer in a directory of its own, the one
        # thing this call may write: empty now, never handed to the build, read by nothing but
        # the plan that prints it. The index and the axioms below still write nothing.
        answers = workdir / "replay"
        if answers.exists():
            shutil.rmtree(answers)
        answers.mkdir(parents=True)
        replayer = _confined(
            seam, read_only=[judge.modules, judge.axioms, plan], read_write=[answers]
        )
        replayed = replayer.replay_each(
            tc,
            targets,
            [judge.modules],
            plan,
            fresh=fresh,
            jobs=max(1, int(caps.cpu)),
            scratch=answers,
            timeout_s=budget.left(),
        )
        log.info(
            "import-build: %d of %d modules answered the replay at %d s (peak %s MiB)",
            len(replayed.replayed),
            len(targets),
            budget.elapsed(),
            replayed.peak_memory_bytes // (1024 * 1024) if replayed.peak_memory_bytes else "?",
        )
        _require_replayed(replayed, targets, memory_mib=caps.memory_mib)
        reader = _confined(seam, read_only=[judge.modules, judge.axioms, plan])
        index = reader.declarations(tc, order, judge.modules, timeout_s=budget.left())
        rows = _declaration_rows(index, set(order))
        log.info("import-build: %d declarations indexed at %d s", len(rows), budget.elapsed())
        entries = _entry_axioms(
            reader, tc, record=record, rows=rows, judge=judge, spec=spec, budget=budget
        )
        log.info("import-build: %d entry theorems judged at %d s", len(entries), budget.elapsed())
    except sandbox.MemoryExceeded as exc:
        raise _refuse(
            Diagnostic(
                "memory-exceeded",
                f"the import build was killed at its {exc.memory_mib} MiB memory cap",
                {"memory_mib": exc.memory_mib, "cmd": str(exc.cmd)},
            )
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise _refuse(
            Diagnostic(
                "timeout",
                f"the import build exceeded its {caps.wallclock_s}s wall-clock cap",
                {"cmd": str(exc.cmd)},
            )
        ) from exc

    peaks = [p for p in (built.peak_memory_bytes, replayed.peak_memory_bytes) if p is not None]
    attestation = schemas.validate(
        {
            "schema": SCHEMA,
            "target": target_id,
            "import": name,
            "tree_sha256": tree,
            "lean_toolchain": str(spec["lean_toolchain"]),
            "mathlib_sha": mathlib_sha,
            "image_digest": image_digest(image),
            "network_commit": str(spec["network_commit"]),
            "graph_commit": graph_commit,
            "modules": [{"module": m, "olean_sha256": hashes[m]} for m in sorted(hashes)],
            "entry_theorems": entries,
            "wall_s": budget.elapsed(),
            "peak_memory_mib": (max(peaks) + 1024 * 1024 - 1) // (1024 * 1024) if peaks else 0,
            "runner": runner,
            # Unsigned here, as every attestation the gate builds is: the gate key signs it in
            # the one key step (``opn-gate sign``; C8), which keeps this seal time.
            "signature": {
                "kind": "none",
                "key_id": None,
                "value": None,
                "timestamp": clock().astimezone(UTC).strftime(TIMESTAMP_FORMAT),
            },
        },
        SCHEMA,
    )
    declarations = schemas.validate(
        {
            "schema": DECLARATIONS_SCHEMA,
            "target": target_id,
            "import": name,
            "tree_sha256": tree,
            "declarations": rows,
        },
        DECLARATIONS_SCHEMA,
    )
    manifest, archives = pack(attestation, tc, judge.modules)
    unprinted = index.doc.get("unprinted")
    return Outcome(
        attestation,
        declarations,
        manifest,
        archives,
        built.peak_memory_source if peaks else "unmeasured",
        int(unprinted) if isinstance(unprinted, int) else 0,
    )


def _require_built(built: TreeBuild) -> None:
    if built.ok:
        return
    failed = built.failed
    if failed:
        first = failed[0]
        errors = [m for m in first.messages if m.severity == "error"] or list(first.messages)
        raise _refuse(
            Diagnostic(
                "import-build-failed",
                f"{first.module} does not build (lean exited {first.exit_code}"
                + (", a kill: most often the memory cap)" if first.exit_code == _SIGKILL else ")"),
                {
                    "module": first.module,
                    "exit_code": first.exit_code,
                    "messages": [m.as_dict() for m in errors[:20]],
                    "stderr": first.stderr,
                    "failed": [m.module for m in failed],
                },
            )
        )
    unbuilt = [m.module for m in built.modules if m.state != "built"]
    raise _refuse(
        Diagnostic(
            "import-build-failed",
            "the build ended before every module was compiled",
            {"unbuilt": unbuilt[:20]},
        )
    )


def _collect(judge: judging.Judge, build_dir: Path, order: Sequence[str]) -> dict[str, str]:
    """Each module's olean copied by name into the judging directory, and its sha256 as copied.
    Only a regular file is taken; anything else the build left is not."""
    hashes: dict[str, str] = {}
    for module in order:
        rel = module_output_path(module, ".olean")
        source = build_dir / rel
        if source.is_symlink() or not source.is_file():
            raise _refuse(
                Diagnostic(
                    "import-build-failed",
                    f"the build left no compiled module for {module}",
                    {"module": module},
                )
            )
        dest = judge.modules / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, dest, follow_symlinks=False)
        hashes[module] = hashlib.sha256(dest.read_bytes()).hexdigest()
    return hashes


def _require_replayed(replayed: TreeReplay, order: Sequence[str], *, memory_mib: int) -> None:
    for index, (module, ok, output) in enumerate(replayed.replayed):
        if ok:
            continue
        code = replayed.exit_codes[index] if index < len(replayed.exit_codes) else None
        if code == _SIGKILL:
            # F35-T16: a kill is the call's cap or the host's, never the kernel's verdict; the
            # first Mathlib run reported one as "the kernel replay rejected" the module.
            raise _refuse(
                Diagnostic(
                    "import-replay-failed",
                    f"leanchecker was killed while replaying {module} (exit {code}, a kill: "
                    f"most often the call's {memory_mib} MiB memory cap); the kernel said "
                    "nothing of the module",
                    {
                        "module": module,
                        "exit_code": code,
                        "memory_mib": memory_mib,
                        "output": output[-4000:],
                    },
                )
            )
        raise _refuse(
            Diagnostic(
                "import-replay-failed",
                f"the kernel replay rejected {module}",
                {"module": module, "exit_code": code, "output": output[-4000:]},
            )
        )
    done = [m for m, _ok, _out in replayed.replayed]
    if not replayed.ok or done != list(order):
        missing = [m for m in order if m not in done]
        raise _refuse(
            Diagnostic(
                "import-replay-failed",
                "the kernel replay did not answer for every module",
                {"unreplayed": missing[:20]},
            )
        )


def _declaration_rows(index: MetaprogramResult, modules: set[str]) -> list[dict[str, Any]]:
    """The index as declarations/v1 rows, in (module, first line, name) order. A row the program
    could not have written (another module, a missing field) refuses the whole index."""
    raw = index.doc.get("declarations")
    if not index.ok or not isinstance(raw, list):
        raise _refuse(
            Diagnostic(
                "import-declarations-failed",
                "the declaration index could not be read from the compiled modules: "
                + str(index.error or index.output[:500]),
                {"output": index.output},
            )
        )
    rows: list[dict[str, Any]] = []
    for item in raw:
        try:
            statement = str(item["statement"])
            if len(statement) > STATEMENT_MAX:
                statement = statement[: STATEMENT_MAX - len(TRUNCATED)] + TRUNCATED
            row = {
                "name": str(item["name"]),
                "module": str(item["module"]),
                "kind": str(item["kind"]),
                "lines": [int(item["lines"][0]), int(item["lines"][1])],
                "statement": statement,
                "uses": sorted({str(u) for u in item["uses"]}),
            }
        except (KeyError, TypeError, ValueError, IndexError) as exc:
            raise _refuse(
                Diagnostic(
                    "import-declarations-failed",
                    f"the declaration index holds a row that is not a declaration: {exc}",
                )
            ) from exc
        if row["module"] not in modules:
            raise _refuse(
                Diagnostic(
                    "import-declarations-failed",
                    f"the declaration index names {row['module']}, which is not of the import",
                )
            )
        rows.append(row)
    return sorted(rows, key=lambda r: (r["module"], r["lines"][0], r["name"]))


def _entry_axioms(  # noqa: PLR0913 — one argument per fact the check needs
    reader: ImportSeam,
    tc: ResolvedToolchain,
    *,
    record: dict[str, Any],
    rows: list[dict[str, Any]],
    judge: judging.Judge,
    spec: dict[str, Any],
    budget: _Budget,
) -> list[dict[str, Any]]:
    """Each entry theorem's axioms, in the record's order, or the refusal that names the theorem
    and the axiom."""
    declared = {row["name"]: row for row in rows}
    allowed = {str(a) for a in spec["axiom_allowlist"]}
    out: list[dict[str, Any]] = []
    for entry in (str(e) for e in record["entry_theorems"]):
        row = declared.get(entry)
        if row is None:
            raise _refuse(
                Diagnostic(
                    "import-entry-missing",
                    f"no module of the import declares the entry theorem {entry}",
                    {"entry_theorem": entry},
                )
            )
        result = reader.axioms(
            tc, row["module"], entry, [judge.modules], judge.axioms, timeout_s=budget.left()
        )
        if not result.ok:
            raise _refuse(
                Diagnostic(
                    "axioms-unreadable",
                    f"could not determine the axioms of {entry}",
                    {"entry_theorem": entry, "output": result.output},
                )
            )
        axioms = sorted(result.axioms)
        if SORRY_AXIOM in axioms:
            raise _refuse(
                Diagnostic(
                    "import-sorry",
                    f"the entry theorem {entry} rests on sorry ({SORRY_AXIOM}): a sorry or an "
                    "admit is somewhere in what it uses",
                    {"entry_theorem": entry, "axiom": SORRY_AXIOM},
                )
            )
        outside = [a for a in axioms if a not in allowed]
        if outside:
            native = [a for a in outside if is_native_decide_axiom(a)]
            raise _refuse(
                Diagnostic(
                    "import-axiom-foreign",
                    f"the entry theorem {entry} depends on {outside[0]}, an axiom outside the "
                    "gate-spec's allowlist"
                    + (" (native_decide trusts the compiler, not the kernel)" if native else ""),
                    {
                        "entry_theorem": entry,
                        "axiom": outside[0],
                        "axioms": outside,
                        "allowlist": sorted(allowed),
                    },
                )
            )
        out.append({"name": entry, "axioms": axioms})
    return out


def write(graph_root: Path, outcome: Outcome) -> list[Path]:
    """The two files a passing build leaves in the checkout, beside the record."""
    doc = outcome.attestation
    directory = import_dir(graph_root, str(doc["target"]), str(doc["import"]))
    attestation = directory / ATTESTATION_FILE
    declarations = directory / DECLARATIONS_FILE
    attestation.write_bytes(schemas.canonical_json(doc))
    declarations.write_bytes(schemas.canonical_json(outcome.declarations))
    return [attestation, declarations]


# --- the cache ----------------------------------------------------------------------------------


def pin_key(lean_toolchain: str, mathlib_sha: str | None) -> str:
    """A short name for the pin the oleans were built at: oleans of one tree differ by pin, and
    an import rebuilt after a re-pin (F35-R13) sits beside the old one."""
    return hashlib.sha256(f"{lean_toolchain}\n{mathlib_sha or ''}\n".encode()).hexdigest()[:16]


def cache_prefix(attestation: dict[str, Any]) -> str:
    """Where an import's oleans live in the olean cache: under the target, the import's name,
    the tree hash, then the pin."""
    pin = pin_key(str(attestation["lean_toolchain"]), attestation["mathlib_sha"])
    return (
        f"{attestation['target']}/imports/{attestation['import']}/"
        f"{attestation['tree_sha256']}/{pin}"
    )


def _tar_gz(files: dict[str, Path], names: Sequence[str]) -> bytes:
    """One archive part, deterministic in its inputs (``cache.pack``'s recipe): no clock, fixed
    tar metadata."""
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.PAX_FORMAT) as tar:
        for rel in names:
            path = files[rel]
            info = tarfile.TarInfo(rel)
            info.size = path.stat().st_size
            info.mtime = 0
            info.mode = 0o644
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            with path.open("rb") as fh:
                tar.addfile(info, fh)
    return gzip.compress(raw.getvalue(), compresslevel=6, mtime=0)


def pack(
    attestation: dict[str, Any], tc: ResolvedToolchain, judged: Path
) -> tuple[bytes, dict[str, bytes]]:
    """The manifest and the archive parts. What is packed is each module's judged ``.olean``,
    the file the attestation's hash is of, and nothing else the build left (an ``.ilean`` serves
    an editor, is attested by nothing, and came from the directory the development's own code
    could write). Parts are closed at ``PART_BYTES`` of content and named in order."""
    staging: dict[str, Path] = {}
    modules: dict[str, dict[str, Any]] = {}
    for row in attestation["modules"]:
        module = str(row["module"])
        name = module_output_path(module, ".olean").as_posix()
        staging[name] = judged / name
        modules[module] = {
            "olean_sha256": row["olean_sha256"],
            "files": {name: row["olean_sha256"]},
        }
    parts: list[list[str]] = [[]]
    size = 0
    for name in sorted(staging):
        length = staging[name].stat().st_size
        if parts[-1] and size + length > PART_BYTES:
            parts.append([])
            size = 0
        parts[-1].append(name)
        size += length
    archives: dict[str, bytes] = {}
    listed: list[dict[str, Any]] = []
    for number, names in enumerate(parts):
        data = _tar_gz(staging, names)
        part = f"oleans-{number:03d}.tar.gz"
        archives[part] = data
        listed.append(
            {"name": part, "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
        )
    manifest = {
        "version": CACHE_VERSION,
        "target": attestation["target"],
        "import": attestation["import"],
        "tree_sha256": attestation["tree_sha256"],
        "lean_toolchain": attestation["lean_toolchain"],
        "toolchain_hash": tc.toolchain_hash,
        "mathlib_sha": attestation["mathlib_sha"],
        "network_commit": attestation["network_commit"],
        "archives": listed,
        "modules": dict(sorted(modules.items())),
    }
    return schemas.canonical_json(manifest), archives


def save_packed(directory: Path, manifest: bytes, archives: dict[str, bytes]) -> None:
    """The packed cache on disk, for a later ``upload_packed`` (the workflow uploads in a step of
    its own, after the build's)."""
    directory.mkdir(parents=True, exist_ok=True)
    (directory / CACHE_MANIFEST).write_bytes(manifest)
    for part, data in archives.items():
        (directory / part).write_bytes(data)


def load_packed(directory: Path) -> tuple[dict[str, Any], bytes, dict[str, bytes]]:
    """A packed cache read back and held to its own manifest: every part present and hashing to
    what the manifest says. ``ValueError`` otherwise; nothing unverified is uploaded."""
    raw = (directory / CACHE_MANIFEST).read_bytes()
    manifest = json.loads(raw)
    if not isinstance(manifest, dict) or manifest.get("version") != CACHE_VERSION:
        msg = f"{directory / CACHE_MANIFEST} is not a version {CACHE_VERSION} import manifest"
        raise ValueError(msg)
    archives: dict[str, bytes] = {}
    for entry in manifest.get("archives") or []:
        part = str(entry["name"])
        if "/" in part or part.startswith("."):
            msg = f"the manifest names an archive outside the directory: {part!r}"
            raise ValueError(msg)
        data = (directory / part).read_bytes()
        if hashlib.sha256(data).hexdigest() != entry["sha256"]:
            msg = f"{part} does not hash to what the manifest says"
            raise ValueError(msg)
        archives[part] = data
    return manifest, raw, archives


def upload(
    store: ObjectStore, prefix: str, manifest: bytes, archives: dict[str, bytes]
) -> list[str]:
    """Archives first, the manifest last (``cache.upload``'s order): a reader that sees the
    manifest can fetch every part it names. Answers the keys written."""
    keys: list[str] = []
    for part in sorted(archives):
        key = f"{prefix}/{part}"
        store.put(key, archives[part], content_type="application/gzip")
        keys.append(key)
    key = f"{prefix}/{CACHE_MANIFEST}"
    store.put(key, manifest, content_type="application/json")
    keys.append(key)
    return keys
