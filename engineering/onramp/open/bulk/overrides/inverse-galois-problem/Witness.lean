/-! Non-vacuity witness (D-4 step 7): the trivial group `PUnit` is a finite group. -/

theorem witness.{u_1} : ∃ (G : Type u_1) (inst : Fintype G) (inst : Group G), True :=
  ⟨PUnit, inferInstance, inferInstance, trivial⟩
