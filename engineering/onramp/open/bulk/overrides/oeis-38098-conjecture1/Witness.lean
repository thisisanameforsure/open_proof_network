/-! Non-vacuity witness (D-4 step 7): k = 3 exceeds 2 and n = 2 is at least 2. -/

theorem witness : ∃ (k : ℕ) (n : ℕ), (2 : ℕ) < k ∧ (2 : ℕ) ≤ n := ⟨3, 2, by decide, le_refl 2⟩
