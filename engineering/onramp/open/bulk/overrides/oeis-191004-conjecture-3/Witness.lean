/-! Non-vacuity witness (D-4 step 7): m = 10: even, above 8, not 32 or 152. -/

theorem witness : ∃ (m : ℕ), 8 < m ∧ Even m ∧ m ∉ ({32, 152} : Finset ℕ) := ⟨10, by decide⟩
