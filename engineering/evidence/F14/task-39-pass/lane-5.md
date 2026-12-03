# Witness lane 5 log

| id | verdict | checks | expected type | note |
|---|---|---|---|---|
| oeis-216265-conjecture | ACCEPTED | 2 | ∃ (n : ℕ), (13 : ℕ) < n | first check refused: 38 theorems in defs; checker now renames def-file theorems to def and sends Local only |
| first-hardy-littlewood-conjecture | ACCEPTED | 1 | ∃ (k : ℕ) (m : Fin k.succ → ℕ), True | no hypothesis |
| oeis-110475-conjecture | ACCEPTED | 1 | ∃ (m : ℕ), m > (0 : ℕ) | |
| erdos-70 | ACCEPTED | 2 | ∃ (β : Ordinal.{0}) (n : ℕ), β.card ≤ ℵ₀ ∧ (2 : ℕ) ≤ n | needs defs DataSetTriplewise + Local |
| oeis-256544-conjecture | ACCEPTED | 2 | ∃ (m : ℕ) (n : ℕ), (0 : ℕ) < m | needs NumberTheoryPolygonalNumber |
| oeis-228425-conjecture-3 | ACCEPTED | 2 | ∃ (k : ℕ) (m : ℕ), (k = 3 ∨ k = 4 ∨ k = 6) ∧ k < m ∧ ¬m ≡ k [MOD 2] | needs NumberTheoryPolygonalNumber |
| oeis-262824-conjecture-1 | ACCEPTED | 2 | ∃ (m : ℕ) (n : ℕ), m ∈ {3, 4, 5, 6} | binders first, then hypotheses |
| oeis-115257-conjecture | ACCEPTED | 1 | ∃ (n : ℕ), (1 : ℕ) ≤ n | |
| oeis-190969-conjecture-1 | ACCEPTED | 1 | ∃ (p : ℕ), Nat.Prime p ∧ p ≠ 2 | p = 3 |
| oeis-208425-conjecture-1 | ACCEPTED | 1 | ∃ (p : ℕ) (n : ℕ), Nat.Prime p ∧ 3 < p ∧ 0 < n | p = 5, n = 1 |
| oeis-212496-conjecture-2 | ACCEPTED | 1 | ∃ (n : ℕ), 324 < n | |
| oeis-218585-conjecture-2 | ACCEPTED | 1 | ∃ (n : ℕ), 12 < n | |
| oeis-219023-conjecture-4 | ACCEPTED | 1 | ∃ (n : ℕ), 4517 < n | |
| oeis-223086-conjecture | ACCEPTED | 1 | ∃ (i : ℕ) (j : ℕ), 0 < i ∧ 0 < j ∧ a i = a j | i = j = 1 |
| oeis-229232-conjecture-1 | ACCEPTED | 1 | ∃ n > 5, n ≠ 13 | |
| oeis-230507-conjecture-2 | ACCEPTED | 1 | ∃ (n : ℕ), n > 8 | |
| oeis-232194-conjecture-6 | ACCEPTED | 1 | ∃ (n : ℕ), n > 5 | |
| oeis-233549-conjecture-1 | ACCEPTED | 1 | ∃ (n : ℕ), 2 < n | |
| oeis-234246-conjecture-3 | ACCEPTED | 1 | ∃ (n : ℕ), 60 ≤ n | |
| oeis-234694-conjecture-2 | ACCEPTED | 1 | ∃ (n : ℕ), 51 < n | |
| oeis-236566-conjecture-1 | ACCEPTED | 1 | ∃ (n : ℕ), 2 < n | |
| oeis-237578-conjecture-1 | ACCEPTED | 1 | ∃ (n : ℕ), 2 < n | |
| oeis-238568-conjecture-1 | ACCEPTED | 1 | ∃ (n : ℕ), 1 < n | |
| oeis-238585-conjecture-5 | ACCEPTED | 1 | ∃ (n : ℕ), 9 < n ∧ n ≠ 18 | |
| oeis-245211-conjecture | ACCEPTED | 1 | ∃ (n : ℕ), 0 < n | |
| oeis-40-conjecture | ACCEPTED | 1 | ∃ (n : ℕ), 0 < n | |
| oeis-64313-conjecture | ACCEPTED | 1 | ∃ (n : ℕ), 3 ≤ n | |
| oeis-71524-conjecture2 | WRITTEN-UNCHECKED | 1 | (not shown) ∃ (m : ℕ), True | SERVICE DEFECT: the network's witness preview program writes bare `Exists`, ambiguous under the statement's `open Matrix` (Matrix.Exists vs Exists); no expected type returned |
| oeis-166944-conjecture | ACCEPTED | 1 | ∃ (R : ℕ), 5 < R ∧ IsDifferenceRecord R | R = 7, the record at n = 9 |
| conjecture189 | ACCEPTED | 3 | ∃ (α : Type u_1) (inst : Fintype α) (inst_1 : DecidableEq α) (inst_2 : Nontrivial α) (G : SimpleGraph α) (inst_3 : DecidableRel G.Adj), G.Connected ∧ (Finset.image G.distEven Finset.univ).max' ⋯ ≤ 1 + G.secondSmallestDegree | ⊤ on ULift (Fin 2); checked with only the three defs it uses (the full VertexDistance file does not elaborate in the probe once its theorems are renamed to defs: `@[grind =]` on a def) |
| oeis-105020-conjecture | ACCEPTED | 2 | ∃ (n i j : ℕ), 1 ≤ n ∧ a i = 2n+1 ∧ a j = 2n+3 ∧ j = i+n+1 | n=1, i=1, j=3; `decide` cannot reduce Nat.sqrt, norm_num with Nat.sqrt_eq does |
| oeis-179537-conjecture1 | ACCEPTED | 2 | ∃ (p : ℕ) (x : ℤ) (y : ℤ), Fact (Nat.Prime p) ∧ p ≠ 7 ∧ legendreSym 7 ↑p = 1 ∧ ↑p = x^2 + 7*y^2 | p=11, x=2, y=1; note the instance binder `[Fact p.Prime]` became a conjunct, not an anonymous existential |
| oeis-262403-conjecture-3 | ACCEPTED | 3 | ∃ (m n : ℕ), 0 < m ∧ 0 < n ∧ primeCountTriangular m = primeCountTriangular n | m = n = 1; probe must send NumberTheoryPolygonalNumber before Local (Local imports it) |
| oeis-79727-conjecture3 | DRAFT-DEFECT | 1 | ∃ (p : ℕ) (hp : sorry), True | `OeisA3625.A` is unknown: the source imports FormalConjectures.OEIS.«3625» and the driver ported no def for it. Witness written against the source (A p := p.Prime ∧ p % 7 ∈ {3,5,6}): p = 3 |
| erdos-1167 | DECLINED | 0 | (not asked) ∃ r lam γ κ, 2 ≤ r ∧ ℵ₀ ≤ lam ∧ 2 ≤ γ ∧ (∀ α, r < κ α) ∧ cardinalPartitionRel (2^lam) (r+1) γ (κ · + 1) | the last hypothesis is a genuine partition theorem: with κ α > r every target is ≥ r + 2, so even the smallest instance (r = 2, γ = 2) is a hypergraph Ramsey statement (2^ℵ₀ → (4,4)^3); no trivial choice satisfies it |
| erdos-41 | DECLINED | 0 | (not asked) ∃ A : Set ℕ, NtupleCondition A 3 ∧ A.Infinite | needs an infinite B_3 set (all 3-element multisums distinct), e.g. powers of 4 with a base-4 digit uniqueness argument over multisets; powers of 2 fail (1+1+4 = 2+2+2). A real construction, beyond the row budget |
| largest-even-lt-largest-odd-neg-fund-disc | DECLINED | 0 | (not asked) ∃ n k k', Even n ∧ IsGreatest {odd fund. disc. of class number n} k ∧ IsGreatest {even ...} k' | needs class numbers of imaginary quadratic fields computed in Lean and the finiteness of each class-number set (Heilbronn); not a value choice |
| oeis-153330-conjecture3 | ACCEPTED | 6 | ∃ (n : ℕ) (v : ℤ), 0 < n ∧ a n = some v ∧ v ≠ 1 ∧ v ≠ 3 ∧ v ≠ 6 | n = 3, v = -5 (collatzSteps 4 = 2, collatzSteps 3 = 7, each shown as the sInf by le_antisymm and interval_cases) |
| rudins-conjecture-unique | ACCEPTED | 1 | ∃ (N q a : ℕ), 6 ≤ N ∧ IsNontrivial q a ∧ Q N q a = Qmax N | N = 6, (q, a) taken from Nat.sSup_mem: the set is nonempty ((1,2)) and bounded by 6. This does not identify the maximiser |
| casas-alvero-conjecture | DRAFT-DEFECT | 3 | (against a corrected statement) ∃ (K : Type u_1) (inst : Field K) (P : K[X]), CharZero K ∧ P.Monic ∧ HasCasasAlveroProp P | the draft does not elaborate. (1) `universe u in` sits dangling before `section conjecture` in defs/Local.lean, so the section is not scoped. (2) The statement lost the section variables `(P : K[X]) (hP : Monic P)` (`include hP`): P is auto-bound over a fresh K, and the Monic hypothesis is gone. (3) It carries `{L} [Field L]`, which the source theorem does not include. The witness K = ULift ℚ, P = 1 was ACCEPTED against a hand-corrected statement (l5res/casas-alvero-conjecture.stmt.lean) |

Summary: ACCEPTED 34, WRITTEN-UNCHECKED 1, DECLINED 3, DRAFT-DEFECT 2 (40 rows).
Draft defects: oeis-79727-conjecture3: a cross-file name from an imported registry file (`OeisA3625.A`, from FormalConjectures.OEIS.«3625») is not ported, so the type shows `sorry`. casas-alvero-conjecture: a dangling `universe u in` before `section`; the statement dropped the explicit and `include`d section variables (P, hP : Monic P) and kept an unused `{L} [Field L]`. Service defect: oeis-71524-conjecture2: the witness preview's bare `Exists` is ambiguous under `open Matrix`. Probe-only issues (not draft defects): lemmas in defs trip the one-theorem check; theorem→def renaming breaks `@[grind =]`; alphabetical concatenation breaks Local → NumberTheoryPolygonalNumber.
