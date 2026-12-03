/-! Non-vacuity witness (D-4 step 7): the edgeless graph on `Unit` is a tree (one vertex) with n = 0 edges. -/

theorem witness : ∃ (V : Type) (T : SimpleGraph V) (n : ℕ), Finite V ∧ T.IsTree ∧ T.edgeSet.ncard = n :=
  ⟨Unit, ⊥, 0, inferInstance,
    ⟨(SimpleGraph.connected_iff _).2
        ⟨fun u v => Subsingleton.elim u v ▸ SimpleGraph.Reachable.refl u, inferInstance⟩,
      SimpleGraph.isAcyclic_bot⟩,
    by simp⟩
