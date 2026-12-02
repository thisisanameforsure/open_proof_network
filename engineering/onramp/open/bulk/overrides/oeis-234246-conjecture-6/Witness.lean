/-! Non-vacuity witness (D-4 step 7): n = 8 exceeds 7 and is not 10 or 19. -/

theorem witness : ∃ (n : ℕ), 7 < n ∧ n ≠ 10 ∧ n ≠ 19 := ⟨8, by norm_num⟩
