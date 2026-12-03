/-! Non-vacuity witness (D-4 step 7): k = 3 and the complete graph on `Fin 4`, whose minimum degree is 3. -/

theorem witness : ∃ (k : ℕ) (V : Type) (inst : Fintype V) (inst_1 : DecidableEq V) (G : SimpleGraph V) (inst_2 : DecidableRel G.Adj),
  (3 : ℕ) ≤ k ∧ k ≤ G.minDegree :=
  ⟨3, Fin 4, inferInstance, inferInstance, ⊤, inferInstance, le_refl 3, by
    first
    | (apply SimpleGraph.le_minDegree_of_forall_le_degree; intro v; simp [SimpleGraph.complete_graph_degree])
    | (apply SimpleGraph.le_minDegree_of_forall_le_degree; intro v; rw [SimpleGraph.degree_top]; simp)
    | (apply SimpleGraph.le_minDegree_of_forall_le_degree; intro v; revert v; decide)
    | decide⟩
