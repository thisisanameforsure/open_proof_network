/-! Non-vacuity witness (D-4 step 7): n = 2 is positive and not 1, 6, 16 or 24. -/

theorem witness : ∃ (n : ℕ), n > 0 ∧ n ≠ 1 ∧ n ≠ 6 ∧ n ≠ 16 ∧ n ≠ 24 := ⟨2, by norm_num⟩
