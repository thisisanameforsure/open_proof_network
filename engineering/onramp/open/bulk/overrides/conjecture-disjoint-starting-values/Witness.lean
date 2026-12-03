/-! Non-vacuity witness (D-4 step 7): j = 1 and k = 393 are two distinct listed starting values. -/

theorem witness : ∃ (j : ℕ) (k : ℕ), j ∈ ({1, 393, 412, 668, 932} : Set ℕ) ∧ k ∈ ({1, 393, 412, 668, 932} : Set ℕ) ∧ j ≠ k := ⟨1, 393, by simp, by simp, by decide⟩
