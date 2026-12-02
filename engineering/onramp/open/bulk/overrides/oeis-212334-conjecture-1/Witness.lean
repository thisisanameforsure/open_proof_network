/-! Non-vacuity witness (D-4 step 7): p = 5 is prime and at least 5. -/

theorem witness : ∃ (p : ℕ), Nat.Prime p ∧ 5 ≤ p := ⟨5, by norm_num, le_refl _⟩
