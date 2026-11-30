import Mathlib
import Defs.ListColouring
import Defs.ChoiceNumber
import Defs.CompleteMultipartite

/-! Erdős problem 753 (calibration): Alon's theorem on choice numbers. Erdős, Rubin and Taylor
asked whether some `c > 0` has `ch(G) + ch(Gᶜ) > n ^ (1/2 + c)` for every graph `G` on `n`
vertices. The answer is no (N. Alon, Choice numbers of graphs: a probabilistic approach, Combin.
Probab. Comput. 1 (1992), 107–114). The statement is the network's own, written over the
target's definitions: for every `ε > 0` and every large enough `n` there is a graph `G` on `n`
vertices, with `G` `k`-choosable and its complement `l`-choosable, and `k + l ≤ n ^ (1/2 + ε)`.
"`k`-choosable with `k ≤ x`" is "`ch(G) ≤ x`" said without an infimum. The header imports all
three definition modules because a proof may not add an import and the paper's route goes
through `Opn.completeMultipartite`. A calibration target (Stages v3.17, F15-R14): a known
result. -/

theorem Opn.erdos_753 :
    ∀ ε : ℝ, 0 < ε → ∃ N : ℕ, ∀ n : ℕ, N ≤ n → ∃ G : SimpleGraph (Fin n), ∃ k l : ℕ,
      Opn.IsChoosable G k ∧ Opn.IsChoosable Gᶜ l ∧
        (k : ℝ) + (l : ℝ) ≤ (n : ℝ) ^ ((1 : ℝ) / 2 + ε) := by
  sorry
