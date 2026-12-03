/-! Non-vacuity witness (D-4 step 7): n = 2 exceeds 1 and is not 8. -/

theorem witness : ∃ (n : ℕ), 1 < n ∧ n ≠ 8 := ⟨2, by decide, by decide⟩
