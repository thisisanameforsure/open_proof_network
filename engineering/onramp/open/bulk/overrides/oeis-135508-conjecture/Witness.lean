/-! Non-vacuity witness (D-4 step 7): p = 2 is prime and p - 2 = 0 is not. -/

theorem witness : ∃ (p : ℕ), Nat.Prime p ∧ ¬Nat.Prime (p - (2 : ℕ)) :=
  ⟨2, by norm_num⟩
