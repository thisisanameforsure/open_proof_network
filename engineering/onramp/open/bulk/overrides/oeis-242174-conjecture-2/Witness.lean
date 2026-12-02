/-! Non-vacuity witness (D-4 step 7): r = 3 exceeds 2. -/

theorem witness : ∃ (r : ℕ), 2 < r := ⟨3, by norm_num⟩
