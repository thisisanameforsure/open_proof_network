/-! Non-vacuity witness (D-4 step 7): n = 3 exceeds 2 and is not 9. -/

theorem witness : ∃ (n : ℕ), 2 < n ∧ n ≠ 9 := ⟨3, by decide, by decide⟩
