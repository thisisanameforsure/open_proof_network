import Mathlib
import Nodes.«erdos-964-imported».Context

/-! Erdős problem 964: the ratios `d(n+1)/d(n)` of consecutive values of the divisor function
are dense in `(0, ∞)`. Written with Mathlib's divisor count `(Nat.divisors n).card` and no
definitions of the network's own: for every real `x > 0` and every `ε > 0` some `n ≥ 1` has
`|d(n+1)/d(n) - x| < ε`. Each ratio with `n ≥ 1` is positive, so this is density in `(0, ∞)`
said without a closure; `n = 0` is excluded because Lean's `d(0)` is `0` and the quotient there
is a junk value. Proved by S. Eberhard, arXiv:2505.00727. -/

theorem Opn.consecutive_divisor_ratios_dense :
    ∀ x : ℝ, 0 < x → ∀ ε : ℝ, 0 < ε → ∃ n : ℕ, 0 < n ∧
      |((n + 1).divisors.card : ℝ) / (n.divisors.card : ℝ) - x| < ε := by
  sorry
