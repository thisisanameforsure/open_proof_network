/-! Non-vacuity witness (D-4 step 7): m = 3. -/

theorem witness : ∃ (m : ℕ), (2 : ℕ) < m :=
  ⟨3, by norm_num⟩
