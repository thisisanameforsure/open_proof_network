/-! Non-vacuity witness (D-4 step 7): m = 3 is in the set and n = 0. -/

theorem witness : ∃ (m : ℕ) (n : ℕ), m ∈ ({3, 4, 5, 6} : Finset ℕ) := ⟨3, 0, by decide⟩
