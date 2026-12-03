/-! Non-vacuity witness (D-4 step 7): n = 1 satisfies 0 < n. -/

theorem witness : ∃ (n : ℕ), 0 < n := ⟨1, by norm_num⟩
