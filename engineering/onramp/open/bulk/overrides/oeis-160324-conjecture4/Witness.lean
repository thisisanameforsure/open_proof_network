/-! Non-vacuity witness (D-4 step 7): m = 3 satisfies 2 < m; n = 0 is any natural. -/

theorem witness : ∃ (m : ℕ) (n : ℕ), (2 : ℕ) < m := ⟨3, 0, by decide⟩
