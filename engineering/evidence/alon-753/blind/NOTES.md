# Blind formalization of Erdős 753 / Alon: judgment calls

Written from the informal text and Mathlib only. Nothing under `engineering/onramp/`, no Formal
Conjectures, no other Lean about problem 753 or choice numbers was read.

## Definitions

1. **Colours are natural numbers.** A list assignment is `S : V → Finset ℕ`. On a finite vertex
   set any colour universe can be relabelled into ℕ, so this loses nothing there. A universe-
   polymorphic colour type was avoided to keep `ch` a plain `ℕ`-valued function.
2. **Lists are finite sets (`Finset`), "at least k" is `k ≤ card`.** Reading the lists as sets
   of exactly `k` colours, or as possibly infinite sets with at least `k` elements, gives the
   same notion (shrink each list to `k` elements).
3. **Proper colouring is written out** as `f : V → ℕ` with `f u ≠ f v` on adjacent vertices,
   not as `G.Coloring`, so the list condition and properness sit in one line.
4. **`ch` is total by `sInf` on ℕ.** `ch G = sInf {k | Choosable G k}`. If no `k` worked the
   value would be the junk `0`; on a finite vertex set `k = |V|` always works, so this is never
   reached in the three theorems (all on `Fin n` or `Fin r × Fin m`). No `Fintype` hypothesis is
   put on the definition itself, so on an infinite graph `ch` may be junk.
5. **Small graphs.** The empty graph on 0 vertices has `ch = 0` (0-choosable vacuously). A graph
   with at least one vertex has `ch ≥ 1`.
6. **`ch` is ℕ-valued and cast to ℝ** in each inequality; the constants `c`, `b`, `c1`, `c2`
   are real.
7. **"Graphs on n vertices" are `SimpleGraph (Fin n)`**, not an arbitrary finite type of
   cardinality `n`. `ch` is invariant under isomorphism, so the two are equivalent.

## K_{m*r}

8. **Argument order `K m r`**: `m` = class size first, `r` = number of classes second, following
   the notation `K_{m*r}`. The vertex type is `Fin r × Fin m` (class index first, position in
   the class second), with `(i, j) ~ (i', j')` iff `i ≠ i'`, written as
   `SimpleGraph.comap Prod.fst ⊤`. Mathlib's `completeMultipartiteGraph` on a sigma type was
   not used; it is the same graph up to isomorphism.

## (Q) `blind_Q`

9. **Shape: the literal negation of the question**, `¬ ∃ c > 0, ∀ n ≥ 1, ∀ G, ch G + ch Gᶜ > n^(1/2+c)`.
   A stronger reading of "the answer is no" (for every `c > 0` the inequality fails for all
   large `n`, or for infinitely many `n`) was not chosen; it follows from (A) but is more than
   the question's negation says.
10. **`n ≥ 1` is required.** Without it the statement is trivially true for a bad reason: at
    `n = 0` both choice numbers are `0` and `0 ^ (1/2 + c) = 0` in Mathlib, so `0 > 0` fails and
    no `c` could work. With `n ≥ 1` the statement has real content: for small `c` the
    inequality holds at small `n`, so the failing `n` must be large.
11. **Strict `>` kept** as in the question. The exponent is `Real.rpow` with exponent
    `(1 : ℝ) / 2 + c` (real division, not ℕ division, which would make `1 / 2 = 0`).
12. `c` is not bounded above. Large `c` makes the inequality fail sooner, so no bound is needed.

## (A) `blind_A`

13. **`n ≥ 2` instead of "every n".** Read literally the corollary is false at `n = 1`:
    `log 1 = 0` makes the right side `0`, while `ch G + ch Gᶜ = 2`. (At `n = 0` it holds as
    `0 ≤ 0`.) "For every n" is taken as every `n ≥ 2`, the least `n` with `log n > 0`.
14. **`log` is the natural logarithm** (`Real.log`). The base changes only the constant `b`.
15. **`n^(1/2)·(log n)^(1/2)` is `Real.sqrt n * Real.sqrt (Real.log n)`**, two square roots as
    printed, not `sqrt (n * log n)`. They are equal for `n ≥ 1`.
16. `≤`, not `<`, as printed.

## (T) `blind_T`

17. **One pair of constants for both bounds**, quantified as `∃ c1 c2, 0 < c1 ∧ 0 < c2 ∧ ∀ m r, …`,
    with `m` quantified before `r` and both `≥ 2` as hypotheses on naturals.
18. **`log m` is `Real.log (m : ℝ)`**, natural log; at `m ≥ 2` it is positive, so no `log 1`
    issue arises here. The product is written `c * r * log m` with `r` cast to ℝ.
19. Both bounds are stated as one conjunction inside the quantifiers, not as two theorems.

## Checking

20. The file was checked with theorem bodies `sorry` (it elaborates; the service reports
    `okay: false` only because of `sorry-present`), and again with each theorem rewritten as
    `def blind_X : Prop := …` and no `sorry` (service `okay: true`, no lint). The file on disk
    is the `theorem … := by sorry` form, as asked.
