# Declarations of `ErdosProblems.Erdos753`

Source: `Erdos753.lean`, 597 lines, one module, one namespace (`Erdos753`, lines 31–594).
Built by reading the file; there is no `declarations.json` yet. 24 declarations, found by a
mechanical scan of declaration keywords and checked against a full read.

Conventions:

- **Lines** are the declaration itself, first keyword (or attribute) to last line of the proof.
  The docstring above it, where there is one, is given in brackets.
- **Uses** lists the other declarations of this file that the body or statement names. Mathlib
  names are left out, except where the proof rests on one named theorem.
- `ch` is the file's `listChromaticNumber`; `K(r, m)` is `completeEquipartite r m`, with `r` parts
  of `m` vertices each. Note the argument order: the paper writes $K_{m*r}$.
- The three `private` lemmas are written here with the names the source gives them. A built
  declaration index will carry Lean's mangled private names instead
  (`_private.ErdosProblems.Erdos753.0.Erdos753.fiber_count_for_subset` and so on).
- A built index may also list compiler-made declarations (for example the proof fields of
  `completeEquipartite`, or equation lemmas). None is listed here.

| # | Full name | Kind | Lines | What it says | Uses |
|---|---|---|---|---|---|
| 1 | `Erdos753.IsKChoosable` | def (Prop) | 78–80 [doc 67–77] | A graph `G` on any vertex type `V` is `k`-choosable if every assignment `L : V → Finset ℕ` with every `|L v| = k` exactly admits a proper colouring `f : G.Coloring ℕ` with `f v ∈ L v` for all `v`. | none |
| 2 | `Erdos753.listChromaticNumber` | noncomputable def | 84–85 [doc 82–83] | `ch(G) := sInf {k : ℕ | IsKChoosable G k}`, a natural number. It is 0 when no `k` works. | 1 |
| 3 | `Erdos753.IsKChoosable.mono` | lemma | 92–98 [doc 89–91] | If `G` is `j`-choosable and `j ≤ k` then `G` is `k`-choosable. | 1 |
| 4 | `Erdos753.listChromaticNumber_le` | lemma | 101–103 [doc 100] | If `G` is `k`-choosable then `ch(G) ≤ k`. | 1, 2 |
| 5 | `Erdos753.isKChoosable_card` | lemma | 106–118 [doc 105] | Every graph on a finite vertex type `V` is `|V|`-choosable. Proved with Mathlib's Hall theorem. | 1 |
| 6 | `Erdos753.choosable_set_nonempty` | lemma | 121–124 [comment 120] | For a graph on a finite vertex type, the set `{k | IsKChoosable G k}` is nonempty. | 1, 5 |
| 7 | `Erdos753.listChromaticNumber_le_card` | lemma | 127–129 [doc 126] | For a graph on a finite vertex type, `ch(G) ≤ |V|`. | 2, 4, 5 |
| 8 | `Erdos753.completeEquipartite` | def | 136–139 [doc 133–135] | `K(r, m)`: the graph on `Fin r × Fin m` in which `v` and `w` are adjacent exactly when their first coordinates differ. | none |
| 9 | `Erdos753.completeEquipartite_adj` | lemma (`@[simp]`) | 141–143 | `K(r, m).Adj v w ↔ v.1 ≠ w.1`. True by definition. | 8 |
| 10 | `Erdos753.compl_completeEquipartite_choosable` | theorem | 154–179 [doc 153] | For all `r m : ℕ`, the complement of `K(r, m)` is `m`-choosable. Proved with Mathlib's Hall theorem, one part at a time. | 1, 8, 9 |
| 11 | `Erdos753.listChromaticNumber_compl_le` | lemma | 182–184 [doc 181] | For all `r m : ℕ`, `ch(K(r, m)ᶜ) ≤ m`. | 2, 4, 10 |
| 12 | `Erdos753.IsKChoosable.equiv` | lemma | 189–196 [doc 188] | If `G` on `V` is `k`-choosable and `e : V ≃ W`, then `G.comap e.symm` (the copy of `G` on `W`) is `k`-choosable. | 1 |
| 13 | `Erdos753.compl_comap_equiv` | lemma | 199–202 [doc 198] | For `e : V ≃ W`: `(G.comap e.symm)ᶜ = Gᶜ.comap e.symm`. | none |
| 14 | `Erdos753.listChromaticNumber_comap_equiv_le` | lemma | 206–211 [doc 205] | For finite `V` and `e : V ≃ W`: `ch(G.comap e.symm) ≤ ch(G)`. | 1, 2, 6, 12 |
| 15 | `Erdos753.proper_coloring_from_partition` | lemma | 238–249 [doc 236–237] | Given lists `L` on the vertices of `K(r, m)` and `f : ℕ → Fin r` such that every vertex `(i, j)` has some `c ∈ L(i, j)` with `f c = i`, there is a proper colouring of `K(r, m)` from the lists. | 8, 9 |
| 16 | `Erdos753.fiber_count_for_subset` | private lemma | 260–292 [doc 257–259] | For a finite colour set `S`, a subset `T` of it and a part `i`: the number of maps `f : S → Fin r` with `f c ≠ i` for all `c ∈ T` is exactly `(r-1)^|T| · r^|S∖T|`, written as two products. (The docstring says "at most" and mentions a `k`; the statement is an equality with no `k`.) | none |
| 17 | `Erdos753.fiber_card_bound` | private lemma | 296–340 [doc 294–295] | For `1 ≤ r`, a list `L_ij ⊆ S` with `k ≤ |L_ij|`, and a part `i`: the number of maps `f : S → Fin r` that send no colour of `L_ij` to `i` is at most `r^|S| · (1 − 1/r)^k`, as real numbers. | 16 |
| 18 | `Erdos753.sum_fiber_bound` | private lemma | 343–367 [doc 342] | For `1 ≤ r`: if every `f : ℕ → Fin r` has a vertex `(i, j)` none of whose colours it sends to `i`, then for any finite `S` the number of maps `S → Fin r` is at most the sum, over all vertices, of the number of maps that are bad at that vertex. | none |
| 19 | `Erdos753.exists_partition_function` | lemma | 372–408 [doc 369–371] | For `1 ≤ r`: if `r · m · (1 − 1/r)^k < 1` and every list has at least `k` colours, then some `f : ℕ → Fin r` gives every vertex `(i, j)` a colour `c ∈ L(i, j)` with `f c = i`. | 17, 18 |
| 20 | `Erdos753.union_bound_condition` | lemma | 415–444 [doc 412–414] | For `2 ≤ r ≤ m`, `2 ≤ m` and a natural `k ≥ 3 · r · log m`: `r · m · (1 − 1/r)^k < 1`. | none |
| 21 | `Erdos753.alon_prop_2_1` | theorem | 448–494 [doc 446–447] | There is a real `C > 0` such that for all naturals `m, r` with `2 ≤ m`, `1 ≤ r` and `r ≤ m`: `ch(K(r, m)) ≤ C · r · log m`. The proof takes `C = 6`. | 1, 2, 4, 8, 9, 15, 19, 20 |
| 22 | `Erdos753.log_dominated_by_rpow` | lemma | 500–529 [doc 498–499] | For any real `C` and any `c > 0` there is `M` such that `C · log m + 1 ≤ m^c` for all naturals `m ≥ M`. (The docstring says `C > 0`; the statement does not assume it.) | none |
| 23 | `Erdos753.erdos_753` | theorem | 539–582 [doc 533–538] | For every real `c > 0` and every `N` there are `n ≥ N` and a graph `G` on `Fin n` with `ch(G) + ch(Gᶜ) ≤ n^(1/2 + c)`. The proof takes `n = m²` and `G` a copy of `K(m, m)`. | 1, 2, 4, 6, 8, 10, 12, 13, 21, 22 |
| 24 | `Erdos753.erdos_753_negation` | theorem | 586–592 [doc 584–585] | There is no `c > 0` and `N` such that `n^(1/2 + c) < ch(G) + ch(Gᶜ)` for all `n ≥ N` and all graphs `G` on `Fin n`. | 2, 23 |

## Not declarations

- Lines 23–29: seven Mathlib imports.
- Line 63: `open Real Finset`.
- Line 596: `#print axioms Erdos753.erdos_753_negation`. Line 597 is a comment recording the expected
  answer (`propext`, `choice`, `Quot.sound`). I did not run it.

## Declarations nothing else in the file uses

Read from the bodies, not from a build:

- `IsKChoosable.mono` (3)
- `listChromaticNumber_le_card` (7)
- `listChromaticNumber_compl_le` (11): `erdos_753` uses `compl_completeEquipartite_choosable` directly.
- `listChromaticNumber_comap_equiv_le` (14): `erdos_753` uses `IsKChoosable.equiv` directly.
- `erdos_753_negation` (24) is the final theorem.
