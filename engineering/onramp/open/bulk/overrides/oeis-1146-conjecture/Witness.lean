/-! Non-vacuity witness (D-4 step 7): k = 16, since 16 ^ 4 - 1 = 2 ^ 16 - 1 divides itself. -/

theorem witness : ∃ (k : ℕ), k ^ (4 : ℕ) - (1 : ℕ) ∣ (2 : ℕ) ^ k - (1 : ℕ) ∧ k > (1 : ℕ) :=
  ⟨16, by norm_num⟩
