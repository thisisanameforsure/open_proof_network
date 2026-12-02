/-! Non-vacuity witness (D-4 step 7): p = 2 is prime and 2 % 3 = 2. -/

theorem witness : ∃ (p : ℕ), p.Prime ∧ p % 3 = 2 := ⟨2, Nat.prime_two, by decide⟩
