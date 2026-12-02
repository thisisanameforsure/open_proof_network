/-! Non-vacuity witness (D-4 step 7): the complete graph on two vertices (ULift (Fin 2)) is connected and every vertex has exactly one vertex at even distance (itself), so the maximum is 1. -/

theorem witness : ∃ (α : Type*) (_ : Fintype α) (_ : DecidableEq α) (_ : Nontrivial α)
    (G : SimpleGraph α) (_ : DecidableRel G.Adj),
    G.Connected ∧ (Finset.univ.image (G.distEven)).max' (by simp) ≤ 1 + G.secondSmallestDegree := by
  refine ⟨ULift (Fin 2), inferInstance, inferInstance, inferInstance, ⊤, inferInstance, ?_, ?_⟩
  · refine SimpleGraph.Connected.mk (fun u v => ?_)
    by_cases h : u = v
    · subst h; exact SimpleGraph.Reachable.refl _
    · exact SimpleGraph.Adj.reachable (by simpa using h)
  · apply Finset.max'_le
    intro y hy
    rw [Finset.mem_image] at hy
    obtain ⟨v, -, rfl⟩ := hy
    suffices h : SimpleGraph.distEven ⊤ v = 1 by omega
    unfold SimpleGraph.distEven
    rw [Finset.card_eq_one]
    refine ⟨v, ?_⟩
    ext w
    simp only [Finset.mem_filter, Finset.mem_univ, true_and, Finset.mem_singleton]
    constructor
    · intro h
      by_contra hne
      have hadj : (⊤ : SimpleGraph _).Adj v w := by simpa [eq_comm] using hne
      rw [SimpleGraph.dist_eq_one_iff_adj.mpr hadj] at h
      exact Nat.not_even_one h
    · rintro rfl
      simp
