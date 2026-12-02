/-! Non-vacuity witness (D-4 step 7): p = 2 is prime. -/

theorem witness : ∃ (p : ℕ), p.Prime := ⟨2, Nat.prime_two⟩
