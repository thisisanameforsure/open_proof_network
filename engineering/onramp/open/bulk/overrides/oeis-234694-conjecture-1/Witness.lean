/-! Non-vacuity witness (D-4 step 7): n = 10. -/

theorem witness : ∃ (n : ℕ), (9 : ℕ) < n :=
  ⟨10, by norm_num⟩
