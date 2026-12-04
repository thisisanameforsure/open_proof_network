# Round 2: the paper as spine, fixed, with the states

Pages: `page.html` (mapping unsigned; the Corollary 1.2 comparison open), `signed.html` (signed by
a steward), `empty.html` (a proof found on the network with no write-up yet). Full-page
screenshots `page-1440.png`, `page-390.png`, `signed-*.png`, `empty-*.png`.
Measured: `scrollWidth == clientWidth` at 1440 and 390 on all three; 0 KaTeX errors; `page.html`
is 7,801 px at 1440 (round 1's A: 9,929) and 15,215 px at 390 (17,164).

## What round 1's critique asked for, and whether it is there

| Asked | Now |
|---|---|
| Strip and weakenings on the first screen | The count line and the six-cell strip end at y = 900 on a 1,000 px screen. The comparison of Corollary 1.2 starts at y = 1,080: one scroll. |
| The weakenings as a wide comparison, change by change | Yes: the paper's corollary in rendered mathematics beside the Lean theorem as code, then a three-column table (the paper / the Lean / what the change costs). "for every $n$" against "for some $n \geq N$, whatever $N$" is now the largest type in the block. |
| Short margin notes | Yes. A note is a mark, its words, a title (steps only) and one closed disclosure. The 500 px hole under Proposition 2.1 is gone; the worst gap left is about 120 px where three steps share a short paragraph. |
| Letters where notes share a paragraph | Yes (a, b, c in the text and on the notes). **Bug:** the notes are in record order, the letters in text order, so one paragraph reads a, c, b down the margin. |
| Plumbing quiet | Yes: "Lean only · Relabelling the vertices · 3 lemmas", one dotted line, opens to plain-language statements. |
| Labelled fold | Yes: "Case 2: $r > m$, the splitting argument. 123 lines of the paper. Not in the Lean. Show the paper's text". Section 3 reads as two statements and two folds, which is the truth about it. |
| The network's statement | Yes, with the one line that proves it and the sentence "the network vouches for this statement and for nothing else on this page". |
| Whole-paper outline | Half. It is a closed disclosure in §3. The strip now carries a row of small marks per result ("6 of 8 proof steps"), which shows Case 2 missing without opening anything. |

## Against the design intent

- **Ten seconds.** On a desktop, yes: "none as the paper states it: 2 in a weaker form, 1 in part,
  3 not at all" and the strip are on the first screen. On a phone, no: the first screen is the
  statement and the import sentence, and the count line is two screens down, below the three
  "who claims what" entries. The head needs one line of verdict.
- **The weakening of Corollary 1.2.** Unmissable once §1 is reached. It is also said in the strip
  ("some large $n$, bound $n^{1/2+c}$") and in the margin beside the corollary itself, which links
  back to the comparison.
- **Plumbing out of the way.** Yes. No tactic proof appears anywhere; Lean statements appear only
  when a disclosure is opened, except in the one open comparison. Seven bookkeeping lemmas take
  three lines of margin.
- **Imported, not the network's.** Said in the first sentence in bold, in the three-part row, in
  the margin (attestation, import record, licence) and again where the network's statement is
  shown. Probably once too often; the margin and the row overlap.
- **Unsigned commentary.** The banner is a dashed box with a dashed ring when unsigned and a
  solid one with a filled ring when signed; the words carry it. It sits above §1, so everything
  below it is covered by it. Good.
- **Routes.** Missing. The notes' section (b), where the Lean proves a step another way (counting
  for probability, $r = m$ for the paper's $m$ and $r$, Hall's theorem for the cliques), shows only
  inside closed summaries. A mathematician checking the map would want these flagged, because
  they are where he would otherwise think the Lean had misread him.
- **Phone.** Works: notes become an indented list under each paragraph, the change table becomes
  labelled pairs, code scrolls inside its own box.
- **No write-up yet (`empty.html`).** The page keeps its three parts, and the write-up part says
  "None yet" with a hatched cell; §2 shows a dashed slot ("No write-up yet … Write this proof up")
  above the Lean in collapsible groups. It still makes sense. Defects: the slot's hatching is
  ragged; the demo's group titles ("Corollary 1.2") are the paper's, which is wrong for a page
  that claims no paper exists.

## To fix in round 3

1. One verdict line in the head, for the phone's first screen.
2. Notes in text order.
3. A mark and a section for "proved another way".
4. Inline mathematics followed by a comma wraps the comma to the next line ("$e$ , unless"): keep
   the punctuation with the formula.
5. Slot hatching; demo titles.
6. §3: only "Not signed." should be bold.
7. Trim the repetition between the margin of the head and the three-part row.
8. The 964 page, which tests the other extreme.
