# Round 4: after the reader test

Pages: `753.html` (top variant V1, comparison unsigned), `753-v2.html` (top variant V2),
`753-signed.html`, `753-empty.html`, `964.html`. Full-page screenshots at 1440 and 390 beside
each. First screens: `top-v1-*.png`, `top-v2-*.png`, `top-964-*.png`. States opened for the
camera: `753-label-open-*.png` (the label beside Corollary 1.2 opened), `964-theorem1-open-*.png`
(the Lean under the cited theorem opened). Built by `_build/r4.py`; measured by `_build/shot4.py`.

## Measured, on every page at both widths

| | 753 (V1) | 753 (V2) | 753 signed | 753 no write-up | 964 |
|---|---|---|---|---|---|
| Sideways scroll (`scrollWidth` − `clientWidth`) | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |
| Lean boxes or lines running past their box | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |
| Display formulas wider than their column | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |
| KaTeX errors | 0 | 0 | 0 | 0 | 0 |
| Page height, 1440 / 390 | 7,143 / 14,640 | 7,946 / 14,226 | 7,141 / 14,660 | 2,601 / 4,672 | 5,106 / 10,536 |
| Rows where the label column is taller than the paper | 5, worst 45 px | 6, worst 63 px | 5, worst 45 px | none | 4, worst 68 px |

Round 3 for comparison: 753 was 8,416 / 16,133 px and 964 was 6,806 / 13,634 px.
On 964 at 390, three display formulas are set smaller so that they fit; the smallest is at 0.67
of its normal size. That is small. The alternative is a formula that scrolls inside its box,
which the brief ruled out as clipping.

## The two tops (finding C)

| | V1: verdict in one screen | V2: paper first |
|---|---|---|
| What is on the first desktop screen | The statement in words; "This proof was imported. The network did not find it."; the one-line verdict; the six results, one line each, each a link into the paper; and beside them the network's Lean statement and its two definitions, whole, with the sentence that it vouches for nothing else. All of it ends at y = 878. | The statement, two lines on whose paper and whose Lean, the one-line verdict, a one-line "commentary" notice, then the paper's heading at y = 450 and its title at y = 615. A rail on the left lists the six results and stays in view while reading. |
| Where the paper's title starts, 1440 / 390 | 1,420 / 2,980 px (round 3: about 2,400 on a desktop) | 615 / 986 px |
| Where the network's own Lean statement is, 1440 / 390 | 156 / 573 px | 5,853 / 10,213 px: after the paper |
| The weakenings, change by change | y = 1,039, two closed lines directly above the paper | after the paper |
| Columns at 1440 | paper 720, labels 400 | rail 200, paper about 590, labels 310 |
| Phone | Statement, import sentence, the network's Lean, verdict, results, then the paper | Statement, verdict, a bar that sticks to the top ("The paper's six results: 2 weaker, 4 not in the Lean") and opens, then the paper |

**I recommend V1.** The page has one thing the network checked and a great deal it did not. V2
puts the paper and an AI system's labels on the first screen and the only checked object 5,800 px
down, which is the mistake the reader test caught in round 3 in another form (the reader could not
find what the network vouches for). V2 also costs the paper column 130 px to the rail, and its
labels wrap more (worst row 63 px taller than its paragraph). V1 is not paper-first: the paper
starts half a screen below the fold on a desktop and three and a half screens down on a phone.
What V1 puts above it is only what a reader must know before reading labels: what is claimed, by
whom, and how much of the paper the Lean has.

Worth taking from V2 into V1 if the owner wants the paper higher on the phone: the sticky bar.
It is built and costs one line of screen.

## What changed, finding by finding

**A1. Lean is never clipped.** Statements wrap with a hanging indent (`_build/r4.py`,
`lean_lines`); a statement now ends at the `:=` that starts its proof, not at the first `:=`, so
the five statements that ended at `let …` are whole. 0 clipped boxes on every page at both widths.

**A2. The network's claim is whole, where it is made.** The head's right column is a box with the
network's Lean statement open, the line that proves it, and directly beneath the definitions it
stands on (`Opn.IsChoosable`, `Opn.choiceNumber`; `Opn.tau`) with the caveats (colours in ℕ, lists
of exactly $k$, an infimum that is 0 when no $k$ works) and a link to each file. On 964 the box
holds both statements. These Lean texts are stand-ins, and the page says so in a strip at its top.

**A3. The labels no longer overclaim.**
- Theorem 1.1 is "Not in the Lean", with "No Lean statement says this. Its upper half, for
  $r \leq m$ only, is Proposition 2.1 below." It is not counted as a partial success.
- Step counts count only "as the paper has it": Corollary 1.2 reads "0 of 2 as the paper has
  them; 1 proved another way; 1 weaker", Proposition 2.1 "3 of 8 …; 2 not in the Lean; 2 proved
  another way; 1 differing both ways".
- A step with another construction is labelled "Proved another way", never "In the Lean".
- Generality that changes nothing (0 allowed; a bound proved for all graphs) gives the label "As
  the paper has it" and, inside, the words "Stated a little more generally in the Lean. Nothing
  changes."

**A4. One vocabulary.** Eleven labels, defined in one list (`LEGEND`), produced by one function
(`status`). The legend beside the paper's title shows every label the page uses. "Another route"
and "Done another way" are one label, "Proved another way". The paper's theorem on 964 is "In the
Lean without a name". Every label is a word; the shape beside it is 12 px and secondary. The
coloured rules down the paper's left edge are gone.

**A5. Counts come from one place** (`facts()` in `_build/r4.py`), with assertions:
- 753: "two in a weaker form … four not at all" is one sentence, used once; the head says "it has
  two, both in a weaker form".
- "The paper's own text, complete … Four passages with no Lean are folded shut".
- 964: 592 files = the main file + 174 by the same authors + 417 of BoundedGaps (asserted).
  The cited theorem's proof is 173 files and 16,093 lines; the opened table sums to exactly that
  (asserted); the six unimported files are named separately and are not in the 173.
- 753: 24 statements and definitions; "Two of them (`alon_prop_2_1`, `erdos_753`) are listed
  under two passages each and counted once". The no-write-up page's headings sum to 24.
- "Every step is in the Lean" is gone; the sentence is derived from the labels: six as the paper
  has them, three proved another way, one without a name.
- The other comparisons listed are older than the one shown, and are marked "(placeholder)".

**A6. What was read, said beside the claim.** On 964, §1 opens with two boxes side by side:
"Checked by the network" (592 files rebuilt, every proof re-checked, no hypothesis on the two
statements) and "The drafter's reading, not checked by anyone" (two of 173 files read in full,
the rest described from file names, BoundedGaps not read). The same pair is repeated inside the
panel under Theorem 1. The bar draws only the two measured parts to scale, the black block is
labelled in a key beneath, and what is not drawn is listed in words.

**A7. Facts.** 964: "copied their Lean byte for byte, apart from three recorded patches to a
library by other authors"; the import record link says it lists them. 753: "one file from the
authors' repository, Apache 2.0". Authors: "Aristotle (Harmonic), an AI system, and Matteo Del
Vecchio"; "Daniel Chin with three AI systems: Aristotle (Harmonic), Gemini and Antigravity".
Placeholders are marked as such.

**B. Plain words.** "This proof was imported. The network did not find it." Gate became "the
network's checker"; replayed, "re-checked"; mapping, "comparison"; mapper, "drafter"; group,
"passage" or "heading"; node, "statement"; "Source held", "its source file is kept here"; "as a
term", "without a name"; "Lean only", "Only in the Lean"; "not measured", "lines not counted".
§3 has "Words used on this page" (seven entries). The program's checks on the comparison are
headed "Bookkeeping a program checked. This says nothing about whether the comparison is right."

**C. In the paper column.** The abstract is labelled and in normal contrast. A paragraph is broken
at the sentence where a new step starts, so a label sits beside its own passage and there are no
a/b/c marks in the text. A label is one or two lines; on a desktop it opens over the label column
without moving the paper (`753-label-open-1440.png`), on a phone it is a one-line box under the
passage that opens in place. The Lean under 964's cited theorem is a blue-headed panel that says
"From the Lean. Not part of the paper."

**Redundancy removed.** The network's statement appears once. The "what is claimed in the end"
section, the "where the Lean goes another way" list, the three-box row, the mapper's notes under
the change table, the step table on 964 and the outline of all groups are gone; what they said is
in the labels beside the passages.

## Reader findings I did not act on, and why

1. **Blank space beside tall side notes is reduced, not zero.** The legend beside the title is
   45 px taller than title, author and abstract on 753 and 68 px on 964, and four rows on 753 are
   up to 31 px taller than their paragraph where two or three labels sit beside one short
   sentence. Removing it entirely needs the labels out of the row grid (placed by script), which
   the no-JavaScript rule argues against.
2. **The phone page is still 14,600 px on 753.** The notes no longer cause it (each is one line);
   the paper does. The four folds are the only shortening I would defend.
3. **The site footer's motto** is left, as instructed.
4. **Three statements of 964 are still not shown** (the definitions `tau`, `R_set` and the
   statement of Theorem 1 live in `Basic.lean`, which the pilot did not hold). One box on the page
   says so. The real page has the file.
5. **The Lean statement of a weakened result still appears in two places** (its label, and its
   line in §1), both closed by default. The §1 line needs it beside the change table.
6. **No V2 of 964.** One variant pair was asked for; 964's short paper would make V2 look better
   than it is.
7. **The legend stays open.** It could be a closed line; the reader's complaint was labels missing
   from it, and an open legend answers that at a glance.

## Still wrong or unproven

- Every label rests on hand data where the record has no field (design-notes.md lists each).
- The label that opens over the column covers the labels beneath it until closed.
- Not tested: dark scheme, print, a screen reader, a browser other than Chromium, a second reader.
