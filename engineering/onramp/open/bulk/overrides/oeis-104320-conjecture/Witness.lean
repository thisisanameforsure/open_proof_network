/-! Non-vacuity witness (D-4 step 7): n = 16. -/

theorem witness : ∃ (n : ℕ), (15 : ℕ) < n :=
  ⟨16, by norm_num⟩
