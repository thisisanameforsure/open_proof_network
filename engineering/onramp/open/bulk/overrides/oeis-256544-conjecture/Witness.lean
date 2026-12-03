/-! Non-vacuity witness (D-4 step 7): m = 1 is positive and n = 0. -/

theorem witness : ∃ (m : ℕ) (n : ℕ), 0 < m := ⟨1, 0, by norm_num⟩
