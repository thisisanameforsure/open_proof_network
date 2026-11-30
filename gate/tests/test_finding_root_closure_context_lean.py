"""F28-T13 (Q18), the real toolchain: the sweep closes a root whose statement imports nothing.

The fast tier (``test_finding_root_closure_context.py``) shows what reaches the join; a fake join
cannot say whether Lean then finds the hole's theorem, which is the whole defect (live on
``erdos-753``: ``hole hCor: no child closes it: erdos-753--h1: erdos_753__h1 is not declared``).
Here the gate's own sweep runs over the same Lean-core tree with the pinned toolchain and the
built ``opn-close``: the staged modules are compiled, the join elaborates the assembly, the kernel
accepts the root's theorem, and a node built over the closed root joins it again.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from harness import TARGET
from test_finding_root_closure_context import (
    ASSEMBLY,
    FACTS,
    HOLE,
    PARENT,
    PARTIAL,
    root_with_a_proved_hole,
)
from test_products import ROOT_NODE, nodes_dir

from opn_gate import close, closure, layout, outline, outline_graph, schemas
from opn_gate.toolchain import LocalToolchain, ResolvedToolchain, module_output_path

pytestmark = pytest.mark.lean


def test_the_sweep_closes_a_root_whose_statement_does_not_import_its_context(
    tmp_path: Path, real_toolchain: LocalToolchain, pinned: ResolvedToolchain, lean_pkg: Path
) -> None:
    root = root_with_a_proved_hole(tmp_path)
    seam = LocalToolchain(real_toolchain.elan, lean_pkg)
    results = close.sweep(seam, pinned, root, TARGET, tmp_path / "work", facts=FACTS, timeout_s=300)
    assert [(r.node, r.ok, r.reason, r.detail) for r in results] == [(PARENT, True, None, "")]
    record = closure.load(nodes_dir(root) / PARENT)
    assert record is not None
    assert record["link"] == {"kind": "route", "id": f"{PARENT}@1", "inputs": [HOLE]}
    assert record["source"]["path"] == PARTIAL
    assert record["source"]["hash"] == schemas.content_hash(ASSEMBLY.encode())
    assert "sorryAx" not in record["axioms"]

    # A node built over the closed root joins it in turn (step 4's staging), and its own merged
    # proof, which uses the root's theorem, compiles against the joined module.
    proof = (nodes_dir(root) / ROOT_NODE / "Proof.lean").read_bytes()
    job = outline_graph.build(
        seam,
        pinned,
        root,
        outline_graph.Found(
            TARGET, ROOT_NODE, outline.Artifact("Proof.lean", schemas.content_hash(proof), "proof")
        ),
        tmp_path / "dependent",
        timeout_s=300,
    )
    joined = job.search_path[0] / module_output_path(layout.node_module(PARENT, "Proof"), ".olean")
    assert joined.is_file()
    elab = seam.elaborate(
        pinned, job.file, job.module, job.search_path[0], root=job.file.parents[2], timeout_s=300
    )
    assert elab.ok, elab.errors or elab.stderr
