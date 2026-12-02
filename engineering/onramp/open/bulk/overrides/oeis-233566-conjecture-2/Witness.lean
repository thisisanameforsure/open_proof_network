/-! Non-vacuity witness (D-4 step 7): n = 3: 2 < 3. -/

theorem witness : ∃ (n : ℕ), 2 < n := ⟨3, by norm_num⟩
