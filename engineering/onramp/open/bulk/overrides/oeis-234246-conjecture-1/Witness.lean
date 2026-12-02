/-! Non-vacuity witness (D-4 step 7): n = 4, which is positive and does not divide 6. -/

theorem witness : ∃ (n : ℕ), (0 : ℕ) < n ∧ ¬n ∣ (6 : ℕ) :=
  ⟨4, by decide⟩
