/-! Non-vacuity witness (D-4 step 7): n = 2 satisfies 2 ≤ n. -/

theorem witness : ∃ (n : ℕ), (2 : ℕ) ≤ n := ⟨2, le_refl 2⟩
