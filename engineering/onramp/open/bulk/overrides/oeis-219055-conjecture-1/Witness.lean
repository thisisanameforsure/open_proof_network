/-! Non-vacuity witness (D-4 step 7): n = 8014, even and above 8012. -/

theorem witness : ∃ (n : ℕ), (Even n ∧ 8012 < n) ∨ (Odd n ∧ 15727 < n) := ⟨8014, Or.inl ⟨by decide, by norm_num⟩⟩
