/-! Non-vacuity witness (D-4 step 7): n = 4 exceeds 3. -/

theorem witness : ∃ (n : ℕ), 3 < n := ⟨4, by norm_num⟩
