/-! Non-vacuity witness (D-4 step 7): p = 11 is a prime other than 7, a square mod 7 (11 ≡ 4), and 11 = 2^2 + 7 * 1^2. -/

theorem witness : ∃ (p : ℕ) (x : ℤ) (y : ℤ), Fact (Nat.Prime p) ∧ p ≠ 7 ∧
    (letI : Fact (Nat.Prime 7) := ⟨by decide⟩; legendreSym 7 (p : ℤ) = 1) ∧
    (p : ℤ) = x ^ 2 + 7 * y ^ 2 :=
  ⟨11, 2, 1, ⟨by norm_num⟩, by norm_num, by decide, by norm_num⟩
