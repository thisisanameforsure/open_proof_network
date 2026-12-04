/-! Non-vacuity witness (D-4 step 7): the statement's one hypothesis is `0 < q`. -/

theorem witness : ∃ q : ℚ, (0 : ℚ) < q := ⟨1, one_pos⟩
