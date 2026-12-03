# Round 3: the chosen design on both pilots

Pages: `753.html` (unsigned), `753-signed.html`, `753-empty.html` (no write-up yet),
`964.html`. Screenshots at both widths beside each; `964-theorem1-open-*.png` has the Lean under
the cited theorem opened. Measured on all four: `scrollWidth == clientWidth` at 1440 and at 390;
0 KaTeX errors. Heights at 1440 / 390: 753 8,416 / 16,133 px; 964 6,806 / 13,634 px.

## What changed since round 2

- One verdict line in the head ("The Lean proves less than the paper. None of the paper's six
  numbered results is in the Lean as stated…"). It is on the first screen of a phone.
- Margin notes follow the order of the text.
- "Another route" is a tag on the note and a short list in §1 ("Where the Lean goes another way").
- Punctuation stays with the formula before it.
- The signer in the signed state is a placeholder name. Round 2 had put the paper's author there,
  which a mockup must not do.

## What 964 forced

1. **A fold on the Lean's side.** In 753 the paper has passages with no Lean, folded shut in the
   paper column. In 964 the Lean has 179 modules with no paper: a full-width row under Theorem 1,
   shut, saying "The Lean proves this cited theorem. 179 modules, 16,637 lines of Lean, and a
   third-party library beneath them. The paper has none of it." Opened, it is a table of the
   mapper's sixteen families with module and line counts and a column saying how well the mapper
   knows each ("guessed from file titles" for fourteen of them).
2. **A picture of where the lines are.** Two bars: the paper (59 lines of its own argument, 8 of
   the cited theorem) over the Lean (1,570 lines, then 16,637, then a hatched library that was not
   measured). It says in one look that the paper's argument is a sliver of the Lean.
3. **Paragraphs broken at steps.** The paper's main paragraph is 42 source lines and five steps.
   With letters it was five notes stacked beside the first five lines. The converter now breaks a
   paragraph at the sentence where a new group starts, so each step sits beside its note. The
   words are unchanged; the line breaks are not the author's. 753 keeps whole paragraphs and
   letters. This is an open choice.
4. **A step table instead of a strip.** The paper has no numbered result of its own, and eleven
   step titles do not fit in cells.
5. **Two statements at the end.** The Lean's named final theorem is the density statement; the
   paper's theorem exists as a one-line term. The page shows both network nodes, each with the
   line that proves it.
6. **Three status words the 753 page did not need:** "Cited by the paper; proved in the Lean",
   "Done another way", "Stated, not used".

## Against the design intent

- **Ten seconds.** 753: the verdict line and the strip are on the first desktop screen; the
  verdict line is on the first phone screen. 964: the verdict line says the paper proves more
  than the headline; the count line and the bars follow.
- **The weakening of Corollary 1.2.** Head line, strip cell, an open comparison with the change
  table as the first thing in §1, and the margin beside the corollary.
- **Plumbing.** 753: three dotted one-line notes for seven lemmas. 964: one closed row for
  16,637 lines.
- **Unsigned.** The dashed banner sits above everything the mapping says. In 964 the fold adds
  its own caution, because most of what it lists is a guess.
- **Imported, not the network's.** First sentence, the three-part row, and the closing line under
  the network's statement ("The network vouches for this statement and for nothing else on this
  page").
- **No write-up yet.** The slot is a dashed box with two actions; the Lean is six collapsible
  groups.

## Still wrong, or not done

- The step and status marks rest on hand-written data wherever the record has no field
  (design-notes.md lists every one). A page built from today's record alone would show longer
  text and coarser marks.
- The network's statements shown in Lean are stand-ins written for the mockup. So is the node id
  `erdos-964--every-rational`.
- The margin still leaves gaps of up to about 120 px in the paper column where several notes
  share a short paragraph (753, proof of Proposition 2.1).
- A 16,000 px phone page. The folds help; a "jump to the next difference" control would help
  more and is not built.
- The hover highlight between a note and its passage (round 1) was dropped in favour of letters
  and row alignment. Nothing on the round 3 pages needs JavaScript except KaTeX.
- Dark scheme: the mockup uses only the site's variables, so it should follow, but it was not
  screenshotted.
- Not checked with a screen reader. The marks carry their words as text; the bars carry labels.
