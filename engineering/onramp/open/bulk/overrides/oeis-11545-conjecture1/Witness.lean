/-! Non-vacuity witness (D-4 step 7): the statement's only binder is n : ℕ with no hypothesis; n = 0. -/

theorem witness : ∃ (n : ℕ), True := ⟨0, trivial⟩
