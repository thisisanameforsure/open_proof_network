/-! Non-vacuity witness (D-4 step 7): x = 10^9 + 1, and v₀ a value of a on 0..x maximising countA x (values outside that image occur zero times). -/

theorem witness : ∃ (x : ℕ) (v₀ : ℕ), (10 : ℕ) ^ (9 : ℕ) < x ∧ IsMostFrequent x v₀ := by
  obtain ⟨v₀, -, hv⟩ := ((Finset.range (10 ^ 9 + 1 + 1)).image a).exists_max_image (countA (10 ^ 9 + 1))
    ⟨a 0, Finset.mem_image_of_mem a (Finset.mem_range.2 (by norm_num))⟩
  refine ⟨10 ^ 9 + 1, v₀, by norm_num, fun v => ?_⟩
  by_cases hT : v ∈ (Finset.range (10 ^ 9 + 1 + 1)).image a
  · exact hv v hT
  · have h0 : countA (10 ^ 9 + 1) v = 0 := by
      unfold countA
      rw [Finset.card_eq_zero, Finset.filter_eq_empty_iff]
      rintro n hn ⟨-, hav⟩
      exact hT (hav ▸ Finset.mem_image_of_mem a hn)
    rw [h0]
    exact Nat.zero_le _
