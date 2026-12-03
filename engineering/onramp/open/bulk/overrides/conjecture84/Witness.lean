/-! Non-vacuity witness (D-4 step 7): the complete graph on two vertices (`ULift (Fin 2)`) is nontrivial, connected, and has minimum degree 1. -/

theorem witness : ∃ (α : Type u_1) (inst : Fintype α) (inst_1 : DecidableEq α) (G : SimpleGraph α) (inst_2 : DecidableRel G.Adj),
    Nontrivial α ∧ G.Connected ∧ (0 : ℕ) < G.minDegree :=
  ⟨ULift (Fin 2), inferInstance, inferInstance, ⊤, inferInstance, inferInstance,
    (SimpleGraph.connected_iff _).2
      ⟨fun u v => by
        by_cases h : u = v
        · exact h ▸ SimpleGraph.Reachable.refl u
        · exact SimpleGraph.Adj.reachable (by simpa using h),
        inferInstance⟩,
    by
      apply SimpleGraph.le_minDegree_of_forall_le_degree
      intro v
      simp [SimpleGraph.complete_graph_degree]⟩
