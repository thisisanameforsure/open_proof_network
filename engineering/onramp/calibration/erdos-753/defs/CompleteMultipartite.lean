import Mathlib

/-! The graph the paper writes `K_{m*r}`: the complete `r`-partite graph with `m` vertices in
each vertex class. The arguments come in the paper's order, the class size `m` first and the
number of classes `r` second. The vertex `(i, j) : Fin r × Fin m` is the paper's `v_i^j`, the
`j`-th vertex of the `i`-th class; two vertices are adjacent exactly when they lie in different
classes. -/

/-- `Opn.completeMultipartite m r` is `K_{m*r}`: `r` classes of `m` vertices each, with an
edge between two vertices exactly when their classes differ. -/
def Opn.completeMultipartite (m r : ℕ) : SimpleGraph (Fin r × Fin m) where
  Adj v w := v.1 ≠ w.1
  symm := ⟨fun _ _ h => Ne.symm h⟩
  loopless := ⟨fun _ h => h rfl⟩
