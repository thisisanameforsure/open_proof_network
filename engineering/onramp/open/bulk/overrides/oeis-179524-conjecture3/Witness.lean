/-! Non-vacuity witness (D-4 step 7): p = 11 is prime and 11 ≡ 11 mod 20. -/

theorem witness : ∃ (p : ℕ), Nat.Prime p ∧ ((p : ℤ) ≡ 11 [ZMOD 20] ∨ (p : ℤ) ≡ 13 [ZMOD 20] ∨ (p : ℤ) ≡ 17 [ZMOD 20] ∨ (p : ℤ) ≡ 19 [ZMOD 20]) := ⟨11, by norm_num, Or.inl (Int.ModEq.refl _)⟩
