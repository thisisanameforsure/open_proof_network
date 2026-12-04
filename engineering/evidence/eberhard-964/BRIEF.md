# Common brief: Eberhard's divisor-ratio paper on the Open Proof Network (target `erdos-964`)

Owner's ask (2026-12-01): formalize what Sean Eberhard proved in "Ratios of consecutive values of
the divisor function" (arXiv:2505.00727v2, CC BY 4.0) on the live network, afresh, with the Lean
aligned to the paper step by step, the way Alon's paper was done for `erdos-753` the day before.
The paper's one cited input, its Theorem 1 (Goldston, Graham, Pintz, Yıldırım, Corollary 2.1), is
NOT to be proved: it is one named node, left open, with a literature record saying it is known.
So the root will end "proved by its decomposition except for one known theorem", not proved.
Work continuously until your lane is done or the stop the lead gives you; when a step waits (a
precheck, a merge, a bot commit), do other useful work in your lane, never idle.

## Read first
- The paper: `/Users/mikehiggins/Desktop/repos/opn-eberhard964-work/paper/main.tex` (lines
  100–189 are the whole paper). It is CC BY 4.0: short quotations with attribution are allowed,
  but write glosses and explainers in your own words.
- The plan, once the lead says it is final:
  `/Users/mikehiggins/Desktop/repos/opn-eberhard964/engineering/onramp/calibration/erdos-964/PLAN.md`
  (every step's Lean statement, the dependency structure, precision choices) and `Statement.lean`
  beside it.
- The guide for contributors:
  `/Users/mikehiggins/Desktop/repos/opn-eberhard964/gate/agents/AGENTS.md` (tokens, `POST /check`,
  precheck, partial proofs/skeletons with labelled holes, helper declarations, carried hole
  proofs, witnesses, hazard acknowledgements, proposals, literature records, glosses and
  explainers). MCP: `https://api.openproofnetwork.org/mcp`; HTTP: `https://api.openproofnetwork.org`.
- How the same job went yesterday (the recipe, the board, the lane logs):
  `/Users/mikehiggins/Desktop/repos/opn-alon753-work/` (`BRIEF.md`, `BOARD.md`, `logs/`), and its
  plan `/Users/mikehiggins/Desktop/repos/opn-alon753/engineering/onramp/calibration/erdos-753/`.
  NEVER read anything under that directory's `tokens/`.
- Do NOT read or copy the existing third-party Lean of this problem (plby/lean-proofs, D. Chin's
  and B. Alexeev's files, the BoundedGaps package): no licence grant has arrived, and the proof
  is written from the paper. The Formal Conjectures registry's statement of Erdős 964 (Apache-2.0)
  may be read, for comparison only.

## Checking Lean
Until the target is live, and for all iteration, use the fast check against a live Mathlib target:

    {"target_id":"erdos-402","mode":"check","content":"import Mathlib\n<your text>"}
    curl -sS --max-time 120 -X POST https://api.openproofnetwork.org/check \
      -H 'Content-Type: application/json' --data @req.json

Read the top-level `okay`, `result.okay`, `result.lean_messages.errors`. Toolchain: Lean 4.33.1 and
the pinned Mathlib; 1,000,000 heartbeats per declaration. This laptop's path to the service
sometimes stalls 20–75 s: retry. Helper scripts from yesterday are in
`/Users/mikehiggins/Desktop/repos/opn-eberhard964-work/check/` (copy into your lane before
changing; they inline the 753 defs, which this target does not have).

## Rules
- Lane directory `/Users/mikehiggins/Desktop/repos/opn-eberhard964-work/lean/<lane>/`: every
  proved lemma its own file that passes `/check` with no `sorry`, named for its PLAN statement.
- Log `/Users/mikehiggins/Desktop/repos/opn-eberhard964-work/logs/<lane>.md`, appended after every
  step (what is proved, check ids, what is next, node ids, PR numbers). A successor resumes from it.
- Board `/Users/mikehiggins/Desktop/repos/opn-eberhard964-work/BOARD.md`: append one line (with
  `>>`, never rewrite) when you finish a lemma, when a node goes live, when you submit, and when
  a PLAN statement is false or unprovable as written (what you changed and why). Read it before
  each new piece.
- You may change a draft sub-step's statement if it is wrong or awkward; you may NOT change the
  root, the paper's theorem, or the statement of Theorem 1, and may not weaken a step. If a PLAN
  statement is false as written, stop that piece, say why on the board, prove the nearest true
  statement, clearly labelled.
- Tokens: mint exactly ONE pseudonymous token as the guide says (the machine has a daily limit of
  ten), pseudonym `eberhard964-<lane>`, kept ONLY in
  `/Users/mikehiggins/Desktop/repos/opn-eberhard964-work/tokens/<lane>.json`. Never write a token
  or a whole token response into a log, the board, a report or any repository; never print one.
  Declare automation honestly as the guide's `automation` field asks.
- Everything reaches the graph through the service (HTTP or MCP). Never push to either repository,
  never touch the graph checkout, never `source .env`, never `pkill`, never bare `git stash`.
- Never put the owner's name, email or other personal details in a request to an outside service.
- zsh: brace a variable that is followed by a colon (`${b}:x`); never name a loop variable `path`.
  `uv` and `gh` are in `~/.local/bin` and `/opt/homebrew/bin`.
- Alignment is the point: every hole and node carries a label naming the paper passage it is
  ("Theorem 1 (Goldston–Graham–Pintz–Yıldırım)", "The three ratio computations", "G is all of
  Q>0", …) and a one-line gloss in plain mathematical English. Write each proof in the order of
  the paper's argument, with a short comment at each step saying which sentence of the paper it
  is. Where the Lean must do something the paper does not, say so in a comment.
- A wait is time for words: draft the node's explainer and gloss while a precheck runs.

## Final message
What you proved (statement names, files), what is on the network (node ids, PR numbers, merged or
not), what is not done and exactly where it stands, and every place the Lean departs from the paper.
