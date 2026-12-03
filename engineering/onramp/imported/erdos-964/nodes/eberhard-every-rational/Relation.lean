import Mathlib
import Nodes.«eberhard-every-rational».Context

-- relation: resolves
theorem relation :
    (∀ q : ℚ, 0 < q →
      {n : ℕ | 0 < n ∧ ((n + 1).divisors.card : ℚ) / (n.divisors.card : ℚ) = q}.Infinite) →
    (∀ x : ℝ, 0 < x → ∀ ε : ℝ, 0 < ε → ∃ n : ℕ, 0 < n ∧
      |((n + 1).divisors.card : ℝ) / (n.divisors.card : ℝ) - x| < ε) :=
  fun h x hx ε hε => by
    obtain ⟨q, hq1, hq2⟩ := exists_rat_btwn (show x < x + ε by linarith)
    have hq : (0 : ℚ) < q := by exact_mod_cast lt_trans hx hq1
    obtain ⟨n, hn0, hn⟩ := (h q hq).nonempty
    have hc : ((n + 1).divisors.card : ℝ) / (n.divisors.card : ℝ) = (q : ℝ) := by
      have := congrArg (fun r : ℚ => (r : ℝ)) hn
      push_cast at this
      exact this
    refine ⟨n, hn0, ?_⟩
    rw [hc, abs_lt]
    constructor <;> linarith
