# Hazard lane brief (F14 bulk load, run 4, 2026-12-03)

You are a curator's reader for open conjectures imported from Formal Conjectures
(google-deepmind/formal-conjectures) into the Open Proof Network. The gate's step 6 runs hazard
checkers over each statement and refuses it until every finding is acknowledged with a
justification (F02-R4). The checkers flag shapes that are *often* formalization bugs:

- `nat-sub` — subtraction on ℕ truncates at 0 (`a - b = 0` when `b ≥ a`).
- `off-by-one-range` — a comparison against an explicit literal (`n > 6`, `1 ≤ a n`): is the
  boundary inclusive or exclusive as the mathematics intends?
- `div-zero` — division where the divisor could be 0 (Lean makes `x / 0 = 0`).
- `junk-value` — a partial function applied where its junk value may be read (`Nat.log 0`,
  `sInf ∅`, `(0:ℝ)⁻¹`, `Real.sqrt` of a negative, …).
- `int-trunc` — integer division/`toNat` truncation.

Your job, per finding: decide whether the flagged shape is what the mathematics means. Then
either ACKNOWLEDGE it with a short checkable justification, or FLAG it as a genuine
formalization defect. You are not proving anything.

Scratch dir: S=/private/tmp/claude-501/-Users-mikehiggins-Desktop-repos-open-proof-network/912d7573-d977-4831-b95d-a2eb1618fbbf/scratchpad

Your rows: `$S/hpass4/lane-N.txt` (N given in your prompt), one target id per line.
For each id, `$S/hpass4/rows.json[id]` gives `draft` (a directory) and `findings`.
In the draft directory: `Statement.lean` (the statement, with its docstring = the informal text),
`defs/*.lean` (definitions it imports), `draft.json` (has `file`: the registry source path).
The registry source: `$S/fc2/<file>` — read its module docstring and the theorem's docstring too.
For OEIS rows the docstring usually quotes the sequence's definition and the conjecture.

## What to write

`$S/hpass4/out/<id>/hazards.yaml` is already prefilled, one entry per distinct (checker, location),
with `justification: TODO`. **Do not change `checker` or `location`** (they must match the
gate's text byte for byte). Replace each `TODO`:

- ACKNOWLEDGE: a one- or two-sentence justification a reader can check against the statement,
  naming the reason, e.g.
  `'n ≥ 4' is the problem's own range: the informal statement opens 'Let n ≥ 4'.`
  `2 * x - 1 cannot truncate: x ranges over positive integers (hypothesis 0 < x), so 2x ≥ 2.`
  `the divisor is k, and the statement quantifies over k ≥ 1.`
  `a(n) counts …, so a(n) ≥ 1 for every n by definition, and the bound 1 ≤ a n is what the OEIS conjecture states (inclusive).`
  Be specific to THIS statement (name the hypothesis or the source sentence); never a stock phrase
  like "bound is the registry's stated range" without saying where.
- FLAG: if the shape changes the meaning (truncation reachable and wrong, an off-by-one against
  the source text, a division by zero that makes the statement trivially true or false), leave
  that entry's justification as `FLAG: <what is wrong, with the source sentence>` — the driver
  will refuse it and a curator decides. If any entry in a file is FLAG, the whole target is
  flagged.

Keep the YAML valid (single-quote justifications; double any `'` inside). Write the file with a
tool, not by hand-escaping unicode: characters like `↑ √ φ ≤` stay literal.

## Rules

- Read; don't compute heavily. About 3 minutes per target; 6 or 7 targets.
- Do not call any network service, open pull requests, or touch any git repository. Only write
  under `$S/hpass4/`.
- Keep a lane log as you go (a crashed agent's log is its hand-off): `$S/hpass4/lane-N.md`, a
  table `| id | verdict | checkers | note |`, verdict ACKNOWLEDGED or FLAGGED. Append a row as soon
  as each target is done.
- Finish with a two-line summary at the bottom of the log: counts by verdict, and every FLAG in one
  line each. Report the same as your final message.
