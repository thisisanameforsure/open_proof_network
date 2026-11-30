import Mathlib
import Defs.ListColouring
import Defs.ChoiceNumber
import Defs.CompleteMultipartite

/-! Sanity tests of the erdos-753 definitions. Not part of the target: a record of what was
checked. PROVED: every theorem in the first block compiled with no `sorry` through the live
`POST /check` (environment lean-4.33.1, exact; the three defs modules inlined) on 2026-11-30.
STATED ONLY: the two theorems at the end elaborate but are not proved here. -/

theorem Opn.sanity_edgeless_one_choosable {V : Type*} :
    Opn.IsChoosable (⊥ : SimpleGraph V) 1 := by
  intro S hS
  have h : ∀ v, (S v).Nonempty := fun v => Finset.card_pos.mp (by rw [hS v]; exact Nat.one_pos)
  exact ⟨fun v => (h v).choose, fun v => (h v).choose_spec, fun v w hvw => absurd hvw (by simp)⟩

theorem Opn.sanity_not_zero_choosable {V : Type*} [Nonempty V] (G : SimpleGraph V) :
    ¬ Opn.IsChoosable G 0 := by
  intro h
  obtain ⟨f, hf, _⟩ := h (fun _ => ∅) (fun _ => rfl)
  exact absurd (hf (Classical.arbitrary V)) (by simp)

theorem Opn.sanity_empty_zero_choosable {V : Type*} [IsEmpty V] (G : SimpleGraph V) :
    Opn.IsChoosable G 0 := by
  intro S _
  exact ⟨fun v => isEmptyElim v, fun v => isEmptyElim v, fun v => isEmptyElim v⟩

theorem Opn.sanity_triangle_not_two_choosable :
    ¬ Opn.IsChoosable (⊤ : SimpleGraph (Fin 3)) 2 := by
  intro h
  obtain ⟨f, hf, hadj⟩ := h (fun _ => {0, 1}) (fun _ => by simp)
  have h0 := hf 0
  have h1 := hf 1
  have h2 := hf 2
  have a01 := hadj 0 1 (by simp)
  have a02 := hadj 0 2 (by simp)
  have a12 := hadj 1 2 (by simp)
  simp only [Finset.mem_insert, Finset.mem_singleton] at h0 h1 h2
  omega

theorem Opn.sanity_completeMultipartite_adj (m r : ℕ) (v w : Fin r × Fin m) :
    (Opn.completeMultipartite m r).Adj v w ↔ v.1 ≠ w.1 :=
  Iff.rfl

theorem Opn.sanity_completeMultipartite_compl_adj (m r : ℕ) (v w : Fin r × Fin m) :
    (Opn.completeMultipartite m r)ᶜ.Adj v w ↔ v ≠ w ∧ v.1 = w.1 := by
  simp [SimpleGraph.compl_adj, Opn.completeMultipartite]

theorem Opn.sanity_completeMultipartite_card (m r : ℕ) :
    Fintype.card (Fin r × Fin m) = m * r := by
  simp [mul_comm]

theorem Opn.sanity_choiceNumber_le {V : Type*} (G : SimpleGraph V) (k : ℕ) :
    Opn.IsChoosable G k → Opn.choiceNumber G ≤ (k : ℕ∞) := by
  intro h
  exact iInf₂_le (f := fun (k : ℕ) (_ : k ∈ {k : ℕ | Opn.IsChoosable G k}) => (k : ℕ∞)) k h

theorem Opn.sanity_choiceNumber_top {V : Type*} (G : SimpleGraph V) :
    (∀ k : ℕ, ¬ Opn.IsChoosable G k) → Opn.choiceNumber G = ⊤ := by
  intro h
  simp [Opn.choiceNumber, h]

theorem Opn.sanity_isChoosable_mono {V : Type*} (G : SimpleGraph V) (k l : ℕ) :
    k ≤ l → Opn.IsChoosable G k → Opn.IsChoosable G l := by
  intro hkl h S hS
  have hsub : ∀ v, ∃ T : Finset ℕ, T ⊆ S v ∧ T.card = k := fun v =>
    Finset.exists_subset_card_eq (by rw [hS v]; exact hkl)
  choose T hT hTc using hsub
  obtain ⟨f, hf, hadj⟩ := h T hTc
  exact ⟨f, fun v => hT v (hf v), hadj⟩

/-! Stated only (elaborate; no proof attempted in the time box). -/

/-- `K_{2*2}`, the 4-cycle, is 2-choosable. -/
theorem Opn.sanity_K22_two_choosable :
    Opn.IsChoosable (Opn.completeMultipartite 2 2) 2 := by
  sorry

/-- A finite graph is `n`-choosable for `n` its number of vertices, so `Opn.choiceNumber` of a
finite graph is finite. -/
theorem Opn.sanity_isChoosable_card {V : Type*} [Fintype V] (G : SimpleGraph V) :
    Opn.IsChoosable G (Fintype.card V) := by
  sorry
