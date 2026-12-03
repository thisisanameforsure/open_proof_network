/-! Non-vacuity witness (D-4 step 7): j = k = j' = k' = 2, the two sums being the same sum. -/

theorem witness : ∃ (j : ℕ) (k : ℕ) (j' : ℕ) (k' : ℕ),
  (1 : ℕ) < j ∧
    j ≤ k ∧
      (1 : ℕ) < j' ∧
        j' ≤ k' ∧
          Int.fract (∑ i ∈ Finset.Icc j k, (1 : ℝ) / (↑(a i) : ℝ)) =
            Int.fract (∑ i ∈ Finset.Icc j' k', (1 : ℝ) / (↑(a i) : ℝ)) :=
  ⟨2, 2, 2, 2, by norm_num, le_refl 2, by norm_num, le_refl 2, rfl⟩
