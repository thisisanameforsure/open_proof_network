/-! Non-vacuity witness (D-4 step 7): p = 3: an odd prime. -/

theorem witness : ∃ (p : ℕ), p.Prime ∧ p ≠ 2 := ⟨3, Nat.prime_three, by decide⟩
