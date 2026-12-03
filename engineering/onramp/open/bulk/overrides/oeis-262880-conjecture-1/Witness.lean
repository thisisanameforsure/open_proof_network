/-! Non-vacuity witness (D-4 step 7): p = (1, 2), the first pair of pairs1, and n = 1. -/

theorem witness : ∃ (p : ℕ × ℕ) (n : ℕ), p ∈ pairs1 ∧ (0 : ℕ) < n := ⟨(1, 2), 1, by decide, Nat.one_pos⟩
