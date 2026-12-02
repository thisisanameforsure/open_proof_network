/-! Non-vacuity witness (D-4 step 7): p = 5 is a prime at least 5 and r = 2 is at least 2. -/

theorem witness : ∃ (p : ℕ) (r : ℕ), p.Prime ∧ 5 ≤ p ∧ 2 ≤ r := ⟨5, 2, by norm_num, le_refl 5, le_refl 2⟩
