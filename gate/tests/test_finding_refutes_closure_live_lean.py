"""F28-T14 (Q19), the real toolchain: the sweep closes a root through a live-shaped disproof.

The fast tier (``test_finding_refutes_closure_live.py``) shows what the sweep stages and in what
order; only Lean can say whether the composed refutation means anything: that the helper made of a
commented, universe-declaring ``Relation.lean`` elaborates under the statement's own ``open``
lines, that the variant's module is there to import, and that the kernel accepts ``¬ root``.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from harness import TARGET
from test_close import FACTS
from test_finding_refutes_closure_live import RELATION, refuted_root
from test_products import ROOT_NODE, nodes_dir

from opn_gate import close, closure
from opn_gate.toolchain import LocalToolchain, ResolvedToolchain

pytestmark = pytest.mark.lean


def test_the_sweep_closes_the_root_as_refuted(
    tmp_path: Path, real_toolchain: LocalToolchain, pinned: ResolvedToolchain, lean_pkg: Path
) -> None:
    root = refuted_root(tmp_path)
    seam = LocalToolchain(real_toolchain.elan, lean_pkg)
    results = close.sweep(seam, pinned, root, TARGET, tmp_path / "work", facts=FACTS, timeout_s=300)
    assert [(r.node, r.ok, r.reason, r.detail) for r in results] == [(ROOT_NODE, True, None, "")]
    record = closure.load(nodes_dir(root) / ROOT_NODE)
    assert record is not None and record["verdict"] == closure.VERDICT_REFUTED
    assert "theorem OpnProp.all_small_refuted : ¬ (" in record["source"]["text"]


def test_a_relation_that_proves_less_records_nothing(
    tmp_path: Path, real_toolchain: LocalToolchain, pinned: ResolvedToolchain, lean_pkg: Path
) -> None:
    """The kernel, not the composing, decides: an implication to the negation of a stronger claim
    (``n < 1``) is a true theorem and no refutation of the root."""
    root = refuted_root(tmp_path, RELATION.replace("→ n < 3", "→ n < 1").replace(
        "(Nat.not_lt.mpr h)", "(by omega)"
    ))  # fmt: skip
    seam = LocalToolchain(real_toolchain.elan, lean_pkg)
    [result] = close.sweep(
        seam, pinned, root, TARGET, tmp_path / "work", facts=FACTS, timeout_s=300
    )
    assert (result.ok, result.reason) == (False, close.JOIN_FAILED), result.detail
    assert "ismatch" in result.detail
    assert closure.load(nodes_dir(root) / ROOT_NODE) is None
