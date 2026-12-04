/-! Non-vacuity witness (D-4 step 7): the statement's hypotheses are `0 < x` and `0 < ε`, so the
expected witness type is their closure. The live service's witness mode printed
`∃ (x : ℝ) (ε : ℝ), (0 : ℝ) < x ∧ (0 : ℝ) < ε` as the expected type for this statement (log id
01M8SMSW2GD9EY3Q2GJC6BK5SV), and for this witness it printed the same type as `given` with
`matches: true` (log id 01M8SNA0NR0XHZK5W68MGRQRKW). -/

theorem witness : ∃ (x : ℝ) (ε : ℝ), (0 : ℝ) < x ∧ (0 : ℝ) < ε :=
  ⟨1, 1, one_pos, one_pos⟩
