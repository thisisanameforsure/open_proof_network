/-! Non-vacuity witness (D-4 step 7): n = 3. -/

theorem witness : ∃ (n : ℕ), 2 < n ∧ n ≠ 26 := ⟨3, by norm_num⟩
