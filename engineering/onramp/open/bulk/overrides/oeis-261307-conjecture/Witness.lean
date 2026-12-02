/-! Non-vacuity witness (D-4 step 7): n = 23: a(2) = 0 is too small, and a(23) = 0 by computing the recurrence. -/

theorem witness : ∃ (n : ℕ), 2 < n ∧ a n = 0 := ⟨23, by decide, by decide⟩
