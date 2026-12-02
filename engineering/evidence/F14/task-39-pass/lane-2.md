# Witness lane 2 log (F14-T39, 2026-12-02)

Pre-flight note: the brief's recipe concatenation is refused (`Statement.lean must declare exactly one theorem, found N`)
whenever a `defs/` file declares a lemma, and an unclosed `namespace SimpleGraph` at the end of
`CombinatoricsSimpleGraphColoringVertex.lean` (legal at a module's end) leaks into every later def file. My checker
(`l2work/chk.py`) indents `theorem`/`lemma` in defs (text otherwise unchanged) and closes each def file's open scopes.

| id | verdict | checks | expected type | note |
|---|---|---|---|---|
| erdos-660 | ACCEPTED | 3 | `∃ (ε : ℝ), (0 : ℝ) < ε` | ε = 1 |
| conjecture-5b | ACCEPTED | 1 | `∃ n > (2 : ℕ), n ≠ (16 : ℕ)` | n = 3 |
| home-prime-conjecture | ACCEPTED | 1 | `∃ (n : ℕ), (2 : ℕ) ≤ n` | n = 2 |
| oeis-101779-conjecture | ACCEPTED | 1 | `∃ (n : ℕ), (1 : ℕ) ≤ n` | n = 1 |
| oeis-109671-conjecture | ACCEPTED | 1 | `∃ (m : ℕ), (0 : ℕ) < m` | m = 1 |
| oeis-114216-conjecture | ACCEPTED | 1 | `∃ (n : ℕ), n > (33900 : ℕ)` | n = 33901 |
| oeis-119591-conjecture | ACCEPTED | 1 | `∃ (n : ℕ), (2 : ℕ) ≤ n` | n = 2 |
| oeis-160324-conjecture3 | ACCEPTED | 1 | `∃ (k : ℕ), (0 : ℕ) < k` | k = 1 |
| oeis-179524-conjecture3 | ACCEPTED | 1 | `∃ (p : ℕ), Nat.Prime p ∧ (↑p ≡ 11 [ZMOD 20] ∨ … ∨ ↑p ≡ 19 [ZMOD 20])` | p = 11 |
| oeis-185150-conjecture | ACCEPTED | 1 | `∃ (n : ℕ), (0 : ℕ) < n` | n = 1 |
| oeis-196697-conjecture-1 | ACCEPTED | 1 | `∃ (n : ℕ), (1 : ℕ) ≤ n` | n = 1 |
| oeis-212334-conjecture-1 | ACCEPTED | 1 | `∃ (p : ℕ), Nat.Prime p ∧ (5 : ℕ) ≤ p` | p = 5 |
| banach-mazur-rotation-problem | DRAFT-DEFECT | 3 | `∃ (E : Type u_1) (inst : NormedAddCommGroup E) (inst_1 : NormedSpace ℝ E), CompleteSpace E ∧ SeparableSpace E ∧ IsPretransitive (E ≃ₗᵢ[ℝ] E) ↑(sphere 0 1)` | Statement does not elaborate as drafted: `failed to synthesize SMul (E ≃ₗᵢ[ℝ] E) ↑(sphere 0 1)`. The registry file's anonymous `instance … : MulAction (E ≃ₗᵢ[ℝ] E) (sphere (0 : E) 1)` was not ported (no Local.lean in defs). With that instance added to a patched copy, the witness (E = PUnit, empty sphere) is okay and matches. |
| erdos-111 | ACCEPTED | 2 | `∃ (V : Type) (G : SimpleGraph V), G.chromaticCardinal = ℵ_ 1` | complete graph on `(ℵ_ 1).out`: identity colouring gives ≤, every colouring of ⊤ is injective gives ≥. (First check also showed preflight-only errors from concatenating defs alphabetically; the checker now orders defs by their `import Defs.*` lines.) |
| erdos-995 | ACCEPTED | 3 | `∃ (n : ℕ → ℕ) (f : ℝ → ℝ), IsLacunary n ∧ MemLp f 2 (volume.restrict (Icc 0 1)) ∧ ∫ x in 0..1, f x = 0` | n k = 2^k with c = 3/2, f = 0 (one call lost to a connect timeout) |
| erdos-342 | DECLINED | 0 | `∃ (a : ℕ → ℕ), IsUlamSequence a` (not asked) | the hypothesis is that `a` is the Ulam sequence; exhibiting one means constructing the whole infinite sequence and proving each term is the least uniquely-representable number above the last — a genuine construction, not a choice of values |
| oeis-214497-conjecture | ACCEPTED | 1 | `∃ (n : ℕ), (0 : ℕ) < n` | n = 1 |
| oeis-217785-conjecture-3 | ACCEPTED | 1 | `∃ (n : ℕ), (1 : ℕ) ≤ n` | n = 1 |
| oeis-219023-conjecture-1 | ACCEPTED | 1 | `∃ (n : ℕ), (2732 : ℕ) < n` | n = 2733 |
| oeis-219838-conjecture-1 | ACCEPTED | 1 | `∃ (n : ℕ), n > (1 : ℕ)` | n = 2 |
| oeis-227923-conjecture-4 | ACCEPTED | 1 | `∃ (n : ℕ), n > (1 : ℕ)` | n = 2 |
| oeis-228623-conjecture | WRITTEN-UNCHECKED | 1 | (not returned) `∃ (n : ℕ), n > 120 ∧ Odd n` expected | n = 121 = 2·60+1. The hosted check cannot run: the statement's `open Matrix` makes the network's own witness-preview program (WitnessType.lean, line 908) fail with ``ambiguous identifier `Exists`: Matrix.Exists, Exists``. A defect in the service's composer (its double-backtick ``Exists`` resolves under the user's opens), not the draft or the witness. |
| oeis-229969-conjecture-4 | ACCEPTED | 1 | `∃ (n : ℕ), n > (4 : ℕ)` | n = 5 |
| oeis-232194-conjecture-3 | ACCEPTED | 1 | `∃ n > (0 : ℕ), n ∉ {1, 30, 54}` | n = 2 |
| oeis-233544-conjecture-1 | ACCEPTED | 1 | `∃ (n : ℕ), (1 : ℕ) < n` | n = 2 |
| oeis-233864-conjecture-1 | ACCEPTED | 1 | `∃ (n : ℕ), (3 : ℕ) < n` | n = 4 |
| oeis-234360-conjecture-3 | ACCEPTED | 1 | `∃ (n : ℕ), (1 : ℕ) < n` | n = 2 |
| oeis-234809-conjecture | ACCEPTED | 1 | `∃ (n : ℕ), (2 : ℕ) < n` | n = 3 |
| oeis-237348-conjecture-1 | ACCEPTED | 1 | `∃ (d : ℕ), (1 : ℕ) ≤ d` | d = 1 |
| oeis-238281-conjecture-1 | ACCEPTED | 1 | `∃ (n : ℕ), (1 : ℕ) < n` | n = 2 |
| oeis-238585-conjecture-2 | ACCEPTED | 1 | `∃ (n : ℕ), (0 : ℕ) < n` | n = 1 |
| oeis-242174-conjecture-2 | ACCEPTED | 1 | `∃ (r : ℕ), (2 : ℕ) < r` | r = 3 |
| oeis-262781-conjecture-3 | ACCEPTED | 1 | `∃ (n : ℕ), (4 : ℕ) < n` | n = 5 |
| oeis-34694-conjecture | ACCEPTED | 1 | `∃ (n : ℕ), (1 : ℕ) < n` | n = 2 |
| oeis-53000-conjecture | ACCEPTED | 1 | `∃ (n : ℕ), (0 : ℕ) < n` | n = 1 |
| oeis-69922-conjecture | ACCEPTED | 1 | `∃ (n : ℕ), (0 : ℕ) < n` | n = 1 |
| oeis-7918-conjecture2 | ACCEPTED | 1 | `∃ (n : ℕ), (1 : ℕ) < n` | n = 2 |
| oeis-253187-conjecture-2 | ACCEPTED | 2 | `∃ (k : ℕ) (m : ℕ) (n : ℕ), (k, m) ∈ cPairs` | (5, 7), n = 0; the unconstrained trailing binder `n` is in the ∃ prefix, not a trailing `∃ n, True` |
| oeis-261876-conjecture-3 | ACCEPTED | 2 | `∃ (t : ℕ × ℕ × ℕ) (n : ℕ), t ∈ triples` | (1, 8, 20), n = 0 |
| prime-add-one-of-a | ACCEPTED | 1 | `∃ (k : ℕ), A k ∧ k ≠ (8 : ℕ)` | k = 1: φ 2 = 1 · φ 2 |

**Summary:** 40 rows: ACCEPTED 37, WRITTEN-UNCHECKED 1 (oeis-228623-conjecture), DRAFT-DEFECT 1 (banach-mazur-rotation-problem; witness written and accepted against a patched copy), DECLINED 1 (erdos-342, Ulam sequence existence). About 48 service calls.
**Defects:** (1) draft: an anonymous `instance` in the registry file is not ported to `defs/` (banach-mazur: `instance : MulAction (E ≃ₗᵢ[ℝ] E) (sphere (0 : E) 1)`), so the statement fails `SMul` synthesis; (2) service: the witness-preview composer's ``Exists`` is ambiguous under a statement's `open Matrix` (`Matrix.Exists`), so oeis-228623 cannot be pre-flighted; (3) the brief's pre-flight recipe: defs that declare a `theorem`/`lemma` at column 0 trip "exactly one theorem" (indent them), an unclosed `namespace SimpleGraph` at the end of `defs/CombinatoricsSimpleGraphColoringVertex.lean` leaks into later files (close each file's open scopes), and alphabetical concatenation breaks dependency order (erdos-111: `Finset.HasPropertyB` used before `CombinatoricsSetFamilyPropertyB`; order by `import Defs.*`). Fixed recipe: `l2work/chk.py`.
