/-! Non-vacuity witness (D-4 step 7): p = 3, a prime other than 7 that is not a square mod 7 (the squares are 1, 2, 4), so (3/7) = -1. -/

theorem witness : ∃ (p : ℕ), Fact (Nat.Prime p) ∧ p ≠ 7 ∧ (letI : Fact (Nat.Prime 7) := ⟨by decide⟩; legendreSym 7 (p : ℤ) = -1) :=
  ⟨3, ⟨by norm_num⟩, by norm_num, by decide⟩
