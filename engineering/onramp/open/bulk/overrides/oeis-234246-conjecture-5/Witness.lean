/-! Non-vacuity witness (D-4 step 7): n = 8 exceeds 7 and is neither 10 nor 20. -/

theorem witness : ∃ (n : ℕ), 7 < n ∧ n ≠ 10 ∧ n ≠ 20 := ⟨8, by decide⟩
