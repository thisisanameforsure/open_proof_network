"""F28-T13 (Q18): the join sees a parent's holes whether or not its statement imports its Context.

Found live on ``erdos-753`` (2026-11-30, the post-merge job of graph #2254): the sweep closed four
parents and failed on the root with ``hole hCor: no child closes it: erdos-753--h1:
erdos_753__h1 is not declared``. A node reaches its holes through its own ``Context`` module, and
the join elaborates the merged assembly under the header the assembly carries, which is its
statement's. Every statement the service writes imports the node's own Context (F08-T13,
F07-T23); a root is written by intake from the curator's text and does not, a statement is never
edited (D-3), and so no intake-written root could be closed by the sweep.

The join now stages the assembly with that one import, placed where ``layout.with_own_context``
puts it: the header step 2 already allows a submitted closing proof of the same node (F00-T10).
The merged file, its hash in the record, and the statement the kernel checks are untouched.

The shape here is the live one on Lean core: ``and-reassoc`` stands for the root (its statement
imports nothing), a one-hole partial has merged on it, and the hole is proved. The real join is
the lean tier's (``test_finding_root_closure_context_lean.py``).
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import samples
import yaml
from fakes import FAKE_RESOLVED, FakeToolchain
from harness import TARGET, copy_graph
from test_products import MERGE, ROOT_NODE, attest, nodes_dir, statement_hash

from opn_gate import close, closure, layout, outline, outline_graph, postmerge, scaffold, schemas
from opn_gate.steps import stage as staging

PARENT = "and-reassoc"
HOLE = f"{PARENT}--h1"
PARTIAL = "attempts/20261130T154531Z-struct-partial.lean"
PROP = "∀ p q r : Prop, (p ∧ q) ∧ r → p ∧ (q ∧ r)"
#: The merged assembly, under its statement's header: no import at all, as an intake root's.
ASSEMBLY = (
    f"theorem OpnProp.and_reassoc : {PROP} := by\n  have hCor : {PROP} := sorry\n  exact hCor\n"
)
FACTS = close.Facts(
    graph_commit="c" * 40,
    network_commit="d" * 40,
    lean_toolchain="leanprover/lean4:v4.33.1",
    mathlib_sha=None,
    timestamp="2026-11-30T19:17:15Z",
)


def root_with_a_proved_hole(tmp_path: Path) -> Path:
    """The fixture with ``and-reassoc`` in the state the live root was in: no ``Proof.lean``, a
    merged one-hole partial, and the hole's node — written as the post-merge job writes one —
    proved by a merged proof."""
    root = copy_graph(tmp_path, publish=True)
    nodes = nodes_dir(root)
    parent = nodes / PARENT
    assert not layout.imports_own_context(PARENT, (parent / "Statement.lean").read_text())
    (parent / "Proof.lean").unlink()
    (parent / PARTIAL).write_text(ASSEMBLY, encoding="utf-8")

    child = nodes / HOLE
    child.mkdir()
    for sub in layout.REQUIRED_DIRS:
        (child / sub).mkdir()
    statement = postmerge.child_statement(HOLE, SimpleNamespace(name="hCor", closed_type=PROP))
    (child / "Statement.lean").write_text(statement, encoding="utf-8")
    (child / "Context.lean").write_text(scaffold.context_for(nodes, ()), encoding="utf-8")
    (child / "Witness.lean").write_text("theorem witness : True := trivial\n", encoding="utf-8")
    proof = statement.replace(
        ":= by\n  sorry\n", ":= by\n  intro p q r h\n  exact ⟨h.1.1, h.1.2, h.2⟩\n"
    )
    assert proof != statement
    (child / "Proof.lean").write_text(proof, encoding="utf-8")
    meta = samples.meta(
        id=HOLE,
        schema="meta/v3",
        origin="skeleton-hole",
        tutorial=False,
        **{"statement-hash": schemas.content_hash(statement.encode())},
    )
    (child / "META.yaml").write_text(yaml.safe_dump(meta, sort_keys=False), encoding="utf-8")

    # what the post-merge job leaves on the parent: the hole as a dep, its signature in Context
    doc = yaml.safe_load((parent / "META.yaml").read_text())
    doc["deps"] = [HOLE]
    (parent / "META.yaml").write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    (parent / "Context.lean").write_text(scaffold.context_for(nodes, (HOLE,)), encoding="utf-8")

    partial = samples.attestation(
        node_id=PARENT,
        statement_hash=statement_hash(root, PARENT),
        merge_commit=MERGE,
        artifact_hash=None,
        steps=[
            {"step": 1, "name": "toolchain", "result": "pass", "diagnostic": None},
            {
                "step": 2,
                "name": "paths",
                "result": "pass",
                "diagnostic": {
                    "code": "partial-submission",
                    "message": f"a partial proof: {PARTIAL} (D-12 #5)",
                    "details": {"path": PARTIAL},
                },
            },
            {
                "step": 4,
                "name": "kernel-replay",
                "result": "pass",
                "diagnostic": {
                    "code": "artifact-partial",
                    "message": "partial",
                    "details": {"holes": ["hCor"], "kind": "partial"},
                },
            },
        ],
    )
    (root / "attestations").mkdir(exist_ok=True)
    (root / "attestations" / "000001.json").write_bytes(schemas.canonical_json(partial))
    attest(
        root,
        HOLE,
        n=2,
        artifact_hash=schemas.content_hash(proof.encode()),
        footprint={"nodes": []},
    )
    return root


def test_the_sweep_hands_the_join_an_assembly_that_sees_the_nodes_holes(tmp_path: Path) -> None:
    """The defect: the root's statement does not import its Context, so the module the join
    elaborated could not name the hole's theorem. What reaches the join imports the node's own
    Context, which the build generated over the hole's proof."""
    root = root_with_a_proved_hole(tmp_path)
    fake = FakeToolchain()
    results = close.sweep(
        fake, FAKE_RESOLVED, root, TARGET, tmp_path / "work", facts=FACTS, timeout_s=60
    )
    assert [(r.node, r.ok) for r in results] == [(PARENT, True)]
    [req] = fake.close_requests
    assert (req.module, req.decl) == (layout.node_module(PARENT, "Proof"), "OpnProp.and_reassoc")
    staged = req.file.read_text(encoding="utf-8")
    assert layout.imports_own_context(PARENT, staged), staged
    # ... and nothing else differs from the merged assembly
    assert staged == layout.with_own_context(ASSEMBLY, PARENT)
    context = (req.file.parent / "Context.lean").read_text(encoding="utf-8")
    assert f"import {layout.node_module(HOLE, 'Proof')}" in context


def test_the_record_still_names_the_merged_assembly_byte_for_byte(tmp_path: Path) -> None:
    """The import is the staged copy's. The merged file is not touched and the record's source
    hash is the merged file's, so the record names what the gate attested."""
    root = root_with_a_proved_hole(tmp_path)
    merged = nodes_dir(root) / PARENT / PARTIAL
    [result] = close.sweep(
        FakeToolchain(), FAKE_RESOLVED, root, TARGET, tmp_path / "work", facts=FACTS, timeout_s=60
    )
    assert merged.read_text(encoding="utf-8") == ASSEMBLY
    assert result.record is not None
    assert result.record["source"] == {
        "path": PARTIAL,
        "hash": schemas.content_hash(ASSEMBLY.encode()),
        "text": None,
    }
    assert result.record["statement_hash"] == statement_hash(root, PARENT)


def test_a_dependent_joins_the_closed_node_under_the_same_header(tmp_path: Path) -> None:
    """Step 4 of anything built over a node closed this way joins it again (``stage_closure``):
    the assembly it stages for that join carries the import too, or the dependent could never
    build."""
    root = root_with_a_proved_hole(tmp_path)
    close.sweep(
        FakeToolchain(), FAKE_RESOLVED, root, TARGET, tmp_path / "work", facts=FACTS, timeout_s=60
    )
    assert closure.path_for(nodes_dir(root) / PARENT).is_file()
    node = layout.load_node(nodes_dir(root) / ROOT_NODE, TARGET)
    assert not isinstance(node, list)
    staged = staging.stage(node, tmp_path / "dependent")
    assert staged.problems == ()
    assert staged.joined[PARENT] == staging.Joined(
        decl="OpnProp.and_reassoc", children=((HOLE, "and_reassoc__h1"),)
    )
    text = (staged.root / staged.rel(PARENT, "Proof")).read_text(encoding="utf-8")
    assert text == layout.with_own_context(ASSEMBLY, PARENT)


def test_an_outline_still_reads_the_merged_assembly_as_it_merged(tmp_path: Path) -> None:
    """The import belongs to the join alone: an outline's positions are the merged file's, so the
    outline job stages the partial unchanged (green before the fix and after it)."""
    root = root_with_a_proved_hole(tmp_path)
    digest = schemas.content_hash(ASSEMBLY.encode())
    job = outline_graph.build(
        FakeToolchain(),
        FAKE_RESOLVED,
        root,
        outline_graph.Found(TARGET, PARENT, outline.Artifact(PARTIAL, digest, "partial")),
        tmp_path / "outline",
        timeout_s=60,
    )
    assert job.file.read_text(encoding="utf-8") == ASSEMBLY


def test_an_assembly_that_already_imports_its_context_is_staged_as_it_is() -> None:
    """Idempotent: the service's nodes, and a partial whose author added the line (F00-T10), are
    joined exactly as before."""
    already = layout.with_own_context(ASSEMBLY, PARENT)
    assert staging.join_source(already, PARENT) == already
