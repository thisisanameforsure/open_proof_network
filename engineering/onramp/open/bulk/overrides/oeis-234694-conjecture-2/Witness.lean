/-! Non-vacuity witness (D-4 step 7): n = 52 satisfies 51 < n. -/

theorem witness : ∃ (n : ℕ), 51 < n := ⟨52, by norm_num⟩
