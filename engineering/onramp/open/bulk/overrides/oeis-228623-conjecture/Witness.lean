/-! Non-vacuity witness (D-4 step 7): n = 121 = 2·60 + 1 is odd and exceeds 120. -/

theorem witness : ∃ (n : ℕ), n > 120 ∧ Odd n := ⟨121, by norm_num, ⟨60, by norm_num⟩⟩
