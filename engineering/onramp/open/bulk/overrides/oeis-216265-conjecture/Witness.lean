/-! Non-vacuity witness (D-4 step 7): n = 14 satisfies 13 < n. -/

theorem witness : ∃ (n : ℕ), 13 < n := ⟨14, by norm_num⟩
