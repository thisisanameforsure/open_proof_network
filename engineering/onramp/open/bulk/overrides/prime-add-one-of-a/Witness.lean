/-! Non-vacuity witness (D-4 step 7): k = 1: φ(2) = 1 · φ(2), and 1 ≠ 8. -/

theorem witness : ∃ (k : ℕ), A k ∧ k ≠ 8 := ⟨1, by simp [A], by decide⟩
