/-! Non-vacuity witness (D-4 step 7): n = 3 satisfies 2 < n. -/

theorem witness : ∃ (n : ℕ), 2 < n := ⟨3, by norm_num⟩
