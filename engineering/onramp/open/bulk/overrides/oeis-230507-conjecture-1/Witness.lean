/-! Non-vacuity witness (D-4 step 7): n = 3. -/

theorem witness : ∃ (n : ℕ), n > (2 : ℕ) :=
  ⟨3, by norm_num⟩
