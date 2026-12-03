/-! Non-vacuity witness (D-4 step 7): p = 3 is an odd prime. -/

theorem witness : ∃ (p : ℕ), p.Prime ∧ p ≠ 2 := ⟨3, by norm_num, by norm_num⟩
