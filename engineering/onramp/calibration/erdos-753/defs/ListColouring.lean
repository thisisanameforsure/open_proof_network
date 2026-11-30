import Mathlib

/-! List colourings, after the Introduction of N. Alon, "Choice numbers of graphs: a
probabilistic approach" (Combin. Probab. Comput. 1 (1992), 107–114); written for the network,
not taken from any other formalization.

Colours are natural numbers. Nothing is lost on a finite graph: a family of finite colour sets
indexed by finitely many vertices has a finite union, which can be renamed into `ℕ` without
changing which colourings are proper. A list assignment is a function `S : V → Finset ℕ`. -/

/-- `Opn.IsListColourable G S`: there is a proper colouring of `G` that gives each vertex `v`
a colour from its own list `S v`. -/
def Opn.IsListColourable {V : Type*} (G : SimpleGraph V) (S : V → Finset ℕ) : Prop :=
  ∃ f : V → ℕ, (∀ v, f v ∈ S v) ∧ ∀ v w, G.Adj v w → f v ≠ f w

/-- `Opn.IsChoosable G k`: the graph `G` is `k`-choosable. Every assignment of a list of
exactly `k` colours to each vertex admits a proper colouring from the lists. -/
def Opn.IsChoosable {V : Type*} (G : SimpleGraph V) (k : ℕ) : Prop :=
  ∀ S : V → Finset ℕ, (∀ v, (S v).card = k) → Opn.IsListColourable G S
