/-! Non-vacuity witness (D-4 step 7): n = 2 is positive and not in {1, 30, 54}. -/

theorem witness : ∃ (n : ℕ), n > 0 ∧ n ∉ ({1, 30, 54} : Finset ℕ) := ⟨2, by decide, by decide⟩
