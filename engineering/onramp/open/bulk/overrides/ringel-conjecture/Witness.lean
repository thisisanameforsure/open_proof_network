/-! Non-vacuity witness (D-4 step 7): the one-vertex edgeless graph on `Unit` is a tree with no edges, so n = 0. -/

theorem witness : ∃ (V : Type) (T : SimpleGraph V) (n : ℕ), Finite V ∧ T.IsTree ∧ T.edgeSet.ncard = n := by
  have hc : (⊥ : SimpleGraph Unit).Connected := by
    first
    | exact (SimpleGraph.connected_iff _).2 ⟨fun u v => by cases u; cases v; exact SimpleGraph.Reachable.refl _, inferInstance⟩
    | exact SimpleGraph.connected_iff.2 ⟨fun u v => by cases u; cases v; exact SimpleGraph.Reachable.refl _, inferInstance⟩
  have ha : (⊥ : SimpleGraph Unit).IsAcyclic := by
    first
    | exact SimpleGraph.isAcyclic_bot
    | (intro v c hc
       cases c with
       | nil => exact absurd rfl hc.ne_nil
       | cons h _ => exact h.elim)
  exact ⟨Unit, ⊥, 0, inferInstance, ⟨hc, ha⟩, by simp⟩
