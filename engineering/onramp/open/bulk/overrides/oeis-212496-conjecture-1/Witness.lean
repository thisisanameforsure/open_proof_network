/-! Non-vacuity witness (D-4 step 7): n = 5. -/

theorem witness : ∃ (n : ℕ), (4 : ℕ) < n :=
  ⟨5, by norm_num⟩
