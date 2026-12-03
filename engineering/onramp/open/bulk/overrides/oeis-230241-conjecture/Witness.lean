/-! Non-vacuity witness (D-4 step 7): n = 6 exceeds 5. -/

theorem witness : ∃ (n : ℕ), n > 5 := ⟨6, by decide⟩
