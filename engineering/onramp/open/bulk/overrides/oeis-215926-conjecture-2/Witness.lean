/-! Non-vacuity witness (D-4 step 7): m = 1. -/

theorem witness : ∃ (m : ℕ), (1 : ℕ) ≤ m :=
  ⟨1, le_refl 1⟩
