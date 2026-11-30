# Checker log — erdos-753 statements (started 2026-11-30 17:35 IST)

- 17:35 read defs/, Statement.lean, PLAN.md, sanity.lean, Blind.lean + NOTES.md, paper/choice.tex.
- 17:37 fetched registry `FormalConjectures/ErdosProblems/753.lean` and its helper
  `FormalConjecturesForMathlib/Combinatorics/SimpleGraph/Coloring/List.lean` into `lean/check/registry/` (untrusted, Apache-2.0, not to be copied into a repo).
  Registry: `IsKChoosable` = lists of exactly k in `Finset ℕ`, colouring as `G.Coloring ℕ`; `listChromaticNumber` = `sInf` on ℕ;
  `erdos_753` = `¬ ∃ c > 0, ∀ n > 0, ∀ G : SimpleGraph (Fin n), n^(1/2+c) < χ_L(G) + χ_L(Gᶜ)` (plain negation, n > 0); variant `alon` = `C * (n * log n)^(1/2)`, `2 ≤ n`.
- Tools: `lean/check/tools/chk.sh <name>` inlines defs and posts `lean/check/<name>.lean`; request/answer kept in `lean/check/out/`.
- 17:50 CHECK 1 PROVED (log_id 01M8PHRK2RMRD693V6F0DKY0YY, file `a_defs.lean` + `prelude.lean`): `Opn.IsChoosable G k ↔ Blind.Choosable G k` and `↔ Reg.IsKChoosable G k` for EVERY vertex type and every k (no finiteness needed); `Opn.completeMultipartite m r = Blind.K m r` (equal, not just isomorphic); `Blind.ch = Reg.listChromaticNumber`; PLAN B1 `choiceNumber G ≤ k ↔ IsChoosable G k`; B4 (finite graph is |V|-choosable, by Hall); on finite V `Opn.choiceNumber G = ↑(Blind.ch G)`; only difference: no k at all ⇒ blind/registry 0, network ⊤.
- 17:50 CHECK 2 PROVED (log_id 01M8PHRSXG2SD3HYCQYVXT486J, `b_impl.lean`): root ⇒ blind_Q; root ⇒ registry erdos_753; blind_Q ⇔ registry erdos_753; Cor 1.2 ⇔ blind_A; blind_A ⇔ registry alon; Thm 1.1 ⇔ blind_T.
- 17:41 CHECK 3 PROVED (log_id 01M8PHXAEGZW8YX0TQV8DPAKVZ, `c_probe.lean`): complete graph on n vertices needs l ≥ n; for EVERY G on Fin n, k-choosable G and l-choosable Gᶜ force n ≤ k·l, hence 2√n ≤ k + l; edgeless and complete witnesses fail the root's inequality for every ε ≤ 1/2, n ≥ 1 (stuck exactly at n + 1 ≤ n^(1/2+ε)); any admissible b in Cor 1.2 satisfies 2√2 ≤ b√2√(log 2). Root is not vacuous; only ε > 1/2 is free (edgeless graph, by hand).
- 17:41 CHECK 4 PROVED (log_id 01M8PHXAEG0K9RKYP9T00GC2XF, `d_small.lean`): C5 not 2-choosable; K_{3,3} = K_{3*2} not 2-choosable; K_{1*r} r-choosable and not k-choosable for k < r.
- 17:46 CHECK 4 PROVED (log_id 01M8PJ63PG01B9CRN3TCF42NQ8, `d_k22.lean`): K_{2*2} is 2-choosable. First try (16 instantiations + omega) hit the 20 s budget twice; structured proof passes.
- 17:53 CHECK 4 PROVED (log_id 01M8PJMPG09TM23Q3XV0EFCW1F, `d_k33.lean`): K_{3,3} is 3-choosable. Brute force (27 by_cases + grind/omega) failed/timed out; proof is: shared colour on one side, else pick a_i ∈ A_i \ B_i.
- 17:55 CHECK 5 boundary instances PROVED (log_id 01M8PJNCYRW4HGDE41TRV0KDCM, `e_boundary.lean`): Cor 1.2 body false at n = 1 (every b); Prop 3.1 body false at m = 0, true at m = 1; Prop 2.1 body false at m = 1; K_{m*1} 1-choosable; Thm 1.1 lower bound / Prop 3.1 false at r = 1 for every constant; Lemma 3.2 body true at m = 1, false at m = 0, and true for free whenever c·log m < 1 (F_j = univ).
- 17:56 prelude statement copies compared to Statement.lean / PLAN.md / Blind.lean / registry files by script: all identical up to whitespace.

## Check 5/6 by hand (paper line numbers are of paper/choice.tex)

No statement found false. Every hypothesis on m, r, n is the one that makes the body true; each neighbouring choice is false (proved above where marked L).

| Statement | Mutation | As written | Paper | Verdict |
|---|---|---|---|---|
| root | ∃N∀ε instead of ∀ε∃N | ∀ε ∃N ∀n≥N ∃G | l.123-126 (question), Cor 1.2 | right; stronger than the question's negation (L: ⇒ blind_Q, ⇒ registry) |
| root | missing complement / same k for both | `IsChoosable G k ∧ IsChoosable Gᶜ l` | l.126 | right |
| root | `<` for `≤`; exponent 1/2 as ℕ division | `≤`, `(1:ℝ)/2 + ε` | negation of `>` | right |
| root | exponent 1/2 − ε | 1/2 + ε | | right; with 1/2 − ε it would be FALSE (L: 2√n ≤ k+l) |
| Thm 1.1 | m, r swapped in `completeMultipartite` | class size m first | l.79-80 | right (L: = Blind.K, adjacency by first coordinate of Fin r × Fin m) |
| Thm 1.1 | log r instead of log m; r missing | `c * r * log m` | l.93 | right |
| Thm 1.1 | lower bound as ∃k instead of ∀k | ∀k (lower), ∃k (upper) | ch = min | right (L: ⇔ blind_T) |
| Thm 1.1 | r ≥ 1 or m ≥ 1 | 2 ≤ m, 2 ≤ r | l.91 | right; r = 1 FALSE (L), m = 1 upper bound FALSE (L) |
| Cor 1.2 | ∀n∃b instead of ∃b∀n | ∃b ∀n | l.99 | right |
| Cor 1.2 | all n | 2 ≤ n | l.99 "for every n" | right; n = 1 FALSE for every b (L); paper's sentence is loose |
| Cor 1.2 | √(n) · log n, or log outside sqrt | √n · √(log n) | l.102 | right (L: ⇔ blind_A ⇔ registry `(n log n)^(1/2)`) |
| Cor 1.3 | proportion with ≥ instead of ≤; limit 0; c inside log | `k ≤ c*n*(log log n / log n)`, → 1 | l.115-118 | right: uniform on SimpleGraph (Fin n) is G(n,1/2); ncard/Nat.card on a finite type are counts; ∃c before the limit as in the paper; c·loglog n/log n → 0 so no c makes it free (n-choosability does not help) |
| Cor 1.3 | notation | `Tendsto`, `atTop`, `𝓝` | | needs `open Filter Topology` in the node's Statement.lean (PLAN snippet does not show it) |
| Prop 2.1 | r ≤ m hypothesis added; m ≥ 1 | 2 ≤ m, 1 ≤ r, no r ≤ m | l.148-149 | right; m = 1 FALSE (L); r = 1 true with c ≥ 1/log 2 |
| Prop 3.1 | ≤ for <; m ≥ 2; r ≥ 1 | 1 ≤ m, 2 ≤ r, strict | l.327-328 | right; m = 0 FALSE (L), m = 1 true (L), r = 1 FALSE (L) |
| Lemma 3.2 | X ≤ c r log m; 10 and 20 swapped; r ≤ m vs m ≤ r | X ≤ c log m (real), 20 always, 10 when r ≤ m | l.340-348 | right; m = 0 FALSE (L), m = 1 true (L), c log m < 1 true for free (L); large regime checked by hand with ⌈s/10⌉-sets: P(X misses F_i) ≥ (1 − 10/(9r))^{⌈s/10⌉} ≥ (4/9)·m^{−0.17c}, count of X ≤ (m²+1)^{c log m}; blow-up gives ⌈t/10⌉·⌊s/t⌋ ≥ s/20 |
| candidate holes A1–A5, B1–B4, C1, C2, P1, L1, L2, remarks | read against the paper's proofs | | | no false one found by hand (A5: the step z³−z² ≥ (z−1)³ fails for z ∈ (1/2,1) but the conclusion survives because s ≥ 0; A4: Hoeffding exponent 2t²/s with t = s^(2/3)/2 is s^(1/3)/2, as stated) |

Notes for the proof lanes (not defects):
- Prop 3.1 from Lemma 3.2 + P1 needs one more fact in the regime ⌊c r log m⌋ < 20: there the lists F_j may be empty and P1 gives only "not 0-choosable". Take d ≤ c/40 and use k ≥ 1 (nonempty graph) when c·r·log m < 2.
- Reusable proved lemmas in `lean/check/prelude.lean`, `a_defs.lean`: mono (B2), B1 `choiceNumber_le_iff`, B4 `card_choosable` (Hall), `card_le_mul`.
- The registry file carries `formal_proof using lean4 at plby/lean-proofs … Erdos753.lean` (Lean 4.29.1): an outside proof of the registry's plain-negation form is claimed. Not read. Root ⇒ registry, not conversely.
- BOARD.md: nothing appended (no statement false or materially off).
