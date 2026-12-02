/-! Non-vacuity witness (D-4 step 7): K = ULift ℚ (characteristic zero) and P = 1, which is monic of degree 0, so the Casas-Alvero property (a condition for each i below the degree) holds vacuously. -/

theorem witness : ∃ (K : Type*) (_ : Field K) (P : K[X]), CharZero K ∧ P.Monic ∧ HasCasasAlveroProp P :=
  ⟨ULift ℚ, inferInstance, 1,
    by first
      | exact RingHom.charZero (RingEquiv.ulift ℚ).toRingHom
      | exact ⟨fun a b h => by simpa using congrArg ULift.down h⟩,
    Polynomial.monic_one, fun i hi => by simp at hi⟩
