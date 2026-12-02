/-! Non-vacuity witness (D-4 step 7): n = 4 exceeds 3 and is neither 9 nor 16. -/

theorem witness : ∃ (n : ℕ), 3 < n ∧ n ≠ 9 ∧ n ≠ 16 := ⟨4, by decide⟩
