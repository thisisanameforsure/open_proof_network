/-! Non-vacuity witness (D-4 step 7): c = 1, M = 0: c positive, M free. -/

theorem witness : ∃ (c : ℝ) (M : ℕ), c > 0 := ⟨1, 0, by norm_num⟩
