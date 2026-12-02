/-! Non-vacuity witness (D-4 step 7): n = 10 satisfies 9 < n and n ≠ 18. -/

theorem witness : ∃ (n : ℕ), 9 < n ∧ n ≠ 18 := ⟨10, by norm_num, by norm_num⟩
