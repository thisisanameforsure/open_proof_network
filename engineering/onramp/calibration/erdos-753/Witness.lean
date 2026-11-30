/-! Non-vacuity witness (D-4 step 7): the statement's only hypothesis is `0 < ε`, so the expected
witness type is its closure, `∃ ε : ℝ, (0 : ℝ) < ε` (the type the live service's witness mode
printed for this statement, and it reported this witness as matching). -/

theorem witness : ∃ ε : ℝ, (0 : ℝ) < ε :=
  ⟨1, one_pos⟩
