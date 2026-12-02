/-! Non-vacuity witness (D-4 step 7): p = 7 is prime with 7 % 3 = 1. -/

theorem witness : ∃ (p : ℕ), p.Prime ∧ p % 3 = 1 := ⟨7, by norm_num⟩
