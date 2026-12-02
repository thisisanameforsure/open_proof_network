/-! Non-vacuity witness (D-4 step 7): n = 1 is not an exception. -/

theorem witness : ∃ (n : ℕ), 1 ≤ n ∧ n ∉ ({3, 4, 27, 36, 37, 52} : Set ℕ) := ⟨1, le_refl 1, by simp⟩
