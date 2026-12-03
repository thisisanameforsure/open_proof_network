/-! Non-vacuity witness (D-4 step 7): n = 14 exceeds 13. -/

theorem witness : ∃ (n : ℕ), n > 13 := ⟨14, by norm_num⟩
