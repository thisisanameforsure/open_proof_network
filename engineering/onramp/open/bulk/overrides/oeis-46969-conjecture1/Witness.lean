/-! Non-vacuity witness (D-4 step 7): p = 7: 7 and 13 are prime and 7 > 3. -/

theorem witness : ∃ (p : ℕ), p.Prime ∧ (2 * p - 1).Prime ∧ 3 < p := ⟨7, by norm_num, by norm_num, by norm_num⟩
