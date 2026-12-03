"""F35-T4 (F35-R4, R5; AC2; D-38 v3.53): the import build, its attestation, the declaration
index and the cache it publishes.

Fast tier: the orchestration and every refusal over a fake seam that returns the structured
results the real one does. Lean tier (``-m lean``): the same fixture development of three
core-only modules through the real toolchain, because no fake can see what Lean does with a
``sorry``, an ``axiom``, a declaration range or a plan run by ``sh``.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from fakes import FakeToolchain
from harness import TARGET
from import_build_support import (
    ENTRY,
    FILES,
    MAIN,
    MODULES,
    NAME,
    ORDER_AXIOM,
    ORDER_SORRY,
    commit_all,
    make_graph,
    write_record,
)

from opn_gate import cli, config, import_build, sandbox, schemas, signer, toolchain
from opn_gate import postmerge as postmergemod
from opn_gate.objectstore import MemoryStore
from opn_gate.toolchain import (
    AxiomResult,
    Message,
    MetaprogramResult,
    ResolvedToolchain,
    TreeBuild,
    TreeModule,
    TreeReplay,
    module_output_path,
)

COMMIT = "c" * 40
STANDARD = frozenset({"propext", "Classical.choice", "Quot.sound"})
CAPS = sandbox.Caps(cpu=2, memory_mib=4096, wallclock_s=600)


def rows() -> list[dict[str, Any]]:
    """What ``opn-declarations`` answers for the fixture, out of order on purpose."""
    return [
        {
            "name": ENTRY,
            "module": "Fix.Main",
            "kind": "theorem",
            "lines": [6, 8],
            "statement": "∀ (n : Nat), n ≤ 2 * n",
            "uses": ["Fix.le_double", "Fix.double_eq"],
        },
        {
            "name": "Fix.double",
            "module": "Fix.Basic",
            "kind": "definition",
            "lines": [3, 4],
            "statement": "Nat → Nat",
            "uses": [],
        },
    ]


@dataclass
class FakeSeam(FakeToolchain):
    """The fake seam's five import calls. ``build_tree`` leaves a file per module as the real one
    leaves an olean; everything else answers as configured and records what it was asked."""

    fail_module: str | None = None
    leave_out: str | None = None
    reject: str | None = None
    index: MetaprogramResult = field(
        default_factory=lambda: MetaprogramResult(
            ok=True, doc={"ok": True, "declarations": rows(), "unprinted": 0}
        )
    )
    axioms_of: dict[str, frozenset[str]] = field(default_factory=dict)
    raises: BaseException | None = None
    built: list[dict[str, Any]] = field(default_factory=list)
    replayed: list[tuple[tuple[str, ...], bool]] = field(default_factory=list)
    mounts: list[tuple[str, tuple[Path, ...], tuple[Path, ...]]] = field(default_factory=list)
    _mounted: tuple[tuple[Path, ...], tuple[Path, ...]] = ((), ())

    def scoped(
        self, *, read_only: Sequence[Path] = (), read_write: Sequence[Path] = ()
    ) -> FakeSeam:
        self._mounted = (tuple(read_only), tuple(read_write))
        return self

    def _note(self, call: str) -> None:
        self.calls.append(call)
        self.mounts.append((call, *self._mounted))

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
        self._note("build_tree")
        if self.raises is not None:
            raise self.raises
        self.built.append({"levels": [list(lv) for lv in levels], "options": options, "jobs": jobs})
        modules: list[TreeModule] = []
        for module in (m for level in levels for m in level):
            assert (root / module_output_path(module, ".lean")).is_file()
            if module == self.fail_module:
                message = Message("Fix/Order.lean", 5, 2, "error", "unknown identifier 'nope'")
                modules.append(TreeModule(module, "failed", 1, (message,), ""))
                continue
            if module != self.leave_out:
                olean = out_dir / module_output_path(module, ".olean")
                olean.parent.mkdir(parents=True, exist_ok=True)
                olean.write_bytes(f"olean of {module}".encode())
            modules.append(TreeModule(module, "built", 0))
        ok = all(m.state == "built" for m in modules)
        return TreeBuild(ok, tuple(modules), 3 * 1024 * 1024 * 1024 + 1, "fake")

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
        self._note("replay_each")
        self.replayed.append((tuple(modules), fresh))
        self.replay_jobs = jobs
        self.replay_scratch = scratch
        done: list[tuple[str, bool, str]] = []
        for module in modules:
            for directory in search_path:
                assert (directory / module_output_path(module, ".olean")).is_file()
            if module == self.reject:
                done.append((module, False, "kernel: declaration type mismatch"))
                break
            done.append((module, True, ""))
        ok = len(done) == len(modules) and all(o for _m, o, _t in done)
        return TreeReplay(ok, tuple(done), 1024, "fake")

    def declarations(
        self,
        tc: ResolvedToolchain,
        modules: Sequence[str],
        directory: Path,
        *,
        timeout_s: float | None = None,
    ) -> MetaprogramResult:
        self._note("declarations")
        return self.index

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
        self._note(f"axioms:{module}:{decl}")
        if decl not in self.axioms_of and self.axioms_of:
            return AxiomResult(ok=False, output="no such declaration")
        return AxiomResult(ok=True, axioms=self.axioms_of.get(decl, STANDARD))


def build(tmp_path: Path, seam: FakeSeam, root: Path, **kwargs: Any) -> import_build.Outcome:
    spec = schemas.load_json(root / "targets" / TARGET / "gate-spec.json", "gate-spec/v1")
    spec = {**spec, **kwargs.pop("spec", {})}
    return import_build.run(
        root,
        TARGET,
        NAME,
        seam,
        tmp_path / "work",
        spec=spec,
        graph_commit=COMMIT,
        runner="local",
        caps=kwargs.pop("caps", CAPS),
        **kwargs,
    )


def refusal(tmp_path: Path, seam: FakeSeam, root: Path, **kwargs: Any) -> Any:
    with pytest.raises(import_build.ImportBuildError) as caught:
        build(tmp_path, seam, root, **kwargs)
    return caught.value.diagnostic


# --- the record and the tree --------------------------------------------------------------------


def test_the_tree_hash_is_the_agreed_recipe(tmp_path: Path) -> None:
    """Path bytes, a NUL, the length as eight big-endian bytes, the file; in path order."""
    src = tmp_path / "src"
    (src / "B").mkdir(parents=True)
    (src / "B" / "x.lean").write_bytes(b"xy")
    (src / "A.lean").write_bytes(b"a")
    expected = hashlib.sha256(
        b"A.lean\x00"
        + (1).to_bytes(8, "big")
        + b"a"
        + b"B/x.lean\x00"
        + (2).to_bytes(8, "big")
        + b"xy"
    ).hexdigest()
    assert import_build.tree_hash(src) == expected


def test_a_changed_byte_is_refused_before_anything_is_built(tmp_path: Path) -> None:
    root, directory = make_graph(tmp_path)
    (directory / "src" / "Fix" / "Main.lean").write_text(MAIN + "\n-- one more line\n")
    seam = FakeSeam()
    found = refusal(tmp_path, seam, root)
    assert found.code == "import-tree-mismatch"
    assert found.details["recorded"] != found.details["computed"]
    assert seam.calls == []


def test_a_link_under_src_is_refused_unread(tmp_path: Path) -> None:
    """The coordinator's ruling: regular files only, a link neither hashed nor followed."""
    root, directory = make_graph(tmp_path)
    outside = tmp_path / "outside.lean"
    outside.write_text("theorem smuggled : True := trivial\n")
    (directory / "src" / "Fix" / "Extra.lean").symlink_to(outside)
    seam = FakeSeam()
    found = refusal(tmp_path, seam, root)
    assert found.code == "import-file-kind"
    assert found.details["path"] == "src/Fix/Extra.lean"
    assert seam.calls == []


def test_a_record_for_another_import_is_refused(tmp_path: Path) -> None:
    root, directory = make_graph(tmp_path)
    write_record(directory, name="other")
    assert refusal(tmp_path, FakeSeam(), root).code == "import-tree-mismatch"


@pytest.mark.parametrize("reserved", ["Mathlib", "Init", "Nodes", "Defs", "Lean"])
def test_a_module_root_that_shadows_a_trusted_library_is_refused(
    tmp_path: Path, reserved: str
) -> None:
    files = {f"{reserved}/Basic.lean": "theorem t : True := trivial\n"}
    root, _directory = make_graph(tmp_path, files, module_roots=[reserved])
    seam = FakeSeam()
    found = refusal(tmp_path, seam, root)
    assert found.code == "import-module-reserved" and found.details["root"] == reserved
    assert seam.calls == []


def test_only_the_module_roots_are_built(tmp_path: Path) -> None:
    files = {**FILES, "lakefile.lean": "import Lake\n", "scripts/Check.lean": "#eval 1\n"}
    root, directory = make_graph(tmp_path, files)
    assert sorted(import_build.modules_of(directory / "src", ["Fix"])) == MODULES
    seam = FakeSeam()
    outcome = build(tmp_path, seam, root)
    assert [m["module"] for m in outcome.attestation["modules"]] == MODULES


def test_the_build_order_follows_the_imports(tmp_path: Path) -> None:
    _root, directory = make_graph(tmp_path)
    src = directory / "src"
    levels = import_build.build_levels(src, import_build.modules_of(src, ["Fix"]))
    assert levels == [["Fix.Basic"], ["Fix.Order"], ["Fix.Main"]]


def test_an_import_cycle_is_refused(tmp_path: Path) -> None:
    files = {"Fix/A.lean": "import Fix.B\n", "Fix/B.lean": "import Fix.A\n"}
    root, _directory = make_graph(tmp_path, files)
    found = refusal(tmp_path, FakeSeam(), root)
    assert found.code == "import-build-failed" and "cycle" in found.message


# --- the run ------------------------------------------------------------------------------------


def test_a_passing_build_attests_every_module_and_stays_unsigned(tmp_path: Path) -> None:
    root, directory = make_graph(tmp_path)
    seam = FakeSeam()
    outcome = build(tmp_path, seam, root)
    doc = outcome.attestation
    assert schemas.violations(doc, "import-attestation/v1") == []
    assert doc["target"] == TARGET and doc["import"] == NAME
    assert doc["tree_sha256"] == import_build.tree_hash(directory / "src")
    assert doc["modules"] == [
        {"module": m, "olean_sha256": hashlib.sha256(f"olean of {m}".encode()).hexdigest()}
        for m in MODULES
    ]
    assert doc["entry_theorems"] == [{"name": ENTRY, "axioms": sorted(STANDARD)}]
    assert doc["lean_toolchain"] == "leanprover/lean4:v4.33.1" and doc["mathlib_sha"] is None
    assert doc["graph_commit"] == COMMIT and doc["network_commit"] == "0" * 40
    assert doc["image_digest"] is None and doc["runner"] == "local"
    assert doc["peak_memory_mib"] == 3 * 1024 + 1  # rounded up, never down
    # The gate's own way: unsigned here, signed in the one key step.
    assert doc["signature"]["kind"] == "none" and doc["signature"]["value"] is None


def test_the_build_gets_the_records_options_and_the_caps_cpu(tmp_path: Path) -> None:
    root, _directory = make_graph(tmp_path)
    seam = FakeSeam()
    build(tmp_path, seam, root)
    assert seam.built == [
        {
            "levels": [["Fix.Basic"], ["Fix.Order"], ["Fix.Main"]],
            "options": {"relaxedAutoImplicit": False, "maxSynthPendingDepth": 3},
            "jobs": 2,
        }
    ]


def test_the_order_is_build_replay_index_axioms(tmp_path: Path) -> None:
    root, _directory = make_graph(tmp_path)
    seam = FakeSeam()
    build(tmp_path, seam, root)
    assert seam.calls == [
        "resolve:leanprover/lean4:v4.33.1:install=False",
        "build_tree",
        "replay_each",
        "declarations",
        f"axioms:Fix.Main:{ENTRY}",
    ]


def test_every_module_is_replayed_fresh_without_mathlib_and_by_name_with_it(
    tmp_path: Path,
) -> None:
    root, _directory = make_graph(tmp_path)
    seam = FakeSeam()
    build(tmp_path, seam, root)
    # --fresh re-checks everything a module imports: the one module nothing imports covers all
    assert seam.replayed == [(("Fix.Main",), True)]
    pinned = FakeSeam()
    outcome = build(tmp_path, pinned, root, spec={"mathlib_sha": "a" * 40})
    assert pinned.replayed == [(("Fix.Basic", "Fix.Order", "Fix.Main"), False)]
    assert outcome.attestation["mathlib_sha"] == "a" * 40


def test_a_fresh_replay_takes_the_modules_nothing_imports() -> None:
    imports = {"A": set(), "B": {"A"}, "C": {"A"}, "D": set()}
    order = ["A", "D", "B", "C"]
    assert import_build.replay_targets(order, imports, fresh=True) == ["D", "B", "C"]
    assert import_build.replay_targets(order, imports, fresh=False) == order


def test_judging_reads_a_directory_no_build_call_could_write(tmp_path: Path) -> None:
    """F02-T10's rule for the import: the build call may write the build directory and its logs;
    the replay, the index and the axioms mount the judging directory read-only and nothing
    writable, and that directory is not under anything the build was handed."""
    root, _directory = make_graph(tmp_path)
    seam = FakeSeam()
    build(tmp_path, seam, root)
    work = tmp_path / "work"
    by_call = {call: (ro, rw) for call, ro, rw in seam.mounts}
    ro, rw = by_call["build_tree"]
    assert set(rw) == {work / "build", work / "logs"}
    assert set(ro) == {work / "src", work / "plan"}
    judged = tmp_path / "work.judge" / "modules"
    for call in ("declarations", f"axioms:Fix.Main:{ENTRY}"):
        ro, rw = by_call[call]
        assert rw == () and judged in ro
    # F35-T17: the replay reads the judging directory and writes one directory of its own, the
    # checkers' answers, which is empty when the call starts and is nothing the build was handed.
    ro, rw = by_call["replay_each"]
    assert judged in ro and rw == (work / "replay",) and seam.replay_scratch == work / "replay"
    handed = [*by_call["build_tree"][0], *by_call["build_tree"][1]]
    assert not any(judged.is_relative_to(p) for p in handed)
    # The graph checkout itself is never mounted: the build has its own copy of the tree.
    assert not any(p.is_relative_to(root) for _c, a, b in seam.mounts for p in (*a, *b))


def test_a_module_that_does_not_build_is_named(tmp_path: Path) -> None:
    root, _directory = make_graph(tmp_path)
    seam = FakeSeam(fail_module="Fix.Order")
    found = refusal(tmp_path, seam, root)
    assert found.code == "import-build-failed"
    assert found.details["module"] == "Fix.Order"
    assert found.details["messages"][0]["text"] == "unknown identifier 'nope'"
    assert "replay_each" not in seam.calls


def test_a_build_that_claims_success_and_left_no_olean_is_refused(tmp_path: Path) -> None:
    """The build's word is not the verdict: a module with no compiled file is not attested."""
    root, _directory = make_graph(tmp_path)
    seam = FakeSeam(leave_out="Fix.Order")
    found = refusal(tmp_path, seam, root)
    assert found.code == "import-build-failed" and found.details["module"] == "Fix.Order"
    assert "replay_each" not in seam.calls


def test_a_link_where_an_olean_should_be_is_not_taken(tmp_path: Path) -> None:
    root, _directory = make_graph(tmp_path)

    @dataclass
    class Linking(FakeSeam):
        def build_tree(self, *args: Any, **kwargs: Any) -> TreeBuild:
            result = super().build_tree(*args, **kwargs)
            olean = args[3] / "Fix" / "Main.olean"
            olean.unlink()
            olean.symlink_to(args[3] / "Fix" / "Basic.olean")
            return result

    found = refusal(tmp_path, Linking(), root)
    assert found.code == "import-build-failed" and found.details["module"] == "Fix.Main"


def test_a_module_the_kernel_rejects_is_named(tmp_path: Path) -> None:
    root, _directory = make_graph(tmp_path)
    seam = FakeSeam(reject="Fix.Order")
    found = refusal(tmp_path, seam, root, spec={"mathlib_sha": "a" * 40})
    assert found.code == "import-replay-failed" and found.details["module"] == "Fix.Order"
    assert "declarations" not in seam.calls


def test_a_replay_that_skips_a_module_is_refused(tmp_path: Path) -> None:
    root, _directory = make_graph(tmp_path)

    @dataclass
    class Skipping(FakeSeam):
        def replay_each(self, *args: Any, **kwargs: Any) -> TreeReplay:
            return TreeReplay(True, (("Fix.Basic", True, ""),))

    found = refusal(tmp_path, Skipping(), root, spec={"mathlib_sha": "a" * 40})
    assert found.code == "import-replay-failed"
    assert found.details["unreplayed"] == ["Fix.Order", "Fix.Main"]


def test_sorry_under_an_entry_theorem_is_refused_by_name(tmp_path: Path) -> None:
    root, directory = make_graph(tmp_path)
    seam = FakeSeam(axioms_of={ENTRY: STANDARD | {"sorryAx"}})
    found = refusal(tmp_path, seam, root)
    assert found.code == "import-sorry"
    assert found.details == {"entry_theorem": ENTRY, "axiom": "sorryAx"}
    assert ENTRY in found.message
    assert not (directory / "attestation.json").exists()


@pytest.mark.parametrize("axiom", ["Fix.cheat", "Lean.ofReduceBool"])
def test_a_foreign_axiom_is_refused_naming_the_theorem_and_the_axiom(
    tmp_path: Path, axiom: str
) -> None:
    """native_decide's axiom is foreign too: an import has no waiver path."""
    root, _directory = make_graph(tmp_path)
    seam = FakeSeam(axioms_of={ENTRY: STANDARD | {axiom}})
    found = refusal(tmp_path, seam, root)
    assert found.code == "import-axiom-foreign"
    assert found.details["entry_theorem"] == ENTRY and found.details["axiom"] == axiom
    assert ENTRY in found.message and axiom in found.message


def test_an_entry_theorem_no_module_declares_is_refused(tmp_path: Path) -> None:
    root, directory = make_graph(tmp_path)
    write_record(directory, entry_theorems=["Fix.not_there"])
    found = refusal(tmp_path, FakeSeam(), root)
    assert found.code == "import-entry-missing"
    assert found.details["entry_theorem"] == "Fix.not_there"


def test_unreadable_axioms_are_a_refusal_not_an_empty_list(tmp_path: Path) -> None:
    root, _directory = make_graph(tmp_path)
    seam = FakeSeam(axioms_of={"something.else": STANDARD})
    assert refusal(tmp_path, seam, root).code == "axioms-unreadable"


def test_an_index_that_cannot_be_read_is_a_refusal(tmp_path: Path) -> None:
    root, _directory = make_graph(tmp_path)
    seam = FakeSeam(index=MetaprogramResult(ok=False, exit_code=1, output="boom"))
    assert refusal(tmp_path, seam, root).code == "import-declarations-failed"
    foreign = rows()
    foreign[0]["module"] = "Mathlib.Data.Nat.Basic"
    seam = FakeSeam(index=MetaprogramResult(ok=True, doc={"ok": True, "declarations": foreign}))
    assert refusal(tmp_path, seam, root).code == "import-declarations-failed"


def test_the_caps_refusals_say_which_cap(tmp_path: Path) -> None:
    root, _directory = make_graph(tmp_path)
    killed = FakeSeam(raises=sandbox.MemoryExceeded(["sh"], 600, 4096))
    found = refusal(tmp_path, killed, root)
    assert found.code == "memory-exceeded" and found.details["memory_mib"] == 4096
    slow = FakeSeam(raises=subprocess.TimeoutExpired(["sh"], 600))
    assert refusal(tmp_path, slow, root).code == "timeout"


def test_the_job_is_not_bound_by_step3_caps(tmp_path: Path) -> None:
    """R4: the spec allows 300 s and 2 cores; the job is given its own."""
    root, _directory = make_graph(tmp_path)
    seam = FakeSeam()
    build(tmp_path, seam, root, caps=sandbox.Caps(cpu=4, memory_mib=14336, wallclock_s=18000))
    assert seam.built[0]["jobs"] == 4
    assert (import_build.DEFAULT_WALLCLOCK_S, import_build.DEFAULT_MEMORY_MIB) == (18000, 14336)


def test_the_image_digest_is_named_only_for_an_image_pinned_by_digest(tmp_path: Path) -> None:
    root, _directory = make_graph(tmp_path)
    ref = "ghcr.io/owner/opn-gate@sha256:" + "d" * 64
    assert build(tmp_path, FakeSeam(), root, image=ref).attestation["image_digest"] == (
        "sha256:" + "d" * 64
    )
    assert (
        build(tmp_path, FakeSeam(), root, image="opn-gate:tag").attestation["image_digest"] is None
    )


# --- the declaration index ------------------------------------------------------------------------


def test_the_index_is_sorted_and_validates(tmp_path: Path) -> None:
    root, directory = make_graph(tmp_path)
    outcome = build(tmp_path, FakeSeam(), root)
    doc = outcome.declarations
    assert schemas.violations(doc, "declarations/v1") == []
    assert doc["tree_sha256"] == import_build.tree_hash(directory / "src")
    assert [d["name"] for d in doc["declarations"]] == ["Fix.double", ENTRY]
    assert doc["declarations"][1]["uses"] == ["Fix.double_eq", "Fix.le_double"]


def test_a_statement_past_the_schemas_cap_is_cut_and_marked(tmp_path: Path) -> None:
    root, _directory = make_graph(tmp_path)
    long = rows()
    long[0]["statement"] = "x" * 30000
    seam = FakeSeam(index=MetaprogramResult(ok=True, doc={"ok": True, "declarations": long}))
    statement = build(tmp_path, seam, root).declarations["declarations"][1]["statement"]
    assert len(statement) == import_build.STATEMENT_MAX
    assert statement.endswith(import_build.TRUNCATED)


def test_write_leaves_the_two_files_beside_the_record(tmp_path: Path) -> None:
    root, directory = make_graph(tmp_path)
    outcome = build(tmp_path, FakeSeam(), root)
    written = import_build.write(root, outcome)
    assert written == [directory / "attestation.json", directory / "declarations.json"]
    assert schemas.load_json(written[0], "import-attestation/v1") == outcome.attestation
    assert schemas.load_json(written[1], "declarations/v1") == outcome.declarations


# --- the cache ----------------------------------------------------------------------------------


def test_the_oleans_are_published_under_the_tree_hash(tmp_path: Path) -> None:
    root, _directory = make_graph(tmp_path)
    outcome = build(tmp_path, FakeSeam(), root)
    doc = outcome.attestation
    prefix = outcome.cache_prefix
    assert prefix.startswith(f"{TARGET}/imports/{NAME}/{doc['tree_sha256']}/")
    store = MemoryStore()
    keys = import_build.upload(store, prefix, outcome.manifest, outcome.archives)
    assert keys[-1] == f"{prefix}/manifest.json" and set(keys) == set(store.objects)
    manifest = json.loads(store.objects[f"{prefix}/manifest.json"])
    assert manifest["tree_sha256"] == doc["tree_sha256"]
    for part in manifest["archives"]:
        data = store.objects[f"{prefix}/{part['name']}"]
        assert hashlib.sha256(data).hexdigest() == part["sha256"] and len(data) == part["bytes"]
    # Each module's olean in the cache is the file the attestation's hash is of.
    attested = {m["module"]: m["olean_sha256"] for m in doc["modules"]}
    for module, entry in manifest["modules"].items():
        assert entry["olean_sha256"] == attested[module]
        rel = module_output_path(module, ".olean").as_posix()
        assert entry["files"][rel] == attested[module]


def test_a_rebuild_at_another_pin_sits_beside_the_first(tmp_path: Path) -> None:
    root, _directory = make_graph(tmp_path)
    first = build(tmp_path, FakeSeam(), root).cache_prefix
    second = build(tmp_path, FakeSeam(), root, spec={"mathlib_sha": "b" * 40}).cache_prefix
    assert first != second and first.rsplit("/", 1)[0] == second.rsplit("/", 1)[0]


def test_a_large_tree_is_packed_in_parts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root, _directory = make_graph(tmp_path)
    monkeypatch.setattr(import_build, "PART_BYTES", 20)
    outcome = build(tmp_path, FakeSeam(), root)
    assert sorted(outcome.archives) == [f"oleans-00{i}.tar.gz" for i in range(3)]
    again = build(tmp_path, FakeSeam(), root)
    assert again.archives == outcome.archives  # no clock in an archive


def test_a_packed_cache_is_held_to_its_manifest_before_upload(tmp_path: Path) -> None:
    root, _directory = make_graph(tmp_path)
    outcome = build(tmp_path, FakeSeam(), root)
    packed = tmp_path / "packed"
    import_build.save_packed(packed, outcome.manifest, outcome.archives)
    manifest, raw, archives = import_build.load_packed(packed)
    assert raw == outcome.manifest and archives == outcome.archives
    assert import_build.cache_prefix(manifest) == outcome.cache_prefix
    (packed / "oleans-000.tar.gz").write_bytes(b"not what was packed")
    with pytest.raises(ValueError, match="does not hash"):
        import_build.load_packed(packed)


# --- the plans (what the real seam hands to sh) ---------------------------------------------------


def test_the_build_plan_quotes_every_word_and_batches_by_jobs() -> None:
    script, order = toolchain.tree_build_plan(
        ["/opt/elan/bin/elan", "run", "tc", "lean"],
        Path("/w/src"),
        [["A", "B", "C"], ["D'"]],
        Path("/w/build"),
        Path("/w/logs"),
        options={"relaxedAutoImplicit": False, "maxSynthPendingDepth": 3, "weak.x": "a b"},
        jobs=2,
        cgroup=True,
    )
    assert order == ["A", "B", "C", "D'"]
    lines = script.splitlines()
    assert lines[1] == "read -r NONCE"  # the nonce is read before any Lean runs
    assert "-DmaxSynthPendingDepth=3 -DrelaxedAutoImplicit=false '-Dweak.x=a b'" in script
    assert "-DmaxHeartbeats" not in script  # the record's options and no other
    starts = [i for i, ln in enumerate(lines) if ln.startswith("one ")]
    waits = [i for i, ln in enumerate(lines) if ln == "wait"]
    assert len(starts) == 4 and len(waits) == 3  # A B | C | D'
    assert waits[0] == starts[1] + 1 and waits[1] == starts[2] + 1
    assert "'D'\"'\"'.lean'" in script  # a quote in a module name reaches sh quoted
    assert "/sys/fs/cgroup/memory.peak" in script
    host, _ = toolchain.tree_build_plan(
        ["lean"], Path("/s"), [["A"]], Path("/b"), Path("/l"), options={}, jobs=1, cgroup=False
    )
    assert "/sys/fs/cgroup" not in host  # a host's cgroup is not the call's


def test_the_replay_plan_is_one_leanchecker_per_module() -> None:
    script = toolchain.tree_replay_plan(
        ["elan", "run", "tc"], ["Fix.Basic", "Fix.Main"], fresh=False, cgroup=False
    )
    checks = [ln for ln in script.splitlines() if "leanchecker" in ln]
    assert checks == [
        "one 0 elan run tc leanchecker Fix.Basic",
        "one 1 elan run tc leanchecker Fix.Main",
    ]
    # One at a time unless the caller says otherwise: each start is followed by its own wait.
    lines = script.splitlines()
    assert [lines[lines.index(check) + 1] for check in checks] == ["wait", "wait"]
    fresh = toolchain.tree_replay_plan(
        ["elan", "run", "tc"], ["Fix.Main"], fresh=True, cgroup=False
    )
    assert "leanchecker --fresh Fix.Main" in fresh
    quoted = toolchain.tree_replay_plan(["elan"], ["D'"], fresh=False, cgroup=False)
    assert "'D'\"'\"''" in quoted  # a quote in a module name reaches sh quoted


# F35-T15: the replay of a real development (592 modules, each a process that first loads the
# pinned Mathlib) ran one process after another on a four-core runner. One process per module is
# F02-T7's rule; one at a time never was.

FAKE_ELAN = """\
#!/bin/sh
# elan run <toolchain> leanchecker [--fresh] <module>: a stand-in that says what it was asked,
# waits until $NEED checkers are alive at once (or gives up), and rejects the module $REJECT.
shift 3
[ "$1" = "--fresh" ] && shift
mod="$1"
: > "$MEET/$mod"
n=0
while [ "$(ls "$MEET" | wc -l)" -lt "$NEED" ] && [ "$n" -lt 100 ]; do sleep 0.05; n=$((n + 1)); done
[ "$(ls "$MEET" | wc -l)" -ge "$NEED" ] || { echo "alone: $mod"; exit 3; }
printf 'replayed %s threads=%s' "$mod" "${LEAN_NUM_THREADS:-unset}"
[ "$mod" = "$REJECT" ] && { echo; echo "kernel: rejected $mod"; exit 1; }
[ "$mod" = "$KILL" ] && kill -9 $$
exit 0
"""


def replay_with_fake_elan(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    modules: list[str],
    *,
    jobs: int,
    need: int,
    reject: str = "",
    kill: str = "",
    scratch: Path | None = None,
) -> TreeReplay:
    """``LocalToolchain.replay_each`` over a stand-in ``elan``: the plan is the real one and sh
    runs it; only the checker is not Lean."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    elan = tmp_path / "elan"
    elan.write_text(FAKE_ELAN, encoding="utf-8")
    elan.chmod(0o755)
    meet = tmp_path / "meet"
    meet.mkdir()
    monkeypatch.setenv("MEET", str(meet))
    monkeypatch.setenv("NEED", str(need))
    monkeypatch.setenv("REJECT", reject)
    monkeypatch.setenv("KILL", kill)
    tc = ResolvedToolchain("tc", "4.33.1", "0" * 40, tmp_path / "lib")
    seam = toolchain.LocalToolchain(elan, tmp_path / "bin", tmp_path / "mathlib")
    return seam.replay_each(
        tc,
        modules,
        [tmp_path / "oleans"],
        tmp_path / "plan",
        fresh=False,
        jobs=jobs,
        scratch=scratch,
    )


def test_the_replay_runs_jobs_checkers_at_a_time_and_answers_in_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Three checkers must be alive at once for any to pass: true of ``jobs=3`` and of nothing
    less. Each module's answer is its own process's output, in the modules' order."""
    modules = ["A", "B.C", "D", "E", "F", "G"]
    done = replay_with_fake_elan(tmp_path, monkeypatch, modules, jobs=3, need=3)
    assert done.ok, done.replayed
    assert [(m, ok, out.split()[:2]) for m, ok, out in done.replayed] == [
        (m, True, ["replayed", m]) for m in modules
    ]


def test_a_parallel_replay_stops_at_the_first_module_the_kernel_rejects(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    modules = ["A", "B", "C", "D", "E", "F"]
    done = replay_with_fake_elan(tmp_path, monkeypatch, modules, jobs=2, need=2, reject="C")
    assert not done.ok
    assert [(m, ok) for m, ok, _out in done.replayed] == [("A", True), ("B", True), ("C", False)]
    assert "kernel: rejected C" in done.replayed[-1][2]
    # Nothing past the batch that failed was started.
    assert sorted(p.name for p in (tmp_path / "meet").iterdir()) == ["A", "B", "C", "D"]


def test_one_job_is_one_checker_at_a_time(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    done = replay_with_fake_elan(tmp_path, monkeypatch, ["A", "B"], jobs=1, need=1)
    assert done.ok and [m for m, _ok, _out in done.replayed] == ["A", "B"]


# F35-T16: what the first Mathlib run found. A module that has sub-modules (the main file of
# Erdős 964 beside its 174) cannot be replayed alone: without --fresh leanchecker replays every
# module the name is a prefix of, all at once in one process, and each after the first has to
# copy the library's oleans instead of mapping them. The process was killed at 14 GiB, and the
# kill was reported as "the kernel replay rejected ErdosProblems.Erdos964".


def test_every_checker_holds_one_environment_at_a_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each checker is told to run one task at a time (LEAN_NUM_THREADS=1), so a name that is
    a prefix of other modules replays them one after another in its process, never together."""
    done = replay_with_fake_elan(tmp_path, monkeypatch, ["P", "P.A", "P.B"], jobs=2, need=1)
    assert done.ok
    assert [out.split()[-1] for _m, _ok, out in done.replayed] == ["threads=1"] * 3


def test_a_checker_that_is_killed_is_told_apart_from_a_module_the_kernel_rejects(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    done = replay_with_fake_elan(tmp_path, monkeypatch, ["A", "B"], jobs=1, need=1, kill="B")
    assert not done.ok and done.exit_codes == (0, 137)
    rejected = replay_with_fake_elan(
        tmp_path / "again", monkeypatch, ["A", "B"], jobs=1, need=1, reject="B"
    )
    assert rejected.exit_codes == (0, 1)


def test_a_killed_replay_is_refused_as_a_kill_naming_the_cap_not_as_a_rejection(
    tmp_path: Path,
) -> None:
    root, _directory = make_graph(tmp_path)

    @dataclass
    class Killed(FakeSeam):
        def replay_each(self, *args: Any, **kwargs: Any) -> TreeReplay:
            done = (("Fix.Basic", True, ""), ("Fix.Order", False, "Killed"))
            return TreeReplay(False, done, exit_codes=(0, 137))

    found = refusal(tmp_path, Killed(), root, spec={"mathlib_sha": "a" * 40})
    # The build's precedent (a killed `lean` is import-build-failed, said as a kill): one code,
    # and words that do not accuse the module.
    assert found.code == "import-replay-failed"
    assert "killed" in found.message and "rejected" not in found.message
    assert found.details["module"] == "Fix.Order" and found.details["exit_code"] == 137
    assert found.details["memory_mib"] == CAPS.memory_mib


# F35-T17: what CI's docker tier found in T15. The plan kept each checker's answer in a
# `mktemp -d` directory, and a sandbox call has no temp directory it may count on: the sandbox
# copies its mounts in with their parent directories, so a work directory under /tmp (pytest's,
# on Linux) leaves /tmp root-owned and unwritable to the call's user. The plan died at its first
# line and the replay answered for nothing. The rehearsal on Mathlib ran under the runner's own
# temp directory and never saw it.


def test_the_replay_answers_where_the_call_has_no_temp_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With nowhere for ``mktemp`` to make a directory (here: a ``mktemp`` that fails, first on
    the path), the answers go to the directory the caller names and mounts writable."""
    shadow = tmp_path / "no-temp"
    shadow.mkdir()
    (shadow / "mktemp").write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    (shadow / "mktemp").chmod(0o755)
    monkeypatch.setenv("PATH", f"{shadow}{os.pathsep}{os.environ['PATH']}")
    answers = tmp_path / "answers"
    done = replay_with_fake_elan(
        tmp_path, monkeypatch, ["A", "B", "C"], jobs=2, need=1, scratch=answers
    )
    assert done.ok, done
    assert [m for m, _ok, _out in done.replayed] == ["A", "B", "C"]
    assert sorted(p.name for p in answers.iterdir()) == [
        "0.code",
        "0.out",
        "1.code",
        "1.out",
        "2.code",
        "2.out",
    ]


def test_the_import_build_replays_at_the_caps_cpu(tmp_path: Path) -> None:
    root, _directory = make_graph(tmp_path)
    seam = FakeSeam()
    build(tmp_path, seam, root)
    assert seam.replay_jobs == 2  # CAPS.cpu, as the build's jobs are


# --- the command ----------------------------------------------------------------------------------


def run_cli(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    seam: FakeSeam,
    argv: list[str],
) -> tuple[int, dict[str, Any]]:
    monkeypatch.setattr(cli, "_import_seam", lambda *a, **k: (seam, None))
    code = cli.main(argv)
    out = capsys.readouterr().out
    return code, json.loads(out)


def test_the_command_writes_the_attestation_and_the_index(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root, directory = make_graph(tmp_path)
    commit = commit_all(root)
    out = tmp_path / "out"
    code, report = run_cli(
        monkeypatch,
        capsys,
        FakeSeam(),
        [
            "import-build",
            "--graph",
            str(root),
            "--target",
            TARGET,
            "--name",
            NAME,
            "--out",
            str(out),
        ],
    )
    assert code == cli.EXIT_PASS, report
    assert report["ok"] is True and report["modules"] == 3 and report["graph_commit"] == commit
    assert report["written"] == [
        f"targets/{TARGET}/imports/{NAME}/attestation.json",
        f"targets/{TARGET}/imports/{NAME}/declarations.json",
    ]
    assert report["caps"] == {"cpu": 4.0, "memory_mib": 14336, "wallclock_s": 18000}
    doc = schemas.load_json(directory / "attestation.json", "import-attestation/v1")
    assert doc["graph_commit"] == commit and doc["signature"]["kind"] == "none"
    assert schemas.load_json(directory / "declarations.json", "declarations/v1")
    assert report["cache"]["uploaded"] is False
    assert (out / "cache" / "manifest.json").is_file()


def test_the_command_reports_a_refusal_and_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root, directory = make_graph(tmp_path)
    commit_all(root)
    seam = FakeSeam(axioms_of={ENTRY: STANDARD | {"sorryAx"}})
    code, report = run_cli(
        monkeypatch,
        capsys,
        seam,
        ["import-build", "--graph", str(root), "--target", TARGET, "--name", NAME],
    )
    assert code == cli.EXIT_FAIL
    assert report["ok"] is False and report["refused"]["code"] == "import-sorry"
    assert not (directory / "attestation.json").exists()
    assert not (directory / "declarations.json").exists()


def test_the_key_step_signs_an_import_attestation_as_it_signs_any(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """C8: one mechanism. ``opn-gate sign`` reads the gate key from the environment, signs the
    record's bytes without its signature block, and keeps the seal time."""
    root, _directory = make_graph(tmp_path)
    outcome = build(tmp_path, FakeSeam(), root)
    unsigned = tmp_path / "attestation.json"
    unsigned.write_bytes(schemas.canonical_json(outcome.attestation))
    key = tmp_path / "gate"
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)], check=True)
    monkeypatch.setenv("OPN_GATE_SIGNING_KEY", key.read_text())
    signed_path = tmp_path / "signed.json"
    code = cli.main(
        [
            "sign",
            "--attestation",
            str(unsigned),
            "--public-key",
            str(key.with_suffix(".pub")),
            "--out",
            str(signed_path),
        ]
    )
    capsys.readouterr()
    assert code == cli.EXIT_PASS
    signed = schemas.load_json(signed_path, "import-attestation/v1")
    assert signed["signature"]["kind"] == "gate"
    assert signed["signature"]["timestamp"] == outcome.attestation["signature"]["timestamp"]
    public = key.with_suffix(".pub").read_text()
    assert postmergemod.verify(signed, public, signer.SshKeygenSigner())
    tampered = {**signed, "tree_sha256": "0" * 64}
    assert not postmergemod.verify(tampered, public, signer.SshKeygenSigner())


# --- lean tier: the real toolchain on the fixture development (AC2) ----------------------------


def real_build(
    tmp_path: Path, real_toolchain: toolchain.LocalToolchain, lean_pkg: Path, root: Path
) -> import_build.Outcome:
    seam = toolchain.LocalToolchain(real_toolchain.elan, lean_pkg)
    spec = schemas.load_json(root / "targets" / TARGET / "gate-spec.json", "gate-spec/v1")
    return import_build.run(
        root,
        TARGET,
        NAME,
        seam,
        tmp_path / "work",
        spec=spec,
        graph_commit=COMMIT,
        runner=config.load().runner,
        caps=sandbox.Caps(cpu=2, memory_mib=4096, wallclock_s=900),
    )


@pytest.mark.lean
def test_real_build_attests_every_olean_and_indexes_every_declaration(
    tmp_path: Path, real_toolchain: toolchain.LocalToolchain, lean_pkg: Path
) -> None:
    root, directory = make_graph(tmp_path)
    outcome = real_build(tmp_path, real_toolchain, lean_pkg, root)
    doc = outcome.attestation
    assert schemas.violations(doc, "import-attestation/v1") == []
    # Every module's olean hash, and each is the hash of the file the build really left.
    assert [m["module"] for m in doc["modules"]] == MODULES
    for row in doc["modules"]:
        olean = tmp_path / "work.judge" / "modules" / module_output_path(row["module"], ".olean")
        assert hashlib.sha256(olean.read_bytes()).hexdigest() == row["olean_sha256"]
        built = tmp_path / "work" / "build" / module_output_path(row["module"], ".olean")
        assert built.read_bytes() == olean.read_bytes()
    (entry,) = doc["entry_theorems"]
    assert entry["name"] == ENTRY
    assert set(entry["axioms"]) <= STANDARD and "sorryAx" not in entry["axioms"]
    assert doc["peak_memory_mib"] > 0
    assert outcome.peak_memory_source == "largest child process (rusage)"

    index = outcome.declarations
    assert schemas.violations(index, "declarations/v1") == []
    by_name = {d["name"]: d for d in index["declarations"]}
    # Every declaration a person wrote, the private one under the name the environment gives
    # it; no constructor, field, recursor or `_proof_1`.
    private = "_private.Fix.Order.0.Fix.step"
    assert sorted(by_name) == sorted(
        [
            "Fix.double",
            "Fix.Pt",
            "Fix.double_eq",
            private,
            "Fix.le_double",
            "Fix.instInhabitedPt",
            ENTRY,
        ]
    )
    kinds = {name: d["kind"] for name, d in by_name.items()}
    assert kinds == {
        "Fix.double": "definition",
        "Fix.Pt": "structure",
        "Fix.double_eq": "theorem",
        private: "theorem",
        "Fix.le_double": "theorem",
        "Fix.instInhabitedPt": "instance",
        ENTRY: "theorem",
    }
    # Line ranges are the declaration's own lines in its source file, doc comment included.
    for name, d in by_name.items():
        source = (directory / "src" / module_output_path(d["module"], ".lean")).read_text()
        first, last = d["lines"]
        text = source.splitlines()[first - 1 : last]
        short = name.rsplit(".", 1)[-1]
        if d["kind"] != "instance":
            assert any(short in line for line in text), (name, text)
    assert by_name["Fix.double"]["lines"] == [3, 4]
    assert by_name[ENTRY]["lines"] == [6, 8] and by_name[ENTRY]["module"] == "Fix.Main"
    assert by_name["Fix.Pt"]["lines"] == [6, 8]
    # Statements as `#check` prints them, with the libraries' notation.
    assert by_name[ENTRY]["statement"] == "∀ (n : Nat), n ≤ 2 * n"
    assert by_name["Fix.double_eq"]["statement"] == "∀ (n : Nat), Fix.double n = 2 * n"
    assert outcome.unprinted == 0
    # Uses: the listed declarations of the import the term reaches, auxiliaries looked through.
    assert by_name[ENTRY]["uses"] == ["Fix.double", "Fix.double_eq", "Fix.le_double"]
    assert by_name["Fix.le_double"]["uses"] == ["Fix.double", private]
    assert by_name["Fix.instInhabitedPt"]["uses"] == ["Fix.Pt"]
    assert by_name["Fix.double"]["uses"] == []


@pytest.mark.lean
def test_real_sorry_in_an_entry_theorems_closure_is_refused(
    tmp_path: Path, real_toolchain: toolchain.LocalToolchain, lean_pkg: Path
) -> None:
    """The sorry is in a private lemma two modules below the entry theorem; the build succeeds
    (Lean only warns), and the walk of the theorem's constants finds it."""
    root, _directory = make_graph(tmp_path, {**FILES, "Fix/Order.lean": ORDER_SORRY})
    with pytest.raises(import_build.ImportBuildError) as caught:
        real_build(tmp_path, real_toolchain, lean_pkg, root)
    found = caught.value.diagnostic
    assert found.code == "import-sorry" and found.details["entry_theorem"] == ENTRY


@pytest.mark.lean
def test_real_foreign_axiom_is_refused_by_name(
    tmp_path: Path, real_toolchain: toolchain.LocalToolchain, lean_pkg: Path
) -> None:
    root, _directory = make_graph(tmp_path, {**FILES, "Fix/Order.lean": ORDER_AXIOM})
    with pytest.raises(import_build.ImportBuildError) as caught:
        real_build(tmp_path, real_toolchain, lean_pkg, root)
    found = caught.value.diagnostic
    assert found.code == "import-axiom-foreign"
    assert found.details["entry_theorem"] == ENTRY and found.details["axiom"] == "Fix.cheat"


@pytest.mark.lean
def test_real_module_that_does_not_compile_is_named_with_leans_message(
    tmp_path: Path, real_toolchain: toolchain.LocalToolchain, lean_pkg: Path
) -> None:
    broken = MAIN.replace("exact le_double n", "exact no_such_lemma n")
    root, _directory = make_graph(tmp_path, {**FILES, "Fix/Main.lean": broken})
    with pytest.raises(import_build.ImportBuildError) as caught:
        real_build(tmp_path, real_toolchain, lean_pkg, root)
    found = caught.value.diagnostic
    assert found.code == "import-build-failed" and found.details["module"] == "Fix.Main"
    assert any("no_such_lemma" in m["text"] for m in found.details["messages"])


@pytest.mark.lean
def test_real_options_reach_lean(
    tmp_path: Path, real_toolchain: toolchain.LocalToolchain, lean_pkg: Path
) -> None:
    """Plain `lean` binds an unbound `p` by itself (autoImplicit is on by default); the same
    file is refused when the record turns that off, so the record's option reached the compiler."""
    files = {
        **FILES,
        "Fix/Basic.lean": FILES["Fix/Basic.lean"].replace(
            "end Fix", "def auto (h : p) : p := h\n\nend Fix"
        ),
    }
    root, directory = make_graph(tmp_path, files, options={"autoImplicit": False})
    with pytest.raises(import_build.ImportBuildError) as caught:
        real_build(tmp_path, real_toolchain, lean_pkg, root)
    found = caught.value.diagnostic
    assert found.code == "import-build-failed" and found.details["module"] == "Fix.Basic"
    write_record(directory, options={})
    outcome = real_build(tmp_path, real_toolchain, lean_pkg, root)
    assert "Fix.auto" in {d["name"] for d in outcome.declarations["declarations"]}


@pytest.mark.lean
def test_real_command_end_to_end(
    tmp_path: Path,
    real_toolchain: toolchain.LocalToolchain,
    lean_pkg: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("OPN_LEAN_PKG_BIN", str(lean_pkg))
    root, directory = make_graph(tmp_path)
    commit = commit_all(root)
    code = cli.main(
        [
            "import-build",
            "--graph",
            str(root),
            "--target",
            TARGET,
            "--name",
            NAME,
            "--out",
            str(tmp_path / "out"),
            "--wallclock-s",
            "900",
        ]
    )
    report = json.loads(capsys.readouterr().out)
    assert code == cli.EXIT_PASS, report
    doc = schemas.load_json(directory / "attestation.json", "import-attestation/v1")
    assert doc["graph_commit"] == commit and len(doc["modules"]) == 3
    assert report["peak_memory_source"] == "largest child process (rusage)"
    manifest, _raw, archives = import_build.load_packed(tmp_path / "out" / "cache")
    assert set(manifest["modules"]) == set(MODULES) and archives


@pytest.mark.lean
def test_real_prefix_replay_of_a_module_with_submodules_answers_for_each(
    tmp_path: Path, real_toolchain: toolchain.LocalToolchain, pinned: ResolvedToolchain
) -> None:
    """F35-T16: the real checker, without ``--fresh`` (what a Mathlib-pinned import gets), on a
    module that has sub-modules: ``leanchecker Top`` replays ``Top.A`` and ``Top.B`` with it, in
    one process, one at a time under the plan's ``LEAN_NUM_THREADS=1``. Each module is still
    asked for by name and each answers. (The memory this saves shows only on Mathlib: the
    rehearsal in CI is that measurement.)"""
    src, build = tmp_path / "src", tmp_path / "build"
    (src / "Top").mkdir(parents=True)
    (src / "Top" / "A.lean").write_text("theorem Top.A.one : 1 + 1 = 2 := rfl\n")
    (src / "Top" / "B.lean").write_text("import Top.A\n\ntheorem Top.B.two : 2 + 2 = 4 := rfl\n")
    (src / "Top.lean").write_text(
        "import Top.A\nimport Top.B\n\ntheorem Top.all : True := trivial\n"
    )
    built = real_toolchain.build_tree(
        pinned,
        src,
        [["Top.A"], ["Top.B"], ["Top"]],
        build,
        plan=tmp_path / "plan",
        logs=tmp_path / "logs",
        options={},
        jobs=2,
    )
    assert built.ok, built.modules
    modules = ["Top.A", "Top.B", "Top"]
    done = real_toolchain.replay_each(
        pinned, modules, [build], tmp_path / "plan", fresh=False, jobs=2
    )
    assert done.ok, done.replayed
    assert [m for m, _ok, _out in done.replayed] == modules and done.exit_codes == (0, 0, 0)
    assert "LEAN_NUM_THREADS=1" in (tmp_path / "plan" / "replay.sh").read_text()
