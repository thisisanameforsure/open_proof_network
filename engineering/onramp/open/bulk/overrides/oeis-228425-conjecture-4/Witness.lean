/-! Non-vacuity witness (D-4 step 7): m = 6, above 5 and divisible by 6. -/

theorem witness : ∃ (m : ℕ), 5 < m ∧ (m ≡ 0 [MOD 6] ∨ m ≡ 4 [MOD 6]) := ⟨6, by norm_num, Or.inl rfl⟩
