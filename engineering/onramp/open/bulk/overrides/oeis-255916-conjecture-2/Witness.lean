/-! Non-vacuity witness (D-4 step 7): j = k = 3 satisfy 3 ≤ j ≤ k. -/

theorem witness : ∃ (j : ℕ) (k : ℕ), 3 ≤ j ∧ j ≤ k := ⟨3, 3, le_refl 3, le_refl 3⟩
