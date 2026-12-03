/-! Non-vacuity witness (D-4 step 7): P = Q = R = 1: monic, with the single coefficient 1, and 1 = 1 * 1. -/

theorem witness : ∃ (P : ℝ[X]) (Q : ℝ[X]) (R : ℝ[X]),
  P.Monic ∧ Q.Monic ∧ (∀ c ∈ P.coeffs, (0 : ℝ) ≤ c) ∧ (∀ c ∈ Q.coeffs, (0 : ℝ) ≤ c) ∧ R = P * Q ∧ IsZeroOne R := by
  have h1 : (1 : ℝ[X]).coeffs = {1} := by
    ext c; simp [Polynomial.mem_coeffs_iff, Polynomial.coeff_one]
  refine ⟨1, 1, 1, Polynomial.monic_one, Polynomial.monic_one, ?_, ?_, (mul_one 1).symm, ?_⟩
  · intro c hc; rw [h1, Finset.mem_singleton] at hc; rw [hc]; exact zero_le_one
  · intro c hc; rw [h1, Finset.mem_singleton] at hc; rw [hc]; exact zero_le_one
  · unfold IsZeroOne; rw [h1]
