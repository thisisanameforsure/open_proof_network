/-! Non-vacuity witness (D-4 step 7): n = 3 and v = -5, since 4 reaches 1 in 2 Collatz steps and 3 in 7, so a 3 = some (2 - 7). -/

theorem witness : ∃ (n : ℕ) (v : ℤ), 0 < n ∧ a n = some v ∧ v ≠ 1 ∧ v ≠ 3 ∧ v ≠ 6 := by
  have h4 : collatzSteps 4 = some 2 := by
    have hex : ∃ k : ℕ, (collatzStep^[k]) 4 = 1 := ⟨2, by decide⟩
    rw [collatzSteps, if_neg (by norm_num), if_pos hex]
    congr 1
    apply le_antisymm (Nat.sInf_le (show 2 ∈ {k : ℕ | (collatzStep^[k]) 4 = 1} by first | decide | exact (rfl : (collatzStep^[2]) 4 = 1)))
    apply le_csInf hex
    intro k hk
    have hk' : (collatzStep^[k]) 4 = 1 := hk
    by_contra h
    push_neg at h
    interval_cases k <;> exact absurd hk' (by decide)
  have h3 : collatzSteps 3 = some 7 := by
    have hex : ∃ k : ℕ, (collatzStep^[k]) 3 = 1 := ⟨7, by decide⟩
    rw [collatzSteps, if_neg (by norm_num), if_pos hex]
    congr 1
    apply le_antisymm (Nat.sInf_le (show 7 ∈ {k : ℕ | (collatzStep^[k]) 3 = 1} by first | decide | exact (rfl : (collatzStep^[7]) 3 = 1)))
    apply le_csInf hex
    intro k hk
    have hk' : (collatzStep^[k]) 3 = 1 := hk
    by_contra h
    push_neg at h
    interval_cases k <;> exact absurd hk' (by decide)
  refine ⟨3, -5, by norm_num, ?_, by norm_num, by norm_num, by norm_num⟩
  unfold a
  rw [if_neg (by norm_num), h4, h3]
  norm_num
