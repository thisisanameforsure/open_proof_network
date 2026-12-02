/-! Non-vacuity witness (D-4 step 7): R = 7, a difference record at n = 9 (d 2..8 are 1, 1, 1, 1, 1, 1, 3... all below 7). -/

theorem witness : ∃ (R : ℕ), 5 < R ∧ IsDifferenceRecord R :=
  ⟨7, by norm_num, 9, by norm_num, by decide, fun k h1 h2 => by interval_cases k <;> decide⟩
