/-! Non-vacuity witness (D-4 step 7): i = j = 1: both positive and a 1 = a 1. -/

theorem witness : ∃ (i j : ℕ), 0 < i ∧ 0 < j ∧ a i = a j := ⟨1, 1, by norm_num, by norm_num, rfl⟩
