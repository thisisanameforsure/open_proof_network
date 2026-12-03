/-! Non-vacuity witness (D-4 step 7): n = 65 = 5 · 13 is composite, φ(77) = 60 = φ(65) + 12 and σ(77) = 96 = σ(65) + 12. -/

theorem witness : ∃ (n : ℕ), OeisA56777.A n :=
  ⟨65, by
    refine ⟨by norm_num, by norm_num, ?_, ?_⟩
    · decide
    · decide⟩
