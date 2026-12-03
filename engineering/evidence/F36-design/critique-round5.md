# Round 5: after the second reader test

Pages: `753.html`, `753-signed.html`, `753-empty.html`, `964.html` (the paper's theorem leads),
`964-root-first.html` (the density statement leads). Full-page screenshots at 1440 and 390 beside
each; first screens are `top-*.png`. Opened states: `753-label-open-*.png` (the label beside
Proposition 2.1 opened), `964-theorem1-open-*.png` (the panel under the cited theorem and its
label opened). Built by `_build/r5.py`; measured by `_build/shot5.py`.

## Measured, on every page at 1440 / 390

| | 753 | 753 signed | 753 no write-up | 964 | 964 root first |
|---|---|---|---|---|---|
| Sideways scroll | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |
| Lean past its box; display formula past its column; KaTeX errors | 0 | 0 | 0 | 0 | 0 |
| Labels inside the checked box | 0 | 0 | 0 | 0 | 0 |
| Any drafter content above the commentary notice | no | no | no | no | no |
| Labels overlapping one another, or lying on the Lean panel | 0 | 0 | none | 0 | 0 |
| Rows taller than their paper text (blank holes) | 0 | 0 | none | 0 | 0 |
| A label starting lower than its passage, worst case | 0 px | 0 px | none | 74 px | 74 px |
| Smallest text in a label or its note | 13 / 14 px | 13 / 14 px | none | 13 / 14 px | 13 / 14 px |
| End of the two zones (y) | 1,427 / 3,138 | 1,469 / 3,201 | 1,114 / 2,200 | 1,373 / 3,047 | 1,373 / 2,994 |
| Paper's title (y) | 2,146 / 4,639 | 2,188 / 4,702 | none | 2,161 / 4,396 | 2,161 / 4,343 |
| Page height | 7,963 / 15,905 | 8,005 / 15,968 | 2,800 / 5,341 | 5,582 / 11,378 | 5,582 / 11,325 |

The same holds with a label opened (`753-label-open`) and with the panel and its label opened
(`964-theorem1-open`): no overlap, no hole, no sideways scroll, the paper column does not move.
On 964 at 390 three display formulas are set smaller to fit, the smallest at 0.67.

## What changed, item by item

**1. The fence.** Under the title the first screen is two boxes side by side. Left, ruled in
blue: "Checked by the network. A program did everything in this box. None of it is anyone's
reading." It holds the network's Lean statement or statements, the line that proves each, the
definitions, and three facts a program established (files rebuilt and re-checked, axioms, no
hypothesis). Right, dashed and hatched: "Read by the drafter. Not checked", which opens with the
commentary notice and then holds the verdict and the results list. The caveats on the
definitions are out of the checked box: they are a second dashed box in the right column, "A
curator's note on the definitions. Not checked … No program checked whether these definitions
are the paper's." A dashed rule under both says "From here to the end of the page: the drafter's
reading … Not checked by any program." `shot5.py` asserts on every page that no label is inside
the checked box and nothing of the drafter's is above the notice. 964 says "these two statements".

**2. The headline says what the Lean says.** 753: "There is no $c > 0$ for which
$ch(G)+ch(G^c) > n^{1/2+c}$ holds for all sufficiently large $n$ and every graph $G$ on $n$
vertices." Under every headline: "In words. The Lean in the box below is what was checked."

**3. Three theorems, three names.** The network's statement is `Opn.erdos_753`. The authors'
declarations are always written with their namespace: `Erdos753.erdos_753`,
`Erdos753.erdos_753_negation`. The proving line says the authors' final theorem "is a different
declaration from their `Erdos753.erdos_753`", and that the checker accepts the line because the
network's definitions unfold to the authors'.

**4. Labels.**
- No shapes. A label is its words in a plain tag; the legend above the paper lists every label the
  page uses.
- "The Lean says more" carries its reason on the same line: "than the question as the paper words
  it: it rules the bound out for all large $n$."
- Theorem 1.1 is "Not stated in the Lean", with "Its upper half, for $r \leq m$ only, is
  Proposition 2.1."
- "As the paper has it" is no longer given to a lemma nothing uses ("Stated, not used": 964's
  triple and its equal-values lemma) or to the assembly of a weakened result (753's assembly of
  Proposition 2.1 inherits "Weaker than the paper").
- Step counts read "2 proof steps: 1 weaker, 1 proved another way".
- An absent result with nothing to open is a line with its reason, not a box.
- Rows of the results list say where they lead ("see the changes", "see it in the paper"), and a
  line under the list says so.

**5. 964.**
- (a) Two tops built. Recommendation below.
- (b) The row "with nothing assumed becomes … if Theorem 1 holds" is gone. The line in §1 opens
  to four plain facts: the authors' lemma takes Theorem 1 as a hypothesis; the authors also prove
  Theorem 1; no named theorem of theirs joins the two and the network's statement does; the
  theorem they did name is density. One table row remains, for the paper's theorem against
  density.
- (c) Counts, all from `facts()` with assertions: 598 files in the import = 592 used + 6 used by
  nothing; 592 = 1 main + 174 more by the same authors + 417 of BoundedGaps; 174 = 1 of shared
  definitions + 173 proving the cited theorem; 180 = 174 + 6. The passage sentence is computed
  from the labels actually drawn beside the paper: twelve passages, 7 as the paper has them, 1 in
  the Lean without a name, 2 proved another way, 2 stated and not used. Reading: two files in
  full, one in part, 170 from file names; the panel's table shows the same three numbers per row
  and in its total.
- (d) The bar is gone. Five lines of sizes in words.
- (e) BoundedGaps and the three patches are described at first mention, with the import record.
- (f) The strip at the top says three authors' statements were not to hand; a marked, hatched
  placeholder block stands where each goes (`964-theorem1-open-*.png`).
- (g) The checked / not-checked pair appears once, as the fence. The panel has one reminder line.

**6. The paper column.**
- A break never falls between a display and the clause that completes it, and no piece under
  twelve words stands alone ("Fix an $i$ and a vertex $v \in V_i$." rejoins its sentence; "where
  the last inequality follows…" stays under its display).
- Rows are exactly as tall as their paper text. The legend moved above the paper, full width.
- Folded boxes have padding; a label for folded text is inside the fold.
- An opened label is at 15 px and pushes the labels below it down within the label column
  (`753-label-open-1440.png`). The paper column does not move. This is done by a 25-line script;
  without it the labels sit in their rows and an opened label pushes the page.
- On the phone, label text is at least 14 px.

**7.** The footer is untouched. The open choice is in design-notes.md.

## Which 964 top

**I recommend the paper's theorem leading (`964.html`), on this page only.** The page is the
proof read against its paper; the network checked both statements; the paper's theorem is the
stronger and density follows from it, so leading with density makes the page open on the weaker
of two checked facts and explain upward. The line under the headline says density is Erdős
Problem 964, and the second statement in the box is labelled so. The owner's ruling that the
root is density is not touched by this: the problem page and the root keep density.
`964-root-first.html` is the same page with the order reversed, if the ruling is meant to cover
this page too.

## Not acted on, and why

1. **The paper starts lower than in round 4** (753: y = 2,146 against 1,420). The fence costs
   it: the checked box cannot share a column with the results list any more, and the curator's
   notes are a box of their own. The first screen now shows both zones' headings and the top of
   each; the zones end at y = 1,427.
2. **"Each label gets its own glyph or none": none.** Thirteen distinguishable shapes at 12 px is
   not achievable; words are.
3. **On 964, two labels start 74 px lower than their passages**, because the first two passages
   are one sentence each and their labels are taller. They do not overlap and nothing is blank.
4. **The line saying why the one-line proof is accepted is inside the checked box.** It is an
   explanation, not a program's output. It is the one sentence there that a person wrote about
   the mathematics; I kept it because the reader asked for it at that spot.
5. **Without JavaScript an opened label pushes the paper.** The requirement (labels push only
   labels) cannot be met by CSS alone with labels aligned to passages.
6. **Formulas set smaller on the 964 phone page** (to 0.67): unchanged from round 4.
7. **The 753 phone page is 15,900 px.** It is the paper.

## Still unproven

No third reader has seen this round. Not tested: dark scheme, print, a screen reader, a browser
other than Chromium.
