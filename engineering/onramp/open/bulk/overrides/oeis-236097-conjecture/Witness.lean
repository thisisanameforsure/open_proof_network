/-! Non-vacuity witness (D-4 step 7): n = 32 exceeds 31. -/

theorem witness : ∃ (n : ℕ), 31 < n := ⟨32, by decide⟩
