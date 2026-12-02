/-! Non-vacuity witness (D-4 step 7): n = 3 is odd and at least 3. -/

theorem witness : ∃ (n : ℕ), 3 ≤ n ∧ Odd n := ⟨3, le_refl 3, by decide⟩
