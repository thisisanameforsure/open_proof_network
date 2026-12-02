/-! Non-vacuity witness (D-4 step 7): n = 4. -/

theorem witness : ∃ (n : ℕ), n > (3 : ℕ) :=
  ⟨4, by norm_num⟩
