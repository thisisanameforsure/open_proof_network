/-! Non-vacuity witness (D-4 step 7): n = 5 exceeds 4 and is not 13. -/

theorem witness : ∃ (n : ℕ), n > 4 ∧ n ≠ 13 := ⟨5, by norm_num⟩
