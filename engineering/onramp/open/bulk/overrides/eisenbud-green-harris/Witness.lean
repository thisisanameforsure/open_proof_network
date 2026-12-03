/-! Non-vacuity witness (D-4 step 7): n = c = 0 over the field `ULift ℚ`, with d and f the empty families, I = ⊥ (homogeneous), and the empty sequence regular in the nontrivial ring MvPolynomial (Fin 0) (ULift ℚ). -/

theorem witness : ∃ (n : ℕ) (k : Type _) (_ : Field k) (c : ℕ) (d : Fin c → ℕ) (I : Ideal (MvPolynomial (Fin n) k)) (f : Fin c → MvPolynomial (Fin n) k), c ≤ n ∧ Monotone d ∧ I.IsHomogeneous (MvPolynomial.homogeneousSubmodule (Fin n) k) ∧ (∀ i, (f i).IsHomogeneous (d i)) ∧ (∀ i, f i ∈ I) ∧ RingTheory.Sequence.IsRegular (MvPolynomial (Fin n) k) (List.ofFn f) :=
  ⟨0, ULift ℚ, inferInstance, 0, Fin.elim0, ⊥, Fin.elim0, le_rfl, fun i => i.elim0,
    Ideal.IsHomogeneous.bot _, fun i => i.elim0, fun i => i.elim0,
    by rw [List.ofFn_zero]; exact RingTheory.Sequence.IsRegular.nil _ _⟩
