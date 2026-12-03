/-! Non-vacuity witness (D-4 step 7): n = 201 exceeds 200 and is not an excluded value. -/

theorem witness : ∃ (n : ℕ), 200 < n ∧ n ∉ ({211, 226, 541, 701} : Finset ℕ) := ⟨201, by decide, by decide⟩
