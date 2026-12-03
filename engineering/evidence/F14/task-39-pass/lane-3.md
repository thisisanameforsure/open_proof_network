# Witness lane 3 log

| id | verdict | checks | expected type | note |
|---|---|---|---|---|
| conjecture-disjoint-starting-values | ACCEPTED | 1 | `∃ (j : ℕ) (k : ℕ), j ∈ {(1 : ℕ), (393 : ℕ), (412 : ℕ), (668 : ℕ), (932 : ℕ)} ∧ k ∈ {(1 : ℕ), (393 : ℕ), (412 : ℕ), (668 : ℕ), (932 : ℕ)} ∧ j ≠ k` | |
| erdos-367 | ACCEPTED | 1 | `∃ (k : ℕ), (1 : ℕ) ≤ k` | |
| eventually-prime | ACCEPTED | 3 | `∃ (n : ℕ), (2 : ℕ) ≤ n` | |
| oeis-103151-conjecture | ACCEPTED | 1 | `∃ (n : ℕ), n ≥ (4 : ℕ)` | |
| oeis-109908-conjecture | ACCEPTED | 1 | `∃ (n : ℕ), n > (3 : ℕ)` | |
| oeis-114362-conjecture1 | ACCEPTED | 1 | `∃ (n : ℕ), (1 : ℕ) < n ∧ Odd n` | |
| oeis-130911-conjecture | ACCEPTED | 1 | `∃ (n : ℕ), (3 : ℕ) < n` | |
| oeis-179524-conjecture4 | ACCEPTED | 1 | `∃ (n : ℕ), (1 : ℕ) ≤ n` | |
| oeis-187759-conjecture | ACCEPTED | 1 | `∃ (n : ℕ), (200 : ℕ) < n ∧ n ∉ {(211 : ℕ), (226 : ℕ), (541 : ℕ), (701 : ℕ)}` | |
| oeis-196698-conjecture-1 | ACCEPTED | 1 | `∃ (n : ℕ), (1 : ℕ) ≤ n` | |
| oeis-212334-conjecture-2 | ACCEPTED | 1 | `∃ (p : ℕ) (r : ℕ), Nat.Prime p ∧ (5 : ℕ) ≤ p ∧ (2 : ℕ) ≤ r` | |
| oeis-215926-conjecture-1 | ACCEPTED | 1 | `∃ (n : ℕ), (2 : ℕ) ≤ n` | |
| oeis-219023-conjecture-2 | ACCEPTED | 1 | `∃ (n : ℕ), (3512 : ℕ) < n` | |
| oeis-219838-conjecture-2 | ACCEPTED | 1 | `∃ (n : ℕ), n > (1157 : ℕ)` | |
| oeis-228425-conjecture-1 | ACCEPTED | 1 | `∃ (n : ℕ), n > (1 : ℕ)` | |
| oeis-230241-conjecture | ACCEPTED | 1 | `∃ (n : ℕ), n > (5 : ℕ)` | |
| oeis-232194-conjecture-4 | ACCEPTED | 1 | `∃ n > (1 : ℕ), n ≠ (8 : ℕ)` | |
| oeis-233544-conjecture-2 | ACCEPTED | 1 | `∃ (n : ℕ), (1 : ℕ) < n` | |
| oeis-233864-conjecture-2 | ACCEPTED | 1 | `∃ (n : ℕ), (0 : ℕ) < n` | |
| oeis-234360-conjecture-4 | ACCEPTED | 1 | `∃ (n : ℕ), (3 : ℕ) < n` | |
| oeis-236097-conjecture | ACCEPTED | 1 | `∃ (n : ℕ), (31 : ℕ) < n` | |
| oeis-237348-conjecture-2 | ACCEPTED | 1 | `∃ (d : Fin (10 : ℕ)) (n : ℕ), ![(2 : ℕ), (11 : ℕ), (4 : ℕ), (15 : ℕ), (31 : ℕ), (4 : ℕ), (2 : ℕ), (77 : ℕ), (4 : ℕ), (7 : ℕ)] d < n` | |
| oeis-238281-conjecture-2 | ACCEPTED | 1 | `∃ (n : ℕ), (1 : ℕ) < n ∧ n ≠ (8 : ℕ)` | |
| oeis-238585-conjecture-3 | ACCEPTED | 1 | `∃ (n : ℕ), (2 : ℕ) < n ∧ n ≠ (9 : ℕ)` | |
| oeis-2426-conjecture | ACCEPTED | 1 | `∃ (n : ℕ), (3 : ℕ) < n` | |
| oeis-55487-conjecture | ACCEPTED | 1 | `∃ (n : ℕ), (1 : ℕ) ≤ n ∧ ¬isFactorialPrime n` | |
| oeis-69923-conjecture | ACCEPTED | 1 | `∃ (n : ℕ), (0 : ℕ) < n` | |
| bondy-conjecture | DECLINED | 1 | `∃ (k : ℕ) (V : Type) (inst : Fintype V) (inst_1 : DecidableEq V) (G : SimpleGraph V) (inst_2 : DecidableRel G.Adj) (a : V) (C : G.Walk a a) (u v : ↑(offWalk C)) (P : (induce (offWalk C) G).Walk u v), 1 ≤ k ∧ G.IsKConnected k ∧ (card V + k(k-1))/(k+1) ≤ minDegree ∧ C.IsCycle ∧ C.length = G.circumference ∧ P.IsPath` | Genuine construction: needs a k-connected graph with a longest cycle (proving `C.length = circumference`) and a vertex off it; at k = 1 the degree bound is Dirac's and forces a Hamiltonian cycle, so no vertex is off it, and K_{k,k} (the obvious k ≥ 2 case) is Hamiltonian too. The hypotheses may be unsatisfiable for small k; worth a human look. |
| infinite-is-wall-sun-sun-prime-of-disc-eq | DECLINED | 1 | `∃ (K : Type u_1) (inst : Field K) (inst_1 : NumberField K) (D : ℤ), IsQuadraticExtension ℚ K ∧ IsTotallyReal K ∧ discr K = D` | Needs an explicit real quadratic number field (e.g. ℚ(√2)) with NumberField, IsQuadraticExtension and IsTotallyReal proved; a real construction, not a value pick. |
| problem-4-2 | DECLINED | 1 | `∃ (n : ℕ) (Ω : Set ℝ) (ν : Measure ℝ), 3 ≤ n ∧ IsUnionOfNIntervals n Ω ∧ IsWeakTilingMeasure Ω ν` | ν = 0 fails (Ωᶜ has positive measure); a real tiling is needed, e.g. Ω = (0,1)∪(2,3)∪(4,5), ν = Σ dirac over {6k+1} ∪ {6k : k ≠ 0}, and proving the a.e. convolution identity is a genuine measure-theory proof. |
| erdos-1110 | DRAFT-DEFECT | 1 | `∃ (p : ℕ), ∃ q < p, 2 ≤ q ∧ p.Coprime q ∧ ¬(p = 3 ∧ q = 2)` | Witness `⟨5, 2, by decide⟩` matches (`matches: true`) but okay is false: `Unknown identifier Erdos246.Gamma` in Local.lean. The registry file imports `FormalConjectures.ErdosProblems.«246»`, which was not ported into defs/. |
| oeis-79727-conjecture1 | DRAFT-DEFECT | 1 | `∃ (p : ℕ) (hp : sorry), True` | `OeisA3625.A` undefined: the registry file imports `FormalConjectures.OEIS.«3625»`, not ported. Witness written against the source (`A p := p.Prime ∧ p % 7 ∈ {3,5,6}`): `⟨3, by unfold OeisA3625.A; norm_num⟩`, unchecked. |
| erdos-670 | ACCEPTED | 2 | `∃ (d : ℕ) (ε : ℝ), (1 : ℕ) ≤ d ∧ ε > (0 : ℝ)` |  |
| oeis-160324-conjecture4 | ACCEPTED | 2 | `∃ (m : ℕ) (n : ℕ), (2 : ℕ) < m` |  |
| oeis-38098-conjecture1 | ACCEPTED | 2 | `∃ (k : ℕ) (n : ℕ), (2 : ℕ) < k ∧ (2 : ℕ) ≤ n` |  |
| oeis-217785-conjecture-4 | ACCEPTED | 2 | `∃ (n : ℕ), (1 : ℕ) ≤ n` | first call curl timeout (HTTP 000) |
| oeis-255916-conjecture-2 | ACCEPTED | 2 | `∃ (j : ℕ) (k : ℕ), (3 : ℕ) ≤ j ∧ j ≤ k` | first check failed only because the brief's alphabetical def order pasted Local.lean before NumberTheoryPolygonalNumber |
| oeis-262403-conjecture-1 | ACCEPTED | 2 | `∃ (n : ℕ), (4 : ℕ) < n` | same order artifact on first check |
| oeis-262813-conjecture-1 | ACCEPTED | 2 | `∃ (n : ℕ), (0 : ℕ) < n` | same order artifact on first check |
| oeis-228624-conjecture-1 | WRITTEN-UNCHECKED | 2 | (not returned) | `∃ (n : ℕ), n > 21 := ⟨22, by decide⟩`. Service bug: under the statement's `open Matrix`, the service's own witness preview program fails with ``ambiguous identifier `Exists` (Matrix.Exists, Exists)``, so `expected` is never returned. |

**Summary:** 40 rows: ACCEPTED 34, WRITTEN-UNCHECKED 1 (oeis-228624, `open Matrix` service bug), DECLINED 3 (bondy-conjecture, infinite-is-wall-sun-sun-prime-of-disc-eq, problem-4-2), DRAFT-DEFECT 2 (erdos-1110, oeis-79727-conjecture1).
**Draft defects:** a cross-file registry import was not ported into defs/: erdos-1110 (`FormalConjectures.ErdosProblems.«246»`, so `Erdos246.Gamma` is unknown) and oeis-79727-conjecture1 (`FormalConjectures.OEIS.«3625»`, so `OeisA3625.A` is unknown and the hypothesis prints as `sorry`). Recipe defects in the brief's check, fixed in l3/chk.py: lemmas in defs/ tripped 'exactly one theorem' (rewrote to def), defs files leave `namespace`/`section` open (closed at file end), and alphabetical order put Local.lean before the defs it uses (Local now goes last).
