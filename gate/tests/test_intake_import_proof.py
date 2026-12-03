"""F35-T6 (R7; AC4; Q14): ``intake import-proof``, the proof-file helper, the ledger's credit for
a proof that names an import, the steward exemption, and the notices an import owes.

The pieces arrive on the record as separate pull requests, in the modes that exist: the intake
(the target and its root), the import (mode ``import``), the import build, each further node (a
proposal), each proof. These tests stage the first with the command, play the others as the
commits they would merge as, and hold every staged tree to the gate's own classifier.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
import samples
import yaml
from fakes import (
    LIBRARY_CONSTANTS,
    FakeToolchain,
    relation_result,
    used_constants_result,
    witness_result,
)
from harness import TARGET, always_admits, copy_graph
from import_build_support import ENTRY, FILES, NAME, write_record
from import_proof_support import CACHE_URL, set_spec
from test_import_build import CAPS, COMMIT, FakeSeam

from opn_gate import (
    admit,
    cache,
    cli,
    config,
    import_build,
    intake,
    layout,
    ledger,
    modes,
    node_imports,
    paths,
    pipeline,
    policy,
    products,
    sandbox,
    schemas,
    toolchain,
)
from opn_gate import graph as graphmod
from opn_gate.objectstore import MemoryStore
from opn_gate.paths import Change, Claim
from opn_gate.steps.base import RunContext

TARGET_ID = "imp-fix"
ROOT = TARGET_ID
SECOND = "imp-fix-shifted"
CURATOR = "thisisanameforsure"
DATE = "2026-11-29T12:00:00Z"
OWN = f"import {layout.node_module(ROOT, 'Context')}\n"
#: The network's own statement of the fixture's theorem, apart from the authors' namespace.
STATEMENT = OWN + "\ntheorem OpnFix.le_twice : ∀ n : Nat, n ≤ 2 * n := by\n  sorry\n"
WITNESS = "theorem witness : ∃ n : Nat, True := ⟨0, trivial⟩\n"
#: A second statement that implies the root, as Erdős 964's second node does (F35-Q8).
SECOND_STATEMENT = (
    f"import {layout.node_module(SECOND, 'Context')}\n"
    "\ntheorem OpnFix.le_twice_add : ∀ n m : Nat, n ≤ 2 * n + m := by\n  sorry\n"
)
SECOND_WITNESS = "theorem witness : ∃ n m : Nat, True := ⟨0, 0, trivial⟩\n"
SECOND_RELATION = (
    f"import {layout.node_module(SECOND, 'Context')}\n\n"
    "-- relation: resolves\n"
    "theorem relation :\n"
    "    (∀ n m : Nat, n ≤ 2 * n + m) →\n"
    "    (∀ n : Nat, n ≤ 2 * n) :=\n"
    "  fun h n => h n 0\n"
)
#: The second node's proof is an application of the entry theorem, not its bare name.
SECOND_TERM = "fun n m => Nat.le_trans (Fix.main_theorem n) (Nat.le_add_right (2 * n) m)"


# --- the fixture: a staged import, a record, a graph ---------------------------------------------


def stage_import(tmp_path: Path, **changes: Any) -> Path:
    """The fixture development staged where a curator would keep it before its pull request:
    ``<somewhere>/fix/import.yaml`` beside ``fix/src/``, its record naming the new target."""
    directory = tmp_path / "staged-imports" / NAME
    for rel, text in FILES.items():
        path = directory / "src" / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    write_record(directory, **{"target": TARGET_ID, **changes})
    return directory


def record_doc(**overrides: Any) -> dict[str, Any]:
    """The curator's half of the record: a formalization-track target on Lean core."""
    doc = samples.target_record(
        id=TARGET_ID,
        title="Every number is at most its double",
        curator=CURATOR,
        library_coverage={"mathlib_sha": None, "missing_prerequisites": []},
    )
    doc["provenance"] = {**doc["provenance"], "author": CURATOR}
    doc.update(overrides)
    return doc


def second_node(**changes: Any) -> intake.NodeSpec:
    fields: dict[str, Any] = {
        "node_id": SECOND,
        "statement": SECOND_STATEMENT,
        "witness": SECOND_WITNESS,
        "relation": "resolves",
        "relation_proof": SECOND_RELATION,
    }
    fields.update(changes)
    return intake.NodeSpec(**fields)


def new_graph(tmp_path: Path) -> Path:
    root = copy_graph(tmp_path, publish=True)
    set_spec(root, olean_cache_url=CACHE_URL)
    (root / modes.CURATORS_FILE).write_text(
        json.dumps({"identities": [{"pseudonym": CURATOR, "github_login": CURATOR}]}),
        encoding="utf-8",
    )
    return root


def template(root: Path) -> dict[str, Any]:
    return schemas.load_json(layout.gate_spec_path(root, TARGET), "gate-spec/v1")


def stage(root: Path, tmp_path: Path, **kwargs: Any) -> intake.ImportedIntake:
    """``intake import-proof`` in process, admission faked (the lean tier runs the real one)."""
    args: dict[str, Any] = {
        "doc": record_doc(),
        "statement": STATEMENT,
        "witness": WITNESS,
        "spec_template": template(root),
        "checker": always_admits,
        "author": CURATOR,
        "date": DATE,
        "nodes": [second_node()],
    }
    args.update(kwargs)
    if "import_dirs" not in args:  # staged only when the test did not stage (or break) its own
        args["import_dirs"] = [stage_import(tmp_path)]
    return intake.import_proof(root, TARGET_ID, **args)


def target_path(root: Path) -> Path:
    return root / "targets" / TARGET_ID


def additions(root: Path, under: Path) -> list[Change]:
    return [
        Change("A", p.relative_to(root).as_posix()) for p in sorted(under.rglob("*")) if p.is_file()
    ]


def curators() -> modes.Curators:
    return modes.Curators(identities=((CURATOR, CURATOR),))


def merge_import(root: Path, staged: Path) -> Path:
    """What the import pull request adds: the staged directory, under the target."""
    directory = import_build.import_dir(root, TARGET_ID, NAME)
    shutil.copytree(staged, directory)
    return directory


def merge_node(root: Path, staged: intake.StagedNode) -> Path:
    """What a further node's proposal adds: its staged directory, among the target's nodes."""
    node_dir = target_path(root) / "nodes" / staged.node_id
    shutil.copytree(staged.directory, node_dir)
    return node_dir


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch) -> MemoryStore:
    memory = MemoryStore()

    def open_store(url: str) -> MemoryStore:
        assert url == CACHE_URL
        return memory

    monkeypatch.setattr(cache, "open_store", open_store)
    return memory


def build_import(tmp_path: Path, root: Path, seam: Any, store: MemoryStore) -> import_build.Outcome:
    """The import build over the merged import, at the new target's own gate-spec; its two
    records written beside the import and its oleans in the cache."""
    spec = schemas.load_json(layout.gate_spec_path(root, TARGET_ID), "gate-spec/v1")
    outcome = import_build.run(
        root,
        TARGET_ID,
        NAME,
        seam,
        tmp_path / "import-work",
        spec=spec,
        graph_commit=COMMIT,
        runner="local",
        caps=CAPS if isinstance(seam, FakeSeam) else sandbox.Caps(2, 4096, 900),
    )
    import_build.write(root, outcome)
    import_build.upload(store, outcome.cache_prefix, outcome.manifest, outcome.archives)
    return outcome


def context(
    tmp_path: Path, root: Path, node_id: str, seam: Any, *, work: str = "work"
) -> RunContext:
    spec_path = layout.gate_spec_path(root, TARGET_ID)
    return RunContext(
        graph_root=root,
        claim=Claim(TARGET_ID, node_id),
        spec=schemas.load_json(spec_path, "gate-spec/v1"),
        gate_spec_hash=schemas.content_hash(spec_path.read_bytes()),
        changes=[Change("A", f"targets/{TARGET_ID}/nodes/{node_id}/Proof.lean")],
        workdir=tmp_path / work,
        toolchain=seam,
        settings=config.load({}),
    )


# --- AC4: the staged intake ----------------------------------------------------------------------


def test_import_proof_stages_an_imported_formalization_target(tmp_path: Path) -> None:
    root = new_graph(tmp_path)
    result = stage(root, tmp_path)
    doc = intake.load_doc(target_path(root))
    assert doc is not None
    assert doc["schema"] == "target/v4" and doc["origin"] == "imported"
    assert doc["track"] == "formalization" and intake.is_imported(doc)
    # The root is the intake's one node; its META lists the import (meta/v8) and nothing else
    # about it differs from what `intake new` leaves.
    nodes = sorted(p.name for p in (target_path(root) / "nodes").iterdir())
    assert nodes == [ROOT]
    meta = schemas.load_yaml(target_path(root) / "nodes" / ROOT / "META.yaml", "meta/v8")
    assert meta["imports"] == [NAME] and meta["origin"] == "authored"
    assert (target_path(root) / "nodes" / ROOT / "Statement.lean").read_text() == STATEMENT
    assert not (target_path(root) / "nodes" / ROOT / "Proof.lean").exists()
    # Nothing of the import rides the intake: it is a pull request of its own.
    assert not (target_path(root) / "imports").exists()
    # The listing declares the root, as `intake new` does (F11-T7).
    from opn_gate import records  # noqa: PLC0415

    assert records.declared_root(target_path(root)) == ROOT
    # The further node is staged outside the graph, whole, a variant that lists the import.
    (staged,) = result.nodes
    assert staged.node_id == SECOND and staged.relation == "resolves"
    assert root not in staged.directory.parents
    second_meta = schemas.load_yaml(staged.directory / "META.yaml", "meta/v8")
    assert second_meta["imports"] == [NAME] and second_meta["origin"] == "variant"
    assert "-- relation: resolves" in (staged.directory / "Relation.lean").read_text()
    assert result.imports == (NAME,) and result.as_dict()["origin"] == "imported"


def test_the_plan_names_every_pull_request_in_the_order_it_merges(tmp_path: Path) -> None:
    root = new_graph(tmp_path)
    plan = stage(root, tmp_path).plan
    assert [step["order"] for step in plan] == list(range(1, len(plan) + 1))
    assert [(step["pull_request"], step["mode"].split()[0]) for step in plan] == [
        ("intake", "intake"),
        (f"import {NAME}", "import"),
        (f"import build {NAME}", "import-build"),
        (f"node {SECOND}", "proposal"),
        (f"proof {ROOT}", "proof"),
        (f"proof {SECOND}", "proof"),
    ]
    assert plan[1]["adds"] == [f"targets/{TARGET_ID}/imports/{NAME}/"]
    assert "import-build" in plan[2]["command"] and f"--name {NAME}" in plan[2]["command"]
    assert plan[4]["adds"] == [f"targets/{TARGET_ID}/nodes/{ROOT}/Proof.lean"]
    assert ENTRY in plan[4]["command"]


def test_the_staged_intake_passes_the_gates_classifier_and_admission(tmp_path: Path) -> None:
    root = new_graph(tmp_path)
    calls: list[str] = []

    def recording(path: Path, subject: str) -> Any:
        calls.append(subject)
        return always_admits(path, subject)

    stage(root, tmp_path, checker=recording)
    # Admission ran on the root and on the further node, through the one seam.
    assert calls == ["root", SECOND]
    changes = additions(root, target_path(root))
    c = modes.classify(changes, author=CURATOR, curators=curators(), graph_root=root)
    assert c.mode == "intake" and c.problems == (), c.as_dict()
    assert c.admit == ROOT and c.needs_admission
    assert modes.check(root, c) == []
    # The gate's admission over the tree as staged, on the fake seam (the lean tier runs it on
    # the real one): every check passes, the hazard and the witness among them.
    fake = FakeToolchain(
        witness=witness_result(expected="∃ n : Nat, True", witness="∃ n : Nat, True")
    )
    ctx = context(tmp_path, root, ROOT, fake)
    ctx.changes = None
    result = admit.run(ctx)
    assert result.admitted, result.as_dict()


def test_each_later_pull_request_is_classified_in_the_mode_the_plan_names(
    tmp_path: Path,
) -> None:
    root = new_graph(tmp_path)
    staged_import = stage_import(tmp_path)
    result = stage(root, tmp_path, import_dirs=[staged_import])
    # The import, after the intake: mode import, and its tree as recorded.
    directory = merge_import(root, staged_import)
    c = modes.classify(additions(root, directory), author=CURATOR, curators=curators())
    assert c.mode == "import" and c.problems == (), c.as_dict()
    assert modes.check(root, c) == []
    # The further node: a proposal, a whole node directory, admitted.
    node_dir = merge_node(root, result.nodes[0])
    c = modes.classify(additions(root, node_dir), author=CURATOR, curators=curators())
    assert c.mode == "proposal" and c.admit == SECOND and c.problems == (), c.as_dict()
    assert modes.check(root, c) == []
    fake = FakeToolchain(
        witness=witness_result(expected="∃ n m : Nat, True", witness="∃ n m : Nat, True"),
        relation=relation_result(label="resolves"),
    )
    ctx = context(tmp_path, root, SECOND, fake)
    ctx.changes = None
    admitted = admit.run(ctx)
    assert admitted.admitted, admitted.as_dict()
    assert admitted.data["relation"]["label"] == "resolves"
    # And the intake could not have carried it: an intake adds exactly one node (F11-R2).
    both = [
        *additions(root, target_path(root) / "nodes"),
        Change("A", f"targets/{TARGET_ID}/target.yaml"),
        Change("A", f"targets/{TARGET_ID}/gate-spec.json"),
    ]
    refused = modes.classify(both, author=CURATOR, curators=curators())
    assert [d.code for d in refused.problems] == ["intake-root"]


def test_memory_mib_overrides_the_targets_step3_cap_and_nothing_else(tmp_path: Path) -> None:
    """Q10: Erdős 964 is taken in with 7168; every other target keeps the template's value."""
    root = new_graph(tmp_path)
    stage(root, tmp_path, memory_mib=7168)
    spec = schemas.load_json(layout.gate_spec_path(root, TARGET_ID), "gate-spec/v1")
    base = template(root)
    assert spec["step3_caps"] == {**base["step3_caps"], "memory_mib": 7168}
    per_target = ("graph_id", "mathlib_sha", "step3_caps")
    assert {k: v for k, v in spec.items() if k not in per_target} == {
        k: v for k, v in base.items() if k not in per_target
    }
    # The template itself is untouched, and so is the target it came from.
    assert template(root)["step3_caps"]["memory_mib"] == base["step3_caps"]["memory_mib"]


def test_without_the_flag_the_cap_is_the_templates(tmp_path: Path) -> None:
    root = new_graph(tmp_path)
    stage(root, tmp_path)
    spec = schemas.load_json(layout.gate_spec_path(root, TARGET_ID), "gate-spec/v1")
    assert spec["step3_caps"] == template(root)["step3_caps"]


# --- the refusals, each before anything is written -----------------------------------------------


def refused(root: Path, tmp_path: Path, match: str, **kwargs: Any) -> None:
    with pytest.raises(intake.IntakeError, match=match):
        stage(root, tmp_path, **kwargs)
    assert not target_path(root).exists()
    assert not (root.parent / f".opn-import-proof-{TARGET_ID}").exists()


def test_an_import_that_is_not_staged_is_refused(tmp_path: Path) -> None:
    root = new_graph(tmp_path)
    refused(root, tmp_path, "no import is staged at", import_dirs=[tmp_path / "nowhere" / NAME])
    refused(root, tmp_path, "names at least one import", import_dirs=[])


def test_an_import_recorded_for_another_target_or_name_is_refused(tmp_path: Path) -> None:
    root = new_graph(tmp_path)
    other = stage_import(tmp_path, target="some-other-target")
    refused(root, tmp_path, "an import of target 'some-other-target'", import_dirs=[other])
    shutil.rmtree(other)
    renamed = stage_import(tmp_path, name="another-name")
    refused(root, tmp_path, "in the directory of its name", import_dirs=[renamed])


def test_an_import_whose_tree_differs_from_its_record_is_refused(tmp_path: Path) -> None:
    root = new_graph(tmp_path)
    staged = stage_import(tmp_path)
    (staged / "src" / "Fix" / "Basic.lean").write_text("-- changed\n", encoding="utf-8")
    refused(root, tmp_path, "import-tree-mismatch", import_dirs=[staged])


def test_an_unlicensed_import_is_refused(tmp_path: Path) -> None:
    root = new_graph(tmp_path)
    source = {
        "id": "fixture",
        "url": "https://example.org/fixture",
        "commit": "1" * 40,
        "path": "",
        "dest": ["Fix/"],
        "licence": None,
        "grant": None,
    }
    staged = stage_import(tmp_path, sources=[source])
    refused(root, tmp_path, "import-unlicensed", import_dirs=[staged])


def test_an_open_track_record_is_refused(tmp_path: Path) -> None:
    """D-6 v3.53: an imported target is on the formalization track; the open track is for
    problems nobody has proved, and the flag there would exempt one from the steward rule."""
    root = new_graph(tmp_path)
    refused(root, tmp_path, "formalization track", doc=record_doc(track="open"))


def test_a_further_node_that_cannot_exist_is_refused(tmp_path: Path) -> None:
    root = new_graph(tmp_path)
    refused(root, tmp_path, "named twice, or is the root", nodes=[second_node(node_id=ROOT)])
    refused(root, tmp_path, "relation to the root", nodes=[second_node(relation="implies")])
    refused(root, tmp_path, "needs a\\s+relation proof", nodes=[second_node(relation_proof=None)])
    refused(
        root,
        tmp_path,
        "not a single sorry-bodied theorem",
        nodes=[second_node(statement="def x := 1\n")],
    )


def test_a_node_that_fails_admission_leaves_nothing_behind(tmp_path: Path) -> None:
    root = new_graph(tmp_path)

    def refuses_second(path: Path, subject: str) -> Any:
        ok = subject != SECOND
        return intake.SubjectCheck(subject, ok, "" if ok else "relation: relation-direction")

    refused(root, tmp_path, f"admission refused node '{SECOND}'", checker=refuses_second)
    # A node admitted and staged before the one that fails is taken back with the rest.
    first = second_node(
        node_id="imp-fix-first",
        statement=SECOND_STATEMENT.replace(SECOND, "imp-fix-first").replace("_add", "_one"),
        relation="related",
        relation_proof=None,
    )
    refused(
        root,
        tmp_path,
        f"admission refused node '{SECOND}'",
        checker=refuses_second,
        nodes=[first, second_node()],
    )


def test_a_target_that_exists_is_refused(tmp_path: Path) -> None:
    root = new_graph(tmp_path)
    stage(root, tmp_path)
    with pytest.raises(intake.IntakeError, match="already"):
        stage(root, tmp_path / "again")


# --- the steward rule ----------------------------------------------------------------------------


def test_an_imported_target_is_exempt_from_the_steward_rule(tmp_path: Path) -> None:
    """D-6 v3.53: exempt at intake, as the formalization track is; an ordinary open-track
    target is still held to the rule when the policy enforces it."""
    root = new_graph(tmp_path)
    stage(root, tmp_path)
    doc = intake.load_doc(target_path(root))
    assert doc is not None
    assert intake.steward_exempt(doc)
    assert intake.claimability(
        doc, status=intake.LISTED, grade=None, steward_rule=True, stewards=()
    ) == (True, ())
    ordinary = samples.target_record(id="an-open-problem", track="open")
    assert not intake.steward_exempt(ordinary)
    assert intake.claimability(
        ordinary, status=intake.LISTED, grade=None, steward_rule=True, stewards=()
    ) == (False, (intake.NO_STEWARD,))
    # With a steward, or with the switch off, the open target is claimable as before.
    assert intake.claimability(
        ordinary, status=intake.LISTED, grade=None, steward_rule=True, stewards=("someone",)
    ) == (True, ())
    assert intake.claimability(ordinary, status=intake.LISTED, grade=None) == (True, ())


def test_the_exemption_is_the_origins_own_and_the_mark_is_refused_on_the_open_track() -> None:
    """The mark exempts by itself (a record merged by hand reads as D-6 says), which is why
    intake refuses it on the open track: there it would exempt an open problem."""
    marked = samples.target_record(id="marked", track="open", schema="target/v4", origin="imported")
    assert intake.steward_exempt(marked)
    with pytest.raises(intake.IntakeError, match="formalization track"):
        intake.check_origin(marked)
    intake.check_origin(samples.target_record(schema="target/v4", origin="imported"))
    intake.check_origin(samples.target_record())  # no mark: nothing to check


def test_under_an_enforced_policy_the_products_publish_the_imported_target_claimable(
    tmp_path: Path,
) -> None:
    root = new_graph(tmp_path)
    stage(root, tmp_path)
    (root / policy.FILE).write_bytes(
        schemas.canonical_json(
            {
                "schema": "policy/v1",
                "steward_rule": {
                    "enforced": True,
                    "since": "2026-11-29",
                    "evidence": "a fixture",
                },
            }
        )
    )
    assert policy.load(root).enforced
    prod = products.generate(root, rendered_from="5" * 40, commit_time=DATE)
    index = json.loads(prod.files[Path("targets/index.json")])
    (entry,) = [t for t in index["targets"] if t["target_id"] == TARGET_ID]
    assert entry["claimable"] is True and entry["not_claimable"] == []


# --- the proof-file helper -----------------------------------------------------------------------


def staged_and_merged(
    tmp_path: Path, store: MemoryStore | None = None
) -> tuple[Path, Path, Path, import_build.Outcome | None]:
    """The graph after the intake, the import and the further node have merged, and (given a
    cache) after the import build: ``(root, root node, second node, the build)``."""
    root = new_graph(tmp_path)
    staged_import = stage_import(tmp_path)
    result = stage(root, tmp_path, import_dirs=[staged_import])
    merge_import(root, staged_import)
    second = merge_node(root, result.nodes[0])
    outcome = build_import(tmp_path, root, FakeSeam(), store) if store is not None else None
    return root, target_path(root) / "nodes" / ROOT, second, outcome


def test_the_helper_writes_a_proof_naming_an_entry_theorem(
    tmp_path: Path, store: MemoryStore
) -> None:
    root, node_dir, _second, _outcome = staged_and_merged(tmp_path, store)
    written = intake.import_proof_file(root, TARGET_ID, ROOT, theorem=ENTRY)
    text = (node_dir / "Proof.lean").read_text()
    assert written.path == f"targets/{TARGET_ID}/nodes/{ROOT}/Proof.lean"
    # The module came from the import build's declaration index.
    assert written.modules == ("Fix.Main",) and written.term == ENTRY
    assert text == (
        OWN + "import Fix.Main\n"
        "\ntheorem OpnFix.le_twice : ∀ n : Nat, n ≤ 2 * n := Fix.main_theorem\n"
    )
    # The gate's own step-2 shape check, asked of the file as written.
    statement = layout.parse_statement((node_dir / "Statement.lean").read_text())
    assert isinstance(statement, layout.Statement)
    roots = node_imports.roots_for(node_dir)
    assert roots == ("Fix",)
    assert paths.check_proof_is_statement(statement, text, node_id=ROOT, import_roots=roots) is None
    # And the whole gate on the fake seam: steps 1 to 8 pass with the import held.
    fake = FakeToolchain(constants=used_constants_result([(ENTRY, "Fix.Main"), *LIBRARY_CONSTANTS]))
    verdict = pipeline.run_submission(context(tmp_path, root, ROOT, fake))
    assert verdict.verdict == "pass", verdict.as_dict()


def test_the_helper_takes_an_explicit_term_for_a_node_the_bare_name_does_not_prove(
    tmp_path: Path, store: MemoryStore
) -> None:
    root, _node, second, _outcome = staged_and_merged(tmp_path, store)
    written = intake.import_proof_file(root, TARGET_ID, SECOND, theorem=ENTRY, term=SECOND_TERM)
    text = (second / "Proof.lean").read_text()
    assert written.term == SECOND_TERM
    assert text == (
        f"import {layout.node_module(SECOND, 'Context')}\nimport Fix.Main\n"
        f"\ntheorem OpnFix.le_twice_add : ∀ n m : Nat, n ≤ 2 * n + m := {SECOND_TERM}\n"
    )
    statement = layout.parse_statement((second / "Statement.lean").read_text())
    assert isinstance(statement, layout.Statement)
    assert (
        paths.check_proof_is_statement(statement, text, node_id=SECOND, import_roots=("Fix",))
        is None
    )
    fake = FakeToolchain(constants=used_constants_result([(ENTRY, "Fix.Main"), *LIBRARY_CONSTANTS]))
    verdict = pipeline.run_submission(context(tmp_path, root, SECOND, fake))
    assert verdict.verdict == "pass", verdict.as_dict()


def test_with_a_term_the_theorem_need_not_be_an_entry_theorem(tmp_path: Path) -> None:
    """The term's constants are the gate's question (steps 4 and 8); the helper only needs a
    module to import, which the curator names where no index lists the declaration."""
    root, node_dir, _second, _outcome = staged_and_merged(tmp_path)
    written = intake.import_proof_file(
        root,
        TARGET_ID,
        ROOT,
        theorem="Fix.le_double",
        term="fun n => Fix.double_eq n ▸ Fix.le_double n",
        modules=["Fix.Order", "Fix.Basic"],
    )
    assert written.modules == ("Fix.Order", "Fix.Basic")
    text = (node_dir / "Proof.lean").read_text()
    assert text.startswith(OWN + "import Fix.Order\nimport Fix.Basic\n\ntheorem")


def test_the_helpers_refusals(tmp_path: Path, store: MemoryStore) -> None:
    root, node_dir, _second, _outcome = staged_and_merged(tmp_path, store)

    def no(match: str, node: str = ROOT, **kwargs: Any) -> None:
        with pytest.raises(intake.IntakeError, match=match):
            intake.import_proof_file(root, TARGET_ID, node, **kwargs)
        assert not (node_dir / "Proof.lean").exists()

    # A theorem the import does not offer, with no term.
    no("not an entry theorem", theorem="Fix.le_double")
    # A node that is not there; a node that lists no import.
    no("has no node", node="nowhere", theorem=ENTRY)
    plain = yaml.safe_load((node_dir / "META.yaml").read_text())
    del plain["imports"]
    plain["schema"] = "meta/v2"
    other = target_path(root) / "nodes" / "plain"
    shutil.copytree(node_dir, other)
    (other / "META.yaml").write_text(yaml.safe_dump(plain, sort_keys=False))
    no("lists no import", node="plain", theorem=ENTRY)
    # A module that is not the import's; a term that proves nothing.
    no("not a module of an import", theorem=ENTRY, modules=["Mathlib.Tactic"])
    no("holds a sorry", theorem=ENTRY, term="sorry")
    # A declaration no index lists, and no module named.
    no("is not known", theorem="Fix.nowhere", term="Fix.nowhere")
    # A proof that is already there is not rewritten.
    intake.import_proof_file(root, TARGET_ID, ROOT, theorem=ENTRY)
    with pytest.raises(intake.IntakeError, match=r"already has a Proof\.lean"):
        intake.import_proof_file(root, TARGET_ID, ROOT, theorem=ENTRY)


def test_a_text_step_2_would_refuse_is_never_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The helper holds what it built to the gate's own step-2 checks before the file exists,
    so a defect in how the text is put together is a refusal here and not a red gate run."""
    root, node_dir, _second, _outcome = staged_and_merged(tmp_path)
    built = intake.proof_file_text

    def at_the_top(statement: Any, *, modules: Any, term: str) -> str:
        text = built(statement, modules=(), term=term)
        return "".join(f"import {m}\n" for m in modules) + text

    monkeypatch.setattr(intake, "proof_file_text", at_the_top)
    with pytest.raises(intake.IntakeError, match="would be refused at step 2"):
        intake.import_proof_file(root, TARGET_ID, ROOT, theorem=ENTRY, modules=["Fix.Main"])
    assert not (node_dir / "Proof.lean").exists()


def test_before_the_import_has_merged_the_helper_says_so(tmp_path: Path) -> None:
    root = new_graph(tmp_path)
    stage(root, tmp_path)
    with pytest.raises(intake.IntakeError, match="merges before a proof names it"):
        intake.import_proof_file(root, TARGET_ID, ROOT, theorem=ENTRY)


def test_before_the_import_build_the_helper_asks_for_the_module(tmp_path: Path) -> None:
    root, node_dir, _second, _outcome = staged_and_merged(tmp_path)
    with pytest.raises(intake.IntakeError, match="after the import build, or name the module"):
        intake.import_proof_file(root, TARGET_ID, ROOT, theorem=ENTRY)
    intake.import_proof_file(root, TARGET_ID, ROOT, theorem=ENTRY, modules=["Fix.Main"])
    assert "import Fix.Main\n" in (node_dir / "Proof.lean").read_text()


# --- the merges: status, and the ledger's credit -------------------------------------------------


class Repo:
    """The graph as a repository; each ``commit`` is one merged pull request by ``author``."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.git("init", "-q")

    def git(self, *args: str, author: str = "seed") -> str:
        env = {
            **config.child_environment(drop=config.GIT_REPO_VARIABLES),
            "GIT_AUTHOR_NAME": author,
            "GIT_AUTHOR_EMAIL": "a@example.org",
            "GIT_COMMITTER_NAME": "committer",
            "GIT_COMMITTER_EMAIL": "c@example.org",
        }
        done = subprocess.run(
            ["git", "-C", str(self.root), *args],
            check=True,
            env=env,
            capture_output=True,
            text=True,
        )
        return done.stdout.strip()

    def commit(self, message: str, *, author: str = "seed") -> str:
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message, author=author)
        return self.git("rev-parse", "HEAD")


def ledger_of(capsys: pytest.CaptureFixture[str], root: Path, commit: str) -> dict[str, Any]:
    capsys.readouterr()
    assert cli.main(["ledger", "--graph", str(root), "--commit", commit]) == cli.EXIT_PASS
    return dict(json.loads(capsys.readouterr().out))


IMPORTED_BLOCK = {
    "origin": "imported",
    "developments": [
        {
            "name": NAME,
            "formal_authors": [{"name": "A. Fixture", "kind": "person"}],
            "informal_authors": ["A. Fixture"],
        }
    ],
}


def test_a_merged_proof_naming_an_import_credits_the_imports_authors_and_no_one_a_proof(
    tmp_path: Path, store: MemoryStore, capsys: pytest.CaptureFixture[str]
) -> None:
    """R7, D-38: the line names the import's formal and informal authors and `origin:
    imported`; it is on the upstreaming line, never the proof line, for the curator (whom D-21
    bars from the proof line anyway) and for anyone else who submits it."""
    root, _node, _second, _outcome = staged_and_merged(tmp_path, store)
    repo = Repo(root)
    repo.commit("the intake, the import, its build and the second node, merged")
    intake.import_proof_file(root, TARGET_ID, ROOT, theorem=ENTRY)
    first = repo.commit(f"prove {ROOT}", author=CURATOR)
    out = ledger_of(capsys, root, first)
    assert out["earned"] is True and out["identity"] == CURATOR, out
    assert out["line"] == "upstreaming" and out["node"] == ROOT
    doc = schemas.load_json(root / "ledger" / f"{CURATOR}.json", "ledger/v3")
    (entry,) = doc["entries"]
    assert entry["line"] == "upstreaming" and entry["artifact"] == "Proof.lean"
    assert entry["merge_commit"] == first and entry["target"] == TARGET_ID
    assert entry["imported"] == IMPORTED_BLOCK
    repo.commit("gate: the post-merge job's own commit, the ledger in it")
    # Someone who is not the curator submits the second node's proof: the same line.
    intake.import_proof_file(root, TARGET_ID, SECOND, theorem=ENTRY, term=SECOND_TERM)
    second = repo.commit(f"prove {SECOND}", author="alice")
    out = ledger_of(capsys, root, second)
    assert out["earned"] is True and out["identity"] == "alice" and out["line"] == "upstreaming"
    (entry,) = schemas.load_json(root / "ledger" / "alice.json", "ledger/v3")["entries"]
    assert entry["node"] == SECOND and entry["imported"] == IMPORTED_BLOCK
    # No one holds a proof line on the target: nothing here is a novelty credit, and a
    # registration's authors (the statement and proof lines, D-19 v3.37) gain no one by it.
    for identity in (CURATOR, "alice"):
        assert not ledger.holds_proof_line(root, identity, TARGET_ID)
    # A replay of the merge credits nothing twice.
    again = ledger_of(capsys, root, second)
    assert again["earned"] is False
    assert len(schemas.load_json(root / "ledger" / "alice.json")["entries"]) == 1


def test_an_ordinary_merged_proof_keeps_its_proof_line_and_carries_no_such_field(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = new_graph(tmp_path)
    proof = root / "targets" / TARGET / "nodes" / "and-reassoc" / "Proof.lean"
    text = proof.read_text()
    proof.unlink()
    repo = Repo(root)
    repo.commit("seed")
    proof.write_text(text)
    merged = repo.commit("prove and-reassoc", author="alice")
    out = ledger_of(capsys, root, merged)
    assert out["earned"] is True and out["line"] == "proof", out
    (entry,) = schemas.load_json(root / "ledger" / "alice.json", "ledger/v3")["entries"]
    assert entry["line"] == "proof" and "imported" not in entry
    fields = ["line", "target", "node", "artifact", "merge_commit", "date", "tooling", "status"]
    assert sorted(entry) == sorted([*fields, "automation"])


def test_ledgers_of_the_earlier_versions_are_read_and_lifted_unchanged(tmp_path: Path) -> None:
    row = {
        "line": "proof",
        "target": "t",
        "node": "n",
        "artifact": "Proof.lean",
        "merge_commit": "a" * 40,
        "date": DATE,
        "tooling": "undeclared",
        "status": "active",
    }
    (tmp_path / "ledger").mkdir()
    for version, entry in (("ledger/v1", row), ("ledger/v2", {**row, "automation": None})):
        path = tmp_path / "ledger" / "someone.json"
        path.write_bytes(
            schemas.canonical_json({"schema": version, "identity": "someone", "entries": [entry]})
        )
        lifted = ledger.read(path)
        assert lifted["schema"] == "ledger/v3" == ledger.SCHEMA
        assert lifted["entries"] == [{**row, "automation": None}]
    assert set(ledger.ACCEPTED_SCHEMAS) == {"ledger/v1", "ledger/v2", "ledger/v3"}


def test_after_the_merges_both_nodes_are_proved_and_the_target_resolved(
    tmp_path: Path, store: MemoryStore
) -> None:
    """R7: the status derives by the ordinary rules; nothing is built for it."""
    root, node_dir, second, _outcome = staged_and_merged(tmp_path, store)
    before = graphmod.load_target(root, TARGET_ID)
    assert before.root == ROOT
    assert before.statuses[ROOT] not in graphmod.RESOLVED_STATUSES
    intake.import_proof_file(root, TARGET_ID, ROOT, theorem=ENTRY)
    intake.import_proof_file(root, TARGET_ID, SECOND, theorem=ENTRY, term=SECOND_TERM)
    (root / "attestations").mkdir(exist_ok=True)
    for n, directory in enumerate((node_dir, second), start=900001):
        doc = samples.attestation(
            graph_id=TARGET_ID,
            node_id=directory.name,
            statement_hash=schemas.content_hash((directory / "Statement.lean").read_bytes()),
            merge_commit=f"{n:040d}",
            graph_commit="1" * 40,
            runner="hosted",
        )
        (root / "attestations" / f"{n:06d}.json").write_bytes(schemas.canonical_json(doc))
    after = graphmod.load_target(root, TARGET_ID)
    assert after.statuses[ROOT] == "proved" and after.statuses[SECOND] == "proved"
    prod = products.generate(root, rendered_from="5" * 40, commit_time=DATE)
    index = json.loads(prod.files[Path("targets/index.json")])
    (entry,) = [t for t in index["targets"] if t["target_id"] == TARGET_ID]
    assert entry["status"] == "resolved"


# --- Q14: the notices an import owes -------------------------------------------------------------


def test_a_graph_with_no_import_renders_its_notices_byte_for_byte_as_before(
    tmp_path: Path,
) -> None:
    root = new_graph(tmp_path)
    targets = [graphmod.load_target(root, t) for t in products.target_ids(root)]
    assert products.notices_text(targets) is None  # nothing copied in: no file
    # A target with a licensed statement source and no import: exactly F14-R12's file.
    stage(
        root,
        tmp_path,
        doc=record_doc(
            sources=[
                {
                    "kind": "formal-conjectures",
                    "url": "https://github.com/google-deepmind/formal-conjectures/blob/x/A.lean",
                    "accessed": "2026-11-29",
                    "licence": "Apache-2.0",
                    "attribution": "Copyright 2025 The Formal Conjectures Authors.",
                    "quote_policy": "cite",
                }
            ]
        ),
    )
    targets = [graphmod.load_target(root, t) for t in products.target_ids(root)]
    doc = intake.load_doc(target_path(root))
    assert doc is not None
    expected = intake.render_notices(intake.notices_entries(TARGET_ID, doc)).encode("utf-8")
    assert products.notices_text(targets) == expected
    assert expected.decode().endswith(
        f"## {TARGET_ID}\n\n"
        "- upstream: google-deepmind/formal-conjectures "
        "(https://github.com/google-deepmind/formal-conjectures/blob/x/A.lean)\n"
        "- licence: Apache-2.0\n"
        "- attribution: Copyright 2025 The Formal Conjectures Authors.\n"
    )


def test_the_notices_list_each_source_of_each_import(tmp_path: Path) -> None:
    root = new_graph(tmp_path)
    sources = [
        {
            "id": "main",
            "url": "https://github.com/plby/lean-proofs",
            "commit": "8" * 40,
            "path": "src/latest",
            "dest": ["Fix/Main.lean"],
            "licence": "Apache-2.0",
            "grant": None,
            "notice": "Copyright (c) 2026 A. Fixture. Released under Apache 2.0.",
        },
        {
            "id": "rest",
            "url": "https://example.org/fixture",
            "commit": "1" * 40,
            "path": "",
            "dest": ["Fix/Basic.lean", "Fix/Order.lean"],
            "licence": None,
            "grant": {
                "grantor": "B. Grantor",
                "date": "2026-11-28",
                "licence": "MIT",
                "scope": "every file of the repository",
                "kept": "a message of 2026-11-28 held by the curator",
            },
        },
    ]
    staged = stage_import(tmp_path, sources=sources)
    stage(root, tmp_path, import_dirs=[staged])
    targets = [graphmod.load_target(root, t) for t in products.target_ids(root)]
    assert products.notices_text(targets) is None  # staged, not merged: nothing is owed yet
    merge_import(root, staged)
    text = products.notices_text(targets)
    assert text is not None
    assert text.decode() == intake.NOTICES_HEAD + (
        f"\n## {TARGET_ID}: import {NAME}, source main\n\n"
        f"- upstream: plby/lean-proofs (https://github.com/plby/lean-proofs) at {'8' * 40}, "
        "src/latest\n"
        "- licence: Apache-2.0\n"
        "- notice: Copyright (c) 2026 A. Fixture. Released under Apache 2.0.\n"
        f"\n## {TARGET_ID}: import {NAME}, source rest\n\n"
        f"- upstream: example.org (https://example.org/fixture) at {'1' * 40}\n"
        "- licence: MIT, by grant of B. Grantor on 2026-11-28 (every file of the repository; "
        "kept: a message of 2026-11-28 held by the curator)\n"
    )
    # The rendered product carries the same file.
    prod = products.generate(root, rendered_from="5" * 40, commit_time=DATE)
    assert prod.files[Path(intake.NOTICES_FILE)] == text
    # An import whose record does not read is left out, and the graph still has products.
    (import_build.import_dir(root, TARGET_ID, NAME) / "import.yaml").write_text("schema: nope\n")
    assert products.notices_text(targets) is None


# --- the command line ----------------------------------------------------------------------------


def write_inputs(tmp_path: Path) -> dict[str, Path]:
    inputs = tmp_path / "inputs"
    node = inputs / SECOND
    node.mkdir(parents=True)
    files = {
        "record": inputs / "target.yaml",
        "statement": inputs / "Statement.lean",
        "witness": inputs / "Witness.lean",
        "node": node,
    }
    files["record"].write_text(yaml.safe_dump(record_doc(), sort_keys=False))
    files["statement"].write_text(STATEMENT)
    files["witness"].write_text(WITNESS)
    (node / "Statement.lean").write_text(SECOND_STATEMENT)
    (node / "Witness.lean").write_text(SECOND_WITNESS)
    (node / "Relation.lean").write_text(SECOND_RELATION)
    return files


def import_proof_argv(
    root: Path, tmp_path: Path, files: dict[str, Path], staged: Path
) -> list[str]:
    return [
        "intake", "import-proof", TARGET_ID,
        "--graph", str(root),
        "--from", str(files["record"]),
        "--statement", str(files["statement"]),
        "--witness", str(files["witness"]),
        "--import", str(staged),
        "--node", str(files["node"]),
        "--spec", str(layout.gate_spec_path(root, TARGET)),
        "--author", CURATOR,
        "--date", DATE,
        "--out", str(tmp_path / "cli-out"),
    ]  # fmt: skip


def test_the_command_stages_the_intake_and_prints_the_plan(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = new_graph(tmp_path)
    files = write_inputs(tmp_path)
    staged = stage_import(tmp_path)
    argv = [*import_proof_argv(root, tmp_path, files, staged), "--no-toolchain"]
    argv += ["--memory-mib", "7168"]
    assert cli.main(argv) == cli.EXIT_PASS
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is True and out["target"] == TARGET_ID and out["origin"] == "imported"
    assert out["imports"] == [NAME] and [n["node"] for n in out["nodes"]] == [SECOND]
    assert out["nodes"][0]["relation"] == "resolves"  # read from Relation.lean's own line
    assert [p["pull_request"] for p in out["pull_requests"]][:2] == ["intake", f"import {NAME}"]
    spec = schemas.load_json(layout.gate_spec_path(root, TARGET_ID), "gate-spec/v1")
    assert spec["step3_caps"]["memory_mib"] == 7168
    written = {c.path for c in additions(root, target_path(root))}
    assert set(out["written"]) == written
    # The proof-file helper, through the command line, once the import is on the tree.
    merge_import(root, staged)
    argv = ["intake", "import-proof-file", TARGET_ID, "--graph", str(root), "--node", ROOT]
    code = cli.main([*argv, "--theorem", ENTRY, "--module", "Fix.Main"])
    assert code == cli.EXIT_PASS
    said = json.loads(capsys.readouterr().out)
    assert said["written"] == [f"targets/{TARGET_ID}/nodes/{ROOT}/Proof.lean"]
    assert said["imports"] == ["Fix.Main"] and said["term"] == ENTRY


def test_the_commands_refusals_exit_nonzero_and_name_the_reason(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = new_graph(tmp_path)
    files = write_inputs(tmp_path)
    argv = [
        *import_proof_argv(root, tmp_path, files, tmp_path / "nowhere" / NAME),
        "--no-toolchain",
    ]
    assert cli.main(argv) != cli.EXIT_PASS
    assert "no import is staged at" in capsys.readouterr().err
    assert not target_path(root).exists()
    # A node directory that says a relation it carries no proof of.
    (files["node"] / "Relation.lean").unlink()
    (files["node"] / "relation").write_text("resolves\n")
    argv = [*import_proof_argv(root, tmp_path, files, stage_import(tmp_path)), "--no-toolchain"]
    assert cli.main(argv) != cli.EXIT_PASS
    assert "relation proof" in capsys.readouterr().err
    assert not target_path(root).exists()


# --- lean tier: the real toolchain, end to end ---------------------------------------------------


@pytest.mark.lean
def test_real_intake_import_build_and_helper_written_proofs_pass_the_gate(  # noqa: PLR0917
    tmp_path: Path,
    real_toolchain: toolchain.LocalToolchain,
    lean_pkg: Path,
    store: MemoryStore,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The command with real admission (the root and the further node, its relation proof
    elaborated against the root), then the import as its pull request adds it, the import build
    on the fixture, and the two proofs exactly as the helper writes them through the gate."""
    seam = toolchain.LocalToolchain(real_toolchain.elan, lean_pkg)
    monkeypatch.setattr(toolchain.LocalToolchain, "from_settings", classmethod(lambda _c, _s: seam))
    root = new_graph(tmp_path)
    files = write_inputs(tmp_path)
    staged = stage_import(tmp_path)
    assert cli.main(import_proof_argv(root, tmp_path, files, staged)) == cli.EXIT_PASS, (
        capsys.readouterr().err
    )
    out = json.loads(capsys.readouterr().out)
    assert [c["ok"] for c in out["admission"]] == [True]
    second = Path(out["nodes"][0]["staged"])
    # The intake as staged is what the gate classifies as one.
    c = modes.classify(additions(root, target_path(root)), author=CURATOR, curators=curators())
    assert c.mode == "intake" and c.problems == ()
    merge_import(root, staged)
    outcome = build_import(tmp_path, root, seam, store)
    assert sorted(m["module"] for m in outcome.attestation["modules"]) == [
        "Fix.Basic",
        "Fix.Main",
        "Fix.Order",
    ]
    shutil.copytree(second, target_path(root) / "nodes" / SECOND)
    for node_id, extra in ((ROOT, []), (SECOND, ["--term", SECOND_TERM])):
        argv = ["intake", "import-proof-file", TARGET_ID, "--graph", str(root)]
        argv += ["--node", node_id, "--theorem", ENTRY, *extra]
        assert cli.main(argv) == cli.EXIT_PASS, capsys.readouterr().err
        capsys.readouterr()
        verdict = pipeline.run_submission(context(tmp_path, root, node_id, seam, work=node_id))
        assert verdict.verdict == "pass", verdict.as_dict()
        assert [(s.step, s.result) for s in verdict.steps] == [
            (n, "pass") for n in (1, 2, 4, 5, 6, 7, 8)
        ]
