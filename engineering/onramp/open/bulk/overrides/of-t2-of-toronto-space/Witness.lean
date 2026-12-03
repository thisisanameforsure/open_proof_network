/-! Non-vacuity witness (D-4 step 7): the one-point space `PUnit` is Hausdorff and, being finite, a Toronto space (`Finite.torontoSpace`). -/

theorem witness.{u_1} : ∃ (X : Type u_1) (inst : TopologicalSpace X) (inst_1 : TorontoSpace X), T2Space X :=
  ⟨PUnit, inferInstance, inferInstance, inferInstance⟩
