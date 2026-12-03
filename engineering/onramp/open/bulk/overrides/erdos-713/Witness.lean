/-! Non-vacuity witness (D-4 step 7): the path on three vertices is bipartite (coloured by parity, 0 and 2 against 1) and has the two edges 0–1 and 1–2. -/

theorem witness : ∃ (q : ℕ) (G : SimpleGraph (Fin q)), G.IsBipartite ∧ (2 : ℕ) ≤ G.edgeFinset.card := by
  refine ⟨3, SimpleGraph.pathGraph 3, ?_, ?_⟩
  · have hv : ∀ {u v : Fin 3}, (SimpleGraph.pathGraph 3).Adj u v →
        (⟨u.val % 2, Nat.mod_lt _ (by norm_num)⟩ : Fin 2) ≠ ⟨v.val % 2, Nat.mod_lt _ (by norm_num)⟩ := by
      intro u v h
      rw [SimpleGraph.pathGraph_adj] at h
      fin_cases u <;> fin_cases v <;> first | simp_all | omega | decide
    first
    | exact ⟨SimpleGraph.Coloring.mk _ hv⟩
    | (unfold SimpleGraph.IsBipartite; exact ⟨SimpleGraph.Coloring.mk _ hv⟩)
  · have hsub : ({s((0 : Fin 3), (1 : Fin 3)), s((1 : Fin 3), (2 : Fin 3))} : Finset (Sym2 (Fin 3))) ⊆
        (SimpleGraph.pathGraph 3).edgeFinset := by
      intro e he
      simp only [Finset.mem_insert, Finset.mem_singleton] at he
      rcases he with rfl | rfl <;> simp [SimpleGraph.pathGraph_adj]
    have hne : s((0 : Fin 3), (1 : Fin 3)) ≠ s((1 : Fin 3), (2 : Fin 3)) := by decide
    calc 2 = ({s((0 : Fin 3), (1 : Fin 3)), s((1 : Fin 3), (2 : Fin 3))} : Finset (Sym2 (Fin 3))).card :=
          (Finset.card_pair hne).symm
      _ ≤ _ := Finset.card_le_card hsub
