/-! Non-vacuity witness (D-4 step 7): n = 29. -/

theorem witness : ∃ (n : ℕ), (28 : ℕ) < n :=
  ⟨29, by norm_num⟩
