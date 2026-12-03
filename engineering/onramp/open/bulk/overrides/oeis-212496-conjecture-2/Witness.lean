/-! Non-vacuity witness (D-4 step 7): n = 325 satisfies 324 < n. -/

theorem witness : ∃ (n : ℕ), 324 < n := ⟨325, by norm_num⟩
