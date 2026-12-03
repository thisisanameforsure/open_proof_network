# Notes for the page designer: Alon's paper beside `Erdos753.lean`

Pilot of the grouping brief on target `erdos-753`, 2026-11-29. The record is `grouping.yaml` (24
groups, 15 differences, all 24 declarations placed). These notes say what the record cannot.

## The short version

The Lean proves a weaker corollary than the paper's, by a shorter route. It formalizes one case
of one proposition (Proposition 2.1, Case 1, $r \leq m$) and a weakened Corollary 1.2. It proves
none of Theorem 1.1 as stated, none of Section 3 (the lower bound), and none of Corollary 1.3.
It does answer the Erdős, Rubin and Taylor question, which is what the target asks.

## (a) What a mathematician most needs to see, in order

1. **What was proved, in one line, against what the paper claims.** The final theorem
   (`erdos_753_negation`): no $\epsilon > 0$ has $ch(G)+ch(G^c) > n^{1/2+\epsilon}$ for all large
   $n$ and all $n$-vertex graphs. Beside it, the paper's own sentence (lines 123 to 126). This is
   the one place the Lean says more than the paper writes down.
2. **The coverage map of the paper.** Six numbered items; two are touched.

   | Paper item | In the Lean? |
   |---|---|
   | Theorem 1.1 (two-sided bound) | No declaration. Upper half only, and only for $r \leq m$. |
   | Corollary 1.2 | Weaker form: arbitrarily large $n$ (squares), bound $n^{1/2+c}$ in place of $b\sqrt{n \log n}$. |
   | Corollary 1.3 (random graphs) | No. |
   | Proposition 2.1 (upper bound) | Case 1 ($r \leq m$) only. Case 2 is absent. |
   | Proposition 3.1 (lower bound) | No. |
   | Lemma 3.2 | No. |

3. **The two weakenings, stated symbol by symbol.** `alon_prop_2_1` adds the hypothesis
   $r \leq m$. `erdos_753` replaces "for every $n$" by "for some $n \geq N$" and
   $b\, n^{1/2}(\log n)^{1/2}$ by $n^{1/2+c}$. These are differences 5, 6 and 9 of the record and
   should sit at the top of the page, not at the bottom of a list.
4. **The definitions, with the argument order warning.** `completeEquipartite r m` is the paper's
   $K_{m*r}$: the Lean writes the number of classes first. Every statement about it is easy to
   misread by swapping the two. The choice number is an infimum that is $0$ when nothing works;
   harmless here because every graph in the theorems is finite.
5. **Case 1 of Proposition 2.1, step by step against lines 168 to 195.** This is the only stretch
   where the Lean follows the paper's proof closely enough to read side by side. Four steps, six
   lemmas.
6. **Last, and collapsed: the plumbing.** Relabelling vertices, the logarithm lemma, the three
   bookkeeping lemmas.

## (b) Where the two proofs take different routes

- **The corollary's construction.** The paper takes $m = \sqrt{n \log n}$ and $r = n/m$
  (line 458), giving $O(\sqrt{n \log n})$. The Lean takes $r = m$ and $n = m^2$ (lines 548 to 555
  of the Lean), giving $C m \log m + m$, which is $O(\sqrt{n} \log n)$: worse by $\sqrt{\log n}$.
  The Lean then gives the logarithm away entirely (`log_dominated_by_rpow`) and states
  $n^{1/2+c}$. With $r = m$ the hypothesis $r \leq m$ holds with equality, so Case 2 is never
  needed.
- **Worth telling the author:** the paper's own choice also has $r \leq m$ (since
  $\sqrt{n/\log n} \leq \sqrt{n \log n}$ once $\log n \geq 1$). So the full Corollary 1.2, for
  large $n$, needs only Case 1 too. The Lean's weakening of the corollary was a choice, not
  forced by the missing Case 2. This is my inference from the two texts; nothing in the Lean
  states it. What a full proof would still need is the rounding the paper waves away ("we omit all
  the floor and ceiling signs") and a graph for every $n$, not only for products $rm$.
- **Probability becomes counting.** The paper picks $f : S \to R$ at random and bounds a failure
  probability. The Lean has no probability space. It counts maps $S \to \{1,\dots,r\}$: exactly
  $(r-1)^{|T|} r^{|S|-|T|}$ avoid class $i$ on a set $T$ (`fiber_count_for_subset`), so at most
  $r^{|S|}(1-1/r)^k$ are bad at a vertex with at least $k$ colours (`fiber_card_bound`). The
  union bound is a proof by contradiction: if every map were bad somewhere, $r^{|S|} \leq
  r^{|S|} \cdot rm(1-1/r)^k < r^{|S|}$ (`sum_fiber_bound`, `exists_partition_function`).
- **The map $f$ lives on all of $\mathbb{N}$.** The paper's $f$ is defined on the colours in
  play. The Lean's is `ℕ → Fin r`, extended arbitrarily off $S$; the counting is done on the
  restriction to $S$.
- **Constants and small cases.** The paper reduces to $m > c$ using the trivial bound $rm$ and
  takes $c \geq 4$. The Lean skips the reduction: lists of size $\lceil 3 r \log m \rceil + 1$
  work for all $2 \leq r \leq m$, and $6 r \log m$ dominates that. It treats $r = 1$ separately
  because its analytic lemma assumes $r \geq 2$.
- **The complement.** The paper says "disjoint union of $r$ cliques of size $m$, thus
  $ch(G^c) = m$". The Lean never forms the union or the clique: it applies Hall's theorem
  (Mathlib) inside each class to pick distinct colours, and proves only $\leq m$.
- **The trivial bound serves a different purpose.** The paper uses $ch \leq rm$ for the small-$m$
  reduction. The Lean proves $ch(G) \leq |V|$ for any finite graph, by Hall again, and uses it
  only to know the infimum defining $ch$ is attained.
- **Relabelling.** The Lean's theorem is about graphs on `Fin n`, so $K_{m*m}$ on pairs has to be
  carried across a bijection. Three lemmas exist only for that.

## (c) What a reader should not have to look at

- `fiber_count_for_subset`, `fiber_card_bound`, `sum_fiber_bound` (lines 260 to 367 of the Lean,
  all `private`): 108 lines of finite-set arithmetic behind one sentence of the paper. Show the
  three statements at most; never the proofs.
- `IsKChoosable.equiv`, `compl_comap_equiv`, `listChromaticNumber_comap_equiv_le`: relabelling.
- `log_dominated_by_rpow`: a calculus fact.
- `completeEquipartite_adj`: the definition restated.
- `IsKChoosable.mono`, `listChromaticNumber_le`, `choosable_set_nonempty`: bookkeeping.
- Four lemmas nothing else uses (`IsKChoosable.mono`, `listChromaticNumber_le_card`,
  `listChromaticNumber_compl_le`, `listChromaticNumber_comap_equiv_le`). I read this from the
  bodies; a built index's `uses` would confirm it. A page could mark them "not on the path to the
  main theorem".
- All tactic proofs. Of 597 lines, a mathematician needs about 40: the two definitions, the
  statements of `alon_prop_2_1`, `exists_partition_function`, `union_bound_condition`,
  `compl_completeEquipartite_choosable`, `erdos_753` and `erdos_753_negation`.

The reader does need to see the Lean's **docstrings with a warning**. Three overstate:
`alon_prop_2_1` is titled "Alon's Proposition 2.1" and the section comment (lines 215 to 218)
gives the proposition with "$1 \leq r \leq m$" as though that were the paper's statement; the
module header says "Alon's Theorem 1.1 shows ..." where the file proves no such theorem;
`fiber_count_for_subset`'s docstring says "at most" over an equality.

## (d) What the record could not express

1. **"The paper states it, the Lean proves a case of it."** `formalized` is a boolean. Theorem 1.1
   and Proposition 2.1 are both partly proved, in different ways. I marked Proposition 2.1
   `formalized: true` (a declaration carries its name) and Theorem 1.1 `formalized: false` (no
   declaration states it), and that asymmetry is a judgment the page will render as fact.
2. **"Nothing at all."** The relation enum has no value for an item with no Lean. I wrote no
   difference for Proposition 3.1, Lemma 3.2 or Corollary 1.3 rather than misuse `partial`; the
   task asked for a difference on every item, so this is a deliberate shortfall. Theorem 1.1 has
   a `partial` difference with `member: null`.
3. **Two directions in one comparison.** `union_bound_condition` is stronger than the paper in
   the constant and weaker in assuming $r \geq 2$. I split it into two differences. A relation
   such as `incomparable`, or several relations on one entry, would say it in one.
4. **A dependency between groups.** Corollary 1.2 uses Proposition 2.1, and uses only its
   $r = m$ instance. `parent` is a tree, so `alon_prop_2_1` sits under Proposition 2.1 and the
   corollary's group cannot point at it.
5. **Mathlib.** Hall's theorem does real work in two proofs. A member must be a declaration of
   the import, so there is no way to say "this step is Mathlib's
   `Finset.all_card_le_biUnion_card_iff_exists_injective`". The same holds for what the brief
   calls a cited result "the Lean takes from Mathlib".
6. **A step done inside a proof.** The $r = 1$ case and the choice $C = 6$ are lines 452 to 472
   and 451 of the Lean, inside `alon_prop_2_1`. A member is a whole declaration; there is no
   anchor into the Lean, only into the paper.
7. **Unused declarations.** No field says "proved but not used".
8. **A remark on the paper itself.** Corollary 1.2 read literally fails at $n = 1$ (the right
   side is $0$), and Proposition 3.1 allows $m = 1$ where Theorem 1.1 says $m \geq 2$. I put the
   first inside a `document_says` in brackets. There is no place for commentary on the document
   that is not a difference from the Lean.
9. **Confidence.** No field says which differences were compared symbol by symbol and which were
   inferred. See (f).
10. **Label versus number.** `\label{c11}` is Corollary **1.2** and `\label{c12}` is Corollary
    **1.3**, because the paper numbers theorems and corollaries on one counter. The record's group
    ids follow the labels and the titles follow the printed numbers. A page that shows labels will
    confuse readers.
11. **The node.** I did not add `{node: erdos-753}` as a member: I was given no `graph.json` and
    did not check what the network's statement says. The comparison of the node's statement with
    `erdos_753_negation` is the most important difference on the page and is missing.

## (e) Where the brief was unclear, wrong or missing a rule

1. **A parent with children but no members of its own is refused.** The gate's
   `grouping-group-empty` fires on any group with `members: []` and `formalized: true`, children
   or not (`groupings.py`, `_structure_problems`). The brief does not say so. A pure container
   ("Case 1", holding four step groups) is therefore impossible unless it is falsely marked
   `formalized: false`. I flattened Case 1's steps to be direct children of Proposition 2.1.
2. **"Exactly one leaf group" against the brief's own example.** The task said every declaration
   belongs in exactly one leaf; the test fixture puts the main theorem on a parent. Together with
   point 1, a nested item must list its theorem on the parent (or be refused as empty) and again
   in a leaf. I did that for `alon_prop_2_1` (`p21` and `p21-assembly`) and `erdos_753` (`c11` and
   `c11-construction`). The gate allows it (ancestor rule). The brief should pick one: either
   "the item's own declaration sits on the item, its lemmas in children", or allow empty parents.
3. **`weaker` or `partial`?** The brief lists the six relations and defines none. An added
   hypothesis ($r \leq m$) is both. The test fixture calls exactly this case `weaker`; I followed
   it and kept `partial` for "one conjunct of several". The brief needs a line per relation, and
   should say whether the relation is logical strength of the statement or coverage of the item.
4. **`cited-result` is defined two ways.** The brief: what the paper cites and the Lean proves
   from scratch. The task: what the Lean takes from Mathlib or proves itself. This paper has
   neither: its citations (binomial tails, Bollobás) fall in parts the Lean skips. I used
   `cited-result` with `formalized: false` for two of them, which the brief does not mention as a
   possibility. Hall's theorem, which the Lean takes from Mathlib, is not cited by the paper at
   all, so it fits neither wording.
5. **Unnumbered steps of a proof.** The brief's method speaks only of numbered items. Proof steps
   (Case 1, Case 2, "the trivial bound") have no kind of their own; I used `paper-item`. The page
   will not be able to tell a proposition from a paragraph of its proof except by `parent`.
6. **Order.** "Groups in the paper's order" does not say whether a child follows its parent or
   its anchor line. The proof of Corollary 1.2 is 360 lines after its statement. I put children
   directly after their parent, ordered by anchor line within it.
7. **Private declarations.** The brief says the index's names are "the only names a member may
   use". Lean mangles private names (`_private.ErdosProblems.Erdos753.0.Erdos753.fiber_card_bound`).
   The schema's `lean_name` pattern accepts that, but the brief should say which form the index
   carries. I wrote the source names; three members will need renaming if the index mangles.
8. **Compiler-made declarations.** If the index lists auxiliary declarations, "full coverage"
   needs a rule for them (a module-prefix plumbing group catches them, but then collides with
   every named member unless it is an ancestor of all).
9. **Quote plus label plus lines.** With `lines` present the quote is searched in those lines
   only; with a label alone it is searched in the whole file. The label is not checked to lie
   inside the line range. The brief says "at its anchor" and does not say this. My checker added
   the label-inside-range test.
10. **Quotes and TeX.** "Copied exactly" means from the `.tex`, markup included
    (`{\em $k$-choosable}`, `Bollob\'as`). The brief should say so, and should say that a quote
    may span a line break (white space is normalised) and may break mid-formula. The page then
    has to render fragments of TeX.
11. **No declaration index yet.** The brief assumes `declarations.json` with printed statements
    and `uses`. I built the list by reading, which is fine at 24 declarations and would not be at
    753.
12. **Length caps are in the schema, not the brief** except the quote's 240: summary 600, title
    200, `document_says` and `lean_says` 1000. A drafter hits them.
13. **Document metadata.** The brief does not say where `url`, `title` and `authors` come from. I
    took the URL from the test fixture and did not fetch it.
14. **"Do not guess" has no outlet.** There is nowhere to record a doubt short of marking a group
    unformalized.

## (f) Time and confidence

**Time.** I did not clock the reading. Two timestamps were taken: 21:01Z, after reading all
inputs and planning the groups, and 21:03Z, after the record was built and validated. By my
estimate, not measurement: reading the brief, schema and gate check a few minutes; reading the
paper and the Lean and deciding the comparison was most of the work; writing `declarations.md`,
the record and these notes the rest. The validation passed on its first run; three negative
controls (a changed quote, a wrong label, an unknown relation) were each caught.

**What was checked by machine.** Schema: `opn_gate.schemas.violations` returns none. Anchors: the
gate's own `_held_anchor_problems` and `_structure_problems` return none against `choice.tex`.
Coverage: each of the 24 names is in exactly one leaf group, and any second placement is on an
ancestor. Not run: the member checks (no index exists), the source and licence checks (no held
source), the Lean itself (nothing was compiled, and `#print axioms` was not run).

**Confidence in each difference.**

| # | Difference | Basis | Confidence |
|---|---|---|---|
| 1 | `IsKChoosable`: colours in ℕ, lists of exactly $k$, any vertex type | Compared symbol by symbol (Lean 78 to 80, paper 62 to 65). That it loses nothing for finite graphs is my inference. | High on the reading; the equivalence is unproved. |
| 2 | `listChromaticNumber`: infimum, $0$ on the empty set | Symbol by symbol. The value $0$ is how `sInf` on ℕ behaves in Mathlib, from memory, not checked against Mathlib today. | High. |
| 3 | `completeEquipartite`: argument order, allows $0$ | Symbol by symbol (Lean 136 to 139, paper 78 to 80). | High. |
| 4 | Theorem 1.1: partial | Inferred from the absence of any declaration with a lower bound; I read every statement. | High. |
| 5 | `erdos_753`: some $n \geq N$, not every $n$ | Symbol by symbol (Lean 539 to 544, paper 99 to 104). "Squares only" read from the proof (line 552). | High. |
| 6 | `erdos_753`: $n^{1/2+c}$, not $b\sqrt{n \log n}$ | Symbol by symbol. That the paper's implies the Lean's and not conversely: inferred. That the Lean's route gives $\sqrt{n}\log n$ at best: inferred from the proof. The remark on $n = 1$: my reading of the paper. | High on the statement; medium on the remarks. |
| 7 | Complement: $\leq m$, not $= m$ | Symbol by symbol (Lean 154 to 155 and 182 to 183, paper 460 to 463). | High. |
| 8 | `erdos_753_negation`: "for all large $n$" | Symbol by symbol (Lean 586 to 589, paper 124 to 126). `stronger` is relative to the question as the paper words it. | High. |
| 9 | `alon_prop_2_1`: extra hypothesis $r \leq m$ | Symbol by symbol (Lean 448 to 450, paper 148 to 149). | High. |
| 10 | `alon_prop_2_1`: constant existential in both; proof uses 6 | Statement symbol by symbol; the value read from the proof (lines 451, 475). | High. |
| 11 | Trivial bound: all finite graphs | Symbol by symbol (Lean 106 to 107, paper 152). | High. |
| 12 | One vertex: count and upper bound, not probability and equality | Lean statements symbol by symbol (260 to 264, 296 to 301). The match to the paper's sentence is a reading of intent. | Medium to high. |
| 13 | Estimate: constant 3 against 4 | Lean symbol by symbol (415 to 417). The paper's side is a displayed chain, not a statement; "stronger" rests on monotonicity in $k$, inferred. | Medium. |
| 14 | Estimate: $r \geq 2$ assumed | Symbol by symbol on the Lean; the $r = 1$ handling read from the proof (452 to 472). | High. |
| 15 | Union bound: $k$ as a hypothesis, $f$ on ℕ | Lean symbol by symbol (372 to 375). The paper's side is the sentence at lines 178 to 181. | High. |

**What I did not verify.** That the file compiles at the stated toolchain. That the placement of
each lemma under a proof step is how the Lean's authors thought of it (the section comments at
Lean lines 213 to 255 agree). The paper's bibliographic details. The network node's statement.
