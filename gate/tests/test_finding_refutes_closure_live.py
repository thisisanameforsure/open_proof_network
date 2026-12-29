"""F28-T14 (Q19): a merged disproof closes its problem, for the files contributors really write.

Found live on 2026-12-28: twenty-nine reviewed proofs merged, eleven of them ``refutes`` variants
of a problem's root, and the sweep closed none of the eleven. Every one of its earlier tests put a
recorder in place of the staging and a bare two-line ``Relation.lean`` in the tree, so four
defects stood behind each other unseen:

* ``as_helper`` read a file's header up to its first comment, so a licence, a module comment or
  the ``-- relation:`` line itself left the file's ``open`` lines in the helper block, which may
  hold none (``link-refused``, ten of the eleven);
* the composed file was written as a dotfile in the node's directory, and the build's own layout
  check refused the directory for it (``build-failed``, the eleventh);
* the composed refutation restates the root's declaration as its negation, so the reading of a
  proof's use lines (which compares it with the statement) found none, and the variant's module
  was never staged or built.

A fourth stood behind those, and would have been worse than an open problem: with the record
written, loading the target asked what vouches for its root, which asked for the root, which
loaded the target. Every load of a problem closed by the sweep and not yet vouched for recursed
until Python stopped it, so the first such record would have ended the rendering of every product.

The real toolchain's half is ``test_finding_refutes_closure_live_lean.py``.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest
import samples
import yaml
from fakes import FAKE_RESOLVED, FakeToolchain
from harness import TARGET, copy_graph
from test_close import FACTS
from test_products import ROOT_NODE, attest, nodes_dir

from opn_gate import (
    close,
    closure,
    graph,
    layout,
    modes,
    paths,
    products,
    sandbox,
    scaffold,
    schemas,
)
from opn_gate.toolchain import ElabResult

VARIANT = "variant-refutes"

LICENCE = (
    "/-\nCopyright 2026 The Formal Conjectures Authors.\n\n"
    'Licensed under the Apache License, Version 2.0 (the "License");\n'
    "you may open it at https://www.apache.org/licenses/LICENSE-2.0\n-/\n"
)
#: The root as intake writes one: a licence, a module comment, several ``open`` lines, no
#: ``Context`` import, and a type that takes a universe.
ROOT_STATEMENT = (
    f"{LICENCE}\n"
    "/-! Every type is small. Open since 1964. -/\n\n"
    "open Nat List\nopen scoped Function\nopen Option\n\n"
    "/-- Every number of members is below three. -/\n"
    "theorem OpnProp.all_small (n : Nat) :\n"
    "    ∀ (V : Type u) (f : V → Nat),\n"
    "      (∃ v, f v = n) → n < 3 := by\n  sorry\n"
)
VARIANT_STATEMENT = "theorem OpnProp.big : ∃ n : Nat, 3 ≤ n := by\n  sorry\n"
#: The eleven live shapes in one: the label, a licence and an author's comment before the opens,
#: a subset of the statement's opens in another order, a ``universe`` line and a doc comment.
RELATION = (
    f"-- relation: refutes\n{LICENCE}\n"
    "open Option\nopen List\nopen scoped Function\n\n"
    "/- A contributor, with an agent. -/\n"
    "universe u_1\n\n"
    "/-- A large number refutes the bound. -/\n"
    "theorem relation :\n"
    "    (∃ n : Nat, 3 ≤ n) →\n"
    "    ¬ ∀ (n : Nat) (V : Type u_1) (f : V → Nat), (∃ v, f v = n) → n < 3 := by\n"
    "  intro ⟨n, h⟩ hall\n"
    "  exact absurd (hall n PUnit (fun _ => n) ⟨⟨⟩, rfl⟩) (Nat.not_lt.mpr h)\n"
)


def refuted_root(tmp_path: Path, relation: str = RELATION) -> Path:
    """The fixture with its root restated as an intake root, no proof of it, and a proved
    ``refutes`` variant beside it: the tree the post-merge job sweeps after a disproof merges."""
    root = copy_graph(tmp_path, publish=True)
    node = nodes_dir(root) / ROOT_NODE
    (node / "Statement.lean").write_text(ROOT_STATEMENT, encoding="utf-8")
    (node / "Context.lean").write_text("-- generated\n", encoding="utf-8")
    (node / "Proof.lean").unlink(missing_ok=True)
    meta = yaml.safe_load((node / "META.yaml").read_text(encoding="utf-8"))
    meta["deps"] = []
    meta["statement-hash"] = schemas.content_hash(ROOT_STATEMENT.encode())
    (node / "META.yaml").write_text(yaml.safe_dump(meta), encoding="utf-8")

    proposal = scaffold.Proposal(
        node_id=VARIANT,
        target_id=TARGET,
        statement=VARIANT_STATEMENT,
        witness="theorem witness : True := trivial\n",
        author="proposer",
        origin="variant",
        relation="refutes",
        relation_proof="theorem relation : True := trivial\n",
        date="2026-12-28T00:00:00Z",
    )
    written = scaffold.write(nodes_dir(root), proposal)
    (written / "Relation.lean").write_text(relation, encoding="utf-8")
    statement = (written / "Statement.lean").read_text(encoding="utf-8")
    proof = statement.replace("by\n  sorry", "⟨3, Nat.le_refl 3⟩")
    assert proof != statement
    (written / "Proof.lean").write_text(proof, encoding="utf-8")
    attest(
        root, VARIANT, n=5,
        artifact_hash=schemas.content_hash(proof.encode()), footprint={"nodes": []},
    )  # fmt: skip
    status = root / "targets" / TARGET / "status"
    status.mkdir(exist_ok=True)
    (status / "2026-12-28-curator.yaml").write_text(
        yaml.safe_dump(samples.target_status(root=ROOT_NODE)), encoding="utf-8"
    )
    return root


def helper(relation: str, prefix: str = ROOT_STATEMENT) -> str:
    st = layout.parse_statement(prefix)
    assert isinstance(st, layout.Statement), st
    return close.as_helper(relation, "variant", st.prefix)


# --- 1. the header is read past its comments --------------------------------------------------


def test_a_commented_header_leaves_no_command_in_the_helper_block() -> None:
    block = helper(RELATION)
    assert paths.helper_problem(block, first_line=1) is None
    code = layout.strip_comments(block)
    assert "open" not in code.split()
    assert "universe" not in code.split()


def test_the_comments_stay_since_they_name_the_authors() -> None:
    block = helper(RELATION)
    assert "A contributor, with an agent." in block
    assert "Copyright 2026 The Formal Conjectures Authors." in block
    assert "/-- A large number refutes the bound. -/\nprivate theorem opn_closing_link" in block


def test_a_universe_the_file_declares_becomes_the_theorems_own() -> None:
    assert "private theorem opn_closing_link.{u_1} :" in helper(RELATION)
    # one no declaration names is dropped, and a declaration that lists its own is left alone
    unused = RELATION.replace("universe u_1", "universe w u_1")
    assert ".{u_1} :" in helper(unused)
    listed = RELATION.replace("universe u_1\n", "universe w\n").replace(
        "theorem relation :", "theorem relation.{u_1} :"
    )
    assert "private theorem opn_closing_link.{u_1} :" in helper(listed)


@pytest.mark.parametrize(
    "line",
    ["open Nat", "open List Nat", "open scoped Nat", "open scoped Function"],
)
def test_an_open_is_the_statements_when_every_name_in_it_is(line: str) -> None:
    text = RELATION.replace("open Option\nopen List\nopen scoped Function\n", f"{line}\n")
    assert paths.helper_problem(helper(text), first_line=1) is None


@pytest.mark.parametrize(
    "line",
    [
        "open Classical",  # not the statement's
        "open Nat Classical",
        "open Function",  # the statement opens it scoped only: its names are not in scope
        "open Nat hiding succ",
        "open Nat (succ)",
    ],
)
def test_an_open_the_statement_does_not_carry_is_refused_behind_a_comment_too(line: str) -> None:
    text = RELATION.replace("open Option\nopen List\nopen scoped Function\n", f"{line}\n")
    with pytest.raises(close.LinkError, match="does not open"):
        helper(text)


def test_an_open_below_the_first_declaration_stays_and_is_refused() -> None:
    """Only the header is lifted: a command between declarations is still the file's own, and
    step 2's rule on helper blocks answers for it."""
    block = helper(f"{RELATION}\nopen Nat\n")
    problem = paths.helper_problem(block, first_line=1)
    assert problem is not None
    line = block.splitlines().index("open Nat") + 1
    assert (problem.code, problem.details["line"]) == ("helper-forbidden", line)


# --- 2. the sweep builds what it composed -------------------------------------------------------


def test_the_sweep_closes_a_live_shaped_root_through_the_real_staging(tmp_path: Path) -> None:
    """No recorder: the sweep stages the composed refutation, builds the variant's module it
    imports, elaborates it, and leaves the record, with nothing else in the node's directory."""
    root = refuted_root(tmp_path)
    node = nodes_dir(root) / ROOT_NODE
    before = sorted(p.relative_to(node) for p in node.rglob("*"))
    fake = FakeToolchain()
    results = close.sweep(
        fake, FAKE_RESOLVED, root, TARGET, tmp_path / "work", facts=FACTS, timeout_s=60
    )
    assert [(r.node, r.ok, r.reason, r.detail) for r in results] == [(ROOT_NODE, True, None, "")]
    record = closure.load(node)
    assert record is not None and record["verdict"] == closure.VERDICT_REFUTED
    built = [c for c in fake.calls if c.startswith("elaborate:")]
    variant = f"elaborate:{layout.node_module(VARIANT, 'Proof')}"
    own = f"elaborate:{layout.node_module(ROOT_NODE, 'Proof')}"
    assert variant in built, built
    assert built.index(variant) < built.index(own)
    after = sorted(p.relative_to(node) for p in node.rglob("*") if p.name != closure.FILE)
    assert after == before


@pytest.mark.parametrize(
    ("killed", "reason"),
    [
        (sandbox.MemoryExceeded(["lean"], 1.0, 4096), "memory-exceeded"),
        (subprocess.TimeoutExpired(["lean"], 600.0), "timeout"),
    ],
)
@pytest.mark.parametrize("module", [VARIANT, ROOT_NODE])
def test_a_build_killed_at_a_cap_fails_that_problem_and_not_the_sweep(
    tmp_path: Path, killed: Exception, reason: str, module: str
) -> None:
    """Found by the dry run over the eleven: erdos-1075's variant was killed at the 4 GiB cap, and
    the exception left the sweep, which visits every target in one process."""

    class Killed(FakeToolchain):
        def elaborate(self, *args: Any, **kw: Any) -> ElabResult:
            if args[2] == layout.node_module(module, "Proof"):
                raise killed
            return super().elaborate(*args, **kw)

    root = refuted_root(tmp_path)
    [result] = close.sweep(
        Killed(), FAKE_RESOLVED, root, TARGET, tmp_path / "work", facts=FACTS, timeout_s=60
    )
    assert (result.ok, result.reason) == (False, reason)
    assert "lean" in str(result.detail)
    node = nodes_dir(root) / ROOT_NODE
    assert closure.load(node) is None
    assert not (node / close.LINK_FILE).exists()


# --- 3. a problem closed by the sweep still loads --------------------------------------------


def swept(tmp_path: Path) -> Path:
    root = refuted_root(tmp_path)
    [result] = close.sweep(
        FakeToolchain(), FAKE_RESOLVED, root, TARGET, tmp_path / "work", facts=FACTS, timeout_s=60
    )
    assert result.ok, result.detail
    return root


def published(root: Path) -> dict[str, Any]:
    """The target's row of ``targets/index.json``, rendered over ``root``."""
    made = products.generate(root, rendered_from="0" * 40, commit_time="2026-12-28T22:00:00Z")
    made.write(root)
    index = schemas.load_json(root / "targets" / "index.json", products.INDEX_SCHEMA)
    return next(t for t in index["targets"] if t["target_id"] == TARGET)


def test_a_closed_root_nothing_vouches_for_loads_and_is_settled(tmp_path: Path) -> None:
    """D-12 v3.59: the disproof settles the problem, and its unchecked statement stays a fact of
    its own in the products: the grade does not rise with the status."""
    root = swept(tmp_path)
    tg = graph.load_target(root, TARGET)
    assert tg.statuses[ROOT_NODE] == "refuted"
    assert tg.root == graph.root_of(root, TARGET) == ROOT_NODE
    assert modes.root_vouched(root / "targets" / TARGET) is None
    closed, was = published(root), published(refuted_root(tmp_path / "before"))
    assert (was["status"], closed["status"]) == ("active", "resolved")
    assert closed["fidelity"] == was["fidelity"]
    frontier = schemas.load_json(root / "frontier.json", products.FRONTIER_SCHEMA)
    assert ROOT_NODE not in {e["node_id"] for e in frontier["entries"]}
