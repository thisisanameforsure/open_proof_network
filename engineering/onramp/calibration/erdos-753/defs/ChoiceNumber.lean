import Mathlib
import Defs.ListColouring

/-! The choice number `ch(G)`: the least `k` for which `G` is `k`-choosable. It takes values in
`ℕ∞`, in the manner of Mathlib's `SimpleGraph.chromaticNumber`: the infimum of an empty family
in `ℕ∞` is `⊤`, so a graph that is `k`-choosable for no `k` has choice number `⊤`, never a
made-up `0`. On a finite graph the family is not empty (a graph on `n` vertices is
`n`-choosable) and the value is the paper's minimum. -/

/-- `Opn.choiceNumber G`: the least `k` such that `G` is `k`-choosable, and `⊤` if there is
none. -/
noncomputable def Opn.choiceNumber {V : Type*} (G : SimpleGraph V) : ℕ∞ :=
  ⨅ k ∈ {k : ℕ | Opn.IsChoosable G k}, (k : ℕ∞)
