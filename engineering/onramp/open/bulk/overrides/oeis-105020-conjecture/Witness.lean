/-! Non-vacuity witness (D-4 step 7): n = 1, i = 1, j = 3, where a 1 = 3 = 2n + 1 and a 3 = 5 = 2n + 3 (Nat.sqrt 9 = 3, Nat.sqrt 25 = 5). -/

theorem witness : ∃ (n i j : ℕ), 1 ≤ n ∧ a i = 2 * n + 1 ∧ a j = 2 * n + 3 ∧ j = i + n + 1 := by
  have h9 : Nat.sqrt 9 = 3 := Nat.sqrt_eq 3
  have h25 : Nat.sqrt 25 = 5 := Nat.sqrt_eq 5
  refine ⟨1, 1, 3, le_rfl, ?_, ?_, rfl⟩
  · first
      | norm_num [a, antidiagonalIndex, triangularNumber, h9]
      | (simp [a, antidiagonalIndex, triangularNumber, h9]; decide)
  · first
      | norm_num [a, antidiagonalIndex, triangularNumber, h25]
      | (simp [a, antidiagonalIndex, triangularNumber, h25]; decide)
