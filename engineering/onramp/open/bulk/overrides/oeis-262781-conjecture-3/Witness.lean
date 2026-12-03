/-! Non-vacuity witness (D-4 step 7): n = 5 exceeds 4. -/

theorem witness : ∃ (n : ℕ), 4 < n := ⟨5, by norm_num⟩
