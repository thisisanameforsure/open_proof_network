/-! Non-vacuity witness (D-4 step 7): m = 2 (a one-digit palindrome), k = 5. -/

theorem witness : ∃ (m : ℕ) (k : ℕ), 1 < m ∧ IsDecimalPalindrome m ∧ 5 ≤ k := ⟨2, 5, by decide, by decide, by decide⟩
