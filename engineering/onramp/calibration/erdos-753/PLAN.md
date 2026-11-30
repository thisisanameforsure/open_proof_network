# erdos-753: the skeleton plan

Target: Erdős problem 753, answered by N. Alon, *Choice numbers of graphs: a probabilistic
approach*, Combin. Probab. Comput. 1 (1992), 107–114. This plan gives one Lean statement for
every numbered result of the paper, says how they depend on each other, and lists every place
the Lean is more precise than the paper. Nothing here is proved. Every statement below
elaborated on 2026-11-30 through the live `POST /check` (Lean 4.33.1, the pinned Mathlib, the
three `defs/` modules inlined); `sorry` bodies only.

All statements are over the definitions in `defs/`:

- `Opn.IsListColourable G S`: a proper colouring of `G` taking each vertex's colour from its list `S v : Finset ℕ`.
- `Opn.IsChoosable G k`: `G` is `k`-choosable (every assignment of lists of exactly `k` colours is colourable).
- `Opn.choiceNumber G : ℕ∞`: the least such `k`, `⊤` if none.
- `Opn.completeMultipartite m r` `: SimpleGraph (Fin r × Fin m)`: the paper's `K_{m*r}`, class size `m` first, number of classes `r` second; `(i, j)` is the paper's `v_i^j`.

**How `ch` is written.** No statement mentions an infimum. "`ch(G) ≤ x`" is written
`∃ k, Opn.IsChoosable G k ∧ (k : ℝ) ≤ x`, and "`ch(G) > x`" is written
`∀ k, Opn.IsChoosable G k → x < (k : ℝ)`. These say exactly what the paper says and cannot be
met by a junk value. `Opn.choiceNumber` is in `defs/` for the record, valued in `ℕ∞` so that
"no `k` works" is `⊤` and not `0`; the bridge (candidate hole B1) is
`Opn.choiceNumber G ≤ k ↔ Opn.IsChoosable G k`, true for every graph.

## 1. The root

```lean
theorem Opn.erdos_753 :
    ∀ ε : ℝ, 0 < ε → ∃ N : ℕ, ∀ n : ℕ, N ≤ n → ∃ G : SimpleGraph (Fin n), ∃ k l : ℕ,
      Opn.IsChoosable G k ∧ Opn.IsChoosable Gᶜ l ∧
        (k : ℝ) + (l : ℝ) ≤ (n : ℝ) ^ ((1 : ℝ) / 2 + ε) := by
  sorry
```

Reading: for every `ε > 0`, every large enough `n` has a graph `G` on `n` vertices with
`ch(G) + ch(Gᶜ) ≤ n^(1/2+ε)`. This is the negative answer to the Erdős–Rubin–Taylor question.

Why this form. The plain negation `¬ ∃ c > 0, ∀ n, ∀ G on n vertices, ch(G) + ch(Gᶜ) > n^(1/2+c)`
is true for a trivial reason: at `n = 0` the empty graph has `ch = 0` and `0^(1/2+c) = 0`. A root
that one line about the empty graph proves would not be the theorem. The form above fails the
inequality at **every** large `n`, not at one `n`, so it implies the plain negation and also the
negation of "for all large `n`". It follows from Corollary 1.2 because
`b·√(n log n) ≤ n^(1/2+ε)` for large `n`. Corollary 1.2 itself (the sharper `b·√(n log n)`
bound) is the first hole of the root's skeleton, so the paper's quantitative result is on the
record as its own node.

Hazard checkers on the root: no findings. Witness: `∃ ε : ℝ, (0 : ℝ) < ε` (see `Witness.lean`).

## 2. The paper's numbered results

### Theorem 1.1 — `ch(K_{m*r})` is between `c₁ r log m` and `c₂ r log m`

```lean
theorem Opn.alon_theorem_1_1 :
    ∃ c₁ c₂ : ℝ, 0 < c₁ ∧ 0 < c₂ ∧ ∀ m r : ℕ, 2 ≤ m → 2 ≤ r →
      (∀ k : ℕ, Opn.IsChoosable (Opn.completeMultipartite m r) k →
        c₁ * (r : ℝ) * Real.log (m : ℝ) ≤ (k : ℝ)) ∧
      (∃ k : ℕ, Opn.IsChoosable (Opn.completeMultipartite m r) k ∧
        (k : ℝ) ≤ c₂ * (r : ℝ) * Real.log (m : ℝ)) := by
  sorry
```

Reading: there are positive constants `c₁, c₂` such that for all `m ≥ 2`, `r ≥ 2`, every `k` for
which `K_{m*r}` is `k`-choosable is at least `c₁ r log m`, and some such `k` is at most `c₂ r log m`.

### Corollary 1.2 — a graph with `ch(G) + ch(Gᶜ) ≤ b √n √(log n)`

```lean
theorem Opn.alon_corollary_1_2 :
    ∃ b : ℝ, 0 < b ∧ ∀ n : ℕ, 2 ≤ n → ∃ G : SimpleGraph (Fin n), ∃ k l : ℕ,
      Opn.IsChoosable G k ∧ Opn.IsChoosable Gᶜ l ∧
        (k : ℝ) + (l : ℝ) ≤ b * Real.sqrt (n : ℝ) * Real.sqrt (Real.log (n : ℝ)) := by
  sorry
```

Reading: there is `b > 0` such that every `n ≥ 2` has a graph on `n` vertices with
`ch(G) + ch(Gᶜ) ≤ b·n^(1/2)·(log n)^(1/2)`.

### Corollary 1.3 — the random graph `G(n, 1/2)`

```lean
theorem Opn.alon_corollary_1_3 :
    ∃ c : ℝ, 0 < c ∧
      Tendsto
        (fun n : ℕ =>
          (({G : SimpleGraph (Fin n) | ∃ k : ℕ, Opn.IsChoosable G k ∧
              (k : ℝ) ≤ c * (n : ℝ) * (Real.log (Real.log (n : ℝ)) / Real.log (n : ℝ))}.ncard : ℝ))
            / (Nat.card (SimpleGraph (Fin n)) : ℝ))
        atTop (𝓝 1) := by
  sorry
```

Reading: there is `c > 0` such that the proportion of graphs on the labelled vertex set
`{0, …, n−1}` with `ch(G) ≤ c·n·log log n / log n` tends to 1.

This is an honest statement of the paper's corollary and needs no probability theory:
`G(n, 1/2)` is the uniform distribution on the `2^(n choose 2)` graphs on `n` labelled vertices,
so its probabilities are proportions. `SimpleGraph (Fin n)` is a finite type, so `Set.ncard` and
`Nat.card` are true counts. What Mathlib lacks is for the **proof**, not the statement: the
paper cites (does not prove) that almost every graph has no independent set larger than
`2 log₂ n` and has chromatic number `O(n / log n)` (Bollobás; the greedy bound suffices). Neither
is in Mathlib; the first is a first-moment count, the second is a real piece of random graph
theory. Expect this node to stay open, or to be closed modulo a hole stating the cited fact.

### Proposition 2.1 — the upper bound

```lean
theorem Opn.alon_proposition_2_1 :
    ∃ c : ℝ, 0 < c ∧ ∀ m r : ℕ, 2 ≤ m → 1 ≤ r →
      ∃ k : ℕ, Opn.IsChoosable (Opn.completeMultipartite m r) k ∧
        (k : ℝ) ≤ c * (r : ℝ) * Real.log (m : ℝ) := by
  sorry
```

Reading: there is `c > 0` such that for all `m ≥ 2` and all positive `r`, `ch(K_{m*r}) ≤ c r log m`.
Note: no hypothesis `r ≤ m`, and `r = 1` is included, as in the paper.

### Proposition 3.1 — the lower bound

```lean
theorem Opn.alon_proposition_3_1 :
    ∃ d : ℝ, 0 < d ∧ ∀ m r : ℕ, 1 ≤ m → 2 ≤ r →
      ∀ k : ℕ, Opn.IsChoosable (Opn.completeMultipartite m r) k →
        d * (r : ℝ) * Real.log (m : ℝ) < (k : ℝ) := by
  sorry
```

Reading: there is `d > 0` such that for all `m ≥ 1` and `r ≥ 2`, `ch(K_{m*r}) > d r log m`.

### Lemma 3.2 — a family with no small hitting set

```lean
theorem Opn.alon_lemma_3_2 :
    ∃ c : ℝ, 0 < c ∧ ∀ m r : ℕ, 1 ≤ m → 2 ≤ r →
      ∃ F : Fin m → Finset (Fin ⌊c * (r : ℝ) * Real.log (m : ℝ)⌋₊),
        (∀ j : Fin m, ⌊c * (r : ℝ) * Real.log (m : ℝ)⌋₊ ≤ 20 * (F j).card) ∧
        (r ≤ m → ∀ j : Fin m, ⌊c * (r : ℝ) * Real.log (m : ℝ)⌋₊ ≤ 10 * (F j).card) ∧
        ¬ ∃ X : Finset (Fin ⌊c * (r : ℝ) * Real.log (m : ℝ)⌋₊),
          (X.card : ℝ) ≤ c * Real.log (m : ℝ) ∧ ∀ j : Fin m, (X ∩ F j).Nonempty := by
  sorry
```

Reading: there is `c > 0` such that for all `m ≥ 1`, `r ≥ 2`, on a ground set of
`⌊c r log m⌋` points there are `m` subsets, each holding at least a twentieth of the points (a
tenth when `r ≤ m`), such that no set of at most `c log m` points meets all of them.

## 3. Dependency structure

```
erdos_753 (root)
  ⇐ Corollary 1.2            [+ real analysis: b·√n·√(log n) ≤ n^(1/2+ε) for large n]
       ⇐ Proposition 2.1     [upper bound for K_{m*r}; r may exceed m here]
       ⇐ C1: complement of K_{m*r} is m-choosable
       ⇐ C2: an n-vertex induced subgraph of K_{m*r} (n ≤ r·m), choosability passes to it
  Proposition 2.1
       ⇐ A1 trivial bound, A2 monotone in r, A3 Case 1 (r ≤ m), A4 the halving step (r > m),
          A5 the recurrence estimate

beside the root (not used by it):
  Theorem 1.1  =  Proposition 2.1  ∧  Proposition 3.1     (restricted to m ≥ 2, r ≥ 2)
  Proposition 3.1  ⇐  Lemma 3.2  ⇐  L1 (case r ≤ m, probabilistic) + L2 (blow-up, r > m)
                   ⇐  P1 (the colour-class counting step)
  Corollary 1.3  ⇐  Proposition 2.1 + cited random-graph facts (not in the paper, not in Mathlib)
```

The root needs only the upper-bound half of the paper. Theorem 1.1, Proposition 3.1 and Lemma
3.2 are stated so the record matches the paper; they go on the graph as variants or cruxes
beside the root, since a proof of the root never uses them.

A proof may not add an import, so `Statement.lean` imports all three `defs/` modules.

## 4. Paper says / Lean says / why

| # | Paper says | Lean says | Why |
|---|---|---|---|
| 1 | colours are arbitrary objects | colours are natural numbers, lists are `Finset ℕ` | on a finite graph any finite family of finite lists can be renamed into ℕ; avoids a universe parameter |
| 2 | lists with `|S(v)| = k` | `(S v).card = k` exactly | the paper's definition; "at least `k`" is equivalent and is candidate hole B2 |
| 3 | `ch(G)` is the minimum `k` | statements use `∃ k, IsChoosable … ∧ k ≤ x` and `∀ k, IsChoosable … → x < k`; `Opn.choiceNumber : ℕ∞` only in `defs/` | `sInf` on ℕ is 0 on the empty set, which would make an upper bound free; the predicate form has no junk value |
| 4 | `K_{m*r}` for positive integers `m`, `r` | defined for all `m r : ℕ` on `Fin r × Fin m`; with `m = 0` or `r = 0` it is the empty graph | total definition; each statement carries the range it needs |
| 5 | the question: "for every `n`-vertex graph `G`" | root: for every `ε > 0`, for all `n ≥ N` there is a counterexample | the plain negation is trivially true at `n = 0`; the eventual form is strictly stronger and is what the paper gives |
| 6 | Cor 1.2: "for every `n`" | `2 ≤ n` | at `n = 1`, `log n = 0`, the bound is 0, and a one-vertex graph has `ch = 1`: the paper's sentence is false there (at `n = 0` it is true, trivially) |
| 7 | Cor 1.2: `b n^(1/2) (log n)^(1/2)` | `b * Real.sqrt n * Real.sqrt (Real.log n)` | literal; for `n ≥ 2` the logarithm is positive |
| 8 | Cor 1.2: `G` is `K_{m*r}` with `n = m r` | the statement only asks for some graph on `Fin n` | `√(n log n)` is not an integer and `m` need not divide `n`; the proof takes an `n`-vertex induced subgraph of `K_{m*r}` with `r·m ≥ n` (hole C2) |
| 9 | Thm 1.1: "`c₁ r log m ≤ ch ≤ c₂ r log m`", `m, r ≥ 2` | same ranges; natural logarithm `Real.log`; casts written out | literal |
| 10 | Prop 2.1: "positive integers `m ≥ 2` and `r`" | `2 ≤ m`, `1 ≤ r` | literal; no `r ≤ m` |
| 11 | Prop 2.1 proof: "`r` is a power of 2", `r/2`, `r/2^i` | hole A4 is stated for `r` and `2 * r`; A2 (monotone in `r`) rounds `r` up to a power of 2 | no division of naturals anywhere |
| 12 | Prop 2.1 proof: `s₀ = c r log m` colours, `s₁ ≥ s₀/2 − s₀^(2/3)/2` | list sizes are naturals `s`, `s'` with `(s' : ℝ) ≤ s/2 − s^(2/3)/2` | no implicit floors |
| 13 | Prop 2.1 proof: "with high probability", "`≪ 1`", "sufficiently large `c`" | A4 carries the explicit union-bound condition `2·r·m·exp(−s^(1/3)/2) < 1`; A3 carries `r·log(r·m) < k` | the probabilistic steps become deterministic statements with their numeric condition as a hypothesis |
| 14 | Prop 3.1: "for all integers `m` and `r ≥ 2`", strict `>` | `1 ≤ m`, `2 ≤ r`, strict `<` | at `m = 0` the graph is empty, `ch = 0`, and `Real.log 0 = 0`, so `0 > 0` fails; `m = 1` is true (`log 1 = 0 < ch`) |
| 15 | Lemma 3.2: `|S| = c r log m` | ground set `Fin ⌊c * r * Real.log m⌋₊` | the one floor the paper leaves out, made explicit |
| 16 | Lemma 3.2: sizes "at least `|S|/20`", "`|S|/10`" | `⌊…⌋₊ ≤ 20 * (F j).card`, `… ≤ 10 * (F j).card` | no division |
| 17 | Lemma 3.2: `|X| ≤ c log m` | `(X.card : ℝ) ≤ c * Real.log m` | no floor on the right; a real comparison |
| 18 | Lemma 3.2: "for all integers `m`" | `1 ≤ m` | at `m = 0` the family is empty and the empty `X` meets all of it, so the lemma is false |
| 19 | Lemma 3.2: "Moreover, in case `m ≥ r` there exists such a family…" | one family, with the tenth bound under the hypothesis `r ≤ m` | a tenth implies a twentieth, so one family serves |
| 20 | Lemma 3.2 proof: parts of size `⌊r/m⌋` or `⌈r/m⌉` | hole L2 takes any `t ≤ s` and asks for a twentieth | with honest floors the part sizes are `⌊s/t⌋` or `⌈s/t⌉`; `⌊s/t⌋ ≥ s/(2t)` gives the twentieth |
| 21 | Cor 1.3: "the probability … tends to 1", `G_{n,1/2}` | the proportion of graphs on `Fin n`, `Tendsto … atTop (𝓝 1)` | `G(n,1/2)` is uniform on labelled graphs |
| 22 | Cor 1.3: `c n log log n / log n` | `c * n * (Real.log (Real.log n) / Real.log n)` | junk values at `n ≤ 2` do not affect a limit |

## 5. Hazard findings to acknowledge (from the live `hazards` mode)

| Statement | Checker | Location | One-line justification |
|---|---|---|---|
| root | — | — | no findings |
| Theorem 1.1 | off-by-one-range | `2 ≤ m`, `2 ≤ r` | the paper's ranges, inclusive |
| Corollary 1.2 | off-by-one-range | `2 ≤ n` | least `n` with `log n > 0`; see row 6 |
| Corollary 1.2 | junk-value | `√(Real.log ↑n)` | `n ≥ 2`, so the logarithm is positive |
| Corollary 1.3 | div-zero (two), junk-value | the two quotients; `Real.log (Real.log ↑n)` | a limit at infinity; the count of graphs is `2^(n choose 2) ≠ 0` |
| Proposition 2.1 | off-by-one-range | `1 ≤ r`, `2 ≤ m` | the paper's ranges |
| Proposition 3.1 | off-by-one-range | `1 ≤ m`, `2 ≤ r` | rows 14 |
| Lemma 3.2 | off-by-one-range | `1 ≤ m`, `2 ≤ r` | row 18 |

The candidate holes below were elaborated but not run through `hazards` mode; expect
off-by-one findings on their literal bounds, and none of them has an unused binder by design
(hypotheses are arrows after the colon).

## 6. Candidate sub-holes, with draft statements

Drafts: each elaborates; each was checked by hand against the paper's argument but none is
proved. A prover may reshape them; a skeleton's holes must be `have`s inside the parent proof.

### Basics (B)

B1. The choice number and the predicate agree.
```lean
theorem Opn.choiceNumber_le_iff {V : Type*} (G : SimpleGraph V) (k : ℕ) :
    Opn.choiceNumber G ≤ (k : ℕ∞) ↔ Opn.IsChoosable G k := by
  sorry
```

B2. Choosability is monotone in `k` (proved in `sanity.lean`).
```lean
theorem Opn.isChoosable_mono {V : Type*} (G : SimpleGraph V) (k l : ℕ) :
    k ≤ l → Opn.IsChoosable G k → Opn.IsChoosable G l := by
  sorry
```

B3. Choosability passes to subgraphs along an injective homomorphism (two forms).
```lean
theorem Opn.isChoosable_of_embedding {V W : Type*} (G : SimpleGraph V) (H : SimpleGraph W)
    (k : ℕ) : Nonempty (G ↪g H) → Opn.IsChoosable H k → Opn.IsChoosable G k := by
  sorry
```

```lean
theorem Opn.isChoosable_of_injective_hom {V W : Type*} (G : SimpleGraph V) (H : SimpleGraph W)
    (k : ℕ) (f : G →g H) : Function.Injective f → Opn.IsChoosable H k → Opn.IsChoosable G k := by
  sorry
```

B4. A graph on `n` vertices is `n`-choosable.
```lean
theorem Opn.isChoosable_card {V : Type*} [Fintype V] (G : SimpleGraph V) :
    Opn.IsChoosable G (Fintype.card V) := by
  sorry
```


### Proposition 2.1 (A)

A1. The trivial bound `ch(K_{m*r}) ≤ r m` (the paper's first sentence; settles `m ≤ c`).
```lean
theorem Opn.completeMultipartite_trivial_bound (m r : ℕ) :
    Opn.IsChoosable (Opn.completeMultipartite m r) (r * m) := by
  sorry
```

A2. `ch(K_{m*r})` is non-decreasing in `r` (lets `r` be rounded up to a power of 2).
```lean
theorem Opn.completeMultipartite_isChoosable_mono_classes (m r r' k : ℕ) :
    r ≤ r' → Opn.IsChoosable (Opn.completeMultipartite m r') k →
      Opn.IsChoosable (Opn.completeMultipartite m r) k := by
  sorry
```

A3. Case 1 (`r ≤ m`): a uniformly random map from colours to classes works. The union bound is
`r·m·(1 − 1/r)^k < 1`, which holds when `k > r·log(r·m)`. First the general form, then the
paper's form with a constant (any constant above 2 works when `r ≤ m`).
```lean
theorem Opn.prop_2_1_case_1 (m r k : ℕ) :
    1 ≤ m → 1 ≤ r → (r : ℝ) * Real.log ((r : ℝ) * (m : ℝ)) < (k : ℝ) →
      Opn.IsChoosable (Opn.completeMultipartite m r) k := by
  sorry
```

```lean
theorem Opn.prop_2_1_case_1_paper (m r k : ℕ) :
    2 ≤ m → 1 ≤ r → r ≤ m → 3 * (r : ℝ) * Real.log (m : ℝ) ≤ (k : ℝ) →
      Opn.IsChoosable (Opn.completeMultipartite m r) k := by
  sorry
```

A4. Case 2 (`r > m`), one halving step: split the colours in two at random; by the binomial
tail bound each vertex keeps at least `s/2 − s^(2/3)/2` usable colours, with failure probability
at most `exp(−s^(1/3)/2)` per vertex, and `K_{m*2r}` has `2·r·m` vertices.
```lean
theorem Opn.prop_2_1_split (m r s s' : ℕ) :
    2 * (r : ℝ) * (m : ℝ) * Real.exp (-((s : ℝ) ^ ((1 : ℝ) / 3)) / 2) < 1 →
    (s' : ℝ) ≤ (s : ℝ) / 2 - (s : ℝ) ^ ((2 : ℝ) / 3) / 2 →
    Opn.IsChoosable (Opn.completeMultipartite m r) s' →
      Opn.IsChoosable (Opn.completeMultipartite m (2 * r)) s := by
  sorry
```

A5. The recurrence estimate (the paper's computation with `z = s^(1/3)`, `x = 1/(2^(1/3) − 1) < 4`).
```lean
theorem Opn.prop_2_1_recurrence (j : ℕ) (s : ℕ → ℝ) :
    (∀ i : ℕ, i ≤ j → 0 ≤ s i) →
    (∀ i : ℕ, i < j → s i / 2 - s i ^ ((2 : ℝ) / 3) / 2 ≤ s (i + 1)) →
      ((s 0 / (2 : ℝ) ^ j) ^ ((1 : ℝ) / 3) - 4) ^ 3 ≤ s j := by
  sorry
```

A6 (not drafted). The choice of `c` and the final arithmetic: with `j` least such that
`r/2^j ≤ m`, `s_j ≥ s₀/2^(j+1)`, then Case 1. State it once A3–A5 have their final shapes.

### Corollary 1.2 (C)

C1. The complement of `K_{m*r}` (a disjoint union of `r` cliques of size `m`) is `m`-choosable;
and, for the record, not `k`-choosable for `k < m`, so its choice number is exactly `m`.
```lean
theorem Opn.completeMultipartite_compl_isChoosable (m r : ℕ) :
    Opn.IsChoosable (Opn.completeMultipartite m r)ᶜ m := by
  sorry
```

```lean
theorem Opn.completeMultipartite_compl_not_isChoosable (m r k : ℕ) :
    1 ≤ r → k < m → ¬ Opn.IsChoosable (Opn.completeMultipartite m r)ᶜ k := by
  sorry
```

C2. Passing to `n` vertices: both bounds survive in an `n`-vertex induced subgraph.
```lean
theorem Opn.corollary_1_2_embedding (m r n : ℕ) (k : ℕ) :
    n ≤ r * m → Opn.IsChoosable (Opn.completeMultipartite m r) k →
      ∃ G : SimpleGraph (Fin n), Opn.IsChoosable G k ∧ Opn.IsChoosable Gᶜ m := by
  sorry
```

C3 (not drafted). The choice `m = ⌈√(n log n)⌉`, `r = ⌈n/m⌉` and the estimate
`c·r·log m + m ≤ b·√n·√(log n)` for `n ≥ 2`.

### Proposition 3.1 and Lemma 3.2 (P, L)

P1. The counting step of Proposition 3.1: give `v_i^j` the list `F j`; the colour sets used on
the `r` classes are pairwise disjoint, so one has at most `s/r` colours and would meet every `F j`.
```lean
theorem Opn.prop_3_1_from_family (m r s k : ℕ) (F : Fin m → Finset (Fin s)) :
    1 ≤ r →
    (∀ j : Fin m, k ≤ (F j).card) →
    (¬ ∃ X : Finset (Fin s), X.card * r ≤ s ∧ ∀ j : Fin m, (X ∩ F j).Nonempty) →
      ¬ Opn.IsChoosable (Opn.completeMultipartite m r) k := by
  sorry
```

L1. Lemma 3.2 when `r ≤ m` (the random family of tenth-size sets).
```lean
theorem Opn.lemma_3_2_case_r_le_m :
    ∃ c : ℝ, 0 < c ∧ ∀ m r : ℕ, 2 ≤ r → r ≤ m →
      ∃ F : Fin m → Finset (Fin ⌊c * (r : ℝ) * Real.log (m : ℝ)⌋₊),
        (∀ j : Fin m, ⌊c * (r : ℝ) * Real.log (m : ℝ)⌋₊ ≤ 10 * (F j).card) ∧
        ¬ ∃ X : Finset (Fin ⌊c * (r : ℝ) * Real.log (m : ℝ)⌋₊),
          (X.card : ℝ) ≤ c * Real.log (m : ℝ) ∧ ∀ j : Fin m, (X ∩ F j).Nonempty := by
  sorry
```

L2. Lemma 3.2 when `r > m`: blow up each point of the `r = m` ground set.
```lean
theorem Opn.lemma_3_2_blow_up (m t s : ℕ) (b : ℝ) (G : Fin m → Finset (Fin t)) :
    1 ≤ t → t ≤ s →
    (∀ j : Fin m, t ≤ 10 * (G j).card) →
    (¬ ∃ Y : Finset (Fin t), (Y.card : ℝ) ≤ b ∧ ∀ j : Fin m, (Y ∩ G j).Nonempty) →
      ∃ F : Fin m → Finset (Fin s),
        (∀ j : Fin m, s ≤ 20 * (F j).card) ∧
        ¬ ∃ X : Finset (Fin s), (X.card : ℝ) ≤ b ∧ ∀ j : Fin m, (X ∩ F j).Nonempty := by
  sorry
```


### Remarks of the Introduction (not numbered in the paper)

`ch(K_{m*1}) = 1` and `ch(K_{1*r}) = r`. (The paper also quotes `ch(K_{2*r}) = r` from
Erdős–Rubin–Taylor without proof; not drafted.)
```lean
theorem Opn.completeMultipartite_one_class (m : ℕ) :
    1 ≤ m → Opn.IsChoosable (Opn.completeMultipartite m 1) 1 ∧
      ¬ Opn.IsChoosable (Opn.completeMultipartite m 1) 0 := by
  sorry
```

```lean
theorem Opn.completeMultipartite_singleton_classes (r : ℕ) :
    Opn.IsChoosable (Opn.completeMultipartite 1 r) r ∧
      ∀ k : ℕ, k < r → ¬ Opn.IsChoosable (Opn.completeMultipartite 1 r) k := by
  sorry
```


## 7. Not sure it is faithful — read before intake

- **Lemma 3.2 with the exact floor and the constants 20 and 10.** The paper drops floors. I
  checked by hand that the argument survives (small cases have `c log m < 1`, so only the empty
  `X` is in play; the blow-up works with parts of size `⌊s/t⌋` or `⌈s/t⌉`), but no one has run
  the numbers for the random-family step with `⌈s/10⌉`-sets. If a prover finds the constants do
  not survive, the fix is to loosen 20 and 10, which Proposition 3.1 tolerates.
- **Root versus Corollary 1.2.** The root is the eventual negation with `n^(1/2+ε)`; the sharp
  `b·√(n log n)` bound is Corollary 1.2, a node under it. The alternative is to make Corollary
  1.2 itself the root.
- **Theorem 1.1's place.** It is the paper's main theorem but the root does not use its lower
  half; on the graph it stands beside the root.
- **Colours in ℕ** makes `IsChoosable` on an infinite vertex set differ from the general notion
  (uncountably many colours cannot be renamed). Every statement here is about finite graphs.
