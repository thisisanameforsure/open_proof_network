/-! Non-vacuity witness (D-4 step 7): n = 177. -/

theorem witness : ∃ (n : ℕ), n > (176 : ℕ) :=
  ⟨177, by norm_num⟩
