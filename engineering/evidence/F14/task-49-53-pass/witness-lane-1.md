# Lane 1 — witness repair, run 4 (2026-12-03)

Probe notes: the hosted witness route refuses a statement with more than one theorem, so for
conjecture-1-3, conjecture40, erdos-713 and of-t2-of-toronto-space the *probe only* renamed the
inlined defs' `theorem`/`lemma` to `def` (DEFIFY), inlined the defs in `import Defs.*` dependency
order rather than alphabetical (the brief's sorted order put users before definers), and for
of-t2-of-toronto-space split `end Set.HasDensity` into `end HasDensity` / `end Set` (the preview
program otherwise resolved the theorem as `Set.HasDensity.Opn.of_t2_of_torontoSpace`). None of this
touches the drafts or the witnesses. Helper and requests: `wpass4/l1/`.

| id | verdict | checks | expected type | note |
|---|---|---|---|---|
| inverse-galois-problem | ACCEPTED | 2 | `∃ (G : Type u_1) (inst : Fintype G) (inst : Group G), True` | `PUnit` at universe `u_1` (old witness used `Type`, i.e. universe 0) |
| dean-conjecture | ACCEPTED | 2 | `∃ (k : ℕ) (V : Type) (inst : Fintype V) (inst_1 : DecidableEq V) (G : SimpleGraph V) (inst_2 : DecidableRel G.Adj), (3 : ℕ) ≤ k ∧ k ≤ G.minDegree` | k = 3, ⊤ on Fin 4; `apply le_minDegree_of_forall_le_degree` (old call fed `3` as the graph) |
| mathoverflow-339137 | ACCEPTED | 3 | `∃ (P : ℝ[X]) (Q : ℝ[X]) (R : ℝ[X]), P.Monic ∧ Q.Monic ∧ (∀ c ∈ P.coeffs, (0 : ℝ) ≤ c) ∧ (∀ c ∈ Q.coeffs, (0 : ℝ) ≤ c) ∧ R = P * Q ∧ IsZeroOne R` | P = Q = R = 1; `coeffs 1 = {1}` by `ext; simp [mem_coeffs_iff, coeff_one]` |
| ringel-conjecture | ACCEPTED | 2 | `∃ (V : Type) (T : SimpleGraph V) (n : ℕ), Finite V ∧ T.IsTree ∧ T.edgeSet.ncard = n` | ⊥ on Unit, n = 0; `connected_iff` takes the graph explicitly; `Finite V` is a conjunct, not a binder |
| sumner-conjecture | ACCEPTED | 2 | `∃ (n : ℕ) (W : Type) (inst : Fintype W) (inst_1 : DecidableEq W) (D : Digraph W) (inst_2 : DecidableRel D.Adj) (V : Type) (inst_3 : Fintype V) (inst_4 : DecidableEq V) (G : Digraph V) (inst_5 : DecidableRel G.Adj), (2 : ℕ) ≤ n ∧ Fintype.card W = n ∧ IsOrientedTree D ∧ Fintype.card V = (2 : ℕ) * n - (2 : ℕ) ∧ G.IsTournament` | n = 2, arc 0→1 on Fin 2 for both; tree ⊤ on Fin 2 via `isTree_iff_connected_and_card` |
| conjecture40 | ACCEPTED | 2 | `∃ (α : Type u_1) (inst : Fintype α) (inst_1 : DecidableEq α) (G : SimpleGraph α), Nontrivial α ∧ G.Connected ∧ (1 : ℕ) < Fintype.card α` | ⊤ on `ULift.{u_1} Bool`; old witness lacked `Nontrivial` and the universe; `top_adj.mpr` → `simpa` |
| of-t2-of-toronto-space | ACCEPTED | 3 | `∃ (X : Type u_1) (inst : TopologicalSpace X) (inst_1 : TorontoSpace X), T2Space X` | `PUnit`, `Finite.torontoSpace`; `TorontoSpace` is a Type-valued class so it is a binder, `T2Space` the conjunct |
| erdos-713 | ACCEPTED | 2 | `∃ (q : ℕ) (G : SimpleGraph (Fin q)), G.IsBipartite ∧ (2 : ℕ) ≤ G.edgeFinset.card` | pathGraph 3; `IsBipartite` is a 2-colouring here, so parity colouring via `Coloring.mk` (old witness gave two vertex sets) |
| conjecture-1-3 | ACCEPTED | 6 (2 timeouts) | `∃ (p : ℕ) (q : ℕ) (μ : Measure 𝕋), (2 : ℕ) ≤ p ∧ (2 : ℕ) ≤ q ∧ p.MultiplicativelyIndependent q ∧ IsProbabilityMeasure μ ∧ MeasureTheory.IsAtomLess μ ∧ MeasurePreserving (Tn p) μ μ ∧ MeasurePreserving (Tn q) μ μ` | p = 2, q = 3, μ = volume: irrationality of log 2/log 3 by parity of 2^b = 3^a; atomless by a finite ball cover (`AddCircle.volume_closedBall 1 ε`); preservation from `AddCircle.ergodic_nsmul` |

Summary: ACCEPTED 9, WRITTEN-UNCHECKED 0, DECLINED 0, DRAFT-DEFECT 0.
Draft defects: none. Probe-side limits (not draft defects): the witness route's one-theorem rule (4 rows), alphabetical defs inlining in the brief's recipe (3 rows), and the preview program's handling of `end A.B` (1 row).
