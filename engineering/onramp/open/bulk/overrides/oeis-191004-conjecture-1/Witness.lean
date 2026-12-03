/-! Non-vacuity witness (D-4 step 7): n = 6 exceeds 5. -/

theorem witness : ∃ (n : ℕ), 5 < n := ⟨6, by decide⟩
