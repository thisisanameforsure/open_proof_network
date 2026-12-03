/-! Non-vacuity witness (D-4 step 7): N = 6; the counts Q 6 q a over nontrivial (q, a) form a nonempty set ((1, 2) is nontrivial) bounded by 6, so its supremum Qmax 6 is attained by some nontrivial (q, a). -/

theorem witness : ∃ (N q a : ℕ), 6 ≤ N ∧ IsNontrivial q a ∧ Q N q a = Qmax N := by
  have hne : {m : ℕ | ∃ q a : ℕ, IsNontrivial q a ∧ Q 6 q a = m}.Nonempty :=
    ⟨_, 1, 2, ⟨by decide, by decide, by decide, by decide⟩, rfl⟩
  have hbdd : BddAbove {m : ℕ | ∃ q a : ℕ, IsNontrivial q a ∧ Q 6 q a = m} := by
    refine ⟨6, ?_⟩
    rintro m ⟨q, a, -, rfl⟩
    calc Q 6 q a ≤ (↑(Finset.range 6) : Set ℕ).ncard :=
          Set.ncard_le_ncard (fun n hn => by simpa using hn.1) (Finset.finite_toSet _)
      _ = 6 := by rw [Set.ncard_coe_finset, Finset.card_range]
  obtain ⟨q, a, hqa, h⟩ := Nat.sSup_mem hne hbdd
  exact ⟨6, q, a, le_rfl, hqa, h⟩
