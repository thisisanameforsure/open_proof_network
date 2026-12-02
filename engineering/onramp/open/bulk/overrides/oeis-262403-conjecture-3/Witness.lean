/-! Non-vacuity witness (D-4 step 7): m = n = 1: both positive and the counts agree. -/

theorem witness : ∃ (m n : ℕ), 0 < m ∧ 0 < n ∧ primeCountTriangular m = primeCountTriangular n := ⟨1, 1, by norm_num, by norm_num, rfl⟩
