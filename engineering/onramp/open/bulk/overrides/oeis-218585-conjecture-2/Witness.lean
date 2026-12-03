/-! Non-vacuity witness (D-4 step 7): n = 13 satisfies 12 < n. -/

theorem witness : ∃ (n : ℕ), 12 < n := ⟨13, by norm_num⟩
