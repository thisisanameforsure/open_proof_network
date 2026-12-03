/-! Non-vacuity witness (D-4 step 7): the complete graph on `ULift Bool` (two vertices) is connected, and the type is nontrivial with two elements. -/

theorem witness.{u_1} : ∃ (α : Type u_1) (inst : Fintype α) (inst_1 : DecidableEq α) (G : SimpleGraph α),
  Nontrivial α ∧ G.Connected ∧ (1 : ℕ) < Fintype.card α := by
  have hc : (⊤ : SimpleGraph (ULift.{u_1} Bool)).Connected :=
    (SimpleGraph.connected_iff _).2 ⟨fun u v => by
      by_cases h : u = v
      · subst h; exact SimpleGraph.Reachable.refl _
      · exact SimpleGraph.Adj.reachable (by simpa using h), inferInstance⟩
  exact ⟨ULift.{u_1} Bool, inferInstance, inferInstance, ⊤, inferInstance, hc, by simp⟩
