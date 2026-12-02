/-! Non-vacuity witness (D-4 step 7): k = 2 and the odd prime p = 3. -/

theorem witness : ∃ (k : ℕ) (p : ℕ), (2 : ℕ) ≤ k ∧ Nat.Prime p ∧ p ≠ (2 : ℕ) := ⟨2, 3, by decide, Nat.prime_three, by decide⟩
