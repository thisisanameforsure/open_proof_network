/-! Non-vacuity witness (D-4 step 7): n = 1. -/

theorem witness : ∃ (n : ℕ), (0 : ℕ) < n :=
  ⟨1, by norm_num⟩
