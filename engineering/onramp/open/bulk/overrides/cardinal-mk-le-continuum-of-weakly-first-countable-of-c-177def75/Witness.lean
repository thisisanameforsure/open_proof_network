/-! Non-vacuity witness (D-4 step 7): `Unit` with its (discrete) topology is T3.5, first countable (hence weakly first countable) and separable (hence of countable Souslin number). -/

theorem witness : ∃ (X : Type) (x : TopologicalSpace X), T35Space X ∧ WeaklyFirstCountableTopology X ∧ HasCountableSouslinNumber X :=
  ⟨Unit, inferInstance, inferInstance, inferInstance, inferInstance⟩
