/-! Non-vacuity witness (D-4 step 7): d = 1. -/

theorem witness : ∃ (d : ℕ), d = 1 ∨ Even d := ⟨1, Or.inl rfl⟩
