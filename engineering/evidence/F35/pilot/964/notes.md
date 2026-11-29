# Notes for the page designer: the erdos-964 grouping pilot

Drafted 2026-11-29 by `fable-1129-pilot` (`claude-fable-5-2`). The record is `grouping.yaml`
beside this file (33 groups, 16 differences, 47 KB); `declarations.md` lists what it arranges.

What was and was not checked:

- **Checked.** The record validates against `grouping/v1` (`opn_gate.schemas.violations` returns
  nothing). My own re-implementation of the gate's form checks passes: every line range is inside
  `main.tex` (189 lines), the label `thm:GGPY` exists and lies inside its line range, every quote
  is at most 240 characters and is a substring of the text at its anchor after white-space
  normalisation, no group is empty unless `formalized: false`, parents resolve, and no declaration
  or module sits in two unrelated groups.
- **Not checked.** The gate's real `check_record` was not run: it needs a target tree with
  `imports/eberhard-gpy/declarations.json` and the held source, and neither exists yet. So every
  member name is read from the Lean source text, not from an index. Nothing was compiled.
- **The `source` hash** is the sha256 of `main.tex` alone
  (`f2e069a5…30f4f`). The real record will carry the hash of the held archive.

## (a) What a mathematician most needs to see, in order

1. **What was proved, against what the paper proves.** The Lean's final theorem `erdos_964` is
   Erdős's density conjecture, not the paper's theorem. The paper's theorem (every positive
   rational is attained infinitely often) is in the Lean, as `R_set_contains_pos_rationals`, but
   only with Theorem 1 as a hypothesis; the unconditional form exists only as a term, not as a
   named declaration. This belongs in the first screen, with the two statements side by side.
2. **That Theorem 1 is proved, not assumed.** The paper cites Goldston, Graham, Pintz and Yıldırım.
   The Lean proves that statement. A reader will want to know at once whether the result is
   conditional (it is not, on the file's own word; see (f)), and how the Lean's statement of
   Theorem 1 reads against the paper's (equal, with $C=0$ also allowed).
3. **The paper's proof as eleven steps, each with its Lean.** The paper is three pages with no
   numbered lemma. I cut it into the steps in the table in (b). Each step maps to between one and
   24 declarations. This is the part the author can check in ten minutes.
4. **The three places the Lean goes another way** (see (c)), since those are where the author
   would otherwise think the formalization had misread him.
5. **Dead and duplicate declarations.** Eight declarations of the main file are used by nothing:
   `identities`, `equal_values_lemma`, `G_subgroup`, `construct_basic_properties`, `f_rat_symm`,
   `two_in_G`, `coprime_a_div_two_plus_one_R1`, `odd_a_div_two_plus_one`. Two more are pure
   restatements (`G_is_everything_pos_rat`, `tau_a_mul_R1_eq`). Two of the unused ones are exactly
   the paper's displayed identities, which a reader would expect to be load-bearing. The page
   should be able to mark "stated, not used".
6. **Last, and collapsed:** the proof of Theorem 1 (179 local modules, then BoundedGaps).

## (b) Sizes: the paper's three pages against the Lean

Lean lines are the sum of the declarations' own line ranges (comments between them not counted).
TeX lines are source lines of `main.tex`, where one line is often a whole sentence.

| Step (group id) | TeX lines | Lean declarations | Lean lines |
|---|---|---|---|
| Erdős's conjecture, line 112 (`erdos-density`) | 1 | 5 | 29 |
| The paper's result, line 113 (`result`) | 1 | 1 | 22 |
| Theorem 1 as stated, 116–123 (`ggpy`) | 8 | 1 def in `Basic` | 10 |
| Triple and identities, 125–128 (`setup`) | 4 | 1 | 8 |
| Three ratio computations, 129–141 (`three-ratios`) | 13 | 4 | 195 |
| One of three values, 142–148 (`one-of-three`) | 7 | 1 | 56 |
| Multiply by $e_i/e_j$, 149–154 (`modified-values`) | 6 | 3 | 102 |
| Equalising $e_i$, 155–166 (`equal-values`) | 12 | 1 (unused) | 17 |
| The choice of $a$, $r$, 168–180 (`construction`) | 13 | 1 + 10 + 24 | 87 + 98 + 380 = 565 |
| $R \supseteq G$, line 181 (`r-contains-g`, `representation`) | 1 | 0 + 4 | 120 |
| $G = \mathbf{Q}^\times_{>0}$, line 183 (`g-everything`) | 1 | 5 | 33 |
| Definitions (`definitions`) | — | 15 + 5 in `Basic` | 18 + about 20 |
| **Paper's own argument, total** | 59 (125–183) | 75 in the main file | 1,570 file lines |
| **Proof of Theorem 1, local** | 0 (cited) | 179 modules, about 768 top-level declarations by a keyword count | 16,637 |
| of which not imported by the proof | | 6 modules | 544 |
| **BoundedGaps** | 0 | 417 modules (figure given to me; not on disk) | unknown |

What this says about collapsing:

- The main file is about 8.6% of the local Lean lines, and less once BoundedGaps is counted. A
  page that shows the Lean in proportion to its size shows the paper's argument as a sliver. Show
  the paper's eleven steps open and Theorem 1's proof as one closed row with its size on it.
- Inside the paper's argument the proportions are also uneven. One displayed equality that the
  paper states without proof (lines 174–180) costs 24 lemmas and 380 lines, a quarter of the main
  file. The closing induction, the paper's most "mathematical" paragraph, costs 33 lines. So
  collapse by default any step whose Lean is more than about five declarations, and show the
  headline declaration only.
- Under Theorem 1 the largest families are `gpy-semiprimes` (22 modules, 2,870 lines) and the
  five `gpy-scalar-*` groups (84 modules, 6,740 lines with their parent). These are names I gave
  to file-name patterns, with roles guessed from each file's title line. They should read as
  guesses on the page.

## (c) Where the Lean's route differs from the paper's

1. **The final theorem is weaker than the paper's.** The Lean deduces density from "every positive
   rational is attained", drops "infinitely often" on the way (`R_set_subset_divisor_ratios`), and
   stops there. The paper stops one step earlier, at the stronger statement.
2. **$G$ contains every prime: no induction.** The paper inducts on $p$ with $2=f(2,3)$ and
   $p=(x+1)^2/f(x,x)$. The Lean observes that every prime is itself a generator,
   $p=f(2p-1,2p-2)$ (I checked the arithmetic by hand: $2p(2p-1)/(4p-2)=p$). The same identity
   gives every integer $n\ge2$, so the Lean's later strong induction over $n$ is not needed either,
   though it is there.
3. **"$R$ contains the subgroup $G$" is never stated.** The Lean proves $G$ is everything first,
   uses that to write any $q>0$ as $\frac43\prod f\prod f^{-1}$ (applying it to $3q/4$, so the
   paper's remark $4/3=f(1,1)$ is not used), and feeds that into the construction. The paper's
   steps at lines 181 and 183 are therefore run in the opposite order. I marked line 181 as
   `formalized: false` with the replacement lemmas in a child group of kind `agent-proposed`.
4. **$C$.** The paper takes $C$ to be the largest prime factor of $a_1a_2a_3r_1r_2r_3$. The Lean's
   ratio lemmas take any $C$ bounding those prime factors, and the proof then uses the product
   itself as $C$.
5. **The $e_i$ algebra is done twice.** `equal_values_lemma` states it as the paper does and is
   unused; `target_val_in_R_set` redoes it inline.
6. **Primes and exponents are lists of triples** $(p,x,y)$, so $k=0$ or $l=0$ is allowed, and the
   Lean spends three lemmas choosing the primes and removing zero exponents
   (`exists_representation_odd_primes`, `exists_representation_clean`), which the paper does by
   saying "let $p_1,\dots$ be distinct odd primes".
7. **Theorem 1 is proved through a more general statement.** `GPYReduction` reduces it to
   `AdmissibleSemiprimeTriples` (three positive, pairwise non-proportional forms $A_it+B_i$ with
   no fixed prime divisor). Whether that is GGPY's own route I could not check: their paper is not
   held.

## (d) What the record could not express

1. **A paper with no numbered items.** The only theorem environment and the only label in the
   source belong to the cited theorem. The paper's own result is in the abstract and one sentence
   of the introduction. Every step is anchored by line range and quote, and its title is mine. The
   record has no field saying "this title is the reader's, not the paper's". Kind `paper-item` for
   a paragraph-level claim is a stretch of the word "item".
2. **A cited theorem that is most of the Lean.** There is no way to say "this group is 90% of
   the import" or to carry sizes at all. The page must compute them from the index.
3. **A statement that exists only as a term.** The paper's theorem is
   `R_set_contains_pos_rationals q hq goldston_graham_pintz_yildirim`. A member is a declaration;
   I could only name the conditional lemma and describe the application in a difference.
4. **Proof differences.** `differences` compares statements, and `relation` describes statements.
   Route differences (2, 3 and 5 in (c)) have no home. I filed the prime induction as `equal`
   with the proof difference in the text, and "$R\supseteq G$" as `partial`, which is the nearest
   value and not a good fit. A relation such as `different-proof` or `restructured` is missing.
5. **"Compared and found equal".** Ten of my sixteen differences have relation `equal`. They are
   not differences. They are a record of what was compared, which (f) needs. If that is the
   intended use of `equal`, the field's name misleads; if not, there is nowhere to record a
   comparison that came out equal.
6. **Declared and unused.** No way to mark the eight unused declarations except in prose.
7. **File-name families.** The 179 modules sit in one flat directory. A `modules` member is a
   dotted prefix, so `Scalar*` cannot be written; each of the 179 modules is its own member. And
   the one dotted prefix that covers them, `ErdosProblems.Erdos964`, also covers the main file, so
   it cannot be used for the cited result without `grouping-member-twice`.
8. **A group that is only a heading.** A group with children and no members of its own is refused
   as empty unless marked not formalized. So each container holds its headline declaration (or,
   for `gpy-scalar`, one module). That is fine here but is forced, not chosen.
9. **A library below a cited result.** BoundedGaps is neither cited by the paper nor plumbing of
   the paper's argument. I made it `cited-result` under `ggpy` with no anchor. No kind says
   "third-party dependency".
10. **Modules that are vendored but not part of the proof** (six of them). Filed as `plumbing`.
11. **Confidence per group.** Fourteen summaries are guesses from file titles. The only way to
    say so is in the summary text.
12. **An anchor into a cited-only document and one into the held paper, on the same group.** A
    group has one anchor. `ggpy` anchors to Eberhard's Theorem 1; I put "Corollary 2.1" of GGPY's
    paper on the child `gpy-reduction` instead.

## (e) Where the brief was unclear, wrong or missing a rule

1. **"List the paper's numbered items"** gives no rule for a paper with none. Needed: when there
   are no numbered items, cut at paragraph-level claims, anchor by lines and quote, and say how
   fine to cut.
2. **The validation command does not work as written.** `PYTHONPATH=gate … python -I` cannot
   import `opn_gate`, because `-I` ignores `PYTHONPATH`. I added the `gate` directory to
   `sys.path` inside the script.
3. **"Every declaration in exactly one leaf group" conflicts with `grouping-group-empty`.** The
   brief's step 6 says leaf group; the gate refuses a parent with no members. The brief should say
   which is meant: a parent holds its headline and children hold the helpers (what I did; one
   main-file declaration, `target_val_in_R_set`, sits in a group that has children), or parents
   repeat what their children hold.
4. **What a "module prefix" is.** The brief says "group it by module prefix". The gate means a
   dotted prefix. For a flat directory that rule gives one group or 179. Say so, and say what to do.
5. **The warning that a prefix swallows the entry file is missing.** `ErdosProblems.Erdos964` is
   both the main module and the parent of the other 179.
6. **Plumbing inside a cited result.** The brief says cited results go in `cited-result` groups
   and everything else is plumbing by prefix. It does not say what kind the sub-groups of a cited
   result's proof have. I used `cited-result` for the number-theoretic families and `plumbing` for
   the analysis helpers and the unimported files.
7. **`agent-proposed` is in the schema and not in the brief.** I used it once, for the lemmas that
   replace a paper step. The brief should say when to use it.
8. **`equal` as a relation** is listed without saying whether a compared-and-equal statement
   should be recorded. See (d) 5.
9. **A statement stronger in one respect and weaker in another** has no rule. I split such cases
   into one difference per respect (the result's quantifiers: `equal`; its hypothesis: `weaker`).
10. **A declaration with a proved hypothesis.** Is `R_set_contains_pos_rationals`, which takes
    Theorem 1 as a hypothesis that the same development proves, `weaker` than the paper's
    theorem or `equal` to it? I chose `weaker` for the declaration as stated and said why.
11. **`formalized: false` with children.** The brief says such a group has no members. It does
    not say whether it may have children that are formalized. I did that for line 181.
12. **Unused declarations, duplicate declarations, aliases** (`ErdosProblem964`): no rule. I
    placed each by topic and said "not used" in the summary.
13. **Automatically generated declarations.** If the index lists equation lemmas or `_proof_`
    auxiliaries, a grouping written from the source text will leave them unassigned. The brief
    should say whether a parent declaration covers them.
14. **Other targets in the same module root.** The clone's `ErdosProblems/` also holds
    `Erdos753.lean`. If the index is built from the module root `ErdosProblems`, it may list that
    module too; this record does not place it.
15. **The cited-only document's anchor.** "Anchor only by section and page" with no source held:
    the only section I know is the one Eberhard cites. The brief should say that is acceptable,
    or not.
16. **"Start at the import's entry theorems and follow `uses`"** assumes the index. A pilot from
    source text has no `uses`; I found unused declarations by word search over the main file only.
17. **Summary length.** The 600-character cap was not hit here (the longest summary is 537), but
    a step that needs the paper's formula and the Lean's variant gets close. The brief gives "one
    or two sentences" and the schema gives 600 characters; they should agree.

## (f) Confidence in each difference

"Symbol by symbol" means I read the Lean statement and the TeX sentence together and matched each
quantifier, hypothesis and term. Nothing was compiled, so every claim is about source text.

| # | Group, declaration | Relation | Compared symbol by symbol? | Confidence |
|---|---|---|---|---|
| 1 | `result`, `R_set_contains_pos_rationals`: quantifiers, "infinitely often", ratio | equal | Yes, with `R_set` and `tau` unfolded from `Basic` | High |
| 2 | `result`, same: the hypothesis `hGPY` | weaker | Yes. I also searched the main file: `goldston_graham_pintz_yildirim` is used only in `erdos_964` | High |
| 3 | `erdos-density`, `erdos_964` against the paper's theorem | weaker | Yes, with `divisor_ratios` unfolded | High |
| 4 | `erdos-density`, `erdos_964` against Erdős's conjecture as quoted | equal | Yes, against the five quoted words only; Erdős's 1986 paper was not read | High for the quoted phrase |
| 5 | `ggpy`, `GoldstonGrahamPintzYildirimStatement` against Theorem 1 | equal | Yes: each of the three coprimality conditions, the index range, `E2`, `L`, the infinite set | High against Eberhard's statement. Not compared with GGPY's Corollary 2.1, which is not held |
| 6 | `ggpy`, same: $C$ | more-general | Yes | High |
| 7 | `definitions`, `tau` | equal | Yes; `Nat.divisors 0 = ∅` is from memory of Mathlib | High |
| 8 | `definitions`, `R_set` | equal | Yes | High |
| 9 | `setup`, `identities` | more-general | Yes; the odd-$a$ claim is my own arithmetic | High |
| 10 | `three-ratios`, `ratio_lemma_12` | more-general | Yes for `_12`; `_23` and `_13` read for shape, hypotheses matched | High |
| 11 | `one-of-three`, `R_contains_one_of_three` | equal | Yes, including `val1`–`val3` | High |
| 12 | `modified-values`, `R_contains_modified_values` | equal | Yes | High |
| 13 | `equal-values`, `equal_values_lemma` | equal | Yes: all three $e_i$ and the target, factor by factor | High |
| 14 | `construction`, `target_val_in_R_set` | equal | Yes for hypotheses and `construct_a`, `construct_r`, `target_val`; the redundancy of `hr_odd` is my reading, not checked by removing it | High; medium for "redundant" |
| 15 | `r-contains-g`, `exists_representation` | partial | Statement read; "no declaration states $G\subseteq R$" rests on reading all 75 statements | High that it is absent; the relation value is a poor fit |
| 16 | `g-everything`, `G_contains_primes` | equal (proof differs) | Statement yes; the proof's witnesses read from the tactic text and checked by hand | High |

Claims in the record that I did not verify:

- **"Unconditional, no axioms beyond the standard three."** This is the file's own comment under
  `#print axioms`. I did not build. A search of the 180 local files for `sorry` and `axiom` found
  nothing; BoundedGaps is not on disk and was not searched.
- **Roles of 14 of the 16 module families** are guesses from each file's title line. I read in
  full only `Basic`, `GGPYUnconditional` and `GPYReduction`, and part of `Admissibility`.
- **Everything about BoundedGaps** beyond the 24 module names the local files import.
- **That the paper's Theorem 1 is a correct special case of GGPY's Corollary 2.1.**
- **The count of 768 declarations** in the local modules is a count of lines beginning with a
  declaration keyword, not an index.
