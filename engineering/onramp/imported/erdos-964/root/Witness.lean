/-! Non-vacuity witness (D-4 step 7): the statement's hypotheses are `0 < x` and `0 < ε`. -/

theorem witness : ∃ (x : ℝ) (ε : ℝ), (0 : ℝ) < x ∧ (0 : ℝ) < ε :=
  ⟨1, 1, one_pos, one_pos⟩
