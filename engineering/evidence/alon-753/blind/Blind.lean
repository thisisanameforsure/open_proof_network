import Mathlib

namespace Blind

/-- (D) `G` is `k`-choosable: for every assignment `S` of a finite list (set) of at least `k`
colours to each vertex, there is a proper colouring of `G` taking each vertex's colour from its
own list. Colours are natural numbers. -/
def Choosable {V : Type*} (G : SimpleGraph V) (k : ℕ) : Prop :=
  ∀ S : V → Finset ℕ, (∀ v, k ≤ (S v).card) →
    ∃ f : V → ℕ, (∀ v, f v ∈ S v) ∧ ∀ u v, G.Adj u v → f u ≠ f v

/-- (D) The choice number `ch(G)`: the least `k` such that `G` is `k`-choosable.
Made total with `sInf` on `ℕ` (the value is `0` if no `k` works, which cannot happen on a
finite vertex set). -/
noncomputable def ch {V : Type*} (G : SimpleGraph V) : ℕ :=
  sInf {k : ℕ | Choosable G k}

/-- (K) `K_{m*r}`: the complete `r`-partite graph with `m` vertices in each class.
The vertex `(i, j)` is the `j`-th vertex of class `i`; two vertices are adjacent exactly when
their classes differ. Argument order follows the notation: `m` (class size) first, `r`
(number of classes) second. -/
def K (m r : ℕ) : SimpleGraph (Fin r × Fin m) :=
  SimpleGraph.comap Prod.fst (⊤ : SimpleGraph (Fin r))

/-- (Q) The negative answer to the question of Erdős, Rubin and Taylor (Erdős problem 753):
there is no constant `c > 0` with `ch(G) + ch(Gᶜ) > n^(1/2 + c)` for every graph `G` on `n ≥ 1`
vertices. -/
theorem blind_Q :
    ¬ ∃ c : ℝ, 0 < c ∧ ∀ n : ℕ, 1 ≤ n → ∀ G : SimpleGraph (Fin n),
      ((ch G : ℝ) + (ch Gᶜ : ℝ)) > (n : ℝ) ^ ((1 : ℝ) / 2 + c) := by
  sorry

/-- (A) Alon's Corollary: there is a constant `b > 0` such that for every `n ≥ 2` there is a
graph `G` on `n` vertices with `ch(G) + ch(Gᶜ) ≤ b · n^(1/2) · (log n)^(1/2)`. -/
theorem blind_A :
    ∃ b : ℝ, 0 < b ∧ ∀ n : ℕ, 2 ≤ n → ∃ G : SimpleGraph (Fin n),
      ((ch G : ℝ) + (ch Gᶜ : ℝ)) ≤ b * Real.sqrt (n : ℝ) * Real.sqrt (Real.log (n : ℝ)) := by
  sorry

/-- (T) Alon's Theorem: there are constants `c1, c2 > 0` such that for every `m ≥ 2` and every
`r ≥ 2`, `c1 · r · log m ≤ ch(K_{m*r}) ≤ c2 · r · log m`. -/
theorem blind_T :
    ∃ c1 c2 : ℝ, 0 < c1 ∧ 0 < c2 ∧ ∀ m r : ℕ, 2 ≤ m → 2 ≤ r →
      c1 * (r : ℝ) * Real.log (m : ℝ) ≤ (ch (K m r) : ℝ) ∧
      (ch (K m r) : ℝ) ≤ c2 * (r : ℝ) * Real.log (m : ℝ) := by
  sorry

end Blind
