/-! Non-vacuity witness (D-4 step 7): p = 3, a prime congruent to 3 mod 7 (A003625 as its registry file defines it). -/

theorem witness : ∃ (p : ℕ), OeisA3625.A p :=
  ⟨3, by unfold OeisA3625.A; norm_num⟩
