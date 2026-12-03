/-! Non-vacuity witness (D-4 step 7): x = y = 2. -/

theorem witness : ∃ (x : ℕ) (y : ℕ), 2 ≤ x ∧ 2 ≤ y := ⟨2, 2, by decide, by decide⟩
