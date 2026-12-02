/-! Non-vacuity witness (D-4 step 7): n = 4: 4! + 1 = 25 = 5 * 5 is not prime. -/

theorem witness : ∃ (n : ℕ), 1 ≤ n ∧ ¬isFactorialPrime n := ⟨4, by decide, by unfold isFactorialPrime; norm_num [Nat.factorial]⟩
