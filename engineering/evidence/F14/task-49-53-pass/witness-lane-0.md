# Witness repair, lane 0 (run 4, 2026-12-03)

Probe notes: the hosted witness route counts every `theorem`/`lemma` in the concatenated statement, so the probe (`l0/chk.py`) marks the ported defs' lemmas `private` (not counted, still referenceable in one file); it orders `defs/` by their `import Defs.*` lines (alphabetical order put `Local` before `NumberTheoryPrimitive` in mod-216-of-a and failed); and it prepends the statement's `open` lines to the witness, as the driver does. Written `Witness.lean` files carry no `open`/`import`. Each ACCEPTED row also had zero errors and only standard axioms (fortune: none).

| id | verdict | checks | expected type | note |
|---|---|---|---|---|
| fortune-conjecture | ACCEPTED | 2 | `∃ (n : ℕ), True` | `⟨0, trivial⟩` |
| kotzig-conjecture | ACCEPTED | 2 | `∃ (V : Type) (T : SimpleGraph V) (n : ℕ), Finite V ∧ T.IsTree ∧ T.edgeSet.ncard = n` | binder order fixed; ⊥ on `Unit`, n = 0 |
| mod-216-of-a | ACCEPTED | 3 | `∃ (n : ℕ), A n` | n = 108; unfold, `sigma_one_apply`, `decide` |
| tournament-anti-sidorenko-trees-conjecture-tournamenton | ACCEPTED | 2 | `∃ (V : Type u_1) (inst : Fintype V) (inst : DecidableEq V) (T : SimpleGraph V) (inst : DecidableRel T.Adj), T.IsTree` | universe fix: ⊥ on `ULift (Fin 1)` |
| conjecture84 | ACCEPTED | 2 | `∃ (α : Type u_1) (inst : Fintype α) (inst_1 : DecidableEq α) (G : SimpleGraph α) (inst_2 : DecidableRel G.Adj), Nontrivial α ∧ G.Connected ∧ (0 : ℕ) < G.minDegree` | ⊤ on `ULift (Fin 2)`; `top_connected` does not exist, connectivity via `connected_iff`; `le_minDegree_of_forall_le_degree` |
| conjecture199 | ACCEPTED | 3 | `∃ (α : Type u_1) (inst : Fintype α) (inst_1 : DecidableEq α) (G : SimpleGraph α), Nontrivial α ∧ G.Connected ∧ G.largestInducedTreeSize - (2 : ℕ) ≤ G.vertexConnectivity` | ⊤ on `ULift (Fin 2)`; tree size ≤ 2 by `csSup_le'`, 2 - 2 = 0 |
| sheehan-conjecture | ACCEPTED | 2 | `∃ (V : Type) (inst : Fintype V) (inst_1 : DecidableEq V) (G : SimpleGraph V) (inst_2 : DecidableRel G.Adj) (v : V) (c : G.Walk v v), (∀ (v : V), G.degree v = (4 : ℕ)) ∧ IsHamiltonianCycle G c` | K₅, cycle 0→1→2→3→4→0; `isTrail_def` then `decide` on edges' `Nodup` |
| petersen-coloring-conjecture | ACCEPTED | 3 | `∃ (V : Type) (inst : Fintype V) (inst_1 : DecidableEq V) (G : SimpleGraph V) (inst_2 : DecidableRel G.Adj), (∀ (v : V), G.degree v = (3 : ℕ)) ∧ G.IsBridgeless` | K₄; `isBridge_iff` leaves only `¬Reachable`, bypass v–x–w in `deleteEdges` |
| berge-fulkerson-conjecture | ACCEPTED | 3 | `∃ (V : Type) (inst : Fintype V) (inst_1 : DecidableEq V) (G : SimpleGraph V) (inst_2 : DecidableRel G.Adj), IsCubic G ∧ G.IsBridgeless` | as petersen; `IsCubic` unfolded rather than `decide` (classical instance) |
| erdos-1173 | DECLINED | 0 | `∃ f, Cardinal.GCH ∧ Erdos1173.IsSetMapping f` (from the gate) | hypothesis is GCH, independent of ZFC: no witness exists in Lean |

ACCEPTED 9, WRITTEN-UNCHECKED 0, DECLINED 1 (erdos-1173, GCH), DRAFT-DEFECT 0.
Draft defects: none. (Probe-only limits, not draft defects: the route's one-theorem count over ported lemmas, and alphabetical `defs/` order.)
