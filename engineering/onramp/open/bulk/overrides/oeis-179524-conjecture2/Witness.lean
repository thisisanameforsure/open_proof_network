/-! Non-vacuity witness (D-4 step 7): p = 3, x = y = 1: 3 is prime, 3 ≡ 3 mod 20, and 2·3 = 1 + 5. -/

theorem witness : ∃ (p : ℕ) (x : ℤ) (y : ℤ), p.Prime ∧ ((p : ℤ) ≡ 3 [ZMOD 20] ∨ (p : ℤ) ≡ 7 [ZMOD 20]) ∧ 2 * (p : ℤ) = x ^ 2 + 5 * y ^ 2 := ⟨3, 1, 1, Nat.prime_three, Or.inl rfl, by norm_num⟩
