/-! Non-vacuity witness (D-4 step 7): k = 1 satisfies 1 ≤ k. -/

theorem witness : ∃ (k : ℕ), 1 ≤ k := ⟨1, le_refl 1⟩
