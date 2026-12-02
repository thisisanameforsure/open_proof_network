/-! Non-vacuity witness (D-4 step 7): n = 59 exceeds 58. -/

theorem witness : ∃ (n : ℕ), n > 58 := ⟨59, by norm_num⟩
