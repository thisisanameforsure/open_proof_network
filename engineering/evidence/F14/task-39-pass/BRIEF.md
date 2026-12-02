# Witness lane brief (F14-T39, 2026-12-02)

You write non-vacuity witnesses (D-4 step 7) for open conjectures imported from Formal
Conjectures (google-deepmind/formal-conjectures) into the Open Proof Network. Each conjecture's
statement has hypotheses: binders before its colon, or a leading `∀ x, P x → …`. Step 7 refuses
a statement whose hypotheses cannot all hold at once (a vacuous conjecture is "proved" by
anything). A witness is a proof that the hypotheses can be satisfied together: an existential
over the statement's binders, conjoined with its hypotheses, proved by exhibiting values. It is
NOT a proof of the conjecture and must never mention its conclusion.

Scratch dir: S=/private/tmp/claude-501/-Users-mikehiggins-Desktop-repos-open-proof-network/912d7573-d977-4831-b95d-a2eb1618fbbf/scratchpad
Your rows: `$S/wpass/lane-N.txt` (N is your lane number, given in your prompt), one id per line.
Each row's drafted files: `$S/wref2/refused/<id>/Statement.lean`, `defs/*.lean` (definitions the
statement imports as `Defs.<stem>`), `draft.json` (the registry file and why the driver refused).
The registry checkout for reading the source and its docstrings: `$S/fc2/<file from draft.json>`.

## What to write

For each row, `$S/wpass/out/<id>/Witness.lean`, exactly this shape and nothing else (no
`import`, no `open`: the driver puts the statement's `open` lines above it and the gate imports
the statement):

```lean
/-! Non-vacuity witness (D-4 step 7): <one line: the values and why they satisfy it>. -/

theorem witness : <expected type> := <proof>
```

The expected type is the statement's binders closed under `∃`, with each hypothesis conjoined,
and the conclusion dropped. Examples from earlier lanes:
`theorem witness : ∃ (ε : ℝ), (0 : ℝ) < ε := ⟨1, by norm_num⟩`;
`theorem witness : ∃ (n : ℕ) (r : ℕ), n > 1 ∧ r > 0 ∧ n.gcd r = 1 := ⟨2, 1, by decide⟩`.
Instance binders become anonymous existentials `(_ : Fintype α)`; type binders `(α : Type)`.
Do not guess the exact printing: ask the service (below) and paste its `expected`.

## How to check (the service, never `sorry`)

Read the token (do not print it, do not copy it into any file outside $S/wpass):
`TOKEN=$(cat $S/wpass/shared.token)`. Build the request with python (stdlib) and POST it:

```python
import json, pathlib, re, sys
d = pathlib.Path(f"{S}/wref2/refused/{rid}")
strip = lambda t: re.sub(r"(?m)^import .*\n", "", t)
defs = "".join(f"\nsection\n{strip(p.read_text())}\nend\n" for p in sorted((d/'defs').glob('*.lean')))
statement = "import Mathlib\n" + defs + "\n" + strip((d/'Statement.lean').read_text())
body = {"mode": "witness", "target_id": "goldbach", "statement": statement, "content": witness_text}
```

`curl -sS -m 90 -X POST https://api.openproofnetwork.org/check -H "Authorization: Bearer $TOKEN"
-H 'Content-Type: application/json' --data @req.json`. Omit `content` (or send
`theorem witness : True := trivial`) the first time to read `witness.expected`. The witness
passes only when the answer's `okay` is true AND `witness.matches` is true. On `504
check-timeout` retry once. If `expected` shows `(x : Sort u_1) (Name : x)` or `sorry` in a type,
a definition did not reach the statement: that is a draft defect, not yours. Record it and move
on (still write your best witness against the binders as the source states them). `errors` are
Lean's, mapped to your lines. Lemma names are the Mathlib of the pin, not your memory; no
`exact?`/`apply?` (20 s budget). Budget: the token is shared by eight lanes at 600 checks an
hour, so about 60 calls an hour for you. Do not loop blindly. On `429` wait for `Retry-After`.

## Rules

- Never write `sorry`, `admit`, `axiom`, `native_decide`, or `set_option`.
- Pick the simplest values: empty set, `Unit`, `Fin 1`, the trivial graph, 0, 1, `⊥`, `id`.
  When a hypothesis is a real theorem or an open question (e.g. "suppose there are infinitely
  many twin primes", or a construction of genuine difficulty), DECLINE the row with the reason.
  Do not spend more than ~10 minutes on one row.
- Do not open pull requests, do not call any write route, do not touch any git repository.
  You only write files under `$S/wpass/`.
- Keep a lane log as you go (a crashed agent's log is its hand-off):
  `$S/wpass/lane-N.md`, a table `| id | verdict | checks | expected type | note |` with verdict
  one of ACCEPTED (okay and matches), WRITTEN-UNCHECKED, DECLINED, DRAFT-DEFECT. Append a row as
  soon as each is done.
- Finish with a two-line summary at the bottom of the log: counts by verdict, and every draft
  defect you saw (the shape, so the driver can be fixed). Report the same counts as your final
  message.
