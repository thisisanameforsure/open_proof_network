/-! Non-vacuity witness (D-4 step 7): n = 1829. -/

theorem witness : ∃ (n : ℕ), (1828 : ℕ) < n :=
  ⟨1829, by norm_num⟩
