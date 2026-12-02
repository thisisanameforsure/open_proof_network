/-! Non-vacuity witness (D-4 step 7): k = 3, m = 4: 3 < 4 and 4, 3 differ mod 2. -/

theorem witness : ∃ (k m : ℕ), (k = 3 ∨ k = 4 ∨ k = 6) ∧ k < m ∧ ¬ m ≡ k [MOD 2] := ⟨3, 4, Or.inl rfl, by norm_num, by decide⟩
