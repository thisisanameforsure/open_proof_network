/-! Non-vacuity witness (D-4 step 7): ε = 1, which is positive and at most 1. -/

theorem witness : ∃ ε > (0 : ℝ), ε ≤ (1 : ℝ) := ⟨1, by norm_num, le_refl _⟩
