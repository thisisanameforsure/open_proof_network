/-! Non-vacuity witness (D-4 step 7): n = 4. -/

theorem witness : ∃ (n : ℕ), (4 : ℕ) ≤ n :=
  ⟨4, le_refl 4⟩
