/-! Sanity facts for erdos-964: the divisor count and the ratio mean what is intended. All are
`sorry`-free and pass the fast check. -/

/-- d(2)/d(1) = 2: the ratio at n = 1. -/
theorem Opn.sanity_ratio_at_one :
    (((1 + 1 : ℕ).divisors.card : ℚ) / ((1 : ℕ).divisors.card : ℚ)) = 2 := by
  have h1 : (1 + 1 : ℕ).divisors.card = 2 := by decide
  have h2 : (1 : ℕ).divisors.card = 1 := by decide
  rw [h1, h2]; norm_num

/-- d(3)/d(2) = 1: the ratio at n = 2. -/
theorem Opn.sanity_ratio_at_two :
    (((2 + 1 : ℕ).divisors.card : ℚ) / ((2 : ℕ).divisors.card : ℚ)) = 1 := by
  have h1 : (2 + 1 : ℕ).divisors.card = 2 := by decide
  have h2 : (2 : ℕ).divisors.card = 2 := by decide
  rw [h1, h2]; norm_num

/-- At n = 0 Lean's ratio is the junk value 0 (d(0) = 0), which is why every statement asks
`0 < n`. -/
theorem Opn.sanity_ratio_at_zero :
    (((0 + 1 : ℕ).divisors.card : ℚ) / ((0 : ℕ).divisors.card : ℚ)) = 0 := by
  simp

/-- d(12) = 6, and `Nat.divisors` agrees with `σ 0`. -/
theorem Opn.sanity_divisor_count :
    (12 : ℕ).divisors.card = 6 ∧ ∀ n : ℕ, ArithmeticFunction.sigma 0 n = n.divisors.card := by
  refine ⟨by decide, fun n => ArithmeticFunction.sigma_zero_apply n⟩

/-- The paper's two numerical remarks: 2 = f(2,3) and 4/3 = f(1,1), with
f(x,y) = (x+1)(y+1)/(x+y+1) written as the statements write it. -/
theorem Opn.sanity_f_values :
    ((((2 : ℕ) : ℚ) + 1) * (((3 : ℕ) : ℚ) + 1)) / (((2 : ℕ) : ℚ) + ((3 : ℕ) : ℚ) + 1) = 2 ∧
    ((((1 : ℕ) : ℚ) + 1) * (((1 : ℕ) : ℚ) + 1)) / (((1 : ℕ) : ℚ) + ((1 : ℕ) : ℚ) + 1) = 4 / 3 := by
  constructor <;> norm_num

/-- The smallest case of the product identity (C): k = l = 0, so b = 2, r = (1,1,1), and the
equalised value d(5)d(6)d(2) / (d(4)d(5)d(3)) is 4/3. -/
theorem Opn.sanity_base_value :
    (((5 : ℕ).divisors.card : ℚ) * ((6 : ℕ).divisors.card : ℚ) * ((2 : ℕ).divisors.card : ℚ)) /
      (((4 : ℕ).divisors.card : ℚ) * ((5 : ℕ).divisors.card : ℚ) * ((3 : ℕ).divisors.card : ℚ)) =
      4 / 3 := by
  have h2 : (2 : ℕ).divisors.card = 2 := by decide
  have h3 : (3 : ℕ).divisors.card = 2 := by decide
  have h4 : (4 : ℕ).divisors.card = 3 := by decide
  have h5 : (5 : ℕ).divisors.card = 2 := by decide
  have h6 : (6 : ℕ).divisors.card = 4 := by decide
  rw [h2, h3, h4, h5, h6]; norm_num
