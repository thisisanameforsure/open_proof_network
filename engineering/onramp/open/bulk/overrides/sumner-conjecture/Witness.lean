/-! Non-vacuity witness (D-4 step 7): n = 2; the oriented tree and the tournament are both the single arc 0 → 1 on `Fin 2` (an orientation of the complete graph on two vertices, a tree), and 2·2 − 2 = 2. -/

theorem witness : ∃ (n : ℕ) (W : Type) (inst : Fintype W) (inst_1 : DecidableEq W) (D : Digraph W) (inst_2 : DecidableRel D.Adj) (V :
  Type) (inst_3 : Fintype V) (inst_4 : DecidableEq V) (G : Digraph V) (inst_5 : DecidableRel G.Adj),
  (2 : ℕ) ≤ n ∧ Fintype.card W = n ∧ IsOrientedTree D ∧ Fintype.card V = (2 : ℕ) * n - (2 : ℕ) ∧ G.IsTournament := by
  have hc : (⊤ : SimpleGraph (Fin 2)).Connected := by
    first
    | exact SimpleGraph.connected_top
    | exact (SimpleGraph.connected_iff _).2 ⟨fun u v => by
        by_cases h : u = v
        · subst h; exact SimpleGraph.Reachable.refl _
        · exact SimpleGraph.Adj.reachable (by simpa using h), inferInstance⟩
  have ht : (⊤ : SimpleGraph (Fin 2)).IsTree := by
    rw [SimpleGraph.isTree_iff_connected_and_card]
    refine ⟨hc, ?_⟩
    first
    | (rw [Nat.card_eq_fintype_card, ← SimpleGraph.edgeFinset_card, SimpleGraph.card_edgeFinset_top_eq_card_choose_two]; simp)
    | (simp only [Nat.card_eq_fintype_card]; decide)
    | (rw [Nat.card_eq_fintype_card, Nat.card_eq_fintype_card]; decide)
  exact ⟨2, Fin 2, inferInstance, inferInstance, ⟨fun u v => u = 0 ∧ v = 1⟩,
    fun u v => inferInstanceAs (Decidable (u = 0 ∧ v = 1)),
    Fin 2, inferInstance, inferInstance, ⟨fun u v => u = 0 ∧ v = 1⟩,
    fun u v => inferInstanceAs (Decidable (u = 0 ∧ v = 1)),
    le_rfl, Fintype.card_fin 2,
    ⟨⊤, ht, by unfold Digraph.IsOrientation; decide⟩,
    Fintype.card_fin 2, by unfold Digraph.IsTournament; decide⟩
