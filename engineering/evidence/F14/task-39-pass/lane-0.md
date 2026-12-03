# Witness lane 0 (F14-T39, 2026-12-02)

Check harness: `$S/wpass/l0/check.py <id>` (the brief's recipe, with two departures recorded under "harness notes").

| id | verdict | checks | expected type | note |
|---|---|---|---|---|
| oeis-108864-conjecture | ACCEPTED | 3 | `∃ (n : ℕ), n > (58 : ℕ)` | n = 59 |
| conjecture-3b | ACCEPTED | 1 | `∃ (n : ℕ), n > 2` | n = 3 |
| eq-one-of-odd-of-a | ACCEPTED | 1 | `∃ (n : ℕ), A n ∧ Odd n` | n = 1 (σ₁(1) = 1 divides 1·σ₀(1)) |
| erdos-579 | ACCEPTED | 1 | `∃ (δ : ℝ), 0 < δ` | δ = 1 |
| erdos-954 | ACCEPTED | 1 | `∃ (ε : ℝ), ε > 0` | ε = 1 |
| oeis-110854-conjecture | ACCEPTED | 1 | `∃ (d : ℕ), d = 1 ∨ Even d` | d = 1 |
| oeis-117531-conjecture | ACCEPTED | 1 | `∃ (n : ℕ), n > 13` | n = 14 |
| oeis-159829-conjecture2 | ACCEPTED | 1 | `∃ (k : ℕ), 3 ≤ k` | k = 3 |
| oeis-191004-conjecture-2 | ACCEPTED | 1 | `∃ (m : ℕ), 64 < m ∧ Odd m ∧ m ∉ {105, 247, 255, 1105}` | m = 65 |
| oeis-212496-conjecture-5 | ACCEPTED | 1 | `∃ (n : ℕ), 1 < n` | n = 2 |
| oeis-217785-conjecture-1 | ACCEPTED | 1 | `∃ (n : ℕ), 2 ≤ n` | n = 2 |
| oeis-179524-conjecture1 | ACCEPTED | 2 | `∃ (p : ℕ) (x : ℤ) (y : ℤ), Nat.Prime p ∧ (p ≡ 1 [ZMOD 20] ∨ p ≡ 9 [ZMOD 20]) ∧ p = x^2 + 5*y^2` | p = 29 = 3² + 5·2²; binders are grouped before the hypotheses |
| oeis-210186-conjecture-1 | ACCEPTED | 2 | `∃ (n : ℕ), (1 : ℕ) ≤ n` | n = 1; needs `DataNatPrimeNth` (`Nat.kthPrimorial`) |
| oeis-182126-conjecture1 | ACCEPTED | 2 | `∃ (x : ℕ) (v₀ : ℕ), 10 ^ 9 < x ∧ IsMostFrequent x v₀` | x = 10⁹+1, v₀ from `Finset.exists_max_image` over the image of `a`; values outside it count 0 |
| unique-primitive-108 | ACCEPTED | 1 | `∃ (n : ℕ), IsPrimitiveTerm n` | n = 108, by `decide` on σ and usigma for 108 and its 11 proper divisors. DRAFT DEFECT: defs lack `NumberTheoryPrimitive` (`Set.IsPrimitive`); checked with GRH row's copy of that file added |
| erdos-243 | ACCEPTED | 2 | `∃ (a : ℕ → ℕ), StrictMono a ∧ Tendsto (fun n => (a n : ℝ) / (a (n - 1) : ℝ) ^ 2) atTop (𝓝 1) ∧ Summable fun x => (1 : ℚ) / (a x : ℚ)` | Sylvester's sequence. Summable is in ℚ, so the sum must be rational: 2^(2^n) fails; Sylvester's reciprocals telescope to 1 (via the ℚ → ℝ inducing map) |
| oeis-218656-conjecture-3 | ACCEPTED | 1 | `∃ (n : ℕ), 1 ≤ n ∧ n ∉ {3, 4, 27, 36, 37, 52}` | n = 1 |
| oeis-219791-conjecture-1 | ACCEPTED | 1 | `∃ n > 0, n ≠ 1 ∧ n ≠ 6 ∧ n ≠ 16 ∧ n ≠ 24` | n = 2 |
| oeis-227923-conjecture-2 | ACCEPTED | 1 | `∃ n > 4, n ≠ 13` | n = 5 |
| oeis-229969-conjecture-1 | ACCEPTED | 1 | `∃ (n : ℕ), n > 5` | n = 6 |
| oeis-232174-conjecture | ACCEPTED | 1 | `∃ (n : ℕ), 1 < n` | n = 2 |
| oeis-232616-conjecture-2 | ACCEPTED | 1 | `∃ (x y n m : ℕ), 1 < x ∧ 1 < y ∧ 1 < n ∧ 1 < m` | all 2 |
| oeis-233566-conjecture-1 | ACCEPTED | 1 | `∃ (n : ℕ), 3 < n` | n = 4 |
| oeis-234246-conjecture-6 | ACCEPTED | 1 | `∃ (n : ℕ), 7 < n ∧ n ≠ 10 ∧ n ≠ 19` | n = 8 |
| oeis-234694-conjecture-5 | ACCEPTED | 1 | `∃ (n : ℕ), 483 < n` | n = 484 |
| oeis-236998-conjecture-2 | ACCEPTED | 1 | `∃ (n : ℕ), 20 < n` | n = 21 |
| oeis-237720-conjecture-3 | ACCEPTED | 1 | `∃ (n : ℕ), 2 < n` | n = 3 |
| oeis-238568-conjecture-5 | ACCEPTED | 1 | `∃ (n : ℕ), 1 < n` | n = 2 |
| oeis-239957-conjecture | ACCEPTED | 1 | `∃ (p : ℕ), Nat.Prime p` | p = 2 |
| oeis-248123-conjecture | ACCEPTED | 1 | `∃ (n : ℕ), 0 < n` | n = 1 |
| oeis-261627-conjecture-1 | ACCEPTED | 1 | `∃ (n : ℕ), 6 < n` | n = 7 |
| oeis-303656-conjecture | ACCEPTED | 1 | `∃ (n : ℕ), 1 < n` | n = 2 |
| oeis-78729-conjecture | ACCEPTED | 1 | `∃ (n : ℕ), 0 < n` | n = 1 |
| oeis-91591-conjecture | ACCEPTED | 1 | `∃ (n : ℕ), n > 122` | n = 123 |
| oeis-262446-conjecture-2 | ACCEPTED | 2 | `∃ (n : ℕ), 3 < n` | n = 4; first check failed only on the harness's alphabetical def order (`Nat.triangular`), green under lane 2's topo-ordered checker |
| oeis-5153-conjecture | ACCEPTED | 2 | `∃ (n : ℕ), 3 ≤ n ∧ Odd n` | n = 3; same def-order harness issue (`Nat.IsPractical`), green under lane 2's checker |
| oeis-228552-conjecture | DRAFT-DEFECT | 2 | `∃ (n : ℕ), n > 15` | witness n = 16 matches; statement does not elaborate: Local.lean keeps `import FormalConjectures.OEIS.«69191»` and uses `OeisA69191.a`, but no def for OEIS/69191 was ported (`Unknown identifier OeisA69191.a`) |
| oeis-69191-conjecture-1 | WRITTEN-UNCHECKED | 1 | `∃ (n : ℕ), 24 ≤ n` (from source) | n = 24; statement under `open Matrix`, service's preview fails on ambiguous `Exists` (Matrix.Exists), service bug |
| asymptotic | DECLINED | 0 | `∃ (p : ℕ → ℝ), ∀ k, Tendsto (fun n ↦ i n k) atTop (𝓝 (p k))` (from source) | needs the limit of i(n,k) (proportion of permutations fixing a k-set) to exist for every k: a real theorem, not a choice of values |
| generalized-riemann-hypothesis | DECLINED | 0 | `∃ q [NeZero q] χ s, χ.IsPrimitive ∧ χ.LFunction s = 0 ∧ s ∉ trivial zeros` (from source) | needs a nontrivial zero of a primitive Dirichlet L-function; existence is not in Mathlib |
| mod-24-of-is-a038552 | DECLINED | 0 | `∃ (n k : ℕ), IsA038552 n k` (from source) | needs a class-number computation plus maximality over all squarefree k (Heegner/Stark for n = 1) |

Harness notes: the brief's recipe fails on most rows with defs (pasted lemmas trip "exactly one theorem"; `SimpleGraph` namespace leaks between pasted modules; alphabetical order puts Local/defs before what they use). My `l0/check.py` dropped the unrelated defs and renamed lemmas to `def`; later rows used lane 2's `l2work/chk.py`. My first batch also looped over all of `out/` and so re-checked ~26 rows belonging to other lanes (no files written there; only budget spent).

**Summary:** ACCEPTED 36, DRAFT-DEFECT 1, WRITTEN-UNCHECKED 1, DECLINED 3 (41 rows).
**Draft defects:** unique-primitive-108's defs lack `NumberTheoryPrimitive` (`Set.IsPrimitive`, which `IsPrimitiveTerm` uses); oeis-228552's Local keeps a registry import of OEIS/69191 with no def ported (`OeisA69191.a` unknown). Also seen: unrelated defs (WeylAlgebra, MilnorK, SimpleGraph Clique/Coloring, RationalClasses, AdditiveCharacter) attached to nearly every OEIS row; they cannot be pasted together, because Clique leaves `namespace SimpleGraph` open.
