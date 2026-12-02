/-! Non-vacuity witness (D-4 step 7): p = 3, an odd prime. -/

theorem witness : ∃ (p : ℕ), Fact (Nat.Prime p) ∧ p ≠ (2 : ℕ) :=
  ⟨3, ⟨Nat.prime_three⟩, by norm_num⟩
