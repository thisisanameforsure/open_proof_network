/-! Non-vacuity witness (D-4 step 7): n = 2 satisfies 1 < n. -/

theorem witness : ∃ (n : ℕ), 1 < n := ⟨2, by norm_num⟩
