/-! Non-vacuity witness (D-4 step 7): n = 2009: 2008 < 2009. -/

theorem witness : ∃ (n : ℕ), 2008 < n := ⟨2009, by norm_num⟩
