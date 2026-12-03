/-! Non-vacuity witness (D-4 step 7): n = 6 satisfies n > 5 and n ≠ 13. -/

theorem witness : ∃ (n : ℕ), n > 5 ∧ n ≠ 13 := ⟨6, by norm_num, by norm_num⟩
