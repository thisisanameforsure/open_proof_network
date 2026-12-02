/-! Non-vacuity witness (D-4 step 7): n = 1. -/

theorem witness : ∃ (n : ℕ), (1 : ℕ) ≤ n :=
  ⟨1, le_refl 1⟩
