/-! Non-vacuity witness (D-4 step 7): p = 11 is an odd prime with 11 % 7 = 4. -/

theorem witness : ∃ (p : ℕ), p.Prime ∧ p ≠ 2 ∧ p % 7 ∈ ({1, 2, 4} : Finset ℕ) := ⟨11, by norm_num⟩
