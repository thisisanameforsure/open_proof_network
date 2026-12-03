/-! Non-vacuity witness (D-4 step 7): n = 1076. -/

theorem witness : ∃ (n : ℕ), (1075 : ℕ) < n :=
  ⟨1076, by norm_num⟩
