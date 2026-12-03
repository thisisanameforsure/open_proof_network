/-! Non-vacuity witness (D-4 step 7): x = y = n = m = 2: each exceeds 1. -/

theorem witness : ∃ (x : ℕ) (y : ℕ) (n : ℕ) (m : ℕ), (1 : ℕ) < x ∧ (1 : ℕ) < y ∧ (1 : ℕ) < n ∧ (1 : ℕ) < m := ⟨2, 2, 2, 2, by norm_num⟩
