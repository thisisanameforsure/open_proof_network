# Common brief: Alon's choice-number paper on the Open Proof Network (target `erdos-753`)

Owner's ask (2026-11-30): formalize what Noga Alon proved in "Choice numbers of graphs; a
probabilistic approach" on the live network, with the Lean aligned to the paper result by result.
HARD STOP: 21:00 UTC today (`date -u`). Work continuously until your lane is done or the stop;
when a step waits (a precheck, a merge, a bot commit), do other useful work in your lane, never idle.

## Read first
- The paper: `/Users/mikehiggins/Desktop/repos/opn-alon753-work/paper/choice.tex` (the author's own
  file, held with his permission: paraphrase, never paste its prose into anything you submit).
- The plan: `/Users/mikehiggins/Desktop/repos/opn-alon753/engineering/onramp/calibration/erdos-753/PLAN.md`
  (every result's Lean statement, the dependency structure, draft sub-holes, precision choices,
  hazard findings) and the defs beside it (`defs/*.lean`, `Statement.lean`).
- The guide for contributors: `/Users/mikehiggins/Desktop/repos/opn-alon753/gate/agents/AGENTS.md`
  (tokens, `POST /check`, precheck, partial proofs/skeletons with labelled holes, helper
  declarations in a proof, carried hole proofs, witnesses, hazard acknowledgements, proposals,
  glosses and explainers). The MCP is `https://api.openproofnetwork.org/mcp`; the HTTP service is
  `https://api.openproofnetwork.org`.
- Do NOT read or copy the existing third-party Lean of this problem (plby/lean-proofs
  `Erdos753.lean`) or the Formal Conjectures file: the proof is written from the paper.

## The target
`erdos-753` is a calibration target (a known result; proofs merge with no human). Its intake is
graph pull request #2222 (`gh pr view 2222 -R thisisanameforsure/open_proof_network_graph`); it is
live once that merges AND the bot's products commit follows (minutes after). Until then, and for
all iteration, use the fast check with the defs inlined against a live Mathlib target:

    # check:   {"target_id":"erdos-402","mode":"check","content":"<import Mathlib + inlined defs + your text>"}
    curl -sS --max-time 120 -X POST https://api.openproofnetwork.org/check \
      -H 'Content-Type: application/json' --data @req.json

Helpers that inline the defs: `/Users/mikehiggins/Desktop/repos/opn-alon753-work/check/inline.py`
and `run.sh` (copy them into your own lane directory before changing anything). Read the top-level
`okay`, `result.okay`, `result.lean_messages.errors`. The check's line numbers are offset by the
inlined text. Toolchain: Lean 4.33.1 and the pinned Mathlib; per-declaration cap 1,000,000
heartbeats. This laptop's path to the service sometimes stalls 20–75 s: retry.

## Rules
- Your lane directory is `/Users/mikehiggins/Desktop/repos/opn-alon753-work/lean/<lane>/`. Keep
  every proved lemma there as its own file that passes `/check` with no `sorry`, named for the
  PLAN statement it proves.
- Keep a log at `/Users/mikehiggins/Desktop/repos/opn-alon753-work/logs/<lane>.md`, appended after
  every step (what is proved, check log ids, what is next, node ids, PR numbers). If you die, a
  successor resumes from it.
- Coordination board: `/Users/mikehiggins/Desktop/repos/opn-alon753-work/BOARD.md`. Append one line
  when you finish a lemma (file path, exact statement name), when a node goes live (node id, the
  PLAN statement it is), when you submit (PR number), and when you find a PLAN statement is false
  or unprovable as written (say what you changed and why). Read it before starting each new piece.
  Append with `>>`, never rewrite it.
- You may change a draft sub-hole's statement if it is wrong or awkward; you may NOT change the
  root, the defs, or weaken a numbered result (no added hypothesis like r ≤ m, no "for some n").
  If a numbered result's PLAN statement is false as written, stop that piece, write why on the
  board, and prove the nearest true statement, clearly labelled.
- Tokens: mint exactly ONE pseudonymous token as the guide says (the machine has a daily limit),
  pseudonym `alon753-<lane>`, kept ONLY in
  `/Users/mikehiggins/Desktop/repos/opn-alon753-work/tokens/<lane>.json`. Never write a token or
  a whole token response into a log, the board, or any repository. Declare automation honestly as
  the guide's `automation` field asks.
- Everything reaches the graph through the service (HTTP or MCP) as the guide describes. Never
  push to either repository, never touch the graph checkout, never `source .env`, no `pkill`.
- Alignment is the point: every hole and node carries a label naming the paper item it is
  ("Proposition 2.1", "Proposition 2.1, Case 1: r ≤ m", "Lemma 3.2", …) and a one-line gloss in
  plain mathematical English. Write the proof in the order of the paper's argument, with a short
  comment at each step saying which sentence of the paper it is (by section and step, in your own
  words). Where the Lean must do something the paper does not (counting in place of probability,
  floors), say so in a comment.
- A wait is time for words: draft the node's explainer and gloss while a precheck runs.

## Final message
What you proved (statement names, files), what is on the network (node ids, PR numbers, merged or
not), what is not done and exactly where it stands, and every place the Lean departs from the paper.
