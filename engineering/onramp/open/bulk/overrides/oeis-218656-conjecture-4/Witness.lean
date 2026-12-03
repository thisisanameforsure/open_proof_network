/-! Non-vacuity witness (D-4 step 7): n = 1: at least 1 and neither 2 nor 4. -/

theorem witness : ∃ (n : ℕ), 1 ≤ n ∧ n ∉ ({2, 4} : Set ℕ) := ⟨1, by norm_num⟩
