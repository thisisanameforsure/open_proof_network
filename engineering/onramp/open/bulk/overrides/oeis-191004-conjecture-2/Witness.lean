/-! Non-vacuity witness (D-4 step 7): m = 65 is odd, above 64, and not an exception. -/

theorem witness : ∃ (m : ℕ), 64 < m ∧ Odd m ∧ m ∉ ({105, 247, 255, 1105} : Finset ℕ) := ⟨65, by norm_num, by decide, by decide⟩
