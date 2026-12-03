/-! Non-vacuity witness (D-4 step 7): the complete graph on two vertices (`ULift (Fin 2)`) is nontrivial and connected, and its largest induced tree has at most 2 vertices, so the bound holds with 2 - 2 = 0. -/

theorem witness : ∃ (α : Type u_1) (inst : Fintype α) (inst_1 : DecidableEq α) (G : SimpleGraph α),
    Nontrivial α ∧ G.Connected ∧ G.largestInducedTreeSize - (2 : ℕ) ≤ G.vertexConnectivity :=
  ⟨ULift (Fin 2), inferInstance, inferInstance, ⊤, inferInstance,
    (SimpleGraph.connected_iff _).2
      ⟨fun u v => by
        by_cases h : u = v
        · exact h ▸ SimpleGraph.Reachable.refl u
        · exact SimpleGraph.Adj.reachable (by simpa using h),
        inferInstance⟩,
    by
      have h : SimpleGraph.largestInducedTreeSize (⊤ : SimpleGraph (ULift (Fin 2))) ≤ 2 := by
        apply csSup_le'
        rintro n ⟨s, rfl, -⟩
        simpa using Finset.card_le_univ s
      omega⟩
