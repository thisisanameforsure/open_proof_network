# Design notes: the page for a proof that has a write-up

Mockups only. Static HTML built by scripts in `_build/` from the two pilot records, the papers'
TeX and the Lean. Open `index.html` for links. **The current design is `round5/`**, built by
`_build/r5.py` after two reader tests (of rounds 3 and 4). Rounds 1 to 4 are kept as they were.

## Round 5 in brief

- **The first screen is two zones.** "Checked by the network" (the statement or statements, the
  proving line, the definitions, the facts a program established) and "Read by the drafter. Not
  checked" (the commentary notice first, then the verdict and the results). Nothing of the
  drafter's is in the first or above the notice; the measuring script asserts it. The caveats on
  the definitions are a curator's note in the not-checked column.
- **The headline says what the Lean says**, quantifiers included, and under it: "In words. The
  Lean in the box below is what was checked."
- **Names never collide.** The network's statement is `Opn.erdos_753` in the mockup; the authors'
  are written `Erdos753.…`. *The real intake should not let a network statement share a short
  name with an authors' declaration* (the pilot's did: `erdos_753` twice, with the proof citing a
  third, `erdos_753_negation`).
- **Labels are words with no shapes**, thirteen in all, from one function. "Stated, not used" and
  "Not stated in the Lean" are new. A label's reason sits on its line.
- **Counts come from `facts()` and from the labels actually drawn**, with assertions.
- **The label column is placed by a small script**: an opened label pushes only the labels below
  it; rows are exactly as tall as their paper text.
- **964 has two tops**; I recommend the paper's theorem leading on this page (see
  `round5/critique.md`).

The sections below were written for round 4 and still hold except where this list says
otherwise: decision 2 (the claim box in the head) is now the checked zone; decision 3's
vocabulary is thirteen labels without shapes; decision 7 (a label opens over the column) is
replaced by the label column; the legend is above the paper, not beside its title.

## The design in one paragraph

The first screen says what is claimed and by whom. On the left: the statement in words, "This
proof was imported. The network did not find it.", one line of verdict, and the paper's numbered
results one per line with a label each. On the right, in a ruled box: the network's own Lean
statement, whole, the line that proves it, the definitions it stands on with their caveats, and
the sentence that the network vouches for this and nothing else. Below that everything is
commentary and says so once. Then the paper, complete, from its source. Beside each passage is a
one-line label ("As the paper has it", "Weaker than the paper", "Proved another way", "Not in the
Lean" …) that opens to the Lean statement and what was compared, without moving the paper.
Passages with no Lean are folded shut and say so; Lean with no paper (964's proof of the cited
theorem) is a panel marked "From the Lean. Not part of the paper."

## Decisions taken, and why

1. **The paper is the spine.** Round 1 tried a ledger and a map; only the spine is
   document-first.
2. **The claim comes before the commentary (top variant V1).** The network's Lean statement and
   its definitions are open on the first screen. A paper-first top (V2, `round4/753-v2.html`)
   puts the paper at y = 615 and the only checked object 5,800 px down. See `round4/critique.md`
   for the comparison. *This is a recommendation; the owner asked for document-first and may
   prefer V2.*
3. **One vocabulary of eleven labels, from one function.** `status()` in `r4.py` decides every
   label; `LEGEND` defines each in a sentence; the legend on the page lists exactly the labels
   that page uses. A label is always words. The 12 px shape beside it is secondary.
4. **Only "as the paper has it" counts as done.** A weaker statement, another construction, or a
   two-way difference is named, not counted. A result with no Lean statement is "Not in the Lean"
   even when another result covers half of it; the words say which half.
5. **Every count is computed once** (`facts()`), with assertions that the parts sum to the totals
   the sentences state.
6. **Lean is wrapped, never clipped.** Hanging indent; a statement is shown whole; its proof never.
7. **The paper column is never pushed apart by default.** A label is one or two lines. On a
   desktop it opens over the label column. On a phone it is a one-line box under its passage and
   opens in place.
8. **A paragraph is broken where a new step starts**, at a sentence boundary, so each step sits
   beside its label. The page says the words are the author's and those breaks are not.
9. **Headline differences are a change table**: the paper / the Lean / what the change costs.
   One closed line per weakened result above the paper, opening to the table and the Lean
   statement.
10. **What a machine checked and what a reader guessed are shown as two boxes side by side**
    wherever both are in play (964: the head of §1 and the panel under the cited theorem).
11. **Unsigned is a state of everything below the claim**, said once: "Commentary. Unverified
    until a person signs it."
12. **Plain words, defined once.** "Words used on this page" in §3 defines Lean, the network's
    checker, the network's statement, imported, comparison and drafter, steward, axioms. The
    page does not say gate, replay, node, mapping, group or term.
13. **No write-up is the same page with an empty slot.**
14. **No JavaScript is needed** except KaTeX and a ten-line script that sets a too-wide display
    formula smaller. Disclosures are `<details>`.

## Open choices for the owner

1. **Top: V1 (claim and verdict in one screen, then the paper) or V2 (paper first)?**
   *Recommend V1*, optionally with V2's sticky results bar on the phone.
2. **Fold passages with no Lean, or show them open?** *Recommend folded* when the passage is at
   least eight source lines; every numbered statement stays visible.
3. **Break paragraphs at steps, or keep them whole?** *Recommend breaking* (both pilots now do).
   The alternative needs marks inside the author's text.
4. **A label opens over the column (desktop), or pushes the page down?** Over the column keeps
   the paper intact and hides the labels beneath until closed. *Recommend over the column.*
5. **A formula too wide for a phone: set smaller, or scroll in its box?** The pages set it
   smaller (down to 0.67 on 964). *Recommend smaller*, with a floor, and scrolling below the
   floor with a visible cue.
6. **Own page, or a section of the problem page?** *Recommend own page.*
7. **Is the paper's author told before an unsigned AI reading of his paper is public?**
   *Recommend yes.* Policy, not layout.
8. **Which comparison is shown?** The newest signed, else the newest; the rest listed. *Recommend
   as mocked.*
9. **Keep "what the change costs"?** *Recommend yes*; it is the drafter's judgment and sits under
   the commentary notice.
10. **Citation labels.** *Recommend* numbering references in bibliography order and accepting
    that they differ from the PDF where the paper's style computes labels.
11. **Who may sign, and what the banner says when the signer is the paper's author.**
    *Recommend* a distinct phrase for that case.
12. **964: which statement leads this page, the paper's theorem or the root (density)?**
    *Recommend the paper's theorem on this page*, with the root kept as density everywhere else.
    Both are built (`round5/964.html`, `round5/964-root-first.html`).
13. **The site footer says "Every result checked by Lean" on a page that is mostly commentary.**
    It was left alone as instructed. Either the footer changes on pages with a not-checked zone
    ("Checked by Lean where this page says so"), or it stays and the fence carries the
    distinction. *Recommend changing it on these pages*: the reader met the motto last, after
    being told most of the page was unchecked.
14. **The label column needs a script** to let an opened label push only the labels below it.
    Without it the page still works and an opened label pushes the paper. *Recommend accepting
    the script*; it is 25 lines and progressive.
15. **Is the sentence explaining why the one-line proof is accepted allowed inside the checked
    box?** It is a person's explanation. *Recommend keeping it there*, worded as a fact about the
    definitions, or moving it to the curator's note if the box is to be programs only.

## What the page needs that the record and products do not give

Everything here is hand-written in `_build/r4.py` or `_build/lib.py` and marked as a gap.
Field names are proposals.

### "Partly formalized", "absent", "a different route"

The page needs all three, as words inside a label, and needs two of them as labels.

- **Partly formalized.** Needed as a fact, not as a label: the reader test showed "In part"
  double-counts. Proposed: `groups[].coverage: full | part | none` replacing `formalized`, plus
  `groups[].covered_by` (a group id) so the page can say "its upper half is Proposition 2.1".
- **Absent.** Label "Not in the Lean". Needs `groups[].absent_because` (one sentence).
- **A different route.** Label "Proved another way". Needs `groups[].route` (one sentence) and a
  rule for when it is the label and when it is a remark under "Weaker than the paper"
  (`groups[].route_is_main: bool`, or let the stronger label win).

### The rest

| Need | Why | Proposed field or source |
|---|---|---|
| A curator's note per definition, kept apart from the definition | Round 5 moved every caveat out of the checked box. The page needs the note as its own field with an author, not as a comment in the Lean file. | `defs/<name>.yaml`: `note`, `note_by`, and the question it answers ("is this the paper's $ch(G)$?") |
| A reason for every label that is not "as the paper has it" | Shown on the label's own line (absent results, "the Lean says more"). | `groups[].why` (one sentence), which subsumes `absent_because` |
| Which result a weakened step belongs to | The assembly of a weakened proposition inherits its label. | `groups[].states: <group id>` when a group's member is another group's statement |
| A name for the network's statement that cannot clash | The pilot had `erdos_753` twice. | intake rule: network statements live in their own namespace |
| The files of an import, sorted into used and unused, with counts | 964's 598 = 592 + 6. | import attestation: `files_total`, `files_built`; module index with `imported_by_root: bool` |
| What the drafter read, per group, as counts | "two in full, one in part, 170 from file names". | `groups[].read: {full, part}` beside `basis` |
| The definitions a network statement stands on | The claim box. The reader found them on neither round 3 page. | product: the `defs/` files a `Statement.lean` imports, in order; a one-sentence `caveat` per definition (a comment convention in the file, or `defs/<name>.yaml`) |
| The network's statement compared with the authors' final theorem | The one comparison that touches what the network vouches for. In neither record. | a required comparison with `member: {node: <root>}` |
| A statement that is only an expression | 964's paper theorem: "In the Lean without a name". | `members[].term`, or a node id as the member |
| A short line per group | The results list and each label's second line. | `groups[].short` (80 characters) |
| Which comparisons lead, and the change in a few symbols | The change table. | `differences[].headline`, `document_term`, `lean_term`, `cost` |
| Whether a difference matters | "0 is also allowed" must not read "the Lean says more". | `differences[].material: false` |
| What a difference compares against | 964's difference 3 is filed on one passage and compares with another. | `differences[].against` |
| "Compared and found the same" | Ten of 964's sixteen. | rename `differences` to `comparisons`; allow `equal` in the brief |
| Where a result's proof is in the paper | Folding. | `groups[].anchor.proof_lines` |
| A top-level verdict | The head line. | `summary` on the record |
| Authors of the Lean, each a person or an AI system; origin; licence; patches | The import sentence and its link. | `import.yaml`: `authors[].kind: person | ai-system`, `origin` in words, `patches[]` with a count the page can state |
| Permission to show the paper's text | "shown with its author's permission". | source record: `text_shown_by: licence | permission` |
| The statement of every declaration, pretty-printed | Cutting the source at `:=` broke on `let`; and three of 964's statements are in a file the pilot did not hold. | `declarations.json` `statement`, for every module of the import |
| Unused declarations | "Stated in the Lean, and then used by nothing." | derive from `declarations.json` `uses` |
| Sizes | 964's bar and panel. | lines per declaration and per module in the index; per-group totals in the grouping product; the import's file count |
| How well the drafter knows a group | "guessed from file names". | `groups[].basis: read | read-in-part | names-only` |
| Titles that are the drafter's | 964 has no numbered result. | `groups[].title_from: document | drafter` |
| The Lean's own comments that overstate | The "Caution" line. | `members[].note` |
| A group that is only a heading; kinds for a statement and a proof step | The gate refuses an empty parent; both are `paper-item`. | allow it; kinds `statement`, `proof-step` |
| Mathlib and third-party steps | Hall's theorem; BoundedGaps. | `members[].external` |
| Which comparison the page shows, and why | "None is signed, so this page shows the newest." | the grouping product: `shown`, `shown_because` |

The page should not take group ids (they follow TeX labels: `c11` is Corollary 1.2) or raw line
numbers as reader-facing text.

## TeX to HTML: what the converter had to handle

The site may not run TeX. `_build/lib.py` does the conversion; mathematics is left for KaTeX.

**Both papers**

- Comment lines, which must not become text and must not shift line numbers.
- `\title`, `\author`, `\thanks`, `\address`, `\date`, `\maketitle`: read for the title block.
- `abstract` (shown with a label).
- Theorem environments declared by `\newtheorem`: printed name, shared counters, numbering
  within sections or not. The printed number is computed and is not the label.
- An optional argument on a theorem (an attribution).
- `\label`, `\ref`, `\Cref` (which prints "Theorem 1").
- Paragraphs from blank lines; `\noindent`; `\,`; `~`.
- Inline `$…$`; display `$$…$$` and `\[…\]`; several displays in a row.
- `equation` with a label: numbered through the paper, rendered with `\tag`.
- `align*`: turned into `aligned` inside a display.
- `{\em …}`, `{\bf …}`, with mathematics inside, and `{\bf Proof}`, `{\bf Case 1:}` as headings.
- Accents `\H{o}`, `\'a`, `\"a`, `{\i}`; TeX quotes.
- `$\Box$` as an end-of-proof mark.
- `\section`.
- Citations: `\cite{key}` numbered by `\bibitem` order; `\cite{key}*{extra}` and labels from an
  amsrefs `.bbl`, which had to be parsed.
- `thebibliography`; `\bibliography{refs}`.
- Preamble macros used in mathematics (964 defines about 25 and uses two): passed to KaTeX.
- Old infix forms: `{a \choose b}`, `{\cal F}`, `<<`, `~~for~~` inside mathematics.

**Needed by the page, not by TeX**

- Placing a group's quotation, with white space normalised; never inside a formula.
- Breaking a paragraph at the sentence that holds a group's quotation, and not inside a formula.
- Keeping punctuation with the inline formula before it.
- Fitting a display formula to a narrow column.
- Source line numbers for every block.

**Not handled, because neither paper has it:** figures, tables, footnotes, lists, `proof`
environments, `\eqref`, numbered `align`, `\input`, user macros with arguments in text,
`\texttt`, `\url`, several authors with addresses. The converter should refuse an unknown
construct by name.

## If the first version had to be half the size

Keep: the head with the claim box (statement and definitions); the import sentence; the
commentary notice; the results list; the paper with one-line labels and folds; §3 reduced to who
drafted, signed or not, the file, and the words list.

Cut, in this order:

1. The change table: show the drafter's "paper says / Lean says" cards under each label.
2. Step counts under each numbered result.
3. 964's bar; keep the two boxes and the panel's one shut line with its counts.
4. Paragraph breaking: labels sit beside whole paragraphs, in text order.
5. Opening a label over the column: let it push.
6. "Used by nothing", cautions on the Lean's own comments, "stated a little more generally".
7. The no-write-up state beyond a sentence and a flat list of headings.

That version needs `coverage`, `short`, `route`, the definitions under a statement and the proof
line range beyond what the record has now.

## What is not real in the mockups

- That the network's definitions "unfold to the authors'" (the reason given for the one-line
  proof) is my stand-in for whatever the real statements do; the F35 probe says only that a
  restated statement is proved by naming the authors' theorem.
- What BoundedGaps is, who made the three patches and how many files they touch are as the
  round 5 brief gave them.
- The network's statements and definitions in Lean (`Opn.erdos_753`, `Opn.choiceNumber`, `Opn.IsChoosable`,
  `Opn.tau`), the curator's notes, the statement id `erdos-964--every-rational`, every link target, the commit in the
  footer, the other comparisons, and the signer are placeholders. Each round 4 page says so in a
  strip at its top.
- `753-empty.html` pretends the network found 753's proof. Its contributors and dates are invented.
- 753's paper year is 1992 here (the F35 spec); the Lean file's header says 1993.
- "Three recorded patches" on 964, "one file from the authors' repository" on 753 and which
  authors are AI systems are as the round 4 brief gave them; I did not check them against the
  import records.
- 964's file and line counts are the pilot's count of files and lines, not a built index. 417 and
  592 are from the F35 probe.
- Nothing was compiled for these pages. Every label is the pilot drafter's unverified reading,
  adjusted by the hand data listed above.
- Not tested: dark scheme, print, a screen reader, a browser other than Chromium, a second
  reader test.
