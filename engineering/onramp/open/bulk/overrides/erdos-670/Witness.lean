/-! Non-vacuity witness (D-4 step 7): d = 1 and ε = 1 satisfy 1 ≤ d and ε > 0. -/

theorem witness : ∃ (d : ℕ) (ε : ℝ), (1 : ℕ) ≤ d ∧ ε > (0 : ℝ) := ⟨1, 1, le_refl 1, one_pos⟩
