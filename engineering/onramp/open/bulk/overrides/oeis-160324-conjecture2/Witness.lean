/-! Non-vacuity witness (D-4 step 7): m = 3, n = 0: m exceeds 2, n is free. -/

theorem witness : ∃ (m : ℕ) (n : ℕ), m > 2 := ⟨3, 0, by norm_num⟩
