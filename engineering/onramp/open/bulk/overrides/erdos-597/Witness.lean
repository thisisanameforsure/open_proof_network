/-! Non-vacuity witness (D-4 step 7): W = Empty, G = ⊥: countable, no 4-clique, no infinite sets at all. -/

theorem witness : ∃ (W : Type) (G : SimpleGraph W), Cardinal.mk W ≤ Cardinal.aleph 1 ∧ G.CliqueFree 4 ∧ ¬ ∃ A B : Set W, Disjoint A B ∧ A.Infinite ∧ B.Infinite ∧ ∀ a ∈ A, ∀ b ∈ B, G.Adj a b := ⟨Empty, ⊥, by simp, SimpleGraph.cliqueFree_bot (by norm_num), fun ⟨A, _, _, hA, _⟩ => hA (Set.toFinite A)⟩
