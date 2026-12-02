/-! Non-vacuity witness (D-4 step 7): x = y = n = m = 2. -/

theorem witness : ∃ (x y n m : ℕ), 1 < x ∧ 1 < y ∧ 1 < n ∧ 1 < m := ⟨2, 2, 2, 2, by norm_num⟩
