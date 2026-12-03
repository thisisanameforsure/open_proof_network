/-! Non-vacuity witness (D-4 step 7): (j, k, s, t) = (2, 5, 4, 4): π(T(2..5)) = 2, 3, 4, 6, so the left sum is 5/4 and the right 1/4, with equal fractional parts. -/

theorem witness : ∃ (j k s t : ℕ), 1 < j ∧ j ≤ k ∧ j ≤ s ∧ s ≤ t ∧ (j, k) ≠ (s, t) ∧
    Int.fract (∑ i ∈ Finset.Icc j k, (primeCountTriangular i : ℚ)⁻¹) =
      Int.fract (∑ r ∈ Finset.Icc s t, (primeCountTriangular r : ℚ)⁻¹) := by
  refine ⟨2, 5, 4, 4, by norm_num, by norm_num, by norm_num, le_refl _, by decide, ?_⟩
  have h2 : primeCountTriangular 2 = 2 := by decide
  have h3 : primeCountTriangular 3 = 3 := by decide
  have h4 : primeCountTriangular 4 = 4 := by decide
  have h5 : primeCountTriangular 5 = 6 := by decide
  have hs : ∑ i ∈ Finset.Icc 2 5, (primeCountTriangular i : ℚ)⁻¹ = ((1 : ℤ) : ℚ) + (4 : ℚ)⁻¹ := by
    rw [show Finset.Icc 2 5 = ({2, 3, 4, 5} : Finset ℕ) by decide]
    simp [h2, h3, h4, h5]
    norm_num
  rw [hs, Finset.Icc_self, Finset.sum_singleton, h4, Int.fract_eq_fract]
  exact ⟨1, by norm_num⟩
