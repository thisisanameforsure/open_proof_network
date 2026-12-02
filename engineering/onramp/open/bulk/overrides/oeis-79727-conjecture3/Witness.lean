/-! Non-vacuity witness (D-4 step 7): p = 3 is a prime with p % 7 = 3, so it is in A003625. -/

theorem witness : ∃ (p : ℕ), OeisA3625.A p := ⟨3, by norm_num [OeisA3625.A]⟩
