/-! Non-vacuity witness (D-4 step 7): p = (3, 4) is in pairs2, n = 0 (n carries no hypothesis). -/

theorem witness : ∃ (p : ℕ × ℕ) (n : ℕ), p ∈ pairs2 := ⟨(3, 4), 0, by decide⟩
