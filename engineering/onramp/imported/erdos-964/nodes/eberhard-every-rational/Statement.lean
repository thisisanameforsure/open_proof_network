import Mathlib
import Nodes.«eberhard-every-rational».Context

/-! The theorem of S. Eberhard, Ratios of consecutive values of the divisor function,
arXiv:2505.00727: every positive rational `q` is `d(n+1)/d(n)` for infinitely many `n ≥ 1`.
Written with Mathlib's divisor count; `n = 0` is excluded because Lean's `d(0)` is `0`. -/

theorem Opn.eberhard_theorem :
    ∀ q : ℚ, 0 < q →
      {n : ℕ | 0 < n ∧ ((n + 1).divisors.card : ℚ) / (n.divisors.card : ℚ) = q}.Infinite := by
  sorry
