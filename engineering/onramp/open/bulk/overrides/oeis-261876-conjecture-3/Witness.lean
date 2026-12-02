/-! Non-vacuity witness (D-4 step 7): t = (1, 8, 20), the first of triples, with n = 0. -/

theorem witness : ∃ (t : ℕ × ℕ × ℕ) (n : ℕ), t ∈ triples := ⟨(1, 8, 20), 0, by decide⟩
