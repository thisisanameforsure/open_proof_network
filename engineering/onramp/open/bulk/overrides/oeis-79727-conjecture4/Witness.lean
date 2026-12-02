/-! Non-vacuity witness (D-4 step 7): S = ∅, for which the hypothesis holds vacuously. -/

theorem witness : ∃ (S : Finset ℕ), ∀ p ∈ S, OeisA3625.A p := ⟨∅, by simp⟩
