import Mathlib

/-! Erdős problem 964 (calibration): Eberhard's theorem on ratios of consecutive divisor counts.
Erdős asked whether the ratios `d(n+1)/d(n)` of consecutive values of the divisor function are
everywhere dense in `(0, ∞)`. They are: S. Eberhard, Ratios of consecutive values of the divisor
function, arXiv:2505.00727, proves that every positive rational is the ratio for infinitely many
`n`. The statement is the network's own, written with Mathlib's divisor count
`(Nat.divisors n).card` and no definitions of its own: for every real `x > 0` and every `ε > 0`
some `n ≥ 1` has `|d(n+1)/d(n) - x| < ε`. This is "dense in `(0, ∞)`" said without a closure:
each ratio with `n ≥ 1` is itself positive, so nothing outside `(0, ∞)` is in play, and `n = 0`
is excluded because Lean's `d(0)` is `0` and the quotient there is a junk value. The paper's
proof rests on one cited theorem (Goldston, Graham, Pintz and Yıldırım, Corollary 2.1), which
this target carries as a single open statement marked known in the literature. A calibration
target (Stages v3.17, F15-R14): a known result. -/

theorem Opn.erdos_964 :
    ∀ x : ℝ, 0 < x → ∀ ε : ℝ, 0 < ε → ∃ n : ℕ, 0 < n ∧
      |((n + 1).divisors.card : ℝ) / (n.divisors.card : ℝ) - x| < ε := by
  sorry
