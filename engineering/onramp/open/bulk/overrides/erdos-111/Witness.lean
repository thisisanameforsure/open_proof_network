/-! Non-vacuity witness (D-4 step 7): the complete graph on a type of cardinality ℵ₁; a colouring of a complete graph is injective and the identity is one, so its chromatic cardinal is ℵ₁. -/

theorem witness : ∃ (V : Type) (G : SimpleGraph V), G.chromaticCardinal = ℵ_ 1 := by
  refine ⟨(ℵ_ 1).out, ⊤, ?_⟩
  have key : (⊤ : SimpleGraph (ℵ_ 1).out).chromaticCardinal = Cardinal.mk (ℵ_ 1).out := by
    apply le_antisymm
    · exact csInf_le' ⟨(ℵ_ 1).out, rfl, ⟨SimpleGraph.Coloring.mk id (fun h => by simpa using h)⟩⟩
    · refine le_csInf ⟨_, (ℵ_ 1).out, rfl,
        ⟨SimpleGraph.Coloring.mk id (fun h => by simpa using h)⟩⟩ ?_
      rintro κ ⟨C, rfl, ⟨c⟩⟩
      refine Cardinal.mk_le_of_injective (f := c) fun a b hab => ?_
      by_contra h
      exact c.valid (by simpa using h) hab
  rw [key, Cardinal.mk_out]
