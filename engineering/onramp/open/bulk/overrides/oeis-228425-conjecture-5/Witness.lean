/-! Non-vacuity witness (D-4 step 7): k = 3, m = 4 satisfy 2 < k ≤ 10 and k < m ≤ 100. -/

theorem witness : ∃ (k : ℕ) (m : ℕ), 2 < k ∧ k ≤ 10 ∧ k < m ∧ m ≤ 100 := ⟨3, 4, by decide⟩
