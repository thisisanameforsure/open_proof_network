/-! Non-vacuity witness (D-4 step 7): n = 1 is positive and not 4. -/

theorem witness : ∃ (n : ℕ), n > 0 ∧ n ≠ 4 := ⟨1, by decide⟩
