# Witness lane 4 log (F14-T39)

Harness note: the brief's concatenation needed two changes to reach the statement at all:
(1) `theorem`/`lemma` in defs rewritten to `def` (the route counts every theorem; 37-65 per row here);
(2) scopes a defs module leaves open closed at its end (`CombinatoricsSimpleGraphColoringVertex.lean`
never closes `namespace SimpleGraph`, as in the registry; fine as a module, leaks when concatenated).

| id | verdict | checks | expected type | note |
|---|---|---|---|---|
| cardinal-mk-le-continuum-of-weakly-first-countable-of-c-177def75 | ACCEPTED | 2 | `∃ (X : Type) (x : TopologicalSpace X), T35Space X ∧ WeaklyFirstCountableTopology X ∧ HasCountableSouslinNumber X` | Unit; instances inferred (first countable, separable via the defs' instances). Defs over-ported: 8 modules incl. WeylAlgebra, MilnorK, Primitive |
| conjecture-infinite | ACCEPTED | 2 | `∃ (n : ℕ), n > (0 : ℕ)` | n = 1 |
| erdos-1160 | ACCEPTED | 2 | `∃ (n : ℕ) (m : ℕ), (0 : ℕ) < n ∧ n ≤ (2 : ℕ) ^ m` | n = 1, m = 0, since 0 < 1 ≤ 2 ^ 0 |
| erdos-382 | ACCEPTED | 2 | `∃ (ε : ℝ), ε > (0 : ℝ)` | ε = 1 |
| erdos-679 | ACCEPTED | 2 | `∃ (ε : ℝ), (0 : ℝ) < ε` | ε = 1 |
| every-prime-occurs | ACCEPTED | 2 | `∃ (p : ℕ), Nat.Prime p` | p = 2 is prime |
| is-a038552-eq-largest-neg-fund-disc | DECLINED | 1 | `∃ (n : ℕ) (k : ℕ), IsA038552 n k` | needs k maximal squarefree with Q(√-k) of class number n, i.e. Baker-Heegner-Stark (k = 163 for n = 1): a real theorem. Harness order bug (Local before FundamentalDiscriminant) gave okay false on the first read |
| oeis-104320-conjecture | ACCEPTED | 2 | `∃ (n : ℕ), (15 : ℕ) < n` | n = 16 |
| oeis-109909-conjecture | ACCEPTED | 2 | `∃ (n : ℕ), n > (3 : ℕ)` | n = 4 |
| oeis-1146-conjecture | ACCEPTED | 2 | `∃ (k : ℕ), k ^ (4 : ℕ) - (1 : ℕ) ∣ (2 : ℕ) ^ k - (1 : ℕ) ∧ k > (1 : ℕ)` | k = 16, since 16 ^ 4 - 1 = 2 ^ 16 - 1 divides itself |
| oeis-135508-conjecture | ACCEPTED | 2 | `∃ (p : ℕ), Nat.Prime p ∧ ¬Nat.Prime (p - (2 : ℕ))` | p = 2 is prime and p - 2 = 0 is not |
| oeis-160324-conjecture5 | ACCEPTED | 2 | `∃ (m : ℕ), (2 : ℕ) < m` | m = 3 |
| oeis-179524-conjecture5 | ACCEPTED | 2 | `∃ (p : ℕ), Fact (Nat.Prime p) ∧ p ≠ (2 : ℕ)` | p = 3, an odd prime |
| oeis-189286-conjecture-3 | ACCEPTED | 2 | `∃ (n : ℕ), (0 : ℕ) < n` | n = 1 |
| oeis-197630-conjecture | ACCEPTED | 2 | `∃ (n : ℕ), (1 : ℕ) < n ∧ Nat.Prime (a n)` | n = 3: the 2nd odd prime is 5, whose Lerch quotient (70 - 5) / 5 = 13 is prime |
| oeis-212496-conjecture-1 | ACCEPTED | 2 | `∃ (n : ℕ), (4 : ℕ) < n` | n = 5 |
| oeis-215926-conjecture-2 | ACCEPTED | 2 | `∃ (m : ℕ), (1 : ℕ) ≤ m` | m = 1 |
| oeis-218585-conjecture-1 | ACCEPTED | 2 | `∃ (n : ℕ), (1 : ℕ) < n ∧ n ≠ (8 : ℕ)` | n = 2 |
| oeis-219023-conjecture-3 | ACCEPTED | 2 | `∃ (n : ℕ), (1828 : ℕ) < n` | n = 1829 |
| oeis-219838-conjecture-3 | ACCEPTED | 2 | `∃ (p : ℕ), Nat.Prime p` | p = 2 is prime |
| oeis-228425-conjecture-2 | ACCEPTED | 2 | `∃ (k : ℕ), (3 : ℕ) ≤ k` | k = 3 |
| oeis-228624-conjecture-2 | WRITTEN-UNCHECKED | 2 | `∃ (n : ℕ), n > (176 : ℕ) (inferred)` | service bug: `open Matrix` makes the preview program's `Exists` ambiguous; with that one line dropped for the check: okay and matches |
| oeis-230507-conjecture-1 | ACCEPTED | 2 | `∃ (n : ℕ), n > (2 : ℕ)` | n = 3 |
| oeis-232194-conjecture-5 | ACCEPTED | 2 | `∃ n > (1 : ℕ), n ≠ (8 : ℕ)` | n = 2 |
| oeis-233544-conjecture-3 | ACCEPTED | 2 | `∃ (n : ℕ), (1 : ℕ) < n` | n = 2 |
| oeis-234246-conjecture-1 | ACCEPTED | 2 | `∃ (n : ℕ), (0 : ℕ) < n ∧ ¬n ∣ (6 : ℕ)` | n = 4, which is positive and does not divide 6 |
| oeis-234694-conjecture-1 | ACCEPTED | 2 | `∃ (n : ℕ), (9 : ℕ) < n` | n = 10 |
| oeis-236511-conjecture | ACCEPTED | 2 | `∃ (n : ℕ), (1075 : ℕ) < n` | n = 1076 |
| oeis-237413-conjecture | ACCEPTED | 2 | `∃ (n : ℕ), (1 : ℕ) < n` | n = 2 |
| oeis-238281-conjecture-3 | ACCEPTED | 2 | `∃ (n : ℕ), (4 : ℕ) < n` | n = 5 |
| oeis-238585-conjecture-4 | ACCEPTED | 2 | `∃ (n : ℕ), (3 : ℕ) < n` | n = 4 |
| oeis-242775-conjecture | ACCEPTED | 2 | `∃ (n : ℕ), (4 : ℕ) ≤ n` | n = 4 |
| oeis-255916-conjecture-3 | ACCEPTED | 2 | `∃ (j : ℕ) (k : ℕ), (3 : ℕ) ≤ j ∧ j ≤ k` | j = k = 3 |
| oeis-262403-conjecture-2 | ACCEPTED | 2 | `∃ (n : ℕ), (4 : ℕ) < n` | n = 5 |
| oeis-262813-conjecture-2 | ACCEPTED | 2 | `∃ (n : ℕ), (0 : ℕ) < n` | n = 1 |
| oeis-38107-conjecture | ACCEPTED | 2 | `∃ (j : ℕ) (k : ℕ) (j' : ℕ) (k' : ℕ), (1 : ℕ) < j ∧ j ≤ k ∧ (1 : ℕ) < j' ∧ j' ≤ k' ∧ Int.fract (∑ i ∈ Finset.Icc j k, (1 : ℝ) / (↑(a i) : ℝ)) = Int.fract (∑ i ∈ Finset.Icc j' k', (1 : ℝ) / (↑(a i) : ℝ))` | j = k = j' = k' = 2, the two sums being the same sum |
| oeis-60841-conjecture1 | ACCEPTED | 2 | `∃ (n : ℕ), (1 : ℕ) ≤ n` | n = 1 |
| oeis-71524-conjecture1 | WRITTEN-UNCHECKED | 2 | `∃ (n : ℕ), (28 : ℕ) < n (inferred)` | service bug: `open Matrix` (as above); with it dropped: okay and matches |
| oeis-79727-conjecture2 | DRAFT-DEFECT | 2 | `∃ (p : ℕ) (hp : sorry), True` | OeisA3625.A (FormalConjectures/OEIS/3625.lean, imported by the registry file) not ported to defs/; witness ⟨3, ...⟩ okay and matches with that def inlined for the check |
| reed-conjecture-delta-6-omega-2 | ACCEPTED | 3 | `∃ (V : Type) (G : SimpleGraph V), G.emaxDegree = (6 : ℕ∞) ∧ G.cliqueNum = (2 : ℕ)` | star K_{1,6} on Fin 7 via fromRel; first try used SimpleGraph.mk anonymous ctor (autoParam fields refused) |

**Summary:** ACCEPTED 36, DECLINED 1, WRITTEN-UNCHECKED 2, DRAFT-DEFECT 1 (of 40).
**Draft defects:** (1) oeis-79727-conjecture2: a cross-file registry import (`FormalConjectures.OEIS.«3625»`, `OeisA3625.A`) not ported, so the statement elaborates with `sorry`; (2) over-porting: rows carry unrelated library modules (WeylAlgebra, MilnorK, RationalClasses, SimpleGraph Clique/ColoringVertex on plain OEIS rows), which is where the 37-65 theorems per row come from; (3) `CombinatoricsSimpleGraphColoringVertex.lean` leaves `namespace SimpleGraph` open (as in the registry; harmless per module, breaks the concatenating pre-flight). Service defect: under `open Matrix` the witness preview program's `` `Exists `` is ambiguous (Matrix.Exists), on oeis-228624 and oeis-71524.
