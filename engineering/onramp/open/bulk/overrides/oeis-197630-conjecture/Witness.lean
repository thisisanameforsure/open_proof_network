/-! Non-vacuity witness (D-4 step 7): n = 3: the 2nd odd prime is 5, whose Lerch quotient (70 - 5) / 5 = 13 is prime. -/

theorem witness : ∃ (n : ℕ), (1 : ℕ) < n ∧ Nat.Prime (a n) := by
  refine ⟨3, by norm_num, ?_⟩
  have h : a 3 = 13 := by
    rw [a, if_pos (by norm_num)]
    show lerchQuotient (Nat.nth Nat.Prime 2) = 13
    rw [Nat.nth_prime_two_eq_five]
    decide
  rw [h]
  norm_num
