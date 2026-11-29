"""F35-T5 (F35-R6; AC3; D-4 v3.53): a node whose proof names a theorem of an imported
development, at steps 2, 3, 4 and 8.

Fast tier: the propositional fixture holding T4's three-module development as an import, a node
that lists it, and the fake seam. Lean tier (``-m lean``): the import built by the real
toolchain, then the node's one-line proof gated against the oleans that build published. Docker
tier (``-m docker``): the same through the step-3 sandbox, where the staged oleans have to reach
the container.
"""

from __future__ import annotations

import gzip
import hashlib
import io
import tarfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from fakes import LIBRARY_CONSTANTS, FakeToolchain, used_constants_result
from harness import TARGET, TUTORIAL
from import_build_support import ENTRY, MODULES, NAME
from import_proof_support import (
    CACHE_URL,
    NODE,
    PROOF_BODY,
    add_import,
    add_node,
    context,
    graph,
    proof_text,
    publish,
    set_spec,
)
from test_import_build import CAPS, COMMIT, FakeSeam

from opn_gate import (
    attestation,
    cache,
    cli,
    defs,
    import_build,
    layout,
    paths,
    pipeline,
    sandbox,
    schemas,
    toolchain,
)
from opn_gate.objectstore import MemoryStore
from opn_gate.paths import Change
from opn_gate.steps import paths_step
from opn_gate.steps.base import RunContext
from opn_gate.toolchain import module_output_path

OTHER = "other"
OTHER_FILES = {"Other/Basic.lean": "theorem Other.trivially : True := trivial\n"}
MATHLIB = "a" * 40
#: What step 8 reads off the one-line proof: the entry theorem, from the import's module.
IMPORT_CONSTANTS = used_constants_result([(ENTRY, "Fix.Main"), *LIBRARY_CONSTANTS])


def fake_build(tmp_path: Path, root: Path, name: str = NAME) -> import_build.Outcome:
    spec = schemas.load_json(layout.gate_spec_path(root, TARGET), "gate-spec/v1")
    return import_build.run(
        root,
        TARGET,
        name,
        FakeSeam(),
        tmp_path / f"import-work-{name}",
        spec=spec,
        graph_commit=COMMIT,
        runner="local",
        caps=CAPS,
    )


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch) -> MemoryStore:
    """The olean cache every run reads, in memory; the spec's URL is what opens it."""
    memory = MemoryStore()

    def open_store(url: str) -> MemoryStore:
        assert url == CACHE_URL
        return memory

    monkeypatch.setattr(cache, "open_store", open_store)
    return memory


def attested(
    tmp_path: Path, store: MemoryStore, *, imports: list[str] | None = None, **spec: Any
) -> tuple[Path, Path, import_build.Outcome]:
    """The fixture graph with the import built, attested and cached, and a node that lists
    ``imports`` (the import, unless told otherwise). Answers the root, the node, the build."""
    root = graph(tmp_path)
    if spec:
        set_spec(root, **spec)
    add_import(root)
    outcome = fake_build(tmp_path, root)
    publish(root, outcome, store)
    node_dir = add_node(root, imports=[NAME] if imports is None else imports)
    return root, node_dir, outcome


def submit(node_dir: Path, **kwargs: Any) -> None:
    (node_dir / "Proof.lean").write_text(proof_text(node_dir, **kwargs), encoding="utf-8")


def run(ctx: RunContext) -> pipeline.Verdict:
    return pipeline.run_submission(ctx)


def code_of(verdict: pipeline.Verdict) -> str | None:
    return verdict.diagnostic.code if verdict.diagnostic is not None else None


def repacked(archive: bytes, replace: dict[str, bytes]) -> bytes:
    """``archive`` with the members ``replace`` names given other bytes."""
    raw = io.BytesIO()
    with (
        tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as old,
        tarfile.open(fileobj=raw, mode="w", format=tarfile.PAX_FORMAT) as new,
    ):
        for member in old.getmembers():
            fh = old.extractfile(member)
            assert fh is not None
            data = replace.get(member.name, fh.read())
            info = tarfile.TarInfo(member.name)
            info.size = len(data)
            new.addfile(info, io.BytesIO(data))
    return gzip.compress(raw.getvalue(), mtime=0)


# --- the pass (AC3's first clause) ---------------------------------------------------------------


def test_a_one_line_proof_naming_the_entry_theorem_passes_with_the_use_recorded(
    tmp_path: Path, store: MemoryStore
) -> None:
    root, node_dir, outcome = attested(tmp_path, store)
    submit(node_dir)
    fake = FakeToolchain(constants=IMPORT_CONSTANTS)
    ctx = context(tmp_path, root, toolchain=fake)
    verdict = run(ctx)
    assert verdict.verdict == "pass", verdict.as_dict()
    assert [(s.step, s.result) for s in verdict.steps] == [
        (n, "pass") for n in (1, 2, 4, 5, 6, 7, 8)
    ]
    # Steps 3 and 4: every attested olean is where the node's build finds it, and where the
    # judging calls read it, byte for byte what the attestation names.
    for row in outcome.attestation["modules"]:
        rel = module_output_path(row["module"], ".olean")
        for where in (ctx.workdir / "build", tmp_path / "work.judge" / "modules"):
            assert hashlib.sha256((where / rel).read_bytes()).hexdigest() == row["olean_sha256"]
    # The node's own modules are built; no module of the import is compiled in a node's run.
    built = [c for c in fake.calls if c.startswith("elaborate:")]
    assert f"elaborate:{layout.node_module(NODE, 'Proof')}" in built
    assert not [c for c in built if c.startswith("elaborate:Fix")]
    # Step 8 and the record: the import's constant, and the attestation the run rested on.
    doc = attestation.build(ctx, verdict, graph_commit=None)
    assert doc["schema"] == "attestation/v9"
    attestation_file = import_build.import_dir(root, TARGET, NAME) / "attestation.json"
    assert doc["imports"] == [
        {
            "name": NAME,
            "tree_sha256": outcome.attestation["tree_sha256"],
            "attestation_sha256": hashlib.sha256(attestation_file.read_bytes()).hexdigest(),
            "used": [ENTRY],
        }
    ]
    assert doc["footprint"] == {"nodes": []}


def test_with_mathlib_pinned_the_imports_modules_are_staged_and_never_replayed(
    tmp_path: Path, store: MemoryStore
) -> None:
    """D-4 v3.53: the replay covers the graph's own modules and takes the import's as its
    attestation left them, the standing Mathlib's compiled modules have."""
    root, node_dir, _outcome = attested(tmp_path, store, mathlib_sha=MATHLIB)
    submit(node_dir)
    fake = FakeToolchain(constants=IMPORT_CONSTANTS)
    verdict = run(context(tmp_path, root, toolchain=fake))
    assert verdict.verdict == "pass", verdict.as_dict()
    replayed = [m for modules, _fresh in fake.replays for m in modules]
    assert layout.node_module(NODE, "Proof") in replayed
    assert not [m for m in replayed if m.startswith("Fix")], replayed
    assert all(not fresh for _modules, fresh in fake.replays)


def test_two_runs_of_one_tree_agree_and_the_field_survives_a_reproduction(
    tmp_path: Path, store: MemoryStore
) -> None:
    """D-5: the new field is a function of the tree, and ``reproduce --compare`` carries it."""
    root, node_dir, _outcome = attested(tmp_path, store)
    submit(node_dir)
    docs = []
    for work in ("work", "again"):
        ctx = context(
            tmp_path, root, toolchain=FakeToolchain(constants=IMPORT_CONSTANTS), work=work
        )
        docs.append(attestation.build(ctx, run(ctx), graph_commit=COMMIT))
    assert attestation.compare(docs[0], docs[1]) == []
    assert cli.reproduction_of(docs[1], docs[0])["imports"] == docs[0]["imports"]
    without = {k: v for k, v in docs[1].items() if k != "imports"}
    assert attestation.compare(docs[0], cli.reproduction_of(without, docs[0])) == ["imports"]


# --- step 2 --------------------------------------------------------------------------------------


def test_a_proof_importing_a_module_of_an_import_the_node_does_not_list_is_refused(
    tmp_path: Path, store: MemoryStore
) -> None:
    root, node_dir, _outcome = attested(tmp_path, store)
    add_import(root, OTHER, OTHER_FILES, module_roots=["Other"])
    submit(node_dir, lines=("import Fix.Main", "import Other.Basic"))
    fake = FakeToolchain()
    verdict = run(context(tmp_path, root, toolchain=fake))
    assert verdict.first_failing_step == 2, verdict.as_dict()
    assert code_of(verdict) == "proof-import-undeclared"
    assert verdict.diagnostic is not None
    assert verdict.diagnostic.details["module"] == "Other.Basic"
    assert verdict.diagnostic.details["import"] == OTHER
    assert not [c for c in fake.calls if c.startswith("elaborate")]


def test_a_node_that_lists_no_import_may_not_import_one(tmp_path: Path, store: MemoryStore) -> None:
    root, _node_dir, _outcome = attested(tmp_path, store)
    plain = add_node(root, "plain-node", imports=None)
    submit(plain)
    verdict = run(context(tmp_path, root, node_id="plain-node"))
    assert verdict.first_failing_step == 2, verdict.as_dict()
    assert code_of(verdict) == "proof-import-undeclared"


def test_a_listing_node_may_not_import_a_module_that_is_of_no_import(
    tmp_path: Path, store: MemoryStore
) -> None:
    root, node_dir, _outcome = attested(tmp_path, store)
    submit(node_dir, lines=("import Fix.Main", "import Elsewhere.Thing"))
    verdict = run(context(tmp_path, root))
    assert verdict.first_failing_step == 2, verdict.as_dict()
    assert code_of(verdict) == "proof-import-undeclared"


@pytest.mark.parametrize("name", ["Statement.lean", "Witness.lean", "Context.lean"])
def test_a_statement_witness_or_context_that_imports_the_import_is_refused(
    tmp_path: Path, store: MemoryStore, name: str
) -> None:
    """D-38: the statement stands on Mathlib and the target's ``defs/`` alone."""
    root, node_dir, _outcome = attested(tmp_path, store)
    path = node_dir / name
    path.write_text("import Fix.Main\n" + path.read_text(encoding="utf-8"), encoding="utf-8")
    if name == "Statement.lean":  # the hash follows the text; the import is what is refused
        meta = yaml.safe_load((node_dir / "META.yaml").read_text(encoding="utf-8"))
        meta["statement-hash"] = schemas.content_hash(path.read_bytes())
        (node_dir / "META.yaml").write_text(yaml.safe_dump(meta, sort_keys=False))
    submit(node_dir)
    verdict = run(context(tmp_path, root))
    assert verdict.first_failing_step == 2, verdict.as_dict()
    assert code_of(verdict) == "statement-imports-import"
    assert verdict.diagnostic is not None
    assert verdict.diagnostic.details["file"] == name
    assert verdict.diagnostic.details["import"] == NAME
    # … and of any tree, whoever loads the node (admission and intake load it the same way).
    found = layout.validate_node(node_dir)
    assert [d.code for d in found] == ["statement-imports-import"]


def test_a_definition_module_that_imports_the_import_is_refused(
    tmp_path: Path, store: MemoryStore
) -> None:
    root, _node_dir, _outcome = attested(tmp_path, store)
    target_dir = layout.gate_spec_path(root, TARGET).parent
    (target_dir / "defs" / "Borrowed.lean").write_text(
        "import Fix.Basic\n\ndef Opn.borrowed : Nat := Fix.double 1\n", encoding="utf-8"
    )
    found = defs.order(target_dir)
    assert not isinstance(found, list)
    assert found.code == "statement-imports-import"
    assert found.details["module"] == "Fix.Basic"


def test_import_lines_stand_beside_a_use_line(tmp_path: Path, store: MemoryStore) -> None:
    """Two allowances of one check, together (the 2026-10-15 log): in either order."""
    root, node_dir, _outcome = attested(tmp_path, store)
    target_dir = layout.gate_spec_path(root, TARGET).parent
    (target_dir / "defs" / "Late.lean").write_text("def Opn.late : Nat := 1\n", encoding="utf-8")
    for lines in (("import Defs.Late", "import Fix.Main"), ("import Fix.Main", "import Defs.Late")):
        submit(node_dir, lines=lines)
        ctx = context(
            tmp_path,
            root,
            toolchain=FakeToolchain(constants=IMPORT_CONSTANTS),
            work="-".join(lines).replace(" ", "_"),
        )
        verdict = run(ctx)
        assert verdict.verdict == "pass", (lines, verdict.as_dict())
        assert verdict.data["uses"]["defs"] == ["Defs.Late"]
        assert attestation.build(ctx, verdict, graph_commit=None)["imports"][0]["used"] == [ENTRY]


def test_import_lines_stand_beside_a_helper_block_and_a_use_line(
    tmp_path: Path, store: MemoryStore
) -> None:
    root, node_dir, _outcome = attested(tmp_path, store)
    target_dir = layout.gate_spec_path(root, TARGET).parent
    (target_dir / "defs" / "Late.lean").write_text("def Opn.late : Nat := 1\n", encoding="utf-8")
    helper = "private theorem OpnFix.step (n : Nat) : n ≤ 2 * n := Fix.main_theorem n\n\n"
    for lines in (("import Fix.Main",), ("import Fix.Main", "import Defs.Late")):
        text = proof_text(node_dir, lines=lines, body=" fun n => OpnFix.step n\n")
        text = text.replace("theorem OpnFix.le_twice", helper + "theorem OpnFix.le_twice")
        (node_dir / "Proof.lean").write_text(text, encoding="utf-8")
        verdict = run(
            context(
                tmp_path,
                root,
                toolchain=FakeToolchain(constants=IMPORT_CONSTANTS),
                work=f"work-{len(lines)}",
            )
        )
        assert verdict.verdict == "pass", (lines, verdict.as_dict())


def test_an_alternate_and_a_partial_assembly_may_carry_the_import_line(
    tmp_path: Path, store: MemoryStore
) -> None:
    """Step 2 reads all three artifacts by one rule; each is the statement once the lines go."""
    root, node_dir, _outcome = attested(tmp_path, store)
    st = layout.parse_statement((node_dir / "Statement.lean").read_text(encoding="utf-8"))
    assert isinstance(st, layout.Statement)
    text = proof_text(node_dir)
    assert paths.check_proof_is_statement(st, text, node_id=NODE) is not None  # no roots given
    assert paths.check_proof_is_statement(st, text, node_id=NODE, import_roots=("Fix",)) is None
    assert paths_step.partial_refusal(st, node_dir, text) is None
    # … and each is held to the node's list, as a proof is.
    add_import(root, OTHER, OTHER_FILES, module_roots=["Other"])
    stray = proof_text(node_dir, lines=("import Other.Basic",))
    refused = paths_step.partial_refusal(st, node_dir, stray)
    assert refused is not None and refused.code == "proof-import-undeclared"


# --- steps 3 and 4 -------------------------------------------------------------------------------


def refused_at_step_4(tmp_path: Path, root: Path, **kwargs: Any) -> pipeline.Verdict:
    fake = FakeToolchain(constants=IMPORT_CONSTANTS)
    verdict = run(context(tmp_path, root, toolchain=fake, **kwargs))
    assert verdict.first_failing_step == 4, verdict.as_dict()
    # Refused before anything of the node is compiled.
    assert not [c for c in fake.calls if c.startswith("elaborate:Nodes")], fake.calls
    return verdict


def test_a_cached_olean_that_differs_from_the_attestation_is_refused(
    tmp_path: Path, store: MemoryStore
) -> None:
    root, node_dir, outcome = attested(tmp_path, store)
    submit(node_dir)
    key = f"{outcome.cache_prefix}/oleans-000.tar.gz"
    member = module_output_path("Fix.Order", ".olean").as_posix()
    store.objects[key] = repacked(store.objects[key], {member: b"another olean"})
    verdict = refused_at_step_4(tmp_path, root)
    assert code_of(verdict) == "import-olean-mismatch"
    assert verdict.diagnostic is not None
    details = verdict.diagnostic.details
    assert details["module"] == "Fix.Order" and details["import"] == NAME
    assert details["got"] == hashlib.sha256(b"another olean").hexdigest()
    assert details["attested"] != details["got"]
    # Nothing unverified is left where a build could find it.
    assert not list((tmp_path / "work").rglob("Fix/*.olean"))


def test_a_cache_that_lacks_an_attested_module_is_refused(
    tmp_path: Path, store: MemoryStore
) -> None:
    root, node_dir, outcome = attested(tmp_path, store)
    submit(node_dir)
    key = f"{outcome.cache_prefix}/oleans-000.tar.gz"
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w") as tar:
        info = tarfile.TarInfo("Fix/Basic.olean")
        info.size = len(b"olean of Fix.Basic")
        tar.addfile(info, io.BytesIO(b"olean of Fix.Basic"))
    store.objects[key] = gzip.compress(raw.getvalue(), mtime=0)
    verdict = refused_at_step_4(tmp_path, root)
    assert code_of(verdict) == "import-olean-mismatch"
    assert verdict.diagnostic is not None and verdict.diagnostic.details["got"] is None


def test_an_attestation_for_another_pin_is_refused(tmp_path: Path, store: MemoryStore) -> None:
    """F35-R13: an attestation at the old pin does not satisfy R6 after a re-pin."""
    root, node_dir, _outcome = attested(tmp_path, store)
    submit(node_dir)
    set_spec(root, lean_toolchain="leanprover/lean4:v4.34.0")
    verdict = refused_at_step_4(tmp_path, root)
    assert code_of(verdict) == "import-unattested"
    assert verdict.diagnostic is not None
    assert verdict.diagnostic.details["field"] == "lean_toolchain"
    # … and a Mathlib pin the attestation does not name is another pin too.
    root2, node2, _ = attested(tmp_path / "second", store)
    submit(node2)
    set_spec(root2, lean_toolchain="leanprover/lean4:v4.33.1", mathlib_sha=MATHLIB)
    verdict = refused_at_step_4(tmp_path / "second", root2)
    assert code_of(verdict) == "import-unattested"
    assert verdict.diagnostic is not None
    assert verdict.diagnostic.details["field"] == "mathlib_sha"


def test_an_import_with_no_attestation_is_refused(tmp_path: Path, store: MemoryStore) -> None:
    root, node_dir, _outcome = attested(tmp_path, store)
    submit(node_dir)
    (import_build.import_dir(root, TARGET, NAME) / "attestation.json").unlink()
    verdict = refused_at_step_4(tmp_path, root)
    assert code_of(verdict) == "import-unattested"
    assert store.reads == [] or not [r for r in store.reads if "/imports/" in r]


def test_an_attestation_of_another_tree_is_refused(tmp_path: Path, store: MemoryStore) -> None:
    """The attestation names the tree it built; the tree on the record must still be that one."""
    root, node_dir, _outcome = attested(tmp_path, store)
    submit(node_dir)
    directory = import_build.import_dir(root, TARGET, NAME)
    (directory / "src" / "Fix" / "Main.lean").write_text("-- changed after the build\n")
    verdict = refused_at_step_4(tmp_path, root)
    assert code_of(verdict) == "import-unattested"
    assert verdict.diagnostic is not None
    assert verdict.diagnostic.details["field"] == "tree_sha256"


def test_an_import_the_node_lists_that_is_not_on_the_tree_is_refused(
    tmp_path: Path, store: MemoryStore
) -> None:
    root, node_dir, _outcome = attested(tmp_path, store, imports=[NAME, "absent"])
    submit(node_dir)
    verdict = refused_at_step_4(tmp_path, root)
    assert code_of(verdict) == "import-unattested"
    assert verdict.diagnostic is not None and verdict.diagnostic.details["import"] == "absent"


def test_a_cache_with_no_copy_says_so_and_nothing_is_rebuilt(
    tmp_path: Path, store: MemoryStore
) -> None:
    root, node_dir, _outcome = attested(tmp_path, store)
    submit(node_dir)
    store.objects.clear()
    verdict = refused_at_step_4(tmp_path, root)
    assert code_of(verdict) == "import-cache-missing"
    # … as does a graph that names no cache at all, and a store that does not answer.
    set_spec(root, olean_cache_url=None)
    assert code_of(refused_at_step_4(tmp_path, root, work="none")) == "import-cache-missing"
    set_spec(root, olean_cache_url=CACHE_URL)
    store.unreachable = True
    assert code_of(refused_at_step_4(tmp_path, root, work="down")) == "import-cache-missing"


# --- step 8 --------------------------------------------------------------------------------------


def test_a_constant_of_a_module_the_attestation_does_not_name_is_undeclared(
    tmp_path: Path, store: MemoryStore
) -> None:
    """A constant is a use of the import only when its module is one the attestation holds."""
    root, node_dir, _outcome = attested(tmp_path, store)
    submit(node_dir)
    constants = used_constants_result([("Fix.smuggled", "Fix.Unattested"), *LIBRARY_CONSTANTS])
    verdict = run(context(tmp_path, root, toolchain=FakeToolchain(constants=constants)))
    assert verdict.first_failing_step == 8, verdict.as_dict()
    assert code_of(verdict) == "undeclared-dependency"


# --- a node with no imports ----------------------------------------------------------------------


def test_a_node_with_no_imports_is_gated_and_attested_exactly_as_before(
    tmp_path: Path, store: MemoryStore
) -> None:
    root = graph(tmp_path)
    fake = FakeToolchain()
    ctx = context(tmp_path, root, node_id=TUTORIAL, toolchain=fake)
    verdict = run(ctx)
    assert verdict.verdict == "pass", verdict.as_dict()
    assert store.reads == []
    doc = attestation.build(ctx, verdict, graph_commit=None)
    assert doc["schema"] == "attestation/v9" and "imports" not in doc
    # Apart from the schema string it is the record v8 described.
    assert schemas.violations({**doc, "schema": "attestation/v8"}, "attestation/v8") == []
    assert not (tmp_path / "work.imports").exists()


def test_the_new_version_is_published_and_accepted() -> None:
    assert attestation.SCHEMA == "attestation/v9"
    assert "attestation/v9" in attestation.ACCEPTED_SCHEMAS
    assert "attestation/v9" in schemas.known_schemas()
    assert schemas.verify_pins() == []


# --- lean tier: the real toolchain (AC3) ---------------------------------------------------------


def real_import(
    tmp_path: Path, root: Path, seam: Any, store: MemoryStore, caps: sandbox.Caps
) -> import_build.Outcome:
    spec = schemas.load_json(layout.gate_spec_path(root, TARGET), "gate-spec/v1")
    outcome = import_build.run(
        root,
        TARGET,
        NAME,
        seam,
        tmp_path / "import-work",
        spec=spec,
        graph_commit=COMMIT,
        runner="local",
        caps=caps,
    )
    publish(root, outcome, store)
    return outcome


def assert_real_pass(ctx: RunContext, root: Path, outcome: import_build.Outcome) -> None:
    verdict = run(ctx)
    assert verdict.verdict == "pass", verdict.as_dict()
    assert [(s.step, s.result) for s in verdict.steps] == [
        (n, "pass") for n in (1, 2, 4, 5, 6, 7, 8)
    ]
    doc = attestation.build(ctx, verdict, graph_commit=None)
    (entry,) = doc["imports"]
    assert entry["name"] == NAME and entry["used"] == [ENTRY]
    assert entry["tree_sha256"] == outcome.attestation["tree_sha256"]
    assert sorted(m["module"] for m in outcome.attestation["modules"]) == sorted(MODULES)


@pytest.mark.lean
def test_real_one_line_proof_over_a_built_import_passes_with_the_use_attested(
    tmp_path: Path,
    real_toolchain: toolchain.LocalToolchain,
    lean_pkg: Path,
    store: MemoryStore,
) -> None:
    """Run the import build on the fixture, then gate a node whose ``Proof.lean`` is the import
    line plus ``:= Fix.main_theorem``: Lean finds the staged oleans, the kernel replays the
    proof over them, and step 8 reads the entry theorem out of the term."""
    seam = toolchain.LocalToolchain(real_toolchain.elan, lean_pkg)
    root = graph(tmp_path)
    add_import(root)
    outcome = real_import(tmp_path, root, seam, store, sandbox.Caps(2, 4096, 900))
    node_dir = add_node(root, imports=[NAME])
    submit(node_dir)
    assert (node_dir / "Proof.lean").read_text().endswith(":=" + PROOF_BODY)
    assert_real_pass(context(tmp_path, root, toolchain=seam), root, outcome)
    # The same proof without the import's oleans in the cache is refused, never rebuilt.
    store.objects.clear()
    verdict = run(context(tmp_path, root, toolchain=seam, work="empty"))
    assert code_of(verdict) == "import-cache-missing"


# --- docker tier: the step-3 sandbox (AC3). Unrun on the laptop that wrote it; CI's. -------------


@pytest.mark.docker
def test_sandboxed_one_line_proof_over_a_built_import_passes(
    tmp_path: Path, sandbox_image: str, store: MemoryStore
) -> None:
    """The sandbox holds only what is staged into it: the import's oleans reach the compile and
    the judging calls through the directories those calls are handed, or the proof cannot
    elaborate there (the three sandbox-only failures of the log)."""
    root = graph(tmp_path)
    add_import(root)
    caps = sandbox.Caps(2, 4096, 900)
    outcome = real_import(
        tmp_path, root, sandbox.SandboxToolchain(sandbox_image, caps), store, caps
    )
    node_dir = add_node(root, imports=[NAME])
    submit(node_dir)
    ctx = context(tmp_path, root)
    ctx.toolchain = sandbox.SandboxToolchain(
        sandbox_image,
        sandbox.Caps.from_spec(ctx.spec),
        read_only=[node_dir],
        read_write=[ctx.workdir],
    )
    assert_real_pass(ctx, root, outcome)
    assert Change("A", f"targets/{TARGET}/nodes/{NODE}/Proof.lean") in (ctx.changes or [])


# --- the post-merge olean cache ------------------------------------------------------------------


def test_the_olean_cache_build_leaves_out_a_node_that_names_an_import(
    tmp_path: Path, store: MemoryStore
) -> None:
    """The post-merge cache compiles every proved node from the tree alone. A proof that names an
    import compiles only beside the import's oleans, and one module that does not compile fails
    the whole cache, so such a node is left out of it (and a run that needs it compiles its one
    line)."""
    from opn_gate import graph as graphmod  # noqa: PLC0415

    root, node_dir, _outcome = attested(tmp_path, store)
    submit(node_dir)
    nodes = graphmod.load_nodes(root, TARGET, [])
    # the two nodes as proved (a second sink leaves the fixture's root for a record to declare)
    tg = SimpleNamespace(nodes=nodes, order=sorted(nodes), statuses=dict.fromkeys(nodes, "proved"))
    order = cache.proved_order(tg)  # type: ignore[arg-type]
    assert TUTORIAL in order and NODE not in order


def test_the_judging_calls_read_the_verified_oleans_not_the_ones_a_compile_could_write(
    tmp_path: Path, store: MemoryStore
) -> None:
    """The compile of a contributor's proof is handed the build directory writable (F02-T10), so
    it can overwrite an import's olean there. What the replay, the axioms walk and step 8 read
    is the copy held to the attestation, which no call was handed."""

    class Tampering(FakeToolchain):
        def elaborate(
            self, tc: Any, source: Path, module: str, out_dir: Path, **kwargs: Any
        ) -> Any:
            planted = out_dir / module_output_path("Fix.Main", ".olean")
            if planted.is_file():
                planted.write_bytes(b"planted by the proof's own elaboration")
            return super().elaborate(tc, source, module, out_dir, **kwargs)

    root, node_dir, outcome = attested(tmp_path, store)
    submit(node_dir)
    ctx = context(tmp_path, root, toolchain=Tampering(constants=IMPORT_CONSTANTS))
    verdict = run(ctx)
    assert verdict.verdict == "pass", verdict.as_dict()
    rel = module_output_path("Fix.Main", ".olean")
    assert (ctx.workdir / "build" / rel).read_bytes().startswith(b"planted")
    attested_hash = {m["module"]: m["olean_sha256"] for m in outcome.attestation["modules"]}
    judged = tmp_path / "work.judge" / "modules" / rel
    assert hashlib.sha256(judged.read_bytes()).hexdigest() == attested_hash["Fix.Main"]
