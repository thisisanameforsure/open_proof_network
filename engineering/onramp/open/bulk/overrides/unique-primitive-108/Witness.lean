/-! Non-vacuity witness (D-4 step 7): n = 108 is primitive in A063880: σ(108) = 280 = 2 · usigma(108) = 2 · 140, and no proper divisor of 108 satisfies σ(d) = 2 · usigma(d). -/

theorem witness : ∃ (n : ℕ), IsPrimitiveTerm n := by
  refine ⟨108, ⟨by norm_num, ?_⟩, ?_⟩
  · rw [ArithmeticFunction.sigma_one_apply]
    decide
  · rw [Set.disjoint_left]
    intro d hd hA
    have hd' : d ∈ Nat.properDivisors 108 := Finset.mem_coe.1 hd
    have e : Nat.properDivisors 108 = {1, 2, 3, 4, 6, 9, 12, 18, 27, 36, 54} := by decide
    rw [e] at hd'
    simp only [Finset.mem_insert, Finset.mem_singleton] at hd'
    obtain ⟨-, h⟩ := hA
    revert h
    rw [ArithmeticFunction.sigma_one_apply]
    rcases hd' with rfl | rfl | rfl | rfl | rfl | rfl | rfl | rfl | rfl | rfl | rfl <;> decide
