/-! Non-vacuity witness (D-4 step 7): n = 3 is odd and greater than 1. -/

theorem witness : ∃ (n : ℕ), 1 < n ∧ Odd n := ⟨3, by decide, ⟨1, rfl⟩⟩
