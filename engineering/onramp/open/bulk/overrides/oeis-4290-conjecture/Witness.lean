/-! Non-vacuity witness (D-4 step 7): k = 1 and n = 0, since 0 < 10 ^ 1 - 1 = 9. -/

theorem witness : ∃ (k : ℕ) (n : ℕ), n < (10 : ℕ) ^ k - (1 : ℕ) := ⟨1, 0, by norm_num⟩
