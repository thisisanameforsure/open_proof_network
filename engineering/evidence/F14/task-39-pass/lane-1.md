# Witness lane 1 log

| id | verdict | checks | expected type | note |
|---|---|---|---|---|
| conjecture-5a | ACCEPTED | 1 | `∃ (n : ℕ), n > (5 : ℕ)` | n = 6 |
| oeis-232616-conjecture-3 | ACCEPTED | 2 | `∃ (x y n m : ℕ), 1 < x ∧ 1 < y ∧ 1 < n ∧ 1 < m` | all 2 |
| erdos-261 | ACCEPTED | 3 | `∃ (n : ℕ), n > (0 : ℕ)` | probe with defs/Local.lean only: the full defs set is refused by /check ("exactly one theorem, found 43") |
| green-59 | ACCEPTED | 2 | `∃ (ε : ℝ), (0 : ℝ) < ε` | probe with Local.lean only (full defs: found 43 theorems) |
| erdos-597 | ACCEPTED | 2 | `∃ (W : Type) (G : SimpleGraph W), #W ≤ ℵ_ 1 ∧ G.CliqueFree 4 ∧ ¬∃ A B, …` | W = Empty, G = ⊥; probe with Local + SetTheoryCardinalSimpleGraph + EdgeColouring (full defs: found 59) |
| erdos-102 | WRITTEN-UNCHECKED | 2 | `∃ (c : ℝ) (M : ℕ), c > (0 : ℝ)` | matches=true, okay=false only from probe defs (theorems rewritten as defs to pass the one-theorem rule broke Geometry2d/GeometryMetric proofs); full defs: found 90 |
| erdos-955 | WRITTEN-UNCHECKED | 3 | (not returned) guess `∃ (A : Set ℕ), A.HasDensity 0` | ⟨∅, Set.HasDensity.empty⟩; /check refuses the full defs (63 theorems); a defified concatenation failed on DataSetDensity's own lemmas, and the service resolved the theorem as `Set.HasDensity.Opn.erdos_955` after `end Set.HasDensity` |
| balister-gyori-schelp-conjecture | DRAFT-DEFECT | 3 | as drafted `∃ (x : Sort u_1) (𝔽₂ : x) (s : ℕ) (v : Fin … → sorry), …`; with the abbrevs supplied `∃ (s : ℕ) (v : Fin (2 ^ (s - 1)) → 𝔽₂ s), 2 ≤ s ∧ (∀ i, v i ≠ 0) ∧ ∑ i, v i = 0` | `𝔽`/`𝔽₂` (FormalConjecturesForMathlib/Data/ZMod/Fp.lean) not ported into defs/. Witness written against the source (s = 2, v constant all-ones) and ACCEPTED (okay+matches) when the two abbrevs were prepended to the probe |
| oeis-100800-conjecture | ACCEPTED | 1 | `∃ (n : ℕ), n ≠ (0 : ℕ)` | n = 1 |
| oeis-108866-conjecture | ACCEPTED | 1 | `∃ (n : ℕ), n > (3 : ℕ)` | n = 4 |
| oeis-114137-conjecture2 | ACCEPTED | 1 | `∃ (k : ℕ), Odd k` | k = 1 |
| oeis-117545-conjecture | ACCEPTED | 1 | `∃ (n : ℕ), (0 : ℕ) < n` | n = 1 |
| oeis-160324-conjecture2 | ACCEPTED | 1 | `∃ (m : ℕ) (n : ℕ), m > (2 : ℕ)` | m = 3, n = 0 |
| oeis-179524-conjecture2 | ACCEPTED | 1 | `∃ (p : ℕ) (x y : ℤ), Nat.Prime p ∧ (p ≡ 3 ∨ p ≡ 7 [ZMOD 20]) ∧ 2p = x²+5y²` | p = 3, x = y = 1 |
| oeis-182126-conjecture3 | ACCEPTED | 1 | `∃ (n : ℕ), (0 : ℕ) < n` | n = 1 |
| oeis-191004-conjecture-3 | ACCEPTED | 1 | `∃ (m : ℕ), 8 < m ∧ Even m ∧ m ∉ {32, 152}` | m = 10, decide |
| oeis-210186-conjecture-2 | ACCEPTED | 3 | `∃ (n : ℕ), (1 : ℕ) < n` | probe needs DataNatPrimeNth (18 theorems: refused as is; accepted with its theorems rewritten as defs) |
| oeis-212496-conjecture-6 | ACCEPTED | 1 | `∃ (n : ℕ), (2008 : ℕ) < n` | n = 2009 |
| oeis-217785-conjecture-2 | ACCEPTED | 1 | `∃ (n : ℕ), (2 : ℕ) ≤ n` | n = 2 |
| oeis-218656-conjecture-4 | ACCEPTED | 1 | `∃ (n : ℕ), 1 ≤ n ∧ n ∉ {2, 4}` | n = 1 |
| oeis-219791-conjecture-2 | ACCEPTED | 1 | `∃ (k : ℕ), (0 : ℕ) < k` | k = 1 |
| oeis-227923-conjecture-3 | ACCEPTED | 1 | `∃ (n : ℕ), n > (1 : ℕ)` | n = 2 |
| oeis-228591-conjecture | WRITTEN-UNCHECKED | 1 | (not returned) guess `∃ (n : ℕ), n > 15` | n = 16. The service's witness preview program fails: `ambiguous identifier `Exists`, possible interpretations: [Matrix.Exists, Exists]` (WitnessType.lean line 104) because the statement has `open Matrix`. Network defect, not the draft's |
| oeis-229969-conjecture-2 | ACCEPTED | 1 | `∃ (n : ℕ), n > (6 : ℕ)` | n = 7 |
| oeis-232194-conjecture-1 | ACCEPTED | 1 | `∃ (n : ℕ), n > (2 : ℕ)` | n = 3 |
| oeis-233566-conjecture-2 | ACCEPTED | 1 | `∃ (n : ℕ), (2 : ℕ) < n` | n = 3 |
| oeis-234360-conjecture-1 | ACCEPTED | 1 | `∃ (n : ℕ), (1 : ℕ) < n` | n = 2 |
| oeis-234694-conjecture-6 | ACCEPTED | 1 | `∃ (n : ℕ), (3 : ℕ) < n` | n = 4 |
| oeis-236998-conjecture-3 | ACCEPTED | 1 | `∃ (n : ℕ), 1 < n ∧ n ≠ 4 ∧ n ≠ 7 ∧ n ≠ 60 ∧ n ≠ 199 ∧ n ≠ 267` | n = 2 |
| oeis-238224-conjecture | ACCEPTED | 1 | `∃ (n : ℕ), (1 : ℕ) < n` | n = 2 |
| oeis-238585-conjecture-1 | ACCEPTED | 1 | `∃ (n : ℕ), (0 : ℕ) < n` | n = 1 |
| oeis-242174-conjecture-1 | ACCEPTED | 1 | `∃ (n : ℕ), (0 : ℕ) < n` | n = 1 |
| oeis-250131-conjecture-1 | ACCEPTED | 1 | `∃ (n : ℕ), n ∈ sievedIndices` | n = 1: b 1 = 2 ≠ 1, no smaller index |
| oeis-261876-conjecture-1 | ACCEPTED | 1 | `∃ (n : ℕ), (0 : ℕ) < n` | n = 1 |
| oeis-262781-conjecture-1 | ACCEPTED | 1 | `∃ (n : ℕ), (6 : ℕ) < n` | n = 7 |
| oeis-308734-conjecture | ACCEPTED | 1 | `∃ (n : ℕ), (1 : ℕ) < n` | n = 2 |
| oeis-5258-conjecture | ACCEPTED | 1 | `∃ (n : ℕ), (1 : ℕ) ≤ n` | n = 1 |
| oeis-69191-conjecture-2 | WRITTEN-UNCHECKED | 1 | (not returned) guess `∃ (n : ℕ), 24 ≤ n` | n = 24. Same `open Matrix` / ambiguous `Exists` failure in the service's witness preview program as oeis-228591 |
| oeis-7918-conjecture1 | ACCEPTED | 1 | `∃ (n : ℕ), (0 : ℕ) < n` | n = 1 |
| oeis-93818-conjecture | ACCEPTED | 1 | `∃ (p : ℕ), Nat.Prime p ∧ p ≠ (2 : ℕ)` | p = 3 |

**Summary:** 40 rows, 40 witnesses written. ACCEPTED 35, WRITTEN-UNCHECKED 4 (erdos-102, erdos-955, oeis-228591, oeis-69191), DECLINED 0, DRAFT-DEFECT 1 (balister-gyori-schelp-conjecture; its witness was accepted once the missing notation was supplied).
**Defects:** (1) Draft: balister-gyori-schelp ports no `𝔽`/`𝔽₂` (abbrevs from FormalConjecturesForMathlib/Data/ZMod/Fp.lean), so `𝔽₂` is an auto-bound variable and the type is `sorry`. (2) Network/probe: with `open Matrix` in the statement, the witness preview program's `` `Exists `` is ambiguous (`Matrix.Exists`), so no statement that opens Matrix can be pre-flighted. Check whether the gate's WitnessType.lean has the same problem. (3) Probe limit: /check refuses defs/ that hold lemmas ("exactly one theorem, found N"), and every erdos row's Local.lean imports every defs module (MilnorK, WeylAlgebra, …) whether it needs it or not. Concatenating modules also breaks name resolution after `end Set.HasDensity` (the theorem was resolved as `Set.HasDensity.Opn.erdos_955`).
