/-! Non-vacuity witness (D-4 step 7): n = 2. -/

theorem witness : ∃ n > (1 : ℕ), n ≠ (8 : ℕ) :=
  ⟨2, by norm_num, by norm_num⟩
