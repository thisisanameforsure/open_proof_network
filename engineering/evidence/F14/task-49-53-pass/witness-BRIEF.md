# Witness repair lane brief (F14 bulk load, run 4, 2026-12-03)

You repair non-vacuity witnesses (D-4 step 7) for open conjectures imported from Formal
Conjectures (google-deepmind/formal-conjectures) into the Open Proof Network. Step 7 refuses a
statement whose hypotheses cannot all hold at once. A witness is a proof that the statement's
hypotheses can be satisfied together: an existential over the statement's binders, conjoined with
its hypotheses, conclusion dropped. It is NOT a proof of the conjecture.

Every row here already had a curator's witness, and the gate refused it in admission run 4,
either because it does not elaborate (`witness-elaboration`: wrong lemma name, `decide` on a
proposition with no computable instance, a typeclass that does not resolve, a universe
mismatch) or because its type is not the expected one (`witness-type-mismatch`: the gate prints
both). Fix it, check it, and write it.

Scratch dir: S=/private/tmp/claude-501/-Users-mikehiggins-Desktop-repos-open-proof-network/912d7573-d977-4831-b95d-a2eb1618fbbf/scratchpad
Your rows: `$S/wpass4/lane-N.txt` (N given in your prompt), one id per line.
`$S/wpass4/rows.json[id]` gives `draft` (a directory), `code`, and `gate_message` (the gate's
full refusal with Lean's messages). In the draft directory: `Statement.lean`, `defs/*.lean`
(definitions the statement imports as `Defs.<stem>`), `Witness.lean` (the refused witness),
`draft.json` (`file`: the registry source path). Registry source: `$S/fc2/<file>`.

## What to write

`$S/wpass4/out/<id>/Witness.lean`, exactly this shape (no `import`, no `open`: the driver puts the
statement's `open` lines above it and the gate imports the statement):

```lean
/-! Non-vacuity witness (D-4 step 7): <one line: the values and why they satisfy it>. -/

theorem witness : <expected type> := <proof>
```

The expected type must match the gate's `expected` exactly, including binder names the
printer chose (an instance binder may print as `inst`; write `∃ (G : Type) (inst : Group G) …`
when that is what `expected` shows). Ask the service and paste its `expected`; do not guess.

## How to check (the service, never `sorry`)

`TOKEN=$(cat $S/wpass4/shared.token)` — never print it or copy it outside `$S/wpass4`.
Build the request with python (stdlib) and POST it:

```python
import json, pathlib, re
d = pathlib.Path(draft)
strip = lambda t: re.sub(r"(?m)^(public )?import .*\n", "", t)
defs = "".join(f"\nsection\n{strip(p.read_text())}\nend\n" for p in sorted((d/'defs').glob('*.lean')))
statement = "import Mathlib\n" + defs + "\n" + strip((d/'Statement.lean').read_text())
body = {"mode": "witness", "target_id": "goldbach", "statement": statement, "content": witness_text}
```

`curl -sS -m 90 -X POST https://api.openproofnetwork.org/check -H "Authorization: Bearer $TOKEN"
-H 'Content-Type: application/json' --data @req.json`. Send `theorem witness : True := trivial`
first to read `witness.expected`. The witness passes only when `okay` is true AND
`witness.matches` is true (read both fields; `matched` on the type beside `okay: false` is a
fail). On `504 check-timeout` retry once; on `429` wait for `Retry-After`. Two lanes share the
token: about 100 calls an hour each, do not loop blindly. Lemma names are the pin's Mathlib, not
your memory; no `exact?`/`apply?`. Prefer `⟨_, by simp⟩`, explicit structure terms, `Fintype`
instances on `Fin n`/`Unit`, and `by decide` only where a `Decidable` instance is computable.

If `expected` shows `sorry`, `(x : Sort u_1)`, or the statement itself fails to elaborate, a
definition did not reach the statement: record DRAFT-DEFECT with the message and move on.

## Rules

- Never write `sorry`, `admit`, `axiom`, `native_decide`, or `set_option`.
- Simplest values first: empty set, `Unit`, `Fin 1`, `⊥`/`⊤` graph, 0, 1, `id`.
- If a hypothesis is itself an open question or an independent axiom (e.g. GCH, "infinitely many
  twin primes") the row cannot have a witness: DECLINE it with the reason. ~10 minutes per row
  at most.
- No pull requests, no write routes, no git. Write only under `$S/wpass4/`.
- Keep a lane log as you go: `$S/wpass4/lane-N.md`, a table
  `| id | verdict | checks | expected type | note |`, verdict one of ACCEPTED (okay and matches),
  WRITTEN-UNCHECKED, DECLINED, DRAFT-DEFECT. Append each row when done.
- Finish with a two-line summary at the bottom of the log: counts by verdict and every draft
  defect (the shape). Report the same as your final message.
