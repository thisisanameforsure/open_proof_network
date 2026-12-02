# Lane 6 witness log (F14-T39, 2026-12-02)

Note: most rows' drafted `defs/` carry unrelated registry library modules (AlgebraWeylAlgebra,
FieldTheoryMilnorKTheory, GroupTheoryRationalClasses, CombinatoricsSimpleGraphClique, ...) whose
theorems make the witness route refuse the statement (`must declare exactly one theorem, found 43`).
Where that happened the check was re-run with only `defs/Local.lean` and
`AnalysisSpecialFunctionsAdditiveCharacter.lean` ("pared" in the note); the expected type comes
from that run.

| id | verdict | checks | expected type | note |
|---|---|---|---|---|
| oeis-190969-conjecture-2 | ACCEPTED | 1 | `∃ (p : ℕ), Nat.Prime p ∧ p ≠ (2 : ℕ) ∧ p % (7 : ℕ) ∈ {(1 : ℕ), (2 : ℕ), (4 : ℕ)}` | p = 11 |
| oeis-110566-conjecture | ACCEPTED | 1 | `∃ (m : ℕ), Odd m` | m = 1 |
| erdos-1192 | ACCEPTED | 2 | `∃ (r : ℕ), r ≥ (2 : ℕ)` | pared; full defs: 43 theorems |
| oeis-105720-conjecture | ACCEPTED | 2 | `∃ (n : ℕ), (0 : ℕ) < n` | pared |
| oeis-167604-conjecture | ACCEPTED | 2 | `∃ (p : ℕ), Nat.Prime p` | pared |
| oeis-208425-conjecture-2 | ACCEPTED | 2 | `∃ (p : ℕ), Nat.Prime p ∧ p % (3 : ℕ) = (1 : ℕ)` | pared; full defs: 38 theorems |
| oeis-212496-conjecture-3 | ACCEPTED | 2 | `∃ (n : ℕ), (5892 : ℕ) < n` | pared |
| oeis-217317-conjecture | ACCEPTED | 2 | `∃ (n : ℕ), (4765516 : ℕ) < n` | pared |
| oeis-218656-conjecture-1 | ACCEPTED | 2 | `∃ (n : ℕ), (1 : ℕ) ≤ n` | pared |
| oeis-219055-conjecture-1 | ACCEPTED | 2 | `∃ (n : ℕ), Even n ∧ (8012 : ℕ) < n ∨ Odd n ∧ (15727 : ℕ) < n` | pared; n = 8014 |
| oeis-224-conjecture | ACCEPTED | 1 | `∃ (n : ℕ), (1 : ℕ) < n` | pared |
| oeis-229232-conjecture-2 | ACCEPTED | 1 | `∃ (n : ℕ), n > (1 : ℕ)` | no Local |
| oeis-231201-conjecture | ACCEPTED | 1 | `∃ (n : ℕ), (1 : ℕ) < n` | pared |
| oeis-2326-conjecture1 | ACCEPTED | 1 | `∃ (p : ℕ), Nat.Prime p ∧ p ≠ (2 : ℕ)` | pared; p = 3 |
| oeis-67836-conjecture | DRAFT-DEFECT | 2 | `∃ (p : ℕ), Nat.Prime p` | witness matches (p = 2); okay false because Local.lean dropped `lemma primeCandidates_nonempty`, which `def leastPrimeAbove` uses (`Unknown identifier`) |
| erdos-786 | WRITTEN-UNCHECKED | 3 | `∃ ε > (0 : ℝ), ε ≤ (1 : ℝ)` | matches true; okay false only because the pared statement lacks DataSetDensity (`HasDensity`), and that module carries theorems so the full statement is refused (85 theorems) |
| oeis-228425-conjecture-4 | ACCEPTED | 3 | `∃ (m : ℕ), (5 : ℕ) < m ∧ (m ≡ (0 : ℕ) [MOD (6 : ℕ)] ∨ m ≡ (4 : ℕ) [MOD (6 : ℕ)])` | m = 6; checked with NumberTheoryPolygonalNumber kept and its lemma paragraphs stripped (its 8 theorems trip the one-theorem rule) |
| oeis-233549-conjecture-2 | ACCEPTED | 1 | `∃ (n : ℕ), (2 : ℕ) < n ∧ n ≠ (26 : ℕ)` | n = 3 |
| oeis-234246-conjecture-4 | ACCEPTED | 1 | `∃ (n : ℕ), (60 : ℕ) < n` | |
| oeis-234694-conjecture-3 | ACCEPTED | 1 | `∃ (n : ℕ), (9 : ℕ) < n` | |
| oeis-236566-conjecture-2 | ACCEPTED | 1 | `∃ (n : ℕ), (30 : ℕ) < n` | |
| oeis-238568-conjecture-3 | ACCEPTED | 1 | `∃ (n : ℕ), (6 : ℕ) < n` | |
| oeis-237578-conjecture-3 | ACCEPTED | 2 | `∃ (n : ℕ), (1 : ℕ) ≤ n` | first call: connect timeout |
| oeis-238902-conjecture-1 | ACCEPTED | 1 | `∃ (n : ℕ), (0 : ℕ) < n` | pared |
| oeis-245212-conjecture | ACCEPTED | 1 | `∃ (n : ℕ), (0 : ℕ) < n` | pared |
| oeis-260194-conjecture | ACCEPTED | 1 | `∃ (d : ℕ), d > (0 : ℕ)` | pared |
| decreasing | DECLINED | 0 | (∃ p : ℕ → ℝ, ∀ k, i n k → p k) | the hypothesis is that i(n,k) converges for every k, a theorem (Eberhard–Ford–Green), not a value to exhibit |
| gap-conjecture | DECLINED | 0 | (∃ G group, finite generating S, HasSuperPolynomialGrowth G) | needs a group proved to have superpolynomial growth (e.g. the free group, counting reduced words): genuine construction |
| mahler-conjecture | DECLINED | 0 | (∃ x, IsZNumber x) | the existence of a Z-number is Mahler's open problem itself |
| sat-no-p-optimal-proof-system | DECLINED | 0 | (∃ L, IsCompleteFor NP L) | needs an NP-complete problem in the registry's complexity library (Cook–Levin scale) |
| comes-from-prime-quadruple-of-a | ACCEPTED | 1 | `∃ (n : ℕ), A n` | pared; n = 65 (φ 77 = 60 = φ 65 + 12, σ 77 = 96 = σ 65 + 12), both by `decide` |
| oeis-11545-conjecture1 | ACCEPTED | 3 | `∃ (n : ℕ), True` | pared; one connect timeout |
| oeis-153330-conjecture4 | ACCEPTED | 2 | `∃ (m : ℤ), m.natAbs ∉ {(1 : ℕ), (3 : ℕ), (6 : ℕ), (16 : ℕ)} ∧ ∃ (n : ℕ), (0 : ℕ) < n ∧ a n = some m` | pared; m = -5, n = 3 (Collatz steps 4 ↦ 2, 3 ↦ 7) |
| oeis-179537-conjecture2 | ACCEPTED | 2 | `∃ (p : ℕ), Fact (Nat.Prime p) ∧ p ≠ (7 : ℕ) ∧ legendreSym (7 : ℕ) (↑p : ℤ) = (-1 : ℤ)` | p = 3; the Fact binder prints as a conjunct |
| oeis-4290-conjecture | ACCEPTED | 2 | `∃ (k : ℕ) (n : ℕ), n < (10 : ℕ) ^ k - (1 : ℕ)` | pared; k = 1, n = 0 |
| oeis-262880-conjecture-1 | ACCEPTED | 4 | `∃ (p : ℕ × ℕ) (n : ℕ), p ∈ pairs1 ∧ (0 : ℕ) < n` | p = (1, 2), n = 1; accepted with lane 2's chk.py (full defs) |
| oeis-262403-conjecture-4 | ACCEPTED | 4 | `∃ (j k s t : ℕ), 1 < j ∧ j ≤ k ∧ j ≤ s ∧ s ≤ t ∧ (j, k) ≠ (s, t) ∧ Int.fract (∑ i ∈ Icc j k, (π(T i))⁻¹) = Int.fract (∑ r ∈ Icc s t, …)` | (2, 5, 4, 4): 5/4 vs 1/4; accepted with chk.py (full defs) |
| oeis-7406-conjecture | DRAFT-DEFECT | 1 | `∃ (n : ℕ), (3 : ℕ) < n` | witness n = 4 matches; statement uses `OeisA89026.a`, from the registry file it imports (`FormalConjectures.OEIS.«89026»`), never ported: `Unknown identifier OeisA89026.a` |
| oeis-79727-conjecture4 | DRAFT-DEFECT | 1 | `∃ (S : Finset ℕ) (hS : (p : ℕ) → p ∈ S → sorry), True` | `OeisA3625.A` from imported registry file `FormalConjectures.OEIS.«3625»` never ported; witness written as S = ∅ against the source's binders |
| erdos-423 | DECLINED | 0 | (∃ a : ℕ → ℕ, IsHofstadterSeq a) | needs the Hofstadter sequence A005243 built in Lean (strong recursion with Nat.find over earlier terms, plus positivity and a locality lemma for IsConsecutiveBlockSum); doable by a curator, past this lane's 10-minute budget |

Summary: 40 rows: ACCEPTED 31, WRITTEN-UNCHECKED 1 (erdos-786), DRAFT-DEFECT 3 (oeis-67836, oeis-7406, oeis-79727), DECLINED 5 (decreasing, gap-conjecture, mahler-conjecture, sat-no-p-optimal-proof-system, erdos-423).
Draft defects: (1) a definition-using lemma stripped from Local.lean (67836: `def leastPrimeAbove` calls the dropped `lemma primeCandidates_nonempty`); (2) names from another registry *problem* file the source imports never ported (7406 ← OEIS.«89026», 79727 ← OEIS.«3625»); (3) unrelated library modules (WeylAlgebra, MilnorKTheory, RationalClasses, SimpleGraphClique/Coloring, APBasic) ported into most OEIS/Erdős rows, whose lemmas trip the witness route's one-theorem rule (the F14-T38 cross-file scope bug).
