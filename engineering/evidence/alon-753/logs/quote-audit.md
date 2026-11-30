# Quote audit: paper prose on the graph under `targets/erdos-753/`

Lane basics2, 2026-11-30. Read at graph `origin/main` = 9c16411048562418cdb15b68429f602ef562f402
(153 files). Compared with `paper/choice.tex`.

Method: (1) a word 5-gram overlap scan of every file against the paper (TeX commands and symbols
removed, case folded) and a listing of every string inside quotation marks; (2) every gloss,
explainer, record (`*.yaml`, `target.yaml`) and every comment line of every `.lean`, `.proof`,
`.witness` file read in full beside the paper. Script: scratchpad `basics2/audit.py`.

Not counted, as the brief allows: formulas, the names of results ("Theorem 1.1", …), the paper's
title in a citation, and the network's own convention phrases in quotation marks
("`ch(G) ≤ x`" is written "`G` is `k`-choosable for some `k ≤ x`"), which are not the paper's text.

Each entry gives the first six words of the phrase only. "Immutable" = a merged Statement /
Proof / partial / defs file (cannot be fixed; a D-8 revision of a statement is a curator act).
"Supersedable" = a gloss or explainer, which a superseding version can replace.
"Derived" = a product the bot re-renders from another file (fixes itself only if the source changes).

## Result in one line

No file reproduces a run of the paper's proof prose. There are 3 short phrases of the paper
inside quotation marks (A), 1 phrase in quotation marks presented as the paper's words that is
NOT in the paper (B), 2 statement docstrings that follow one sentence of the abstract closely
(C), and one definitional noun phrase repeated word for word in 2 immutable files and 5 glosses (D).

## A. The paper's own words inside quotation marks

| # | File | Line | Phrase (first six words) | Paper | Kind |
|---|---|---|---|---|---|
| A1 | `nodes/erdos-753/attempts/20261130T154531Z-alon753-struct-partial.lean` | 68 | "for every n" (3 words, whole phrase) | Corollary 1.2's statement | immutable (merged partial) |
| A2 | `nodes/erdos-753--h1/gloss/43774e83d37b….md` | 19 | "for every n" (same sentence as A1, copied from the hole's comment) | same | supersedable (statement gloss, author alon753-struct) |
| A3 | `nodes/spec-f32e48f6/Statement.lean` | 12 | "for all integers `m`" (4 words, whole phrase) | Proposition 3.1's statement | immutable (statement) |
| A3' | `nodes/spec-f32e48f6/attempts/20261130T165716Z-alon753-lowl-partial.lean` | 12 | same (the statement's docstring, which a partial must repeat byte for byte) | same | immutable (merged partial) |
| A3'' | `nodes/spec-f32e48f6/CONTEXT.json` | 98 | same | same | derived |

All three are three- or four-word quantifier phrases quoted to explain a change of range
(n ≥ 2, m ≥ 1); none is a sentence.

## B. Quotation marks around words that are not the paper's

| # | File | Line | Phrase (first six words) | Note | Kind |
|---|---|---|---|---|---|
| B1 | `nodes/erdos-753--h1/attempts/20261130T163841Z-alon753-struct-partial.lean` | 115 | "Let m, r satisfy n =" | Set in quotation marks as if the paper's sentence. The paper's proof of Corollary 1.2 (Section 4) begins differently (it defines m and r by formulas); this is a paraphrase wearing quotation marks, so it is not a copy, but it misattributes wording to the author. | immutable (merged partial) |
| B1' | same file | 10 | "n = m r" (formula in quotation marks, attributed to "end of Section 1") | A formula, fine as text; the location is wrong: the choice of m and r is in Section 4 (Applications), not Section 1. | immutable (merged partial) |

Related location slips, not quotations (for whoever writes the superseding words):
`erdos-753--h1` partial lines 88, 100, 112 and gloss `nodes/erdos-753--h1--h2/gloss/86b004cdc79d….md`
line 19 say "Section 1" / "the sentence before Corollary 1.2" for the complement-is-cliques remark and
for the proof of Corollary 1.2; in the paper both are in Section 4. Root partial lines 17, 63, 72
say "end of Section 1" similarly. The gloss is supersedable; the partials are immutable.

## C. Statement docstrings that follow a sentence of the paper closely (no quotation marks)

| # | File | Lines | Phrase (first six words) | Paper | Kind |
|---|---|---|---|---|---|
| C1 | `nodes/variant-04caad57/Statement.lean` | 8–11 | there are positive constants `c₁` and | The abstract's sentence stating the main theorem: the same clause order and mostly the same words for about 35 words (21 consecutive words identical after symbols are removed; "lies between" for "is between", "in each class" for "in each vertex class"). The closest thing to a copied sentence on the target. | immutable (statement) |
| C1' | `nodes/variant-04caad57/CONTEXT.json` | 75 | same | same | derived |
| C2 | `nodes/spec-f32e48f6/Statement.lean` | 8–10 | there is a positive constant `d` | Built on the same abstract sentence (16 consecutive words identical after symbols are removed), with Proposition 3.1's constant and bound put in. | immutable (statement) |
| C2' | `nodes/spec-f32e48f6/attempts/20261130T165716Z-alon753-lowl-partial.lean` | 8–10 | same (statement docstring repeated) | same | immutable (merged partial) |
| C2'' | `nodes/spec-f32e48f6/CONTEXT.json` | 98 | same | same | derived |

Both are statements of a theorem, where the content fixes most of the wording; but C1 in
particular is a sentence a reader would recognise. Neither can be changed without a D-8
revision of the statement (a curator act; the docstring is part of the hashed statement).
The glosses of these two nodes (`variant-04caad57/gloss/331e05b91081….md`,
`spec-f32e48f6/gloss/0b8d635df9ef….md`) state the results by formula and do not repeat the sentence.

## D. The definitional phrase for K_{m*r}, word for word

The paper's noun phrase defining K_{m*r} (Introduction; also in the abstract).

| # | File | Line | Phrase (first six words) | Kind |
|---|---|---|---|---|
| D1 | `defs/CompleteMultipartite.lean` | 3–4 | the complete `r`-partite graph with `m` (12 words identical) | immutable (defs) |
| D2 | `gloss/08991435565f….md` (definition gloss of CompleteMultipartite) | 23 | the complete $r$-partite graph with $m$ (12 words identical) | supersedable (author alon753-up2) |
| D3 | `nodes/erdos-753--h1/attempts/20261130T163841Z-alon753-struct-partial.lean` | 92–93 | the complete r-partite graph with m (10 words; "in each class") | immutable (merged partial) |
| D4 | `nodes/erdos-753--h1--h1/gloss/8a959bfb384f….md` | 19 | same as D3 (copied from the hole's comment) | supersedable (author alon753-struct) |
| D5 | `nodes/spec-f32e48f6/gloss/0b8d635df9ef….md` | 21 | the complete $r$-partite graph with $m$ (10 words) | supersedable |
| D6 | `nodes/variant-04caad57/gloss/331e05b91081….md` | 21 | the complete $r$-partite graph with $m$ (10 words) | supersedable |

This is the standard name of the object and arguably terminology, not prose; listed because it
is the longest exact run outside C. Judgment for the lead/owner whether it needs rewording
("r classes of m vertices each, two vertices adjacent exactly when in different classes" is
already the wording of the def's second docstring and avoids it).

## Read and found clean (paraphrase only)

- `target.yaml`, `status/`, every `META.yaml` (hazard justifications), both withdrawals.
- `defs/ListColouring.lean`, `defs/ChoiceNumber.lean` and their glosses (`71ea22fba8df…`, `d923d5e2d811…`):
  the definitions are restated in the network's words; "the least k for which G is k-choosable"
  is the definition itself.
- Root: `Statement.lean`, `Witness.lean`, the root partial apart from A1, explainer `75b7e89c265c….md`,
  witness glosses `b56c85d0…`, `b72ff67d…` (the quotation marks in `b56c85d0…` line 21 are around the
  statement's own form, not the paper).
- `erdos-753--h1` and its three holes: Proof files of `--h2`, `--h3` (comments are the lanes' own),
  glosses `86b004cd…` (close paraphrase of the complement remark: same fact, different words), `0246d076…`.
- `spec-f32e48f6` and holes: the lowl partial's step comments cite the paper by position
  ("first sentence", "Next sentence", "Last step") in their own words; `--h2/Proof.lean` line 59 and
  the `.2.proof` line 48 end with a five-word echo ("against the choice of the family") of the
  paper's closing step, too short and generic to list above; glosses `8a530cca…`, `a41eb6da…`.
- `variant-3475cf1e` (Corollary 1.3): the statement docstring paraphrases; "the probability tends
  to 1" in quotation marks at lines 12–13 is not the paper's wording (the paper's sentence has the
  event between those words); glosses `7824bca3…`, `5fd256bf…`.
- `variant-c4814dac` (remarks) Statement and Proof, `variant-f5d79df0` (bridge) Statement.
- `glosses.json`, `graph.json`, `outlines/*.json`, `CONTEXT.json`: derived; they repeat the
  texts above (approach lines, claims, statement docstrings) and nothing else of the paper.

## Not covered

Open pull requests not yet on main at the commit above (re-run `audit.py` on a fresh export
after the remaining skeletons and proofs merge; the 16:58Z and 17:00Z board notes say lowl's and
up1's texts were reworded before submission and that up2's Prop 2.1 file still had quoted
fragments at that time).

## Updates after the first pass (merges audited as they landed; same method)

| Merge | Files added | Finding |
|---|---|---|
| #2247 (17:30Z) proof of `variant-f5d79df0` | `nodes/variant-f5d79df0/Proof.lean` | clean (my lane's file; the docstring is the statement's) |
| #2248 (17:46Z) Theorem 1.1 skeleton | `nodes/variant-04caad57/attempts/20261130T172417Z-alon753-struct-partial.lean` + 2 witnesses | no new quotation. Lines 8–10 repeat the statement docstring (C1 again, immutable); line 26 has the K_{m*r} noun phrase (D, 10 words, "the complete r-partite graph with m"). Its "End of Section 3" at line 38 is the right place. |
| #2249 (17:53Z) Lemma 3.2 skeleton | `nodes/spec-f32e48f6--h1/attempts/20261130T172235Z-alon753-lowl-partial.lean`, `.1.proof`, `.2.proof`, 2 witnesses | clean: steps are cited by position ("First part of the proof", "Second case") in the lane's own words; no quotation marks around paper text; longest shared run 5 words. |
| bot commit 83e0e24b (17:55Z) | `nodes/variant-04caad57/Context.lean` (gate-written) | carries the docstring of Proposition 3.1's statement at lines 23–29, so A3 (line 28) and C2 (lines 24–26) appear once more; derived from `spec-f32e48f6/Statement.lean`, immutable. |
| bot commit 05f2a912 (18:05Z) | nodes `spec-f32e48f6--h1--h1`, `--h1--h2` (Statement, Proof, Witness, Context, META, one gloss each) | clean: the gate wrote them from the #2249 partial audited above. |
| #2250 (18:19Z) Corollary 1.3 skeleton | `nodes/variant-3475cf1e/attempts/20261130T172408Z-alon753-up1-partial.lean`, `.2.proof`, `.3.proof`, 3 witnesses | no quotation marks around paper text; the paper is cited by position ("the sentence that fixes r", "the next sentence", "the final display"). One more copy of D, the longest: lines 236–237, "the choice number of the complete" (14 words identical to the abstract's noun phrase; immutable, merged partial). The hole it labels restates an existing node, so no new gloss carries it. |
| bot commit c382aa84 (18:34Z) | nodes `variant-3475cf1e--h2`, `--h3` (gate-written from #2250), `closure.json` for `spec-f32e48f6--h1` and `spec-f32e48f6` | clean. |
| #2251 (18:50Z) Proposition 2.1 partial | `nodes/erdos-753--h1--h1/attempts/20261130T172536Z-alon753-up2-partial.lean`, `.1`–`.5.proof`, 5 witnesses (809 lines) | THREE more short paper phrases inside quotation marks, all in the partial's `.lean` (immutable, merged partial), flagged on the board at 17:29Z before the merge and left by the lane's decision (18:01Z): **A4** line 13, "sufficiently large" (2 words, whole phrase); **A5** line 14, "one can easily check" (4 words, whole phrase); **A6** line 243, "sufficiently large c" (3 words). The other quotation marks in the file (lines 16, 40, 154) are around formulas; `.4.proof` line 5 has one word in scare quotes. No prose sentence of Section 2 is reproduced: the steps are cited by position ("Case 1, sentence 1", "end of the second paragraph", "(2.1) and (2.2)") and said in the lane's words; longest shared word run 6 ("the choice number of the complete", line 213, with "multipartite graph" after it, not the paper's phrase). The five hole labels and glosses (lines 204–238), which the gate copies into the hole nodes, carry no quotation. |

### Count after the updates

A: 6 short phrases of the paper in quotation marks (A1–A6; 2 to 4 words each; 5 in immutable
files, 1 in a supersedable gloss). B: 1. C: 2 statement docstrings. D: the K_{m*r} noun phrase in
2 immutable defs/partial files at first pass, plus 2 more merged partials (#2248 line 26, #2250
lines 236–237), and 5 glosses (supersedable; superseding versions are drafted in
`lean/basics2/words/supersede/` and authorised by the heads' authors, to be filed when the words
hold lifts).
| #2252 (18:57Z) closing proof of Lemma 3.2, landed as an alternate | `nodes/spec-f32e48f6--h1/attempts/20261130T181704Z-alon753-lowl-alternate.lean` | clean. |
| #2253 (19:04Z) closing proof of Proposition 3.1 | `nodes/spec-f32e48f6/Proof.lean` | repeats the statement docstring byte for byte, as a proof must (A3 at line 12, C2 at lines 8–10; immutable); its own comments carry no quotation. |
| bot commit c71c6b84 (19:10Z) | nodes `erdos-753--h1--h1--h1` … `--h5` (gate-written from #2251: Statement, Proof, Witness, Context, one gloss each) | clean: none of A4–A6 reaches them (those lines are in the assembly, not in a hole block or a carried proof). |
| struct's explainer of the Corollary 1.2 partial (19:17Z) | `nodes/erdos-753--h1/explainer/f03e41a5e763….md` | clean: the paper's Section 4 argument is summarised in formulas and the author's own sentences, with the right section; supersedable. |
| #2255 (19:36Z) closing proof of Proposition 2.1, landed as an alternate | `nodes/erdos-753--h1--h1/attempts/20261130T192709Z-alon753-up2-alternate.lean` | clean: the three quoted fragments of #2251 (A4–A6) were reworded here. |
| words merged 19:40Z–19:47Z (#2257–#2272, #2274–#2278) | 9 explainers (lowl: Lemma 3.2 partial, L1, L2, closing alternate; up2: Prop 2.1 partial, `--h1--h1--h1`, `--h2`, `--h4`, `--h5` proofs), 5 witness glosses (up2), my 5 superseding glosses and 2 statement glosses | no quotation of the paper and no shared prose run above 5 words in any explainer (about 3,500 words in all): the paper is named by section and the argument is the author's own text. One item: up2's explainer of the Prop 2.1 partial, `nodes/erdos-753--h1--h1/explainer/0074ed31f2b0….md` line 15, has the K_{m*r} noun phrase (D, 10 words, "the complete $r$-partite graph with $m$"); supersedable. The superseding glosses remove A2 and five of the D copies and put the cliques remark in Section 4. |
| #2256 (19:48Z) closing proof of the root | `nodes/erdos-753/Proof.lean` | clean: no quotation; the locations are right here ("Section 1, the remark after Corollary 1.3", "Sections 1 and 4"). |
| words merged 19:50Z (#2273, #2279–#2282, #2284–#2286) | up1's explainers of Case 1 (`erdos-753--h1--h1--h3`) and of the Cor 1.3 partial, witness glosses (lowl, up2), my superseding gloss of Prop 2.1 and two explainers | clean: no quotation, no shared prose run above 5 words. |
| words merged 19:53Z (#2283, #2287–#2293) | lowp's explainers of the Prop 3.1 partial and of the counting step, up1's explainers of the two random-graph facts and their witness glosses, my two witness glosses | clean: no quotation marks at all in lowp's explainers; no shared prose run above 5 words. |
| words merged 19:56Z (#2294–#2299) | lowp's explainer of Prop 3.1's closing proof and three witness glosses, up2's explainer of Prop 2.1's closing proof, struct's explainer of the Thm 1.1 partial | no quotation, no copied sentence. Two more copies of the K_{m*r} noun phrase (D, 10 words, "the complete $r$-partite graph with $m$"): `nodes/erdos-753--h1--h1/explainer/35e36c60e09f….md` line 15 (up2) and `nodes/variant-04caad57/explainer/2bae9f599d20….md` line 15 (struct); both supersedable. |

## Whole-tree re-scan at graph `origin/main` = 3f5f8dd0b95269c8344fabd4862c9b42e9c16fad (20:00Z, 277 files)

Same script over the whole target again, after every structure PR, every closing proof and the words
PRs filed up to 19:56Z had merged. It finds exactly what the tables above list and nothing else:

- Paper phrases in quotation marks: "for every n" ×2 (root partial :68; gloss 43774e83, now
  superseded by b2e828e8 but still in the tree, as every superseded version is);
  "for all integers `m`" ×4 (the docstring of `spec-f32e48f6`: its Statement, the #2246 partial,
  the #2253 Proof and the gate-written `variant-04caad57/Context.lean`); "sufficiently large",
  "one can easily check", "sufficiently large c" ×1 each (#2251 partial :13, :14, :243).
- Pseudo-quote: "Let m, r satisfy n =" ×1 (`erdos-753--h1` partial :115).
- Longest runs shared with the paper outside quotation marks: the statement docstrings of
  `variant-04caad57` (21 words, in 3 files: Statement, its partial, CONTEXT.json) and
  `spec-f32e48f6` (16 words, in 6 files), and the K_{m*r} noun phrase (10–14 words): in
  `defs/CompleteMultipartite.lean`, three merged partials, the two superseded-but-present glosses
  and their three now-superseded siblings, and three explainers (up2 ×2, struct ×1).
- No explainer, gloss, proof or partial reproduces a sentence of Sections 1–4.

What could still be done (not done by me): superseding versions of the three explainers that
carry the K_{m*r} phrase (their authors: up2 for `0074ed31…` and `35e36c60…`, struct for
`2bae9f59…`); nothing can be done about the immutable files short of a D-8 revision of the
two statements, which is a curator's act and the owner's call.
| words merged 20:04Z–20:06Z (#2300–#2304, lowp) | witness glosses of `erdos-753--h1`, `--h1--h2`, `--h1--h3`; explainers of the proofs of `--h1--h2` and `--h1--h3` | no quotation, no copied sentence. One more K_{m*r} noun phrase (D, 10 words): `nodes/erdos-753--h1--h3/gloss/38f768445b92….md` line 21 (supersedable). |
