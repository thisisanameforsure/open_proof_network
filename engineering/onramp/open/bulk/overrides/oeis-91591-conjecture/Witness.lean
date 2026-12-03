/-! Non-vacuity witness (D-4 step 7): n = 123. -/

theorem witness : ∃ (n : ℕ), n > 122 := ⟨123, by norm_num⟩
