# Round 1: three layouts, looked at and judged

Screenshots: `a-1440.png`, `a-390.png`, `b-1440.png`, `b-390.png`, `c-1440.png`, `c-390.png`
(full page), `c-c11-*.png` (C with Corollary 1.2 selected). Files beginning `_` are the viewport
slices. Measured with Playwright: `scrollWidth == clientWidth` at 1440 and at 390 on all
three (no sideways scroll); 0 KaTeX errors; page heights at 1440 / 390: A 9,929 / 17,164 px,
B 6,299 / 11,245 px, C 2,033 / 4,272 px.

All three share the same head: the statement, one sentence saying whose mathematics and whose Lean
and that the network imported it, a three-step "who claims what" row, then the verdict (a lead
paragraph, the Lean's final theorem, a count line and a six-cell strip of the paper's numbered
results).

## Shared defects (all three)

1. **The ten-second answer is below the fold.** The six-cell strip, which is the answer, starts
   at y = 1,090 on a 1,000 px screen; the 40 px headline and the lead paragraph push it down.
   The lead paragraph does say it in words, but a reader has to read five lines.
2. **The weakening of Corollary 1.2 is not unmissable.** It is a strip cell with small grey
   words and, further down, one card among many. The notes ask for differences 5, 6 and 9 at the
   top, stated symbol by symbol. Nothing on the page shows "every n" against "some n ≥ N".
3. **The network's own statement is named but never shown**, and nothing compares it with the
   authors' final theorem (the record has no such entry; notes (d) 11).
4. The "in part" and "weaker" marks are too alike at 11 px; the words carry it, the shapes do not.
5. A strip cell wraps "($r \leq m$ )" badly.

## A. The paper as the spine, Lean in the margin

- **Document-first: yes.** It reads as the paper. The theorem and, on demand, its Lean statement
  sit side by side, which is the comparison a mathematician wants.
- **Not formalized is plain** where it is folded ("Case 2 … 123 lines of the paper, not in the
  Lean"), but the hatch is too faint and reads as a disabled control.
- **Defect: the margin breaks the paper.** A note taller than its paragraph opens a white gap in
  the text (500 px under Proposition 2.1 with its two differences open, 150 px under each
  not-formalized item, whose note only repeats the theorem in other words). The reader came for
  the paper and gets holes in it.
- **Defect: 24 notes of equal weight.** Plumbing ("Bookkeeping for the choice number") speaks as
  loudly as Corollary 1.2.
- The little square where a quote starts reads as a stray bullet inside a theorem; with three
  notes on one paragraph nothing but hover says which square is whose, and hover does not exist
  on a phone or on paper.
- **Phone:** works, no sideways scroll, but 17,000 px: every note is a full card between
  paragraphs.
- **No paper yet:** the layout has no spine and so no page. It needs a fallback.

## B. The ledger

- **Best comparison of statements**: paper and Lean in two columns under each item.
- **Not document-first.** The paper is cut into quotes; a step shows eight words and an ellipsis.
  A reader who knows the paper sees fragments of it, in boxes.
- The first screen of the ledger is two definitions and a bookkeeping row (paper order), so the
  headline is three screens down. Plumbing rows have the weight of theorems.
- Every difference card is open: the page is a wall of "The paper says / The Lean says".
- **Phone:** good; the two columns stack naturally.
- **No paper yet:** the best of the three. Drop the paper column and it is a list of groups with
  their Lean. This is the fallback A needs.

## C. The map first, one item at a time

- **Best ten-second answer once reached**: the whole paper as 24 lines with marks, on one screen,
  and it shows the shape of the gap (Case 2 and all of Section 3 are dotted).
- The pane is focused and wide enough for the statements.
- **Defects:** every item but one is hidden, so the page cannot be searched, printed or read
  top to bottom, and on a phone the map is 1,000 px of list before any mathematics, with a jump
  down and a "back to the map" link for every item. The paper never appears as a paper.
- Long step titles wrap to three lines in a 390 px rail.
- **No paper yet:** works (the map becomes the Lean's own outline).

## Verdict

A is the direction: it is the only one that is document-first. It takes from C the idea that the
whole paper's coverage must be visible at once (a compact outline, not hidden content), and from
B the two-column statement comparison for the few differences that matter and the plain list of
groups as the page when there is no write-up. To fix in round 2:

1. Strip and the two weakenings on the first screen; smaller headline.
2. The weakenings as a wide comparison: the paper's statement in rendered mathematics, the Lean's
   as code, and each change named as "the paper: every $n$ / the Lean: some $n \geq N$".
3. Margin notes one or two lines by default, so the paper is never pushed apart unless the reader
   opens something. Do not repeat a theorem's statement in the note beside it.
4. Letters, not squares, where two or more notes point into one paragraph; nothing inside a
   theorem statement.
5. Plumbing as one quiet line with a count.
6. A stronger, labelled fold for stretches of the paper with no Lean.
7. The network's statement shown, with the line that proves it.
8. A coverage outline of the whole paper that stays on the page (not a hide-and-show pane).
9. The states the brief lists: signed, a second mapping, no write-up yet.
