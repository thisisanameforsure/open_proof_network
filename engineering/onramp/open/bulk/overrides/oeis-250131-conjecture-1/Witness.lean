/-! Non-vacuity witness (D-4 step 7): n = 1: b 1 = 2 ≠ 1 and no index lies below it. -/

theorem witness : ∃ (n : ℕ), n ∈ OeisA250131.sievedIndices := ⟨1, le_refl 1, by decide, fun k hk => by omega⟩
