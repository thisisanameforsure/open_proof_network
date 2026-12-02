/-! Non-vacuity witness (D-4 step 7): n = 3 exceeds 2 and is not 16. -/

theorem witness : ∃ (n : ℕ), n > 2 ∧ n ≠ 16 := ⟨3, by decide, by decide⟩
