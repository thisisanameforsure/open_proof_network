/-! Non-vacuity witness (D-4 step 7): s = 2 and v the constant all-ones vector of 𝔽₂ 2 on both indices: nonzero, and 1 + 1 = 0 in characteristic 2. -/

theorem witness : ∃ (s : ℕ) (v : Fin (2 ^ (s - 1)) → 𝔽₂ s), 2 ≤ s ∧ (∀ i, v i ≠ 0) ∧ ∑ i, v i = 0 := ⟨2, fun _ _ => 1, le_refl 2, fun _ h => absurd (congrFun h 0) (by decide : ¬ ((1 : ZMod 2) = 0)), by decide⟩
