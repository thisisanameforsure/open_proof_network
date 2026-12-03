/-! Non-vacuity witness (D-4 step 7): n = 1, m = 0, since 0 < 1 ≤ 2 ^ 0. -/

theorem witness : ∃ (n : ℕ) (m : ℕ), (0 : ℕ) < n ∧ n ≤ (2 : ℕ) ^ m :=
  ⟨1, 0, by norm_num⟩
