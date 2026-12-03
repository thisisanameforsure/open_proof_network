/-! Non-vacuity witness (D-4 step 7): the edgeless graph on one vertex (`ULift (Fin 1)`) is a tree. -/

theorem witness : ∃ (V : Type u_1) (inst : Fintype V) (inst : DecidableEq V) (T : SimpleGraph V) (inst : DecidableRel T.Adj), T.IsTree :=
  ⟨ULift (Fin 1), inferInstance, inferInstance, ⊥, inferInstance,
    ⟨(SimpleGraph.connected_iff _).2
        ⟨fun u v => Subsingleton.elim u v ▸ SimpleGraph.Reachable.refl u, inferInstance⟩,
      SimpleGraph.isAcyclic_bot⟩⟩
