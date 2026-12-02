/-! Non-vacuity witness (D-4 step 7): p = 5 is a prime above 3 and n = 1 is positive. -/

theorem witness : ∃ (p : ℕ) (n : ℕ), p.Prime ∧ 3 < p ∧ 0 < n := ⟨5, 1, by norm_num, by norm_num, by norm_num⟩
