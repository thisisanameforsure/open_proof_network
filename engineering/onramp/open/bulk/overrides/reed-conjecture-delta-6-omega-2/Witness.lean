/-! Non-vacuity witness (D-4 step 7): the star K_{1,6} on `Fin 7` (vertex 0 joined to the other six) has maximum degree 6 and is triangle-free with an edge, so its clique number is 2. -/

theorem witness : ∃ (V : Type) (G : SimpleGraph V), G.emaxDegree = (6 : ℕ∞) ∧ G.cliqueNum = (2 : ℕ) := by
  obtain ⟨G, hG⟩ : ∃ G : SimpleGraph (Fin 7), ∀ i j, G.Adj i j ↔ (i ≠ j ∧ (i = 0 ∨ j = 0)) :=
    ⟨SimpleGraph.fromRel (fun i _ => i = 0), fun i j => SimpleGraph.fromRel_adj _ i j⟩
  have hN0 : G.neighborSet 0 = ↑({1, 2, 3, 4, 5, 6} : Finset (Fin 7)) := by
    ext w
    simp only [SimpleGraph.mem_neighborSet, hG, Finset.coe_insert, Finset.coe_singleton,
      Set.mem_insert_iff, Set.mem_singleton_iff]
    revert w
    decide
  have hNv : ∀ v : Fin 7, v ≠ 0 → G.neighborSet v = ↑({0} : Finset (Fin 7)) := by
    have h : ∀ v : Fin 7, v ≠ 0 → ∀ w : Fin 7, (v ≠ w ∧ (v = 0 ∨ w = 0)) ↔ w = 0 := by decide
    intro v hv
    ext w
    simp only [SimpleGraph.mem_neighborSet, hG, Finset.coe_singleton, Set.mem_singleton_iff]
    exact h v hv w
  have he0 : G.edegree 0 = 6 := by
    rw [SimpleGraph.edegree, hN0, Set.encard_coe_eq_coe_finsetCard]
    rfl
  have hev : ∀ v : Fin 7, v ≠ 0 → G.edegree v = 1 := by
    intro v hv
    rw [SimpleGraph.edegree, hNv v hv, Set.encard_coe_eq_coe_finsetCard]
    rfl
  have hfree : G.CliqueFree 3 := by
    intro s hs
    obtain ⟨a, b, c, hab, hac, hbc, -⟩ := SimpleGraph.is3Clique_iff.mp hs
    rw [hG] at hab hac hbc
    revert hab hac hbc
    revert a b c
    decide
  refine ⟨Fin 7, G, ?_, ?_⟩
  · apply le_antisymm
    · apply iSup_le
      intro v
      by_cases hv : v = 0
      · subst hv
        rw [he0]
      · rw [hev v hv]
        norm_num
    · exact le_iSup_of_le 0 he0.ge
  · apply le_antisymm
    · by_contra h
      obtain ⟨s, hs⟩ := G.exists_isNClique_cliqueNum
      exact (SimpleGraph.CliqueFree.mono (by omega : 3 ≤ G.cliqueNum) hfree) s hs
    · have hpair : G.IsClique (({0, 1} : Finset (Fin 7)) : Set (Fin 7)) := by
        rw [Finset.coe_pair, SimpleGraph.isClique_pair]
        intro _
        rw [hG]
        decide
      simpa using hpair.card_le_cliqueNum
