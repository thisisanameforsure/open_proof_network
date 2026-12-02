/-! Non-vacuity witness (D-4 step 7): p = 5, q = 2 are coprime with 2 ≤ q < p and (p, q) ≠ (3, 2). -/

theorem witness : ∃ (p : ℕ) (q : ℕ), q < p ∧ 2 ≤ q ∧ Nat.Coprime p q ∧ ¬(p = 3 ∧ q = 2) := ⟨5, 2, by decide⟩
