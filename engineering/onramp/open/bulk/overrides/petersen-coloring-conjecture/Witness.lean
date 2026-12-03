/-! Non-vacuity witness (D-4 step 7): the complete graph K₄ is cubic, and bridgeless because any edge vw is bypassed by the path v–x–w through a third vertex x. -/

theorem witness : ∃ (V : Type) (inst : Fintype V) (inst_1 : DecidableEq V) (G : SimpleGraph V) (inst_2 : DecidableRel G.Adj),
    (∀ (v : V), G.degree v = (3 : ℕ)) ∧ G.IsBridgeless :=
  ⟨Fin 4, inferInstance, inferInstance, ⊤, inferInstance,
    fun v => by simp [SimpleGraph.complete_graph_degree],
    by
      have key : ∀ v w : Fin 4, ∃ x : Fin 4, x ≠ v ∧ x ≠ w := by decide
      intro e he
      induction e using Sym2.inductionOn with
      | hf v w =>
        obtain ⟨x, hxv, hxw⟩ := key v w
        intro hb
        rw [SimpleGraph.isBridge_iff] at hb
        apply hb
        have h1 : ((⊤ : SimpleGraph (Fin 4)).deleteEdges {s(v, w)}).Adj v x := by
          simp [SimpleGraph.deleteEdges_adj, Sym2.eq_iff, hxv, hxw, Ne.symm hxv, Ne.symm hxw]
        have h2 : ((⊤ : SimpleGraph (Fin 4)).deleteEdges {s(v, w)}).Adj x w := by
          simp [SimpleGraph.deleteEdges_adj, Sym2.eq_iff, hxv, hxw, Ne.symm hxv, Ne.symm hxw]
        exact h1.reachable.trans h2.reachable⟩
