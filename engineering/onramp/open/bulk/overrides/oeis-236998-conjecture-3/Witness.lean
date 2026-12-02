/-! Non-vacuity witness (D-4 step 7): n = 2: above 1 and none of the five exceptions. -/

theorem witness : ∃ (n : ℕ), 1 < n ∧ n ≠ 4 ∧ n ≠ 7 ∧ n ≠ 60 ∧ n ≠ 199 ∧ n ≠ 267 := ⟨2, by norm_num⟩
