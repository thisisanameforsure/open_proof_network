/-! Non-vacuity witness (D-4 step 7): p = 3 is a prime congruent to 3 mod 7, so it lies in A003625. -/

theorem witness : ∃ (p : ℕ), OeisA3625.A p := ⟨3, by unfold OeisA3625.A; norm_num⟩
