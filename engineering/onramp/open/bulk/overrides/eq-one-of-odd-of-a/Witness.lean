/-! Non-vacuity witness (D-4 step 7): n = 1 is in A001599 (sigma 1 1 = 1 divides 1) and is odd. -/

theorem witness : ∃ (n : ℕ), OeisA1599.A n ∧ Odd n := ⟨1, ⟨by norm_num, by simp⟩, odd_one⟩
