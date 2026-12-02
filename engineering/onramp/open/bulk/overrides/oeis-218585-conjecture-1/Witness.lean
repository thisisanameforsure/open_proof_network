/-! Non-vacuity witness (D-4 step 7): n = 2. -/

theorem witness : ∃ (n : ℕ), (1 : ℕ) < n ∧ n ≠ (8 : ℕ) :=
  ⟨2, by norm_num⟩
