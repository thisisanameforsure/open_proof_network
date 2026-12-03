/-! Non-vacuity witness (D-4 step 7): k = 2, n₁ = 1, n₂ = 2. -/

theorem witness : ∃ (k : ℕ) (n₁ : ℕ) (n₂ : ℕ), (2 : ℕ) ≤ k ∧ (0 : ℕ) < n₁ ∧ (0 : ℕ) < n₂ ∧ n₁ ≠ n₂ := ⟨2, 1, 2, by decide⟩
