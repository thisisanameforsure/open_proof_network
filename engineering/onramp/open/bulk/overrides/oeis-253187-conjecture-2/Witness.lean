/-! Non-vacuity witness (D-4 step 7): (k, m) = (5, 7), the first pair of cPairs, with n = 0. -/

theorem witness : ∃ (k : ℕ) (m : ℕ) (n : ℕ), (k, m) ∈ cPairs := ⟨5, 7, 0, by simp [cPairs]⟩
