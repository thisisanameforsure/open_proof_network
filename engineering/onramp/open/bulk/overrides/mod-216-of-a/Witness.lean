/-! Non-vacuity witness (D-4 step 7): n = 108, where σ(108) = 280 = 2 · 140 = 2 · usigma(108) (unitary divisors 1, 4, 27, 108). -/

theorem witness : ∃ (n : ℕ), A n :=
  ⟨108, by
    unfold A usigma unitaryDivisors
    simp only [ArithmeticFunction.sigma_one_apply]
    decide⟩
