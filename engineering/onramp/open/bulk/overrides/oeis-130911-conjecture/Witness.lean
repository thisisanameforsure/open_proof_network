/-! Non-vacuity witness (D-4 step 7): n = 4 satisfies 3 < n. -/

theorem witness : ∃ (n : ℕ), 3 < n := ⟨4, by decide⟩
