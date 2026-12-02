/-! Non-vacuity witness (D-4 step 7): p = 29 is prime, 29 ≡ 9 mod 20, and 29 = 3^2 + 5 * 2^2. -/

theorem witness : ∃ (p : ℕ) (x : ℤ) (y : ℤ),
  Nat.Prime p ∧
    ((↑p : ℤ) ≡ (1 : ℤ) [ZMOD (20 : ℤ)] ∨ (↑p : ℤ) ≡ (9 : ℤ) [ZMOD (20 : ℤ)]) ∧
      (↑p : ℤ) = x ^ (2 : ℕ) + (5 : ℤ) * y ^ (2 : ℕ) := ⟨29, 3, 2, by norm_num, Or.inr (by decide), by norm_num⟩
