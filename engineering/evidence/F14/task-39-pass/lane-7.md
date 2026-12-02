# Witness lane 7 (F14-T39, 2026-12-02)

Probe note: the hosted witness route takes one theorem, so the probe (`l7/chk.py`) renames `theorem`/`lemma`
in inlined defs to `def` (as lane 4 did) and closes any namespace/section a def file leaves open
(CombinatoricsSimpleGraphColoringVertex.lean ends inside `namespace SimpleGraph`, which breaks the probe's
`section … end` wrapper). Neither changes what the gate sees.

| id | verdict | checks | expected type | note |
|---|---|---|---|---|
| oeis-108569-conjecture | ACCEPTED | 3 | `∃ (n : ℕ), (0 : ℕ) < n` | n = 1 |
| oeis-110835-conjecture | ACCEPTED | 1 | `∃ (n : ℕ), n > (0 : ℕ)` | n = 1 |
| conjecture-3a | ACCEPTED | 1 | `∃ (n : ℕ), n > (6 : ℕ)` | n = 7 |
| general-supercongruence | ACCEPTED | 1 | `∃ (m : ℕ), True` | m = 0 |
| oeis-157237-conjecture | ACCEPTED | 1 | `∃ (n : ℕ), (0 : ℕ) < n` | n = 1 |
| oeis-17666-conjecture | DRAFT-DEFECT | 1 | (statement does not elaborate) | `OeisA5153.A` unknown: the statement uses another registry file's namespace (OEIS/5153.lean) and no def ports it; witness `⟨1, by decide⟩` written against `∃ (n : ℕ), 0 < n` |
| oeis-179537-conjecture3 | ACCEPTED | 1 | `∃ (n : ℕ), (1 : ℕ) ≤ n` | n = 1 |
| oeis-191004-conjecture-1 | ACCEPTED | 1 | `∃ (n : ℕ), (5 : ℕ) < n` | n = 6 |
| oeis-208425-conjecture-3 | ACCEPTED | 1 | `∃ (p : ℕ), Nat.Prime p ∧ p % (3 : ℕ) = (2 : ℕ)` | p = 2 |
| oeis-212496-conjecture-4 | ACCEPTED | 1 | `∃ (n : ℕ), (0 : ℕ) < n` | n = 1 |
| erdos-50 | DECLINED | 0 | `∃ (f : ℝ → ℝ), IsDistributionOfPhiRatio f` | the hypothesis is that {n : φ(n) < cn} has a natural density for every c ∈ [0,1]: Schoenberg's theorem, a real theorem, not a choice of values |
| erdos-173 | DECLINED | 0 | `∃ c T₁ T₂, ¬HasMonochromaticCopy c T₁ ∧ ¬HasMonochromaticCopy c T₂` | needs a 2-colouring of the plane and a non-degenerate triangle with no monochromatic congruent copy (Euclidean Ramsey construction); genuine geometry, not a trivial value |
| oeis-217703-conjecture-1 | ACCEPTED | 1 | `∃ (n : ℕ), (1 : ℕ) ≤ n` | n = 1 |
| oeis-218656-conjecture-2 | ACCEPTED | 1 | `∃ (n : ℕ), (1 : ℕ) ≤ n` | n = 1 |
| oeis-219055-conjecture-2 | ACCEPTED | 1 | `∃ (d₁ : ℤ) (d₂ : ℤ), (6 : ℤ) ∣ d₁ ∧ (6 : ℤ) ∣ d₂` | d₁ = d₂ = 0 |
| oeis-227923-conjecture-1 | ACCEPTED | 1 | `∃ (n : ℕ), n > (1 : ℕ)` | n = 2 |
| oeis-228425-conjecture-5 | ACCEPTED | 1 | `∃ (k : ℕ) (m : ℕ), (2 : ℕ) < k ∧ k ≤ (10 : ℕ) ∧ k < m ∧ m ≤ (100 : ℕ)` | k = 3, m = 4 |
| oeis-229232-conjecture-3 | ACCEPTED | 1 | `∃ n > (0 : ℕ), n ≠ (4 : ℕ)` | n = 1 |
| oeis-231577-conjecture | ACCEPTED | 1 | `∃ (n : ℕ), n > (1 : ℕ)` | n = 2 |
| oeis-233549-conjecture-3 | ACCEPTED | 1 | `∃ (n : ℕ), (3 : ℕ) < n ∧ n ≠ (9 : ℕ) ∧ n ≠ (16 : ℕ)` | n = 4 |
| oeis-234246-conjecture-5 | ACCEPTED | 1 | `∃ (n : ℕ), (7 : ℕ) < n ∧ n ≠ (10 : ℕ) ∧ n ≠ (20 : ℕ)` | n = 8 |
| oeis-234694-conjecture-4 | ACCEPTED | 1 | `∃ (n : ℕ), (21 : ℕ) < n` | n = 22 |
| oeis-236998-conjecture-1 | ACCEPTED | 1 | `∃ (n : ℕ), (8 : ℕ) < n` | n = 9 |
| oeis-237720-conjecture-1 | ACCEPTED | 1 | `∃ (n : ℕ), (5 : ℕ) < n` | n = 6 |
| oeis-238568-conjecture-4 | ACCEPTED | 1 | `∃ (n : ℕ), (2 : ℕ) < n` | n = 3 |
| oeis-238902-conjecture-2 | ACCEPTED | 1 | `∃ (n : ℕ), (0 : ℕ) < n` | n = 1 |
| oeis-247824-conjecture-1 | ACCEPTED | 1 | `∃ (n : ℕ), (0 : ℕ) < n` | n = 1 |
| oeis-261307-conjecture | ACCEPTED | 1 | `∃ (n : ℕ), (2 : ℕ) < n ∧ a n = (0 : ℕ)` | n = 23 (first n > 2 with a(n) = 0; a(2) = 0 is excluded), both by `decide` |
| oeis-262446-conjecture-1 | DRAFT-DEFECT | 1 | `∃ (n : ℕ), (3 : ℕ) < n` | witness matches (n = 4); okay false only because a def uses `Nat.triangular`, unknown: FormalConjecturesForMathlib/NumberTheory/PolygonalNumber.lean not ported |
| oeis-46969-conjecture1 | ACCEPTED | 1 | `∃ (p : ℕ), Nat.Prime p ∧ Nat.Prime ((2 : ℕ) * p - (1 : ℕ)) ∧ (3 : ℕ) < p` | p = 7 (13 prime) |
| oeis-69004-conjecture1 | ACCEPTED | 1 | `∃ (n : ℕ), (1 : ℕ) < n` | n = 2 |
| oeis-7468-conjecture | ACCEPTED | 1 | `∃ (n : ℕ), (0 : ℕ) < n` | n = 1 |
| oeis-83753-conjecture | ACCEPTED | 1 | `∃ (m : ℕ) (k : ℕ), (1 : ℕ) < m ∧ IsDecimalPalindrome m ∧ (5 : ℕ) ≤ k` | m = 2, k = 5 |
| second-hardy-littlewood-conjecture | ACCEPTED | 1 | `∃ (x : ℕ) (y : ℕ), (2 : ℕ) ≤ x ∧ (2 : ℕ) ≤ y` | x = y = 2 |
| erdos-80 | DRAFT-DEFECT | 1 | (statement does not parse) | `≫` (registry notation from FormalConjecturesForMathlib/Analysis/Asymptotics/Basic.lean) not ported: "expected token"; witness `⟨1 / 4, …⟩` written against `∃ (c : ℝ), 0 < c ∧ c < 1 / 2`, unchecked |
| mod-216-of-a | DRAFT-DEFECT | 1 | `∃ (n : ℕ), A n` | witness matches (n = 108 by `decide`, no error on it); okay false only because Local.lean's `{n | A n}.IsPrimitive` needs `Set.IsPrimitive` from FormalConjecturesForMathlib/NumberTheory/Primitive.lean, not ported (dot-notation use) |
| oeis-262880-conjecture-2 | DRAFT-DEFECT | 2 | `∃ (p : ℕ × ℕ) (n : ℕ), p ∈ pairs2` | witness matches (p = (3, 4), n = 0); okay false only because Local.lean's `a` uses `Nat.triangular` (PolygonalNumber module not ported) |
| oeis-1157-conjecture | ACCEPTED | 2 | `∃ (k : ℕ) (n₁ : ℕ) (n₂ : ℕ), (2 : ℕ) ≤ k ∧ (0 : ℕ) < n₁ ∧ (0 : ℕ) < n₂ ∧ n₁ ≠ n₂` | k = 2, n₁ = 1, n₂ = 2 |
| oeis-2326-conjecture2 | ACCEPTED | 2 | `∃ (k : ℕ) (p : ℕ), (2 : ℕ) ≤ k ∧ Nat.Prime p ∧ p ≠ (2 : ℕ)` | k = 2, p = 3 |
| eisenbud-green-harris | DRAFT-DEFECT | 2 | (as drafted: `hI` is `sorry`, and `n` is auto-bound) | the draft dropped the source's `attribute [local instance] MvPolynomial.gradedAlgebra` (so `GradedRing (homogeneousSubmodule (Fin n) k)` fails and hI becomes `sorry`) and its `variable {n : ℕ}` (n auto-bound). Against a copy with both lines restored (`l7/patched/`) the witness (n = c = 0, k = ULift ℚ, I = ⊥, empty f, `IsRegular.nil`) is okay and matches |

**Counts:** 40 rows: ACCEPTED 32, DRAFT-DEFECT 6 (witness written for all six; four match the service's expected type, eisenbud-green-harris matches once the statement is patched, erdos-80 is unchecked), DECLINED 2 (erdos-50, erdos-173), WRITTEN-UNCHECKED 0.
**Draft defects:** (1) cross-file registry namespace not ported: `OeisA5153.A` in oeis-17666-conjecture. (2) Library modules not ported when a name is reached by namespace-qualified, dot or notation use: `Nat.triangular` (NumberTheory/PolygonalNumber) in oeis-262446-conjecture-1 and oeis-262880-conjecture-2; `{n | A n}.IsPrimitive` (NumberTheory/Primitive) in mod-216-of-a; the `≫` notation (Analysis/Asymptotics/Basic) in erdos-80. (3) Source-file context dropped: `attribute [local instance] MvPolynomial.gradedAlgebra` and `variable {n : ℕ}` in eisenbud-green-harris. (Probe only, not the gate: CombinatoricsSimpleGraphColoringVertex.lean ends inside `namespace SimpleGraph`.)
