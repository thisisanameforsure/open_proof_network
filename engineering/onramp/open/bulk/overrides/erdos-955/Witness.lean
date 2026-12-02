/-! Non-vacuity witness (D-4 step 7): A = ∅: the empty set has density 0. -/

theorem witness : ∃ (A : Set ℕ), A.HasDensity 0 := ⟨∅, Set.HasDensity.empty⟩
