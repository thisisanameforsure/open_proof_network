/-! Non-vacuity witness (D-4 step 7): n = 9 satisfies n > 8. -/

theorem witness : ∃ (n : ℕ), n > 8 := ⟨9, by norm_num⟩
