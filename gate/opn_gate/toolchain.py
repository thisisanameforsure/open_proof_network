"""The ``Toolchain`` seam: the one module that talks to elan, lean and leanchecker.

Conventions §1 names this seam; §2 requires that its fake returns structured results and never
imitates Lean's stdout. Everything the gate learns from the toolchain therefore crosses this
boundary as one of the small records below.

Kernel replay uses ``leanchecker`` (``--fresh`` for one module, or a list of module prefixes):
lean4checker was merged into the Lean toolchain at
v4.28.0 and ships under that name (F00-Q10), so no separate checker is installed.

Run ``python -m opn_gate.toolchain --require`` to check that elan is reachable; it exits 1 with a
diagnostic naming the install script otherwise (F00-R16).
"""

from __future__ import annotations

import hashlib
import json
import re
import resource
import secrets
import shlex
import shutil
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from opn_gate import config

INSTALL_SCRIPT = "gate/scripts/install-toolchain.sh"

#: Axiom names that mean the proof leaned on the compiler instead of the kernel (D-4).
NATIVE_DECIDE_MARKERS: tuple[str, ...] = ("native_decide", "Lean.ofReduceBool")

_AXIOMS_RE = re.compile(r"^'(?P<decl>[^']+)' depends on axioms: \[(?P<axioms>[^\]]*)\]\s*$", re.M)
_NO_AXIOMS_RE = re.compile(r"^'(?P<decl>[^']+)' does not depend on any axioms\s*$", re.M)


class ToolchainMissingError(RuntimeError):
    """elan or the pinned toolchain is not available on this machine."""


class ToolchainError(RuntimeError):
    """The toolchain ran but its output could not be interpreted."""


@dataclass(frozen=True)
class ResolvedToolchain:
    """What step 1 pins: a toolchain name and the Lean commit it resolves to — and, for a graph
    that pins Mathlib (D-7; F11-R6), the library search path of that checkout's built oleans,
    which every ``lean`` and metaprogram invocation is handed after the build directory and
    before the toolchain's own lib. The path is where *this* host keeps the checkout and is
    never recorded; ``mathlib_sha`` is what the attestation carries (D-5)."""

    name: str
    version: str
    githash: str
    libdir: Path
    mathlib_sha: str | None = None
    library_path: tuple[Path, ...] = ()

    @property
    def toolchain_hash(self) -> str:
        """sha256 over name and commit — platform-independent, so identical on every runner."""
        return hashlib.sha256(f"{self.name}\n{self.githash}\n".encode()).hexdigest()

    def search_path(self, *before: Path) -> list[Path]:
        """``LEAN_PATH`` in the gate's order: the caller's build directories, then Mathlib's
        packages when pinned, then the toolchain's lib — the one place the order is decided."""
        return [*before, *self.library_path, self.libdir]


@dataclass(frozen=True)
class Message:
    """One diagnostic from ``lean --json``."""

    file: str
    line: int
    column: int
    severity: str
    text: str

    def as_dict(self) -> dict[str, object]:
        return {
            "file": self.file,
            "line": self.line,
            "column": self.column,
            "severity": self.severity,
            "text": self.text,
        }


@dataclass(frozen=True)
class ElabResult:
    ok: bool
    messages: tuple[Message, ...] = ()
    stderr: str = ""

    @property
    def errors(self) -> tuple[Message, ...]:
        return tuple(m for m in self.messages if m.severity == "error")


@dataclass(frozen=True)
class ReplayResult:
    ok: bool
    output: str = ""


@dataclass(frozen=True)
class AxiomResult:
    ok: bool
    axioms: frozenset[str] = field(default_factory=frozenset)
    output: str = ""


@dataclass(frozen=True)
class WitnessRequest:
    """Inputs of ``opn-witness-type`` (F01-R3).

    F02-T12: the program reads compiled modules only. ``statement`` and ``witness`` name the
    sources step 7 compiles; what reaches the program is the statement's module, imported from
    the judging directory's build of the node's own files, and ``witness_olean``, the witness as
    the gate compiled it apart, read as data. A contributor's source is never an argument."""

    statement: Path
    statement_module: str
    decl: str
    witness: Path | None = None
    witness_module: str | None = None
    #: F07-T44 (D-29 v3.22): the statement's binders the merged assembly proved, from the hole's
    #: ``META.yaml``; empty for every node without that record, whose expected type is today's.
    proved: tuple[int, ...] = ()
    #: F02-T12: the witness module's olean, in the judging directory's ``contributed/``.
    witness_olean: Path | None = None

    def args(self) -> list[str]:
        out = ["--module", self.statement_module, "--decl", self.decl]
        if self.witness_olean is not None:
            out += ["--witness-olean", str(self.witness_olean.resolve())]
        if self.proved:
            out += ["--proved", ",".join(str(i) for i in self.proved)]
        return out


@dataclass(frozen=True)
class UsedConstantsRequest:
    """Inputs of ``opn-used-constants`` (F01-R4).

    F02-T12: with ``file`` ``None`` the declaration is read from the compiled module ``module``
    (step 8: the artifact's ``Proof`` module, which step 4 replayed), and nothing of it runs.
    A ``file`` is elaborated, and is only ever a statement of record (products, statement QA)."""

    file: Path | None
    module: str
    decl: str

    def args(self) -> list[str]:
        out = ["--file", str(self.file.resolve())] if self.file is not None else []
        return [*out, "--module", self.module, "--decl", self.decl]


@dataclass(frozen=True)
class ArtifactRequest:
    """Inputs of ``opn-artifact-type`` (F07-R4, R5): the statement, and the artifact beside it."""

    statement: Path
    statement_module: str
    decl: str
    artifact: Path
    artifact_module: str
    artifact_decl: str
    kind: str  # proof | counterexample | vacuity | partial | reduction
    #: F07-T7: the manifest of the target's other statements, staged as probes; ``None`` asks no
    #: sibling question and every hole reports ``defeq_sibling: null``.
    siblings: Path | None = None
    #: F07-T34: the manifest of the node's ancestors, staged the same way; ``None`` asks no
    #: ancestor question and every hole reports ``defeq_ancestor: null``.
    ancestors: Path | None = None
    #: F02-T12, F08-T29b: the statement's olean from the judging directory. Given, the artifact
    #: (one with no holes) is judged from compiled modules alone: its own module, imported with
    #: nothing of it executed, and the statement's type read from this file.
    statement_olean: Path | None = None
    #: F02-T13: a partial's (or a reduction's) assembly, as the olean step 4 replayed, in the
    #: judging directory's ``modules/``; read as data and added through the kernel.
    artifact_olean: Path | None = None
    #: F02-T13: the directory the assembly's graph imports (``Nodes.*``: the deps' and uses'
    #: ``Proof`` modules and the generated ``Context``s) are read from by path, as data. Never
    #: on the program's ``LEAN_PATH``.
    modules: Path | None = None

    def args(self) -> list[str]:
        extra = ["--siblings", str(self.siblings.resolve())] if self.siblings is not None else []
        if self.ancestors is not None:
            extra += ["--ancestors", str(self.ancestors.resolve())]
        if self.statement_olean is not None:
            compiled = [
                "--statement-olean",
                str(self.statement_olean.resolve()),
                "--decl",
                self.decl,
                "--artifact-module",
                self.artifact_module,
                "--artifact-decl",
                self.artifact_decl,
                "--kind",
                self.kind,
            ]
            if self.artifact_olean is not None:
                compiled += ["--artifact-olean", str(self.artifact_olean.resolve())]
            if self.modules is not None:
                compiled += ["--modules", str(self.modules.resolve())]
            return compiled + extra
        return [
            "--statement",
            str(self.statement.resolve()),
            "--module",
            self.statement_module,
            "--decl",
            self.decl,
            "--artifact",
            str(self.artifact.resolve()),
            "--artifact-module",
            self.artifact_module,
            "--artifact-decl",
            self.artifact_decl,
            "--kind",
            self.kind,
            *extra,
        ]


@dataclass(frozen=True)
class RelationRequest:
    """Inputs of ``opn-relation-type`` (D-30; F08-R4): a variant, its target's root, the claim."""

    variant: Path
    variant_module: str
    variant_decl: str
    root: Path
    root_module: str
    root_decl: str
    label: str  # resolves | partial | related | refutes (v3.46)
    relation: Path | None = None
    relation_module: str | None = None
    relation_decl: str = "relation"
    #: F02-T12: the compiled form. The statements' oleans from the judging directory, the
    #: relation proof's olean from its ``contributed/``, and the imports the environment is built
    #: from. Given, no source is an argument and nothing of the relation proof runs.
    imports: tuple[str, ...] = ()
    variant_olean: Path | None = None
    root_olean: Path | None = None
    relation_olean: Path | None = None

    def args(self) -> list[str]:
        if self.variant_olean is not None and self.root_olean is not None:
            compiled = [
                "--imports",
                ",".join(self.imports),
                "--variant-olean",
                str(self.variant_olean.resolve()),
                "--variant-decl",
                self.variant_decl,
                "--root-olean",
                str(self.root_olean.resolve()),
                "--root-decl",
                self.root_decl,
                "--label",
                self.label,
            ]
            if self.relation_olean is not None:
                compiled += [
                    "--relation-olean",
                    str(self.relation_olean.resolve()),
                    "--relation-decl",
                    self.relation_decl,
                ]
            return compiled
        out = [
            "--variant",
            str(self.variant.resolve()),
            "--variant-module",
            self.variant_module,
            "--variant-decl",
            self.variant_decl,
            "--root",
            str(self.root.resolve()),
            "--root-module",
            self.root_module,
            "--root-decl",
            self.root_decl,
            "--label",
            self.label,
        ]
        if self.relation is not None and self.relation_module is not None:
            out += [
                "--relation",
                str(self.relation.resolve()),
                "--relation-module",
                self.relation_module,
                "--relation-decl",
                self.relation_decl,
            ]
        return out


@dataclass(frozen=True)
class MeaningRequest:
    """Inputs of ``opn-statement-meaning`` (F08-R17): the statement as compiled under its own
    header, and the artifact's compiled module, whose declaration must have the same type."""

    statement_olean: Path
    decl: str
    artifact_module: str
    artifact_decl: str

    def args(self) -> list[str]:
        return [
            "--statement-olean",
            str(self.statement_olean.resolve()),
            "--decl",
            self.decl,
            "--artifact-module",
            self.artifact_module,
            "--artifact-decl",
            self.artifact_decl,
        ]


@dataclass(frozen=True)
class HazardsRequest:
    """Inputs of ``opn-hazards`` (F02-R1, R3): the statement and exactly the checkers to run."""

    statement: Path
    module: str
    decl: str
    checkers: tuple[str, ...]

    def args(self) -> list[str]:
        return [
            "--statement",
            str(self.statement.resolve()),
            "--module",
            self.module,
            "--decl",
            self.decl,
            "--checkers",
            ",".join(self.checkers),
        ]


@dataclass(frozen=True)
class OutlineRequest:
    """Inputs of ``opn-outline`` (F19-R1 to R4): the artifact, elaborated as ``module``, and the
    declaration whose proof is outlined. ``automation`` is the configured list a closing block's
    tactics must all be on to read as automation (F19-Q5, C6); ``doc_modules`` the module
    prefixes whose constants carry a docstring and tags (the gate's library prefixes). The
    artifact is elaborated: the program runs only in the step-3 sandbox (D-4)."""

    file: Path
    module: str
    decl: str
    automation: tuple[str, ...]
    doc_modules: tuple[str, ...]

    def args(self) -> list[str]:
        return [
            "--file",
            str(self.file.resolve()),
            "--module",
            self.module,
            "--decl",
            self.decl,
            "--automation",
            ",".join(self.automation),
            "--doc-modules",
            ",".join(self.doc_modules),
        ]


@dataclass(frozen=True)
class MetaprogramResult:
    """What a gate metaprogram (F01-R1) returned: parsed JSON on success, raw output otherwise."""

    ok: bool
    doc: dict[str, Any] = field(default_factory=dict)
    exit_code: int = 0
    output: str = ""  # first 8 KiB of stdout+stderr when the contract was not honoured (R9)

    @property
    def error(self) -> str | None:
        err = self.doc.get("error")
        return str(err) if err is not None else None

    @property
    def messages(self) -> tuple[Message, ...]:
        raw = self.doc.get("messages") or []
        return tuple(
            Message(
                file="",
                line=int(m.get("line", 0)),
                column=int(m.get("column", 0)),
                severity=str(m.get("severity", "error")),
                text=str(m.get("text", "")),
            )
            for m in raw
            if isinstance(m, dict)
        )


METAPROGRAM_OUTPUT_CAP = 8192


#: F02-T11: the tag a metaprogram's verdict line carries, ``@opn-verdict <nonce> <json>``.
@dataclass(frozen=True)
class CloseRequest:
    """Inputs of ``opn-close`` (F28-T7, decisions v3.42): a node's merged assembly, elaborated as
    ``module``, the declaration it proves, ``children`` (a JSON file naming the route's hole nodes
    and their theorems), and where the joined, kernel-checked ``Proof`` module is written. The
    assembly is elaborated: the program runs only in the step-3 sandbox (D-4)."""

    file: Path
    module: str
    decl: str
    children: Path
    out_olean: Path

    def args(self) -> list[str]:
        return [
            "--file",
            str(self.file.resolve()),
            "--module",
            self.module,
            "--decl",
            self.decl,
            "--children",
            str(self.children.resolve()),
            "--out-olean",
            str(self.out_olean.resolve()),
        ]


VERDICT_TAG = "@opn-verdict"

# --- F35-T4: a whole tree built, and replayed module by module, in one call each ----------------

#: The tags the two plans print, each followed by the call's nonce (read from stdin first).
TREE_BUILD_TAG = "@opn-build"
TREE_REPLAY_TAG = "@opn-replay"
#: Where a container's own memory accounting is read (cgroup v2, then v1).
_CGROUP_PEAK = (
    "/sys/fs/cgroup/memory.peak",
    "/sys/fs/cgroup/memory/memory.max_usage_in_bytes",
)


@dataclass(frozen=True)
class TreeModule:
    """How one module of a tree build ended: ``built`` (exit 0), ``failed`` (with the exit code
    and what ``lean --json`` said) or ``unbuilt`` (the plan stopped before it)."""

    module: str
    state: str
    exit_code: int | None = None
    messages: tuple[Message, ...] = ()
    stderr: str = ""


@dataclass(frozen=True)
class TreeBuild:
    """What :meth:`LocalToolchain.build_tree` found. ``ok`` only when every module built.
    ``peak_memory_bytes`` and ``peak_memory_source`` say what was measured and how: the
    container's own accounting in the sandbox, the largest child process otherwise."""

    ok: bool
    modules: tuple[TreeModule, ...]
    peak_memory_bytes: int | None = None
    peak_memory_source: str = "unmeasured"

    @property
    def failed(self) -> tuple[TreeModule, ...]:
        return tuple(m for m in self.modules if m.state == "failed")


@dataclass(frozen=True)
class TreeReplay:
    """What :meth:`LocalToolchain.replay_each` found: each module replayed in a process of its
    own, in order, as ``(module, ok, output)``; the plan stops at the first that fails, and a
    module it never reached is not in ``replayed``."""

    ok: bool
    replayed: tuple[tuple[str, bool, str], ...]
    peak_memory_bytes: int | None = None
    peak_memory_source: str = "unmeasured"
    #: Each replayed module's checker exit status, in ``replayed``'s order (F35-T16): 137 is a
    #: kill, which says nothing about the module. Empty where a seam does not report them.
    exit_codes: tuple[int, ...] = ()


def lean_option_args(options: dict[str, Any]) -> list[str]:
    """``-Dname=value`` for each option, in name order, as ``lean`` reads them."""
    out: list[str] = []
    for name in sorted(options):
        value = options[name]
        text = ("true" if value else "false") if isinstance(value, bool) else str(value)
        out.append(f"-D{name}={text}")
    return out


def _peak_line(tag: str, cgroup: bool) -> str:
    """The plan's last line: the tag, the nonce, the plan's own verdict and the peak."""
    read = " || ".join(f"cat {path} 2>/dev/null" for path in _CGROUP_PEAK) if cgroup else "false"
    return f'peak="$({read} || echo -)"; echo "{tag} $NONCE done $fail $peak"'


def tree_build_plan(
    lean: Sequence[str],
    root: Path,
    levels: Sequence[Sequence[str]],
    out_dir: Path,
    logs: Path,
    *,
    options: dict[str, Any],
    jobs: int,
    cgroup: bool,
) -> tuple[str, list[str]]:
    """The sh plan that compiles ``levels`` (each a set of modules whose imports are in earlier
    ones) under ``root``, at most ``jobs`` at a time, and the modules in the order their logs are
    numbered. Every word that reaches the shell is quoted here; a module's log is
    ``<logs>/<index>.out`` (``lean --json``), ``.err`` and ``.code`` (its exit status)."""
    q = shlex.quote
    command = " ".join(q(part) for part in [*lean, "--json", *lean_option_args(options)])
    log = q(str(logs))
    order: list[str] = []
    lines = [
        "#!/bin/sh",
        "read -r NONCE",
        f"cd {q(str(root))} || exit 1",
        "fail=0",
        f"finish() {{ {_peak_line(TREE_BUILD_TAG, cgroup)}; }}",
        "one() { ( "
        + command
        + ' -o "$2" -i "$3" "$4" </dev/null '
        + f'>{log}/"$1".out 2>{log}/"$1".err; echo $? >{log}/"$1".code ) & }}',
    ]
    width = max(1, jobs)
    for level in levels:
        names = list(level)
        for start in range(0, len(names), width):
            indexes: list[int] = []
            for module in names[start : start + width]:
                index = len(order)
                order.append(module)
                indexes.append(index)
                olean = out_dir / module_output_path(module, ".olean")
                ilean = out_dir / module_output_path(module, ".ilean")
                source = module_output_path(module, ".lean")
                lines.append(f"one {index} {q(str(olean))} {q(str(ilean))} {q(source.as_posix())}")
            lines.append("wait")
            checks = " ".join(str(i) for i in indexes)
            lines.append(
                f'for i in {checks}; do [ "$(cat {log}/$i.code 2>/dev/null)" = 0 ] || fail=1; done'
            )
            lines.append('[ "$fail" = 0 ] || { finish; exit 0; }')
    lines.append("finish")
    return "\n".join(lines) + "\n", order


def tree_replay_plan(
    checker: Sequence[str],
    modules: Sequence[str],
    *,
    fresh: bool,
    cgroup: bool,
    jobs: int = 1,
    scratch: Path | None = None,
) -> str:
    """The sh plan that runs ``leanchecker`` once per module, each in a process of its own
    (F02-T7), at most ``jobs`` at a time, stopping after the first batch in which one fails.

    Each checker writes to a file of its own under a directory the plan makes, and the plan
    prints the answers in the modules' order once a batch is done: ``start <i>``, the checker's
    output, ``end <i> <exit status>``, so what a module's answer is never depends on which
    process finished first. The ``end`` line is always on a line of its own, whether or not the
    output before it ended one (F35-T15).

    Every checker runs its own tasks one at a time (``LEAN_NUM_THREADS=1``, F35-T16). Without
    ``--fresh`` ``leanchecker`` replays every module its argument is a *prefix* of, as tasks
    started together in the one process, so a module that has sub-modules brings its whole
    subtree with it; each task imports the libraries again, and only the first can map their
    oleans, the rest copy them. Erdős 964's main module, with 174 beneath it on Mathlib, was
    killed at 14 GiB that way. One task at a time holds one environment at a time; the
    sub-modules are replayed twice (once as themselves), which costs time and no memory.

    The answers are kept under ``scratch`` where the caller names one (F35-T17): a sandboxed
    call has no temp directory it may count on, so the caller mounts one writable. With none
    named (a host), ``mktemp -d``."""
    q = shlex.quote
    width = max(1, jobs)
    answers = f"T={q(str(scratch))}" if scratch is not None else 'T="$(mktemp -d)" || exit 1'
    lines = [
        "#!/bin/sh",
        "read -r NONCE",
        "LEAN_NUM_THREADS=1; export LEAN_NUM_THREADS",
        "fail=0",
        f"finish() {{ {_peak_line(TREE_REPLAY_TAG, cgroup)}; }}",
        answers,
        'one() { i="$1"; shift; ( "$@" </dev/null >"$T/$i.out" 2>&1; echo $? >"$T/$i.code" ) & }',
        "answer() {",
        f'  echo "{TREE_REPLAY_TAG} $NONCE start $1"',
        '  cat "$T/$1.out" 2>/dev/null; echo',
        '  code="$(cat "$T/$1.code" 2>/dev/null)"',
        f'  echo "{TREE_REPLAY_TAG} $NONCE end $1 ${{code:-1}}"',
        '  [ "$code" = 0 ]',
        "}",
    ]
    names = list(modules)
    for start in range(0, len(names), width):
        batch = range(start, min(start + width, len(names)))
        for index in batch:
            argv = [*checker, *replay_command([names[index]], fresh=fresh)]
            lines.append(f"one {index} " + " ".join(q(part) for part in argv))
        lines.append("wait")
        indexes = " ".join(str(i) for i in batch)
        lines.append(f"for i in {indexes}; do answer $i || {{ fail=1; break; }}; done")
        lines.append('[ "$fail" = 0 ] || { finish; exit 0; }')
    lines.append("finish")
    return "\n".join(lines) + "\n"


def _tagged(stdout: str, tag: str, nonce: str) -> list[list[str]]:
    """The fields of every line ``<tag> <nonce> …``, in order."""
    prefix = f"{tag} {nonce} "
    return [ln[len(prefix) :].split() for ln in stdout.splitlines() if ln.startswith(prefix)]


def _peak_of(fields: list[list[str]]) -> int | None:
    """The peak the plan's one ``done`` line reports, when it is a number."""
    done = [f for f in fields if f and f[0] == "done"]
    if len(done) != 1 or len(done[0]) != 3 or not done[0][2].isdigit():
        return None
    return int(done[0][2])


def children_peak_bytes() -> int:
    """The largest resident set of any child process this process has waited for. Linux counts
    it in KiB, macOS in bytes."""
    peak = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    return int(peak) if sys.platform == "darwin" else int(peak) * 1024


#: The executables the Lake package builds (F01-R1, F02-R1, F07-R4).
METAPROGRAMS: tuple[str, ...] = (
    "opn-witness-type",
    "opn-used-constants",
    "opn-hazards",
    "opn-artifact-type",
    "opn-relation-type",
    "opn-statement-meaning",
    "opn-axioms",
    "opn-outline",
    "opn-close",
    "opn-declarations",
)


def parse_metaprogram_output(
    exit_code: int, stdout: str, stderr: str, nonce: str | None = None
) -> MetaprogramResult:
    """R1/R9: the verdict must be one JSON object; anything else is a failure.

    Without ``nonce`` (a program run by hand, or one that predates F02-T11) the verdict is the
    last stdout line. With it, the verdict is the one line ``@opn-verdict <nonce> <json>``, and
    there must be exactly one: an untagged line, wherever it stands, is not the verdict, and two
    tagged ones are a failure. The nonce is written on the program's stdin and read before it
    loads anything (``OpnGate.runMain``), so code the program goes on to load cannot learn it
    there; see the evidence for F02-T11 for what that does and does not rule out."""
    doc: Any = None
    if nonce is None:
        lines = [ln for ln in stdout.splitlines() if ln.strip()]
        candidate = lines[-1] if lines else None
    else:
        tag = f"{VERDICT_TAG} {nonce} "
        tagged = [ln[len(tag) :] for ln in stdout.splitlines() if ln.startswith(tag)]
        candidate = tagged[0] if len(tagged) == 1 else None
    if candidate is not None:
        try:
            doc = json.loads(candidate)
        except json.JSONDecodeError:
            doc = None
    if not isinstance(doc, dict) or "ok" not in doc:
        capped = (stdout + stderr)[:METAPROGRAM_OUTPUT_CAP]
        return MetaprogramResult(ok=False, exit_code=exit_code, output=capped)
    return MetaprogramResult(ok=bool(doc["ok"]) and exit_code == 0, doc=doc, exit_code=exit_code)


def new_nonce() -> str:
    """A per-call nonce (F02-T11): 128 random bits, hex."""
    return secrets.token_hex(16)


class Toolchain(Protocol):
    """Everything the gate steps need from Lean, in order of use."""

    def resolve(
        self, toolchain: str, *, install: bool = False, mathlib_sha: str | None = None
    ) -> ResolvedToolchain:
        """Step 1: make ``toolchain`` available and report what it is — and, when the graph pins
        Mathlib, find the checkout and its built oleans (F11-R6)."""

    def elaborate(
        self,
        tc: ResolvedToolchain,
        source: Path,
        module: str,
        out_dir: Path,
        *,
        root: Path | None = None,
        timeout_s: float | None = None,
    ) -> ElabResult:
        """Compile ``source`` as module ``module``; the olean lands at ``out_dir/<module path>``.

        ``root`` is the directory the module path is relative to (default: the source's own
        directory); Lean derives the module name for private declarations from it.
        """

    def kernel_replay(
        self,
        tc: ResolvedToolchain,
        modules: Sequence[str],
        search_path: Sequence[Path],
        *,
        fresh: bool,
        timeout_s: float | None = None,
    ) -> ReplayResult:
        """Step 4 over ``search_path``. ``fresh``: ``leanchecker --fresh <module>`` for exactly one
        module, re-checking every import. Otherwise ``leanchecker <prefix> ...``: every module
        whose name has one of ``modules`` as a prefix has its own declarations replayed into the
        environment built from its imports' oleans (``replayFromImports``)."""

    def axioms(
        self,
        tc: ResolvedToolchain,
        module: str,
        decl: str,
        search_path: Sequence[Path],
        scratch: Path,
        *,
        timeout_s: float | None = None,
    ) -> AxiomResult:
        """Step 5: the axioms ``decl`` (defined in ``module``) depends on."""

    def witness_type(
        self,
        tc: ResolvedToolchain,
        req: WitnessRequest,
        search_path: Sequence[Path],
        *,
        timeout_s: float | None = None,
    ) -> MetaprogramResult:
        """Step 7: ``opn-witness-type`` — the expected witness type, and the witness against it."""

    def used_constants(
        self,
        tc: ResolvedToolchain,
        req: UsedConstantsRequest,
        search_path: Sequence[Path],
        *,
        timeout_s: float | None = None,
    ) -> MetaprogramResult:
        """Step 8: ``opn-used-constants`` — the proof's dependency footprint with module origins."""

    def hazards(
        self,
        tc: ResolvedToolchain,
        req: HazardsRequest,
        search_path: Sequence[Path],
        *,
        timeout_s: float | None = None,
    ) -> MetaprogramResult:
        """Step 6: ``opn-hazards`` — the named checkers' findings over the statement."""

    def artifact_type(
        self,
        tc: ResolvedToolchain,
        req: ArtifactRequest,
        search_path: Sequence[Path],
        *,
        timeout_s: float | None = None,
    ) -> MetaprogramResult:
        """F07: ``opn-artifact-type`` — what the artifact declares, and its holes if it has any."""

    def relation_type(
        self,
        tc: ResolvedToolchain,
        req: RelationRequest,
        search_path: Sequence[Path],
        *,
        timeout_s: float | None = None,
    ) -> MetaprogramResult:
        """F08: ``opn-relation-type`` — the implication a labeled variant claims (D-30)."""

    def statement_meaning(
        self,
        tc: ResolvedToolchain,
        req: MeaningRequest,
        search_path: Sequence[Path],
        *,
        timeout_s: float | None = None,
    ) -> MetaprogramResult:
        """F08-R17: ``opn-statement-meaning`` — whether an artifact that declares uses proved
        the statement as its own environment reads it."""

    def outline(
        self,
        tc: ResolvedToolchain,
        req: OutlineRequest,
        search_path: Sequence[Path],
        *,
        timeout_s: float | None = None,
    ) -> MetaprogramResult:
        """F19: ``opn-outline`` — the step tree of a proof artifact, with its constants."""

    def close(
        self,
        tc: ResolvedToolchain,
        req: CloseRequest,
        search_path: Sequence[Path],
        *,
        timeout_s: float | None = None,
    ) -> MetaprogramResult:
        """F28: ``opn-close`` — the closing proof of a node whose decomposition is proved."""


# --- helpers shared by the real implementation and its tests --------------------------------


def is_native_decide_axiom(name: str) -> bool:
    return any(marker in name for marker in NATIVE_DECIDE_MARKERS)


def parse_axioms(output: str, decl: str) -> frozenset[str] | None:
    """Read ``#print axioms`` output for ``decl``; ``None`` if it is not there, or if more than
    one line answers for it (F02-T11: a line printed by code the probe loaded must not be taken
    for the answer, so two answers are no answer). The gate's own step 5 no longer reads this
    output: it asks ``opn-axioms``, which loads no contributor code."""
    found: list[frozenset[str]] = []
    for m in _AXIOMS_RE.finditer(output):
        if m.group("decl") == decl:
            raw = m.group("axioms").strip()
            found.append(frozenset(a.strip() for a in raw.split(",") if a.strip()))
    for m in _NO_AXIOMS_RE.finditer(output):
        if m.group("decl") == decl:
            found.append(frozenset())
    return found[0] if len(found) == 1 else None


def parse_json_messages(stdout: str) -> tuple[Message, ...]:
    """Parse ``lean --json`` output: one JSON object per line; other lines are ignored."""
    out: list[Message] = []
    for raw in stdout.splitlines():
        line = raw.strip()
        if not line.startswith("{"):
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        pos = obj.get("pos") or {}
        out.append(
            Message(
                file=str(obj.get("fileName", "")),
                line=int(pos.get("line", 0)),
                column=int(pos.get("column", 0)),
                severity=str(obj.get("severity", "error")),
                text=str(obj.get("data", "")),
            )
        )
    return tuple(out)


def find_elan(*, path_env: str | None, elan_home: Path) -> Path:
    """Locate the elan binary on ``path_env`` or under ``elan_home``; raise if neither has it."""
    found = shutil.which("elan", path=path_env) if path_env is not None else shutil.which("elan")
    if found:
        return Path(found)
    candidate = elan_home / "bin" / "elan"
    if candidate.is_file():
        return candidate
    msg = (
        f"elan not found on PATH or at {candidate}. The pinned Lean toolchain is installed by "
        f"{INSTALL_SCRIPT} (it never edits your shell config; set OPN_ELAN_HOME if elan lives "
        "elsewhere)."
    )
    raise ToolchainMissingError(msg)


#: What ``gate/scripts/install-mathlib.sh`` (and the image) leave beside the checkout so the pin
#: can be verified without git: the commit the checkout is at.
MATHLIB_STAMP = "MATHLIB_SHA"
INSTALL_MATHLIB_SCRIPT = "gate/scripts/install-mathlib.sh"
_SHA_RE = re.compile(r"^[0-9a-f]{40}$")


def mathlib_library_path(home: Path, sha: str, toolchain: str) -> tuple[Path, ...]:
    """The built library directories of the Mathlib checkout pinned at ``sha`` (F11-R6; D-7):
    Mathlib's own and each of its packages', in a fixed order, or ``ToolchainMissingError``
    naming the install script.

    Three things are checked, because each has been the bug somewhere: the stamp says the
    checkout is at the pinned commit (a checkout at another commit elaborates a different
    Mathlib); its ``lean-toolchain`` is the graph's pin (Mathlib oleans are specific to the Lean
    that built them); and the oleans exist (a clone without ``lake exe cache get`` is a
    two-hour build waiting to time out inside the sandbox).
    """
    if not _SHA_RE.match(sha):
        msg = f"mathlib_sha {sha!r} is not a 40-hex commit"
        raise ToolchainMissingError(msg)
    checkout = home / sha
    hint = f"run {INSTALL_MATHLIB_SCRIPT} {sha} (OPN_MATHLIB_HOME={home})"
    stamp = checkout / MATHLIB_STAMP
    if not stamp.is_file():
        msg = f"no Mathlib checkout for {sha} under {home}; {hint}"
        raise ToolchainMissingError(msg)
    stamped = stamp.read_text(encoding="utf-8").strip()
    if stamped != sha:
        msg = f"the Mathlib checkout under {checkout} is stamped {stamped!r}, not {sha}; {hint}"
        raise ToolchainMissingError(msg)
    pin_file = checkout / "lean-toolchain"
    pinned = pin_file.read_text(encoding="utf-8").strip() if pin_file.is_file() else ""
    if pinned != toolchain:
        msg = (
            f"Mathlib {sha[:12]} pins {pinned or 'no toolchain'}, but the graph pins {toolchain}; "
            "a graph pins the Mathlib built by its own toolchain (D-7)"
        )
        raise ToolchainMissingError(msg)
    lib = Path(".lake") / "build" / "lib" / "lean"
    own = checkout / lib
    if not own.is_dir():
        msg = f"Mathlib {sha[:12]} has no built oleans at {own}; {hint}"
        raise ToolchainMissingError(msg)
    # Every package that has oleans. One that has none (``Cli``, a build-time dependency of
    # Mathlib's own cache tool) is not on the search path because nothing imports it.
    packages = checkout / ".lake" / "packages"
    extra = (
        [pkg / lib for pkg in sorted(packages.iterdir()) if (pkg / lib).is_dir()]
        if packages.is_dir()
        else []
    )
    return (own, *extra)


def replay_command(modules: Sequence[str], *, fresh: bool) -> list[str]:
    """The ``leanchecker`` argv for :meth:`Toolchain.kernel_replay`. ``--fresh`` takes exactly one
    module (the toolchain refuses more); the prefix form takes one or more."""
    if isinstance(modules, str):
        raise TypeError("kernel_replay takes a sequence of module names, not one string")
    names = list(modules)
    if not names:
        raise ValueError("kernel_replay needs at least one module")
    if fresh:
        if len(names) != 1:
            raise ValueError("leanchecker --fresh replays exactly one module")
        return ["leanchecker", "--fresh", names[0]]
    return ["leanchecker", *names]


def module_output_path(module: str, suffix: str) -> Path:
    """``Nodes.«a-b».Proof`` -> ``Nodes/a-b/Proof<suffix>``; bare ``Proof`` -> ``Proof<suffix>``."""
    parts: list[str] = []
    current = ""
    quoted = False
    for ch in module:
        if ch == "«":
            quoted = True
        elif ch == "»":
            quoted = False
        elif ch == "." and not quoted:
            parts.append(current)
            current = ""
            continue
        else:
            current += ch
    parts.append(current)
    return Path(*parts[:-1], parts[-1] + suffix)


def _join_search_path(search_path: Sequence[Path]) -> str:
    return ":".join(str(p.resolve()) for p in search_path)


class LocalToolchain:
    """The real seam: shells out to elan-managed binaries. Used by pregate.sh, CI and reproduce."""

    #: F35-T4: whether a call's process tree is its own memory cgroup, so a plan can read the
    #: peak there. True of the step-3 sandbox (one container per call), false on a host.
    cgroup_accounting = False

    def __init__(
        self,
        elan: Path,
        lean_pkg_bin: Path = config.DEFAULT_LEAN_PKG_BIN,
        mathlib_home: Path = config.DEFAULT_MATHLIB_HOME,
    ) -> None:
        self.elan = elan
        self.lean_pkg_bin = lean_pkg_bin
        self.mathlib_home = mathlib_home

    @classmethod
    def from_settings(cls, settings: config.Settings) -> LocalToolchain:
        return cls(
            find_elan(path_env=None, elan_home=settings.elan_home),
            settings.lean_pkg_bin,
            settings.mathlib_home,
        )

    def metaprogram(self, name: str) -> Path:
        """Path of a built metaprogram; ``ToolchainMissingError`` if the package is unbuilt."""
        path = self.lean_pkg_bin / name
        if not path.is_file():
            msg = (
                f"metaprogram {name} not found at {path}; build the Lake package with "
                f"`elan run <toolchain> lake build` in gate/lean (or set OPN_LEAN_PKG_BIN)"
            )
            raise ToolchainMissingError(msg)
        return path

    # -- process plumbing ---------------------------------------------------------------------

    def _exec(
        self,
        cmd: Sequence[str],
        *,
        cwd: Path | None = None,
        extra_env: dict[str, str] | None = None,
        timeout_s: float | None = None,
        stdin: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        """The one place a process is started. The sandbox seam overrides this alone. ``stdin``
        is written to the process's standard input (F02-T11: a metaprogram's nonce); without it
        the process gets an empty one, never the gate's own."""
        return subprocess.run(
            list(cmd),
            cwd=cwd,
            env=_env_with(extra_env),
            capture_output=True,
            text=True,
            timeout=timeout_s,
            check=False,
            input=stdin if stdin is not None else "",
        )

    def _elan(self, args: Sequence[str]) -> subprocess.CompletedProcess[str]:
        return self._exec([str(self.elan), *args])

    def _run(
        self,
        tc_name: str,
        args: Sequence[str],
        *,
        cwd: Path | None = None,
        lean_path: Sequence[Path] | None = None,
        timeout_s: float | None = None,
    ) -> subprocess.CompletedProcess[str]:
        extra_env = None
        if lean_path is not None:
            extra_env = {"LEAN_PATH": _join_search_path(lean_path)}
        return self._exec(
            [str(self.elan), "run", tc_name, *args],
            cwd=cwd,
            extra_env=extra_env,
            timeout_s=timeout_s,
        )

    # -- the seam -----------------------------------------------------------------------------

    def resolve(
        self, toolchain: str, *, install: bool = False, mathlib_sha: str | None = None
    ) -> ResolvedToolchain:
        listed = self._elan(["toolchain", "list"])
        installed = {line.split()[0] for line in listed.stdout.splitlines() if line.strip()}
        if toolchain not in installed:
            if not install:
                msg = (
                    f"toolchain {toolchain} is not installed under elan "
                    f"({self.elan}); run {INSTALL_SCRIPT} {toolchain}"
                )
                raise ToolchainMissingError(msg)
            done = self._elan(["toolchain", "install", toolchain])
            if done.returncode != 0:
                msg = f"elan toolchain install {toolchain} failed: {done.stderr.strip()}"
                raise ToolchainMissingError(msg)
        version = self._run(toolchain, ["lean", "--version"])
        githash = self._run(toolchain, ["lean", "--githash"])
        libdir = self._run(toolchain, ["lean", "--print-libdir"])
        for proc in (version, githash, libdir):
            if proc.returncode != 0:
                msg = f"lean under {toolchain} failed: {proc.stderr.strip()}"
                raise ToolchainError(msg)
        m = re.search(r"version (\S+),", version.stdout)
        if not m:
            msg = f"could not parse lean --version output: {version.stdout!r}"
            raise ToolchainError(msg)
        library_path: tuple[Path, ...] = ()
        if mathlib_sha is not None:
            library_path = mathlib_library_path(self.mathlib_home, mathlib_sha, toolchain)
        return ResolvedToolchain(
            name=toolchain,
            version=m.group(1),
            githash=githash.stdout.strip(),
            libdir=Path(libdir.stdout.strip()),
            mathlib_sha=mathlib_sha,
            library_path=library_path,
        )

    def elaborate(
        self,
        tc: ResolvedToolchain,
        source: Path,
        module: str,
        out_dir: Path,
        *,
        root: Path | None = None,
        timeout_s: float | None = None,
    ) -> ElabResult:
        out_dir = out_dir.resolve()
        source = source.resolve()
        cwd = (root or source.parent).resolve()
        olean = out_dir / module_output_path(module, ".olean")
        ilean = out_dir / module_output_path(module, ".ilean")
        olean.parent.mkdir(parents=True, exist_ok=True)
        proc = self._run(
            tc.name,
            [
                "lean",
                "--json",
                # F02-T15: the gate's cap, never the file's (a set_option outside a proof's body
                # is refused at step 2, F00-T11).
                f"-DmaxHeartbeats={config.MAX_HEARTBEATS}",
                "-o",
                str(olean),
                "-i",
                str(ilean),
                str(source.relative_to(cwd)),
            ],
            cwd=cwd,
            lean_path=tc.search_path(out_dir),
            timeout_s=timeout_s,
        )
        messages = parse_json_messages(proc.stdout)
        ok = proc.returncode == 0 and olean.is_file()
        return ElabResult(ok=ok, messages=messages, stderr=proc.stderr)

    def kernel_replay(
        self,
        tc: ResolvedToolchain,
        modules: Sequence[str],
        search_path: Sequence[Path],
        *,
        fresh: bool,
        timeout_s: float | None = None,
    ) -> ReplayResult:
        proc = self._run(
            tc.name,
            replay_command(modules, fresh=fresh),
            lean_path=tc.search_path(*search_path),
            timeout_s=timeout_s,
        )
        return ReplayResult(ok=proc.returncode == 0, output=proc.stdout + proc.stderr)

    def axioms(
        self,
        tc: ResolvedToolchain,
        module: str,
        decl: str,
        search_path: Sequence[Path],
        scratch: Path,
        *,
        timeout_s: float | None = None,
    ) -> AxiomResult:
        """F02-T11: ``opn-axioms``, which reads ``module`` from its olean with initializers off
        and walks the declaration's constants itself. Until T11 this was ``lean`` on a probe file
        importing the module: the frontend runs the imported modules' ``initialize`` blocks, so
        code in the artifact could print an axioms line of its own, and ``#print axioms`` reads
        an imported declaration's axioms from data its olean carries rather than from its body.
        ``scratch`` is no longer written to; it stays in the signature for the callers."""
        del scratch
        result = self._metaprogram_run(
            tc, "opn-axioms", ["--module", module, "--decl", decl], search_path, timeout_s
        )
        output = result.output or json.dumps(result.doc)
        raw = result.doc.get("axioms")
        if not result.ok or result.doc.get("decl") != decl or not isinstance(raw, list):
            return AxiomResult(ok=False, output=output)
        if not all(isinstance(a, str) for a in raw):
            return AxiomResult(ok=False, output=output)
        return AxiomResult(ok=True, axioms=frozenset(raw), output=output)

    def ensure_metaprograms(self, tc: ResolvedToolchain) -> None:
        """Build the Lake package once if its executables are missing (pregate on a fresh clone)."""
        if all((self.lean_pkg_bin / n).is_file() for n in METAPROGRAMS):
            return
        pkg = self.lean_pkg_bin.parents[2] if len(self.lean_pkg_bin.parents) > 2 else None
        if pkg is None or not (pkg / "lakefile.lean").is_file():
            return
        proc = self._exec([str(self.elan), "run", tc.name, "lake", "build"], cwd=pkg, timeout_s=900)
        if proc.returncode != 0:
            msg = f"lake build of {pkg} failed: {(proc.stdout + proc.stderr)[-2000:]}"
            raise ToolchainError(msg)

    def _metaprogram_run(
        self,
        tc: ResolvedToolchain,
        name: str,
        args: Sequence[str],
        search_path: Sequence[Path],
        timeout_s: float | None,
    ) -> MetaprogramResult:
        self.ensure_metaprograms(tc)
        binary = self.metaprogram(name)
        sysroot = tc.libdir.parent.parent
        # F02-T11: a fresh nonce per call, on stdin; the verdict is the one line tagged with it
        nonce = new_nonce()
        proc = self._exec(
            [str(self.elan), "run", tc.name, str(binary), *args, "--nonce", "stdin"],
            extra_env={
                "LEAN_PATH": _join_search_path(tc.search_path(*search_path)),
                "LEAN_SYSROOT": str(sysroot),
            },
            timeout_s=timeout_s,
            stdin=nonce + "\n",
        )
        return parse_metaprogram_output(proc.returncode, proc.stdout, proc.stderr, nonce=nonce)

    def witness_type(
        self,
        tc: ResolvedToolchain,
        req: WitnessRequest,
        search_path: Sequence[Path],
        *,
        timeout_s: float | None = None,
    ) -> MetaprogramResult:
        return self._metaprogram_run(tc, "opn-witness-type", req.args(), search_path, timeout_s)

    def used_constants(
        self,
        tc: ResolvedToolchain,
        req: UsedConstantsRequest,
        search_path: Sequence[Path],
        *,
        timeout_s: float | None = None,
    ) -> MetaprogramResult:
        return self._metaprogram_run(tc, "opn-used-constants", req.args(), search_path, timeout_s)

    def hazards(
        self,
        tc: ResolvedToolchain,
        req: HazardsRequest,
        search_path: Sequence[Path],
        *,
        timeout_s: float | None = None,
    ) -> MetaprogramResult:
        return self._metaprogram_run(tc, "opn-hazards", req.args(), search_path, timeout_s)

    def artifact_type(
        self,
        tc: ResolvedToolchain,
        req: ArtifactRequest,
        search_path: Sequence[Path],
        *,
        timeout_s: float | None = None,
    ) -> MetaprogramResult:
        return self._metaprogram_run(tc, "opn-artifact-type", req.args(), search_path, timeout_s)

    def relation_type(
        self,
        tc: ResolvedToolchain,
        req: RelationRequest,
        search_path: Sequence[Path],
        *,
        timeout_s: float | None = None,
    ) -> MetaprogramResult:
        return self._metaprogram_run(tc, "opn-relation-type", req.args(), search_path, timeout_s)

    def statement_meaning(
        self,
        tc: ResolvedToolchain,
        req: MeaningRequest,
        search_path: Sequence[Path],
        *,
        timeout_s: float | None = None,
    ) -> MetaprogramResult:
        return self._metaprogram_run(
            tc, "opn-statement-meaning", req.args(), search_path, timeout_s
        )

    def outline(
        self,
        tc: ResolvedToolchain,
        req: OutlineRequest,
        search_path: Sequence[Path],
        *,
        timeout_s: float | None = None,
    ) -> MetaprogramResult:
        return self._metaprogram_run(tc, "opn-outline", req.args(), search_path, timeout_s)

    def close(
        self,
        tc: ResolvedToolchain,
        req: CloseRequest,
        search_path: Sequence[Path],
        *,
        timeout_s: float | None = None,
    ) -> MetaprogramResult:
        return self._metaprogram_run(tc, "opn-close", req.args(), search_path, timeout_s)

    # -- F35-T4: an imported development, built and replayed whole ------------------------------

    def _peak(self, fields: list[list[str]]) -> tuple[int | None, str]:
        if self.cgroup_accounting:
            peak = _peak_of(fields)
            return peak, "container cgroup" if peak is not None else "unmeasured"
        return children_peak_bytes(), "largest child process (rusage)"

    def build_tree(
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
    ) -> TreeBuild:
        """Compile every module of ``levels`` from ``root`` into ``out_dir`` in one call: the
        gate writes an sh plan into ``plan`` (a directory the call needs only to read) and runs
        it, ``lean`` once per module with ``options`` and nothing of the gate's own, at most
        ``jobs`` modules of one level at a time. The modules' sources are whatever ``root``
        holds: contributor Lean, so the caller mounts ``root`` and ``plan`` read-only and
        ``out_dir`` and ``logs`` writable, and believes nothing this answers about a module
        beyond "its olean may be there" (the import build judges the oleans apart)."""
        root, out_dir, plan, logs = (p.resolve() for p in (root, out_dir, plan, logs))
        for directory in (plan, logs):
            directory.mkdir(parents=True, exist_ok=True)
        script, order = tree_build_plan(
            [str(self.elan), "run", tc.name, "lean"],
            root,
            levels,
            out_dir,
            logs,
            options=options,
            jobs=jobs,
            cgroup=self.cgroup_accounting,
        )
        for module in order:
            olean = out_dir / module_output_path(module, ".olean")
            olean.parent.mkdir(parents=True, exist_ok=True)
        path = plan / "build.sh"
        path.write_text(script, encoding="utf-8")
        nonce = new_nonce()
        proc = self._exec(
            ["sh", str(path)],
            extra_env={"LEAN_PATH": _join_search_path(tc.search_path(out_dir))},
            timeout_s=timeout_s,
            stdin=nonce + "\n",
        )
        modules: list[TreeModule] = []
        for index, module in enumerate(order):
            raw = _read_log(logs / f"{index}.code").strip()
            olean = out_dir / module_output_path(module, ".olean")
            if raw == "0" and olean.is_file() and not olean.is_symlink():
                modules.append(TreeModule(module, "built", 0))
            elif not raw.isdigit():
                modules.append(TreeModule(module, "unbuilt"))
            else:
                messages = parse_json_messages(_read_log(logs / f"{index}.out"))
                stderr = _read_log(logs / f"{index}.err")[-4000:]
                modules.append(TreeModule(module, "failed", int(raw), messages, stderr))
        peak, source = self._peak(_tagged(proc.stdout, TREE_BUILD_TAG, nonce))
        ok = bool(modules) and all(m.state == "built" for m in modules)
        return TreeBuild(ok, tuple(modules), peak, source)

    def replay_each(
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
    ) -> TreeReplay:
        """``leanchecker`` once for each of ``modules``, each in a process of its own, at most
        ``jobs`` at a time, in one call (F02-T7: never one process asked to hold several
        modules' environments).
        ``scratch`` is where each checker's answer is kept until its batch is printed: a
        directory the caller mounts writable (the sandbox has no temp directory to count on).
        ``fresh`` replays each module's whole import closure from an empty environment, as
        :meth:`kernel_replay` does for a graph with no Mathlib; otherwise each module's own
        declarations are replayed against its imports' oleans. ``leanchecker`` reads oleans and
        runs nothing of them, and the caller mounts ``search_path`` and ``plan`` read-only."""
        plan = plan.resolve()
        plan.mkdir(parents=True, exist_ok=True)
        if scratch is not None:
            scratch = scratch.resolve()
            scratch.mkdir(parents=True, exist_ok=True)
        path = plan / "replay.sh"
        script = tree_replay_plan(
            [str(self.elan), "run", tc.name],
            modules,
            fresh=fresh,
            cgroup=self.cgroup_accounting,
            jobs=jobs,
            scratch=scratch,
        )
        path.write_text(script, encoding="utf-8")
        nonce = new_nonce()
        proc = self._exec(
            ["sh", str(path)],
            extra_env={"LEAN_PATH": _join_search_path(tc.search_path(*search_path))},
            timeout_s=timeout_s,
            stdin=nonce + "\n",
        )
        prefix = f"{TREE_REPLAY_TAG} {nonce} "
        replayed: list[tuple[str, bool, str]] = []
        codes: list[int] = []
        current: int | None = None
        output: list[str] = []
        for line in proc.stdout.splitlines():
            if not line.startswith(prefix):
                if current is not None:
                    output.append(line)
                continue
            fields = line[len(prefix) :].split()
            if fields[:1] == ["start"] and fields[1:] == [str(len(replayed))]:
                current, output = len(replayed), []
            elif fields[:2] == ["end", str(current)] and len(fields) == 3:
                if current is not None and current < len(modules):
                    replayed.append((modules[current], fields[2] == "0", "\n".join(output)))
                    codes.append(int(fields[2]) if fields[2].isdigit() else 1)
                current = None
        peak, source = self._peak(_tagged(proc.stdout, TREE_REPLAY_TAG, nonce))
        ok = len(replayed) == len(modules) and all(done for _m, done, _o in replayed)
        return TreeReplay(ok, tuple(replayed), peak, source, tuple(codes))

    def declarations(
        self,
        tc: ResolvedToolchain,
        modules: Sequence[str],
        directory: Path,
        *,
        timeout_s: float | None = None,
    ) -> MetaprogramResult:
        """F35-R5: ``opn-declarations`` — the declaration index of the compiled ``modules``
        under ``directory``, read as data. ``directory`` is an argument and never on the
        program's ``LEAN_PATH``, whose entries are the toolchain's and Mathlib's alone: what the
        program imports is only what the development stands on."""
        return self._metaprogram_run(
            tc,
            "opn-declarations",
            ["--dir", str(directory.resolve()), "--modules", ",".join(modules)],
            [],
            timeout_s,
        )


def _read_log(path: Path) -> str:
    """A plan's log file as text, empty when it is missing or is not a regular file."""
    if path.is_symlink() or not path.is_file():
        return ""
    return path.read_text(encoding="utf-8", errors="replace")


def _env_with(extra: dict[str, str] | None) -> dict[str, str] | None:
    """The child's environment: the inherited one plus ``extra`` (read via config only, R17)."""
    if not extra:
        return None
    return config.child_environment(extra)


def main(argv: Sequence[str] | None = None) -> int:
    """``python -m opn_gate.toolchain --require``: exit 0 if elan is reachable, else 1."""
    args = list(sys.argv[1:] if argv is None else argv)
    if args != ["--require"]:
        sys.stderr.write("usage: python -m opn_gate.toolchain --require\n")
        return 2
    settings = config.load()
    try:
        elan = find_elan(path_env=None, elan_home=settings.elan_home)
    except ToolchainMissingError as exc:
        sys.stderr.write(f"verify-lean: {exc}\n")
        return 1
    sys.stdout.write(f"verify-lean: elan at {elan}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
