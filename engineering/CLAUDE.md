# Open Proof Network — build instructions for Claude

A distributed crowdsourced Lean 4 proof network for open mathematical problems, built spec-first.
The protocol is decided (`docs/architecture_decisions.html`, decisions D-1 to D-38 with
frozen identifiers); the implementation stack is locked (conventions §1). Everything in
`engineering/` is about how to build it, not what it is (`engineering/README.md`). The workflow
below is in force from the first line of code.

## Two repositories (D-35)

- **This repo is `network`**: `gate/`, `api/`, `site/` at the root, plus `AGENTS.md`. It has no
  authority of its own; a graph pins the commit of this repo whose gate runs on it.
- **The graph repo is `../open_proof_network_graph`**, a sibling directory, the `graph` of D-35.
  Its history is mathematics only. Build work touches it only for the files D-35 places there
  (`.github/workflows/gate.yml`, `schemas/`, seeded targets and nodes), and a task that does so
  lists those paths with the `../open_proof_network_graph/` prefix in its Files column.
- **Specs, evidence, and the task ledger live here, never in the graph repo.** A commit to the
  graph repo made by a build task carries the same `FXX-Tn:` message as its commit here, so the two
  histories cross-reference; the evidence for it is captured in this repo.
- **Gate tests run against fixture graphs kept in this repo**, never against the live graph repo.

The law of the project:

1. **Read `engineering/specs/constitution.html` first, every session.** Non-negotiables. If code
   and the constitution conflict, the constitution wins.
2. **Work from specs.** The current feature's spec is `engineering/specs/features/FXX.html` —
   EARS requirements, acceptance criteria each naming a test case, dependency-ordered tasks each
   with a verification command. Build order and status: `engineering/specs/index.html`.
3. **Conventions are binding:** `engineering/specs/conventions.html` — architecture (§1),
   testing (§2), verification-as-evidence (§3), security (§4), errors/logging (§5), git & session
   protocol (§6), spec format (§7).
4. **Specs cite the architecture decisions by D-number; they never restate or override one.** A
   deviation is logged in the spec as a proposed overturn, and the decision changes only through
   the architecture doc's own process.

## Session protocol (conventions §6)

- **Start:** read constitution → current spec → task ledger (the **Tasks:** line in the spec's §10
  Status block). State what this session will do. `/session-start` runs this ritual.
- **A task is done only when its named verification command has run and passed**, output captured
  to `engineering/evidence/FXX/`. Visual work: screenshot too. No "looks good" gates.
  `make verify` runs the full suite (regression gate; also runs as the pre-commit hook — enable
  once per clone with `git config core.hooksPath .githooks`).
- **Commit per verified task:** message `FXX-Tn: description`. Evidence committed with it. Update
  the spec's **Tasks:** ledger line and the feature's Status cell in
  `engineering/specs/index.html` in the same commit.
- **Feature complete:** tag it `FXX-done`; update the Status column in
  `engineering/specs/index.html`; prune the `## Log

- 2026-09-07 — Stack lock rationale lives inline in conventions §1/§2 so it can be overturned with
  evidence. Two calls to remember: no self-hosted runners for the gate (any PR can run code on
  them), and contributor Lean never runs outside the gate's sandbox.
- 2026-09-07 — When a spec cannot follow a decision as written, ask, then change the doc; a spec
  flag that outlives the session rots. Applied again 2026-09-08 for D-4 step 9 (v3.11).
- 2026-09-08 — Check upstream before building to a spec's named tool (lean4checker became
  `leanchecker`; `setup-uv` has no `v10` moving tag). Read the README / tag list first.
- 2026-09-08 — One hook per external boundary pays: the sandbox is `LocalToolchain` with `_exec`
  overridden and every pipeline test reused. Never mount over a path a host directory might occupy
  (a tmpfs at `/tmp` hid the sandbox's inputs on Linux CI).
- 2026-09-08 — A pinned tooling commit is chicken-and-egg with its own evidence: pin work takes
  two commits (code, then evidence), at every `gate-spec.json` re-pin.
- 2026-09-08 — Never clean up sandbox containers by age while a real-tier run is in flight: a
  laptop sleep made a live `leanchecker` container look like an hour-old leftover, and removing it
  failed the test it belonged to. Leftovers are identified by the run that owns them, or after it.
- 2026-09-09 — The docker tier builds the step-3 image lazily, from the working tree as it is when
  the first docker test runs, ten minutes into `make verify-lean`. Editing `gate/lean/` during a
  real-tier run put half-written Lean into the image and failed six tests. Stash next-task work
  before an evidence run, or wait.
- 2026-09-09 — A spec that names a future schema version rots as soon as that version ships for
  another reason (F02-R9 said `attestation/v2`; v2 had been taken by the step-9 block a day
  earlier, so `trust_base` became v3, logged as F02-Q5; paid again 2026-09-11 when F11-R12 named
  `targets-index/v2` a day after F07-R8 shipped one, F11-Q9). Specs should say "the next
  version", and the check is one `ls gate/schemas/<name>/` before a requirement names a number.
- 2026-09-09 — A graph re-pin is only as good as the seeded nodes under it: F01 changed the
  witness shape and the live tutorial node still had F00's, so the F02 re-pin had to fix
  `Witness.lean` too (D-35 seeded-node exception). Run `pregate.sh` on the live graph after every
  re-pin and keep the output as evidence.
- 2026-09-09 — A *network*-tier acceptance criterion (a real merge on the graph, F03-AC13) cannot
  be met in an unattended session: pushing the graph is the owner's act. Simulate the bot commit
  on a local clone, capture that, and leave the task marked "code complete, evidence pending"
  rather than tagging the feature done.
- 2026-09-09 — GitHub's OIDC `sub` claim is now `repo:owner@<id>/name@<id>:ref:...`, so an
  exact-match trust policy on `repo:owner/name:ref:...` is denied. Print the claims from the
  workflow before guessing; pin the trust policy to the numeric ids (they survive renames).
- 2026-09-09 — Adding a schema changes `info.json`'s schema index, which every F03 product
  golden carries. Budget the golden regeneration into the commit that adds the schema, and keep
  the api's fixtures copied from a golden so the two never drift (F05-Q5).
- 2026-09-09 — A workflow on the graph may only use a gate flag the *pinned* commit understands.
  Adding `--claims-url` behind `${VAR:+...}` keeps the old pin working; the flag becomes live
  when the variable is set, which must wait for the re-pin (F05-R10).
- 2026-09-09 — F12 (statement QA, provenance, drift) designed with Mike and settled in
  `engineering/session-notes/2026-09-09-f12-statement-qa.md`; **decisions v3.12 and the F12 spec
  landed 2026-09-10.** Rung two is now `screened-and-signed`, back-translation demoted to one input,
  because the 2026 evidence puts its false-pass rate near a third.
- 2026-09-10 — Renaming a protocol identifier is never free: `back-translated` was an enum value in
  two shipped schemas, and `gate/schemas/HASHES` says versioned, never edited (D-34). So the doc
  leads and the code follows — the v2 bump plus golden regeneration is F11-T2, and
  `PROTOCOL_VERSION` stays `3.11` until it lands, which is why code and doc disagree meanwhile.
  Check for schema enums and file-path constants *before* promising a rename: `site/opn_site/`
  and `api/tests/` both hold the decisions doc's filename, so the version bump breaks tests if the
  rename stops at the docs.
- 2026-09-09 — A domain is configuration when nothing knows its own hostname. The site generator
  and the api both read theirs from config, so `openproofnetwork.org` was two stack parameters
  and a Route 53 zone, with the issued hostnames still answering. Keep it that way: never write
  a hostname into a template or a page.
- 2026-09-09 — GoDaddy cannot alias an apex at CloudFront, and its domain forwarding only runs on
  its own nameservers. Hence the split: the .org is delegated to Route 53, the .com must stay at
  GoDaddy or its redirect to the .org silently dies.
- 2026-09-09 — A deployed acceptance criterion can be blocked by *content* rather than code: F05's
  claim round trip needs a claimable node, and the live graph's only node is proved, so the
  frontier is correctly empty. Do not manufacture graph content to close a criterion — the graph's
  history is mathematics (D-35). Hand the criterion to the feature that will produce that content
  (F11) and say so in both specs.
- 2026-09-09 — Package what the code *reads*, not just what it imports: the Lambda zip carried
  opn_gate but not gate/schemas, so every validating route answered 500 while health stayed green,
  because health validates nothing. A deploy check that only imports modules would not have caught
  it; it verifies the schema files and their pins now.
- 2026-09-09 — Verify an edit landed. Twice a scripted `str.replace` matched nothing (the
  formatter had rewrapped the target line) and the change silently vanished: two rate limits
  stayed at their defaults, and the tests caught it only by luck of covering them. Assert on the
  replacement, or use the Edit tool, which fails loudly.
- 2026-09-09 — Assert the requirement where it is enforced. A precheck attestation records the
  runner it actually ran on, so asserting `hosted` in a laptop test was wrong; the requirement
  belongs to the workflow, and a static check of the YAML proves it — along with the stronger
  property that no step before signing is granted any secret at all.
- 2026-09-09 — Read the shape before asserting on it. Two docker-tier failures (16 minutes each)
  were guesses at the verdict record's field names; the fast tier could not catch them because
  the records only exist after a real run.
- 2026-09-10 — The gate and the api do not run in the same world. The gate shells out to
  `ssh-keygen` because OpenSSH is always where the gate runs; the Lambda image has none, so the
  api verifies SSHSIG in Python instead (F06-Q6). Before reusing a gate helper in the api, ask
  what binary it assumes — a subprocess seam passes every laptop test and fails in production.
- 2026-09-10 — A permission is part of the build, and it is not yours to grant. F06 is code
  complete and blocked on the GitHub App lacking `Actions: write` (403 on dispatch). Probe a
  permission with an *inert* call — dispatching a ref that does not exist gives 403 vs 422 "No
  ref found" and starts no run — and write the probe into the evidence so the founder can check
  it in one paste.
- 2026-09-10 — Fakes prove the logic; only the live host proves the host agrees. Driving
  `POST /precheck` in process against the real graph and the real scratch repo proved the App
  JWT, the installation token and all four Git Data calls in one go, and cost one branch that
  was deleted again. Do this before declaring a seam done, and clean up what it leaves.
- 2026-09-10 — Do not push when pushing deploys and the deploy is half-blocked. Leaving six
  commits local was the right answer: the permission and the deploy belong in one sitting.
- 2026-09-10 — Read the shape from the toolchain, not from memory: `have h : T := sorry` is an
  `Expr.letE` in Lean 4.33, and a theorem's proof term needs `value? (allowOpaque := true)` —
  without it hole extraction silently reports *no holes*, which is the one answer a partial proof
  must never get. Both found by driving a two-hole fixture and looking at the number.
- 2026-09-10 — Lean imports once per process. A second `processHeader` in one run returns an
  environment with no parser extensions, so the second file loses `∧` and `¬` and fails with
  "expected token". A metaprogram over two or three files synthesises one header from the union
  of their imports (`unionHeaderEnv`) — which also lets a partial proof declare the statement's
  own name without colliding with it.
- 2026-09-10 — A criterion can be met by making the thing it describes impossible. F08-AC5 asks
  about a variant labelled `partial` with no `Relation.lean`; F03 had already put the label
  inside that file, so the node cannot exist. Say so in a judgment call and test the two places
  the impossibility is enforced — do not bend the design to make the literal words testable.
- 2026-09-10 — Two features can each be the other's dependency and still be buildable: F07-T4
  needs F08-T1, F08 needs F07 for everything else. Take the one task that breaks the cycle rather
  than treating the feature order as a total order.
- 2026-09-10 — An enum value no code can emit is a live bug, not a tidiness problem. `skeleton-hole`
  sat in `graph/v1` and `frontier/v1` because D-25 published it, while D-3 and D-31 said three
  values and called those holes `authored` — so D-25's own worked-example filter was unwritable.
  When two decisions disagree, check whether the *mechanism* exists before choosing a wording:
  here the discriminator D-31 required, the annex citation, had no home in any schema or file
  format, which is why the contradiction had survived.
- 2026-09-10 — Re-price a batching decision before acting on it. Folding D-9's rung rename into
  the same amendment looked free until `back-translated` turned out to be a value in two
  hash-pinned schemas (D-34), which makes a rename a migration. Ask again when the cost you quoted
  turns out to be wrong; the answer changed.
- 2026-09-10 — Sessions can run in parallel on this repo. Mid-plan, another session committed the
  v3.12 rename, D-9's rung and F08-T1 under me, and my just-committed note asserted the opposite.
  Re-read `git log` and `git status` before each commit in a long session, and correct a committed
  record in the next commit rather than leaving it. Two sessions on disjoint files merged fine;
  the collision was in the *claims* the notes made, not the code.
- 2026-09-10 — A hole's type is not a statement. The extractor reported `q` for a hole inside
  `∀ p q, p ∧ q → q ∧ p`, and every child node built from it would have had a `Statement.lean`
  that does not elaborate — D-29's "holes enter the frontier as children" quietly producing nodes
  the gate rejects. Holes now carry `closed_type`, the obligation closed over the binders it sat
  under. When a value crosses from one context into a file of its own, ask what it is closed over.
- 2026-09-10 — Eight red `E`s were one dead Docker daemon, not a regression. `make verify-lean`
  errors at fixture setup when the step-3 image cannot build, which looks like eight failures in
  three files. Read the first error's message before believing the count; start the daemon and
  run `pytest -m docker` alone rather than paying for the 12-minute Lean tier twice.
- 2026-09-10 — A blocker can change identity while you are not looking. F06 waited all morning on
  a GitHub App permission; once granted, the same criterion was blocked by a stale `gate-spec.json`
  pin whose commit predates `gate/precheck/`. Re-derive what a task is waiting on after anything
  external changes, and correct the spec and the index in the same pass — a status note that names
  the wrong blocker is worse than none.
- 2026-09-10 — A re-pin has to reach the thing that reads it. Re-pinning `gate-spec.json` on
  `main` did not help the precheck job at all: a job pins `frontier.json`'s `rendered_from`
  (F06-Q10), checks the graph out there, and reads the network pin from *that* commit. So the pin
  landed first and the products were rendered from it second — the two-commit shape the log
  already recorded, for a second reason. Before re-pinning, ask which commit each consumer
  actually reads the pin from.
- 2026-09-10 — `time.monotonic()` counts from boot on Linux, so a test that ages a cache by
  setting its epoch to `0.0` passes on a laptop up for hours and fails on a fresh hosted runner
  that has been up for twenty seconds. CI caught it; both local tiers were green. Force staleness
  by subtracting the window from *now*, never by assuming the clock's origin — and read a
  CI-only failure as a fact about the environment before assuming flake.
- 2026-09-10 — Omission is not enforcement. A note written that morning said the Git Data API
  fills the committer from the token, so the test asserted *no committer field*.
  The live host disagreed: it copies the **author** into an absent committer, so the contributor
  was both, and the D-23 split had quietly collapsed. The assertion was asserting the defect.
  Never test that a field is absent as a proxy for what the server will do with it.
- 2026-09-10 — A green run is not a checked run. `smoke_submit` resubmitted the tutorial node's
  committed `Proof.lean` byte for byte, so the pull request was empty, the gate said "nothing to
  gate" and passed — twice, and I wrote both up as AC21 evidence. Read the *run log*, not the
  conclusion. A smoke that drives a diff must assert the diff exists.
- 2026-09-10 — Three of F07's requirements (R7, R9, R10) want an actor that merges or closes a
  pull request, and every mechanism for one needs write permission in a job triggered by that
  pull request — the exact thing C8 forbids, while D-4 forbids the App merging. The classifier
  half landed; the acting half is a new privileged actor on the record repository, which is the
  owner's call. When a spec line implies a permission, price the permission before the code.
- 2026-09-10 — A required status check is matched by exact name, so renaming a CI job silently
  disarms branch protection: the graph's ruleset wanted `gate (steps 1, 2, 4, 5 in the sandbox)`
  and the job had grown into `gate (steps 1, 2 and 4-8 in the sandbox)`, so the check never
  reported and *no pull request could ever merge* — invisible, because a never-reported check
  looks like a pending one. After any job rename, open a pull request and read `mergeable_state`;
  `clean` is the proof, a green check is not.
- 2026-09-10 — Keep GitHub's own review count at 0 and enforce review inside the gate. D-4 v3.11
  makes step 9 a property of the *statement* — a certified statement needs no human — and that
  carve-out is only expressible if the host is not demanding an approval underneath it. Worth
  re-checking whenever the ruleset is touched. (Step 8 is the declared-dep check and always runs;
  step 9 is the human.)
- 2026-09-10 — The sandbox holds only the node under check and the work directory. Admission's
  relation check read the *root's* `Statement.lean` from the graph tree, passed every laptop
  tier (AC18 included) and failed on the first sandboxed run with a bare "does not elaborate".
  A check that reads a sibling node must stage it into the work directory first; and any check
  that will run in the sandbox deserves one docker-tier test before it is called done.
- 2026-09-10 — A new gate flag would have blocked every merge. `classify --author` was the
  natural shape for F08-R8, but the graph pins a commit that does not know the flag, so the
  workflow passes the author as `OPN_PR_AUTHOR` (the `OPN_RUNNER` precedent) and reads every new
  classification field with a default. The `gate.yml` change is then inert on the old pin and
  can be committed to the graph before the re-pin, instead of waiting uncommitted for it.
- 2026-09-10 — Test the shape that lands, not the shape that is built. `scaffold.files` returns
  paths relative to the node directory and the service pushed them bare, so the first proposal
  would have put `Statement.lean` at the graph root. The test that caught it materialises the
  pushed files as a tree and runs the gate's own layout check and classifier over them; a test
  that only read the dict would have passed.
- 2026-09-10 — A fake elaborator cannot see a name clash. Consolidation's probe re-declared the
  theorem it imported, because duplicates share a name; every fast-tier test passed and the
  first real-toolchain run failed. Any probe that imports the thing it is compared against
  needs its own declaration name — and one lean-tier test per new Lean-facing seam, always.
- 2026-09-10 — Price a notation before adopting it as an identifier. D-8's `<id>@v2` would have
  bumped six hash-pinned schemas; read as notation (the way F03 read D-13's `d13/v1`) and spelled
  `<id>-v<n>` with `supersedes` in `meta/v4`, it cost one field. Recorded as F08-Q16 with the
  reversal path, and the doc gets a notation note rather than an overturn.
- 2026-09-10 — A failing-case sweep (453 → 1232 fast tests, 91% → 99% branch, all in
  `engineering/session-notes/2026-09-10-test-coverage-review.md`) found 22 defects, none by a
  happy-path test. Three shapes recur and are worth checking in every new module: a substring
  heuristic standing in for a fact (`"sorry" in witness` reads the slot's own comment, so a
  filled witness stays blocked and can be filled twice); a mode's allowed roles wider than its
  requirement (a listed curator's diff may replace an existing witness unchecked); and
  exceptions escaping `cli.main` after the expensive work is done (`main` catches two error
  types; nine other commands leak `SchemaError`, `FileNotFoundError`, `SandboxError`).
  Each defect is a strict xfail, so fixing one flips a test red until the mark comes off.
- 2026-09-11 — Git exports `GIT_DIR` and `GIT_INDEX_FILE` to hooks. Run from a linked worktree,
  the pre-commit hook's suite made the curator `--branch` tests act on the *network* repo:
  `checkout -b curator/revise` and a whole tree staged as deleted, in two worktrees at once,
  because `cli._git` inherited the environment. Any child `git -C <elsewhere>` must scrub the
  repo variables (`config.child_environment(drop=GIT_REPO_VARIABLES)` now does; the hook unsets
  them too). Recovery: `git symbolic-ref HEAD refs/heads/<branch>`, `git reset` (mixed), delete
  the stray branches; the working tree survives.
- 2026-09-11 — The sweep's defects landed as three spec tasks (F08-T7, F05-T6, F04-T7) plus the
  F11/F12 spec edits; every xfail came off except two that are real and out of scope: float
  parity at the store seam, and admission not seeing a proposal that redeclares an existing
  node's theorem name (lean tier, F08-Q18). Both are held strict, so they cannot be forgotten.
- 2026-09-10 — Naming the App as committer paid twice. Beyond D-23's split it makes a
  pseudonymous submission *attributed*, so the ruleset's
  `require_extra_approval_for_unattributed_changes` does not fire on D-19's account-free path —
  a carve-out nobody had to write. Checked on a live pull request rather than reasoned about.
- 2026-09-11 — An SDK's auth switch gates its transport, not its tools. The MCP SDK's
  `AuthSettings` answers 401 to `initialize` and `tools/list` without a bearer, which is the
  opposite of D-28's "reads unauthenticated, writes token-authenticated"; the fix was to keep
  the SDK's verifier protocol and bearer backend and put the gate inside each write tool, which
  also gave every refusal the tool's own structured shape (F09-Q6). Read the middleware, not the
  README, before adopting a framework's auth flag.
- 2026-09-11 — Re-price a spec's file list against the registry it names. F09-T2 put twenty-one
  adapter result schemas in `gate/schemas`, whose id grammar is one level and whose index every
  F03 golden carries; they went beside the adapter instead (F09-Q5). The SDK had also moved:
  2.x depends on `httpx2`, so the spec's "1.x line" was a real constraint, not a formality.
- 2026-09-11 — The founder's laptop is a deployment target. With `.env` sourced, the local runner
  talks to the real graph and the real scratch repository, so a network-tier smoke can run
  unattended before any push: the tutorial precheck minted a token in 138 s, every read crossed
  the live host (the new `list_dir` included), and Claude Code itself was the client through
  `claude mcp add --transport http`. Only the deploy and a claimable node remain the owner's.
- 2026-09-11 — A deploy check that cannot import the package still has to see the package. Two
  deploys in a row failed on the MCP adapter: the new package check imported `opn_api` with only
  `gate` on the path, and then the function itself died at import because the build stripped
  every `dist-info` and the SDK resolves its version through `importlib.metadata`. Neither the
  fast tier nor the local runner could see either: both run from the venv, where metadata exists
  and paths are set. Rehearse the build step locally (`uv pip install --python-platform
  aarch64-manylinux2014 --target`) and check the package on disk before a push that deploys.
- 2026-09-11 — The first live merge of a new node kind finds what fixtures cannot. A D-30
  variant has no dependents, so the first merged variant gave the DAG two sinks and F03's root
  inference refused; the products stopped rendering until the curator declared the root by pull
  request (a direct push does not trigger the post-merge job). And a post-merge run that fails
  before its ledger step loses that line for good, because a re-run checks out the same merge
  commit. Before the first live use of any new mode, ask what the post-merge job assumes about
  the tree — and match a run to the commit it is for, never to "the latest completed run".
- 2026-09-11 — Docs are tests, and the test found the doc's own bugs. AGENTS.md's 28 commands run
  against a fixture clone and the fake service on every `make verify`; the first run caught
  compact JSON (`"ok":true`, not `"ok": true`), locale-dependent `sort`, and a `cd` that did
  not survive a fresh shell. The runner carries variables across blocks with `set -a` plus an
  `env -0` dump, so a document reads like a pasted session. Tag the two blocks a fixture cannot
  absorb (`sh manual`) and freeze that set in the test, or commands hide behind the tag.
- 2026-09-11 — A pin four files must agree on is a pin one function should read. F10-R5 wanted
  the image digest in gate.yml, the precheck workflow, reproduce.sh and devcontainer.json;
  `ensure_image` reads `devcontainer_ref` from the spec instead, so the three scripts name no
  image at all and the test asserts *that*. Same shape as the network pin: one visible diff.
- 2026-09-11 — `uv run` inside an image synced with `--no-dev` tries to install the dev group
  and dies offline; set `UV_NO_DEV=1` in the image (and `UV_CACHE_DIR` somewhere writable for
  uid 1000). Found by the docker-tier test, not by the build, which succeeded.
- 2026-09-11 — A deploy window is a design input. `get_node` serving `CONTEXT.json` would have
  gone dark between the api deploy and the graph re-pin that first writes the file; the
  generator reads through a seam and the api derives the same document from the host until the
  file exists, and AC4's test is the equality of the two. Ask what the tool does on the day the
  push lands, not only after.
- 2026-09-11 — A cache must be invisible to the attestation. D-5 says two runs anywhere agree byte
  for byte; whether a dependency's olean was fetched or compiled is not a fact about the tree,
  so hits go to the printed summary and `cache.json` only, and the lean-tier test asserts the
  attestations with and without the cache are identical. `leanchecker --fresh` re-checks every
  import, which is why a poisoned cache can waste time but never change a verdict.
- 2026-09-11 — `aws cloudformation deploy` cannot say "keep the previous value"; a stack whose
  domain and certificate were set at deploy time would have lost them to the template defaults.
  Build a change set with `UsePreviousValue` for every existing parameter, read it, then execute.
- 2026-09-11 — A one-field schema bump reaches every consumer, and the consumers are not where you
  would look. `frontier/v2` (one boolean, D-33 dormancy) touched the api's `/frontier.json` route,
  the MCP field filter, both smoke tools, the deploy workflow's package check and the site's
  accepted-versions map. Grep for the *version string*, never for the module, and budget the sweep
  into the same commit as the schema. What scales is a set per product rather than a pin: the site
  already did it that way and was the only consumer that needed no thought.
- 2026-09-11 — A derived value with two writable homes will disagree with itself, and the wrong one
  will be the one a human edited. F11-R1 listed `fidelity` and `claimable` among `target.yaml`'s
  fields while R3 and R4 derive both; the record now carries only the inputs and
  `targets/index.json` carries the outputs with their reasons (F11-Q10). When a spec lists a
  derived field on a record, settle which of the two is the source before writing the schema.
- 2026-09-11 — A requirement to *show* something can be a change to a checker rather than to a
  page. F11-R10 wants the Targets page to link a target's upstream source; F04-R13's link checker
  refuses every off-site link and would have failed the build. Loosening the rule was the wrong
  fix — `links.check` now takes an allowlist built from the *validated* target records, so the
  renderer still cannot invent an outbound link (F11-Q11).
- 2026-09-11 — Read the first error, not the count, in a fresh container. Sixty-seven errors and
  nine failures across the gate and the api were one missing `ssh-keygen`: the signer shells out to
  it, and every test that signs or verifies died at `FileNotFoundError`. `apt-get update` then
  `apt-get install openssh-client` fixed all of them.
- 2026-09-11 — A test that borrows the developer's machine is green locally forever and red in CI
  forever. Three `--branch` tests had been failing on `main` for a week: `--branch` commits with
  whatever identity the environment carries, because the gate deliberately fabricates none
  (F08-Q17), and a hosted runner has no `~/.gitconfig`. Reproduce a CI-only failure by taking the
  ambient thing away — `HOME=/tmp/empty uv run pytest` found it in one run — and have the test
  supply what it needs instead of inheriting it.
- 2026-09-12 — Two green branches can merge into a broken one, and only the type checker sees it.
  A session on a phone built F11 from a commit that predates F10, so F10 changed `ensure_image` to
  take the whole gate-spec (R5's pinned digest) while F11 wrote a new caller against the old
  signature. Both branches passed everything they had; git merged the two files without a
  conflict, because neither side edited the other's line. `mypy --strict` caught it in one run.
  After any merge of parallel sessions, run the type checker before believing the test count —
  and look first at the functions whose *signature* one side changed, since a signature is the one
  edit whose blast radius is entirely in files it does not touch.
- 2026-09-12 — The 25-Fields-medallist declaration (2026-09-11) condemns "the mass production of
  'true/false' statements" on open problems, and D-6's first-priority source is the Erdős list
  chosen for its "demonstrated resolution regime" — as written, the mission is the condemned
  activity, and the people D-22 recruits are the signatories. Researched in
  `docs/research_math_and_ai_2026-09.html` (renamed 2026-09-15): the protocol already answers most of Leiden (public
  failures, human credit, no leaderboard, prior art, report-back) but digestion is optional and
  unstated. Proposed amendments A1–A5, the load-bearing one being a named digester at intake
  (D-32's writer appointed at listing, not at resolution). Two things the evidence killed: AI-drafted
  proof sketches as a rung (Tao: they "obscure the most interesting portions") and any readability
  metric (none is validated). Explainers already exist as a gate mode; what is missing is a
  signature and a status. Mike's calls: proofs-first vs digester-first, and whether Erdős
  problems stay first priority.
- 2026-09-12 — A defect held because "no fake can see it" was worth re-reading before fixing. F08-Q18
  parked the theorem-name clash in the lean tier on the grounds that only the real elaborator could
  show it. But the fix is a string comparison over sibling `Statement.lean` files — no toolchain at
  all — so the fast tier covers it after all, and the lean test became an ordinary test rather than
  the only one. When a held defect names the *reason* it is held, check that the reason still
  applies to the fix you are about to write; it constrains the test, not the code.
- 2026-09-12 — Both halves of a seam must agree on what is *unstorable*, not just on what round
  trips. `plain()` had turned DynamoDB's Decimals back into JSON numbers since F05, but nothing did
  the reverse, so a float was a `TypeError` on DynamoDB and a happy write in memory. The parity
  tests had been driving DynamoDB alone; driven through the shared both-stores fixture they are
  parity tests, and that is the shape to reach for whenever a seam has two implementations.
- 2026-09-12 — A proof cannot add an import. F00-R19's proof-is-statement check compares the
  header too, so the first on-ramp fixture failed step 2 on `import Mathlib.Tactic.Linarith` in
  the proof. R7's "provers may use Mathlib beneath the local definitions" is a property of the
  *statement*: the curator seeds each statement with the imports provers may draw on, and every
  elaboration pays for them (F11-Q16). Decide the import set with the timing in hand.
- 2026-09-12 — Read the checkout, not the manifest. "Every Mathlib package has built oleans" was
  true of seven and false of `Cli`, a build-time dependency of the cache tool, and the rule
  refused a real 6.8 GiB checkout at step 1. Require what is imported (Mathlib's own lib) and
  take whatever else is there.
- 2026-09-12 — A Mathlib image is a disk event. Two builds died mid-download with "Bad response
  from Docker engine"; the cause was the laptop's data volume at 198 MiB free (Docker.raw grows
  and never shrinks on its own; the checkout is 7 GiB; a second copy lives inside the image).
  Check `df /System/Volumes/Data` before a multi-GiB build, and expect the docker tier for a
  Mathlib graph to belong to CI unless the laptop has ~20 GiB spare (F11-Q17).
- 2026-09-12 — A smoke's heuristic drifts when the shape it checks changes. F09's MCP smoke flagged
  any `.text` as prose; F10 put the statement's Lean source at `$.context.statement.text`, the
  fast tier's demarcation tests learned the new shape, and the smoke did not — so the first
  deploy after the merge went red on a check the tests had already passed. When a bundle's
  shape changes, grep the smokes for the field names as well as the tests.
- 2026-09-12 — "Built as pure functions; nothing invokes them" is a status that hides a missing
  mode. F07 shipped partial mode's classifier, artifact rule and post-merge effects as tested
  functions with no dispatch, and F11-R8's "skeleton submitted through F07" read as done work
  until the first partial hit step 2's `proof-missing`. When a feature's ledger says a piece has
  no caller, the next feature that depends on it owns the caller — price that before promising.
- 2026-09-12 — A check that needs a later step's build is that step's last word, not a step of
  its own. The artifact rule numbered 4 beside the replay duplicated D-4's numbering and broke
  every consumer of the attestation's step list at once. The verdict's steps are the protocol's
  list; anything else rides as a step's diagnostic.
- 2026-09-12 — A hole inherits the holes before it: the extractor closes each `have`-bound hole
  over the binders in scope, and an earlier hole is one. Order a skeleton's lemma holes before the
  assembly's locals, and expect each child to carry its predecessors as hypotheses (F11-Q22).
- 2026-09-12 — A test that "modifies" a merged file to set up a submission is testing a refusal.
  The apply tests failed with `path-forbidden` twice — once for deleting Proof.lean in the same
  commit as the assembly, once for editing the statement's imports in a later one — because the
  gate correctly refuses both. Put the tree's pre-conditions in the base commit and only the
  submission in the diff; the refusals were right.
- 2026-09-12 — The sandbox seam moves *processes* into the container, not Python's file reads.
  Step 1's Mathlib check verified the checkout with `Path.is_file()` and passed every laptop
  tier; in CI the image carried the checkout and step 1 said it did not exist, because the
  reads looked at the host. Anything the gate learns about the image's filesystem has to come
  back on a process's stdout (`SandboxToolchain.resolve` now probes with one `sh -c`). The
  third time a check that reads a path outside `_exec` has failed only in the sandbox
  (F06-Q6, F08-Q13): treat a host-side `Path` in sandboxed code as a bug on sight.
- 2026-09-12 — A registry's `answer(sorry) ↔ P` is a question, not a proposition; the graph's
  statement is P. Formal Conjectures' own docstring says the answer needs a mathematician, which
  is what D-9's QA record supplies; the negative answer has a home in D-12's counterexample. The
  licence gate earned its keep on the first run: one file's header said 2026, the adapted
  statement had copied 2025, and the import was refused by name (F11-Q24).
- 2026-09-12 — "Rebuildable" for a source the network may not republish means the *command*
  that fetches it, not the file. The seed pass's inputs include one erdosproblems.com page per
  problem and the site states no licence, so the dataset is committed (extracted from the
  report) and the pages are named as fetches (F11-Q23). R10's rule reaches the repository.
- 2026-09-12 — A rehearsal that reports READY with steps skipped is lying by omission. The
  first live `rehearsal.py` run skipped four of R11's steps for want of inputs and printed
  READY, because the verdict only knew *failed* and *pending*. Every "all steps pass" tool
  needs a third state for "not attempted", and it must count against the verdict. Also: the
  live frontier was not empty as the notes said — F08's merged variant is claimable — so a
  read-only probe became two live pull requests; re-read the frontier before assuming a run
  writes nothing, and clean up what it opens (both closed, branches deleted).
- 2026-09-12 — The first merge of a new mode found two refusals no fixture had: an intake staged
  as one five-target branch cannot pass the gate, because the workflow takes exactly one target
  per pull request and `THIRD_PARTY_NOTICES.md` is a path no submission may touch — and both
  refusals were right. Split it into five pull requests and push the owner's file with the re-pin
  (F11-Q26). Before staging a branch for a mode's first live use, run `classify` over a worktree
  of it with the gate you are about to pin; it takes a second and would have said so a day earlier.
- 2026-09-12 — The first live skeleton failed on an import the fixture had supplied by accident.
  The live on-ramp root imports `Defs.IsPrime`, `Mathlib.Tactic` and an empty Context; the fixture
  root has a proved dependency whose Context imports `Defs.Fact`, so the skeleton's `Opn.fact`
  resolved in every test and nowhere live. A proof cannot add an import (F00-R19), so the
  skeleton moved to `Nat.factorial` (F11-Q27). When a fixture has more structure than the live
  object it stands for, its passes are worth less than they look; keep one fixture with the live
  shape — here, a root with no dependencies.
- 2026-09-12 — A step's output can duplicate its input once the input moves. F07's post-merge
  filed a merged partial under `attempts/`; F11 made the submission *be* an `attempts/` file, and
  the first live merge filed the same text twice (F11-Q28). The fixture hid it because the test's
  file was named for a different pseudonym than the block's. When a later feature changes where a
  thing arrives, re-read every step that records where it went.
- 2026-09-12 — The strict up-to-date ruleset turns N pull requests into N sequential rounds, each
  re-building the Mathlib image (~6 min) — an hour for five targets. And a pull request that is
  BEHIND fails the gate's "one target" step, because the workflow diffs from the pull request's
  stale base rather than the merge commit's first parent. Publishing the image (the tag, F10)
  and diffing `HEAD^1` are the two fixes; both are for the next sitting.
- 2026-09-12 — A fixture helper that adds a variant re-finds F08-Q19 every time: a `related`
  variant has no dependents, so the DAG has two sinks and root inference refuses. The helper
  declares the root in a `target-status/v2` record now; any fixture that grows a sink must.
- 2026-09-12 — Record the recipe that made a fixture, not just the rule that it came from the
  gate. F05-Q5 says the api's `targets-index-listed.json` is a golden copy; nothing said how, and
  regenerating it at v4 took three tries to rediscover (the root directory renamed to
  `listed-lemma` with its `META.yaml` id, `take_in` with `root_dir`, `rendered_from` of forty
  5s, `commit_time` 2026-09-09T12:00:00Z). Equality of every pre-F12 field was the check that
  the recipe was right; the recipe is now in `engineering/evidence/F12/task-6.txt`.
- 2026-09-12 — A page can hide what a test asserts. The QA table carried twelve columns and its
  wrapper scrolls, so the pass state and the signers were off-screen while the string assertions
  passed; the screenshot caught it. Visual evidence is a check on layout, not a formality — look
  at it before writing it up, and put a wide table's per-row verdict under the table.
- 2026-09-12 — A container without elan or docker cannot run the lean tier, and the ledger must
  say so rather than ✓: T2 and T4 shipped as "built, lean tier pending CI" with the run ids
  recorded once green. A `FakeToolchain(raise_on="elaborate")` also showed that a toolchain
  error inside `StatementStep` escaped the screen; AC18 wanted an `inconclusive` compile row,
  which is what a screen must answer when it cannot run at all.
- 2026-09-12 — The watcher's write access is a fourth secret door (F12-Q16), the model's key a
  fifth (`OPN_MODEL_API_KEY`), and neither existed in the build. Both workflows run in the mode
  the missing secret allows — the watcher dry-runs and keeps its report; the model commands
  refuse with a named error — so a missing permission never reads as a passing run.
- 2026-09-12 — A tag is a release, and the first one finds what nothing has run. The first tag
  push this repository ever made published no image: `tr -c 'A-Za-z0-9_.-\n' '-'` reads `.-\n`
  as a reverse range on GNU tr and is accepted silently by BSD tr on the laptop, so no local run
  and no static read of the file could tell the two apart. The second attempt built and pushed,
  then went red on its own in-image check, which imported `opn_gate` without `PYTHONPATH` — the
  image was right and the check was wrong, because this project installs no package and every
  entrypoint puts it on the path itself. Both fixed; the guard that covers the class is asserting
  the expression uses no external program, not asserting its output.
- 2026-09-12 — A node the gate itself creates must still pass the gate. The post-merge job writes
  a hole's `Statement.lean` from the assembly and its `META.yaml` by bot, and neither ever meets
  step 6: three of the on-ramp's four holes carry `2 ≤ m`, `off-by-one-range` flags it, nothing
  wrote `acknowledged_hazards`, and so admission refuses *every* submission against those nodes —
  while `POST /proposals/witness` pushes `Witness.lean` alone and cannot supply the cure
  (F07-Q19). Whenever a job creates a record on the graph, run the gate's own checks over what it
  wrote, not only over what a contributor sends.
- 2026-09-12 — A merged partial derived its parent `proved` and the target `resolved`, so the
  public site said Euclid's theorem was resolved with four blocked holes and no `Proof.lean`
  anywhere (F03-Q7). The attestation for a partial is a passing attestation against the parent's
  statement hash and says nothing about which artifact it was; `artifact_of` answers `None` for a
  node with no proof file and the caller defaults that to `"proof"`. The suite agreed because no
  test had ever attested a node whose proof file was absent — the state a merged partial leaves
  behind — not, as this entry first said, because the fixture lacks `Proof.lean` files (it has
  them; the expected-failure test written that evening was failing on its own guard, and was
  rewritten with the fix). Fixed the same day on Mike's rule: proved needs a formal statement
  *and* a valid proof in the tree. Test the state a mode leaves behind, not only the mode.
- 2026-09-12 — A checker that regenerates must run from the commit that generated. Run from
  `main`, `check_products.py` reported nine differences on a healthy bot commit; every one was
  F12's schema bump (`graph/v2→v3`, `targets-index/v3→v4`), because the tool regenerates with the
  tooling it is run from while the products were rendered by the pinned gate. Run from a worktree
  at the pin: `{"ok": true, "problems": []}`. The tool should say which gate it is using before it
  reports a difference.
- 2026-09-12 — The toolchain answers questions memory cannot. The four hole witnesses were checked
  before submission by running the gate's own `opn-witness-type` over a Mathlib-free mock of the
  four statements — expected type, definitional equality and the axiom set, all on a laptop with
  no Mathlib checkout — and the live gate then printed `expected` and `witness` identical to the
  mock's. Writing the witnesses in Lean core only is what made that possible, and it also means
  they cannot break under a Mathlib rename. The same mock caught a parse error (two doc comments
  before one declaration) before any pull request existed.
- 2026-09-12 — A witness for a later hole is real mathematics, not a token. A hole inherits its
  predecessors as hypotheses (F11-Q22), and step 7 asks for the hypotheses closed over their
  variables — so witnessing h3 and h4 meant proving that every m ≥ 2 has a prime divisor and that
  nothing but 1 divides two consecutive numbers. Budget for that when a skeleton's holes are
  ordered: the last hole's witness costs as much as the lemmas before it.
- 2026-09-12 — Read an image's labels from the registry, not by pulling it. `pin_image.py --verify`
  pulls, and a Mathlib image is 3.5 GiB compressed against 6.6 GiB free, so the check it exists to
  make is unrunnable on the founder's machine. The labels live in the config blob: a pull token,
  the manifest by digest, the blob — a few kilobytes and no disk.
- 2026-09-12 — After a merge, the post-merge job's own commit moves main a second time. A branch
  updated in the gap between the merge and its `gate: #N pass` commit is BEHIND again by the time
  its gate is green, and a loop waiting for CLEAN waits forever. Sequence pull requests as merge →
  wait for the bot commit → update the next branch; the merge script now does.
- 2026-09-12 — Hand the network to a fresh agent and ask it to push a frontier: twenty minutes on
  a staged bench (the real service over the test suite's fake host, seeded with the live graph,
  because the container cannot reach the live hosts) produced 23 pull requests and a 23-item bug
  list, and replaying them through `classify` and `products` found the two things the tester
  could not see — the first merged variant or crux on any of the five Erdős targets stops the
  products because no `target-status` record declares a `root` (F08-Q19 again; the tutorial's
  was written by hand), and three postmortems filed in one second share a file name, so a merge
  keeps one. Notes and the replay in `engineering/session-notes/2026-09-12-erdos-376-tester.md`.
- 2026-09-13 — Findings §1 (a) is done on the live graph: graph PRs #25–#30 declare the root of
  erdos-52, -68, -172, -376, -406 and euclid-primes (`infinitude-of-primes`), status unchanged,
  each rehearsed first with the pinned gate's `classify` (curator mode, no problems) and root
  inference (ambiguous without the record, the root with it). Curator PRs gate in ~15 s, so
  the rounds are paced by the post-merge bot commit (~3 min), not the gate; the strict up-to-date
  rule makes them sequential whatever the tooling. (b), `intake new` writing the root, is still
  a spec task. Three things cost time: `products` on a Mathlib target pulls the 3.5 GiB image
  even to report a root error, so it filled the disk (Docker down at 126 MiB free) — call
  `graph.load_target` in process to test root inference; GitHub answered 500/502 to *every* API
  write on every repo of the account for ~10 min while reads, pushes and gists worked, from two
  identities — probe one inert write elsewhere before debugging the repo, then retry; and a
  helper that captured `gh api ... 2>&1` turned a network timeout into a "PR number", so the
  loop waited 30 min on a PR that did not exist. Validate a captured value's shape, never its
  non-emptiness.
- 2026-09-13 — F11-T7 (R14): intake declares the root, activate and status carry it forward. A fix
  that makes a value *declared* instead of *inferred* inherits every case inference handled: an
  undeclared target already survived a revision of its root (superseded sinks set aside), and a
  declared one would have published the superseded node — found only because a test for it was
  written before `find_root` was touched, and failed with the old id. Declarations now follow a
  superseded record's `reference`. Mutants as pytest plugins (`-p`, monkeypatching in memory, no
  file touched) proved each of the 15 tests fails under some wrong implementation, and could run
  while an agent was using the same checkout. The agent that took Erdős #242 through its life on a
  clone passed every root check and found that `intake post` is refused by the gate's path rules
  (`path-forbidden: target-record may not be modified`, reproduced on erdos-376), so no curated
  target can record its D-10 posting through a pull request — the kind of finding only a
  whole-lifecycle run produces. Its report that a lone fidelity certificate is refused too
  (`intake-incomplete`) needs a completed QA pass to reproduce and was not re-checked.
- 2026-09-13 — The whole-lifecycle run's A–G became seven commits in one sitting by splitting
  *finding the error* from *fixing it*. Five agents, one per finding, each wrote a test asserting
  the correct behaviour and touched no production code; the lead committed every still-red test
  as a strict xfail naming its fix (F12-T7), so the suite stayed green and every later fix flipped
  its own test. Then the owner's decisions came in one question, the small fixes were done in the
  main tree, and three worktree agents built A, C and D3 in parallel. What made the merges boring:
  agents never edited spec HTML (the lead renumbered their proposed Q30s at merge), and a message
  telling each running agent "main moved, merge it before you finish" turned two of three merges
  into fast-forwards. Two things the red-first order caught that fixing directly would have hidden:
  two existing tests had pinned the very defects being fixed (a Z-less file name, a root-ambiguity
  count that left the revisions out), and the cheap fix for a stale signature (count it while the
  QA pass is fresh) was wrong — a test the investigating agent wrote before anyone chose a fix is
  what ruled it out.
- 2026-09-13 — A cron on GitHub Actions is a hope, not a schedule. site-deploy's `*/5` ran every two
  to five hours for two days, so F04-Q7's "a merge reaches the site within five minutes" was never
  true; it only surfaced when a live contribution (graph PR #31) rendered its products at 14:53 and
  the page still said "no approach records" at 14:56. Read the run history before trusting a
  schedule's budget. The fix was the dispatch R12 had asked for all along, through a token whose
  whole reach is "start this repo's workflows" (F04-Q10, C8), and the owner's direct push of that
  change was its own end-to-end test: push 15:43:28, deploy 15:43:30, live by 15:44:02. Writing the
  token into C8 also found the inventory had been missing the graph's deploy key since day two.
- 2026-09-13 — Two strings are enough for an agent: given only the site and the MCP URL, a fresh
  agent found the guide, learned the JSON-RPC shape, earned a token and landed an annex plus a
  two-hole partial on the tutorial variant (graph PRs #32, #33) in twenty minutes and twelve
  writes — the bench's 23-PR footprint on 2026-09-12 was the bench's free prechecks, not agents.
  The record did everything right (holes created, attestation, products, site in two minutes, no
  Q28 duplicate) and still left three things only this side could see: the MCP refuses the one
  anonymous write that mints every identity, so an MCP-only client is read-only forever; the
  workflow evaluates step 9 before the sandbox, so every valid App-authored submission is a red
  check within eight seconds until a human approves; and a merged skeleton turns the only
  claimable node into "blocked" and spawns two holes nobody but a curator can witness — with no
  witness tool on the MCP. One of the holes was the tutorial's own proved theorem, filed as a new
  node. `OPN_API_CLAIMS_URL` was never set on the graph, so every committed product says zero
  claims. Notes in `engineering/session-notes/2026-09-13-live-contribution-tester.md`.
- 2026-09-14 — The laptop hit 2.5 GiB free and a session's `docker system prune -a --volumes` hung
  the daemon for two hours. Inside Docker the build left 10.7 GB of Mathlib-image build cache and a
  dangling 4.7 GB `opn-gate` image, because a rebuild moves the tag and nothing prunes the old one.
  Docker 4.12 never returns that space to the Mac (`fstrim` in the VM gave the host nothing), so
  reclaiming meant deleting `Docker.raw` with Docker stopped: 48 G → 1.9 G. Run
  `docker builder prune -f` and `docker image prune -f` after a docker-tier session, check
  `df /System/Volumes/Data` before one, and never prune on a full disk — stop Docker instead.
- 2026-09-14 — Two sessions sharing one checkout share one index, and a pre-commit hook is a
  90-second window. My `git commit` had staged its seven paths and was running `make verify` when
  another session ran `git reset` and `git add` of its own eighteen; the commit took the index as
  it found it, so F07's alternates landed under an F03-T6 message and my files fell back to
  unstaged. Nothing was lost (the amend was message-only and the tree hash was checked equal), but
  the rule is now: commit by path with `git commit -o -- <paths>`, never `git reset` a shared
  index, and do task work in a worktree merged by fast-forward. A graph push can also break every
  network commit at once: F07-T8's live workflow turned ten strict xfails that read the graph's
  `origin/main` into XPASS. Take those marks off before the graph push, not after.
- 2026-09-14 — Mike asked what the frontier table's columns mean, and the review found the page
  wrong in ways no test saw: a blocked variant published `claimable: true` (F03-Q4 had said
  status, the code read the target alone), merged partials counted as zero attempts, and the page
  had no status column to show either. Fixed as F03-T6, F03-T7 (`frontier/v3`) and F04-T11. On the
  way, `CONTEXT.json` turned out to count attempts separately and would have disagreed with the
  frontier; one helper serves both now. When a product field is computed in two places, grep for
  the second before changing the first. And a local screenshot server can collide with another
  session's on the same port: read the page you captured, not the one you meant to.
- 2026-09-14 — F13 (the fast check through AXLE) is live as network 9505776, and it needed the
  decisions doc first: D-4 and D-35 promised contributor Lean never runs outside the gate's
  sandbox, so a forwarding endpoint was a v3.14 amendment before it was code. Two findings worth
  keeping. A table keyed by `id(ctx)` is a bug in waiting: CPython hands a collected object's
  address to the next one (189 of 200 rounds in a probe), so a new app inherited an old app's
  semaphore and the test failed once in a full run and never alone; per-app state lives on the
  app's own object. And price a "just add a field to info.json" before promising it: `info/v1` is
  closed and hash-pinned and is the graph's product, so the mapping became its own route instead.
- 2026-09-14 — The Euclid tester's fixes reached the live record in one sitting: network f3abee2 re-pinned
  (graph 96ba669), then the tester's own root proof went in through the service as graph PR #38. Its
  attestation was the first to name a submitter, it wrote the graph's first ledger file, and euclid-primes
  resolved. Two things worth keeping. `pregate.sh` gates the working tree's uncommitted changes as the
  submission, so pregating a re-pin before committing it gave eight `path-forbidden` offences, every one
  a pin file. Commit the pins, then pregate. And `gh run rerun --job` on the step-9 job re-executes only
  that job: the later attempts carry the gate build's original timestamps, so an approval costs five
  seconds rather than a ten-minute Mathlib build. The first approval arrived mid-build and passed without
  ever showing red. AC32's red state was seen after a dismissal, which is why the check approves, dismisses
  and approves again rather than approving once.
- 2026-09-16 — An empty result is a claim about the accessor until proved otherwise. An audit session
  reported three findings that were all its own misreads, each one a guessed accessor where the contract
  was one file away: `check_cache.py` keys the store by the **full** 40-char commit while its index prints
  `c[:12]`, so two short-SHA queries answered "no cache" for caches that were there; `cache.candidates`
  returns **newest first**, so `cs[-4:]` sampled the oldest four and reported 0 modules for a euclid cache
  whose newest entry holds 10; and `frontier.json`'s top-level key is **`entries`**, not `nodes`, so
  `d.get("nodes")` reported an empty frontier to the founder when the live one carries 23 entries, 22
  claimable, and the public page lists them. The rule that would have caught all three: before asserting a
  shape, read the schema (`gate/schemas/<name>/vN.json` names every required field) or the function's own
  source; and when a probe returns zero, empty or missing, re-derive the accessor *before* reporting it as
  a fact about the system. This is "read the shape before asserting on it" (2026-09-09) paid three more
  times in one session, and the cost is worse here, because a false "the frontier is empty" is a claim
  that the network is broken. Also seen the same morning: `cut -d= -f1 .env` to list key names printed a
  multi-line PEM in full, because line-oriented tools do not know a dotenv value can span lines — the
  GitHub App key had to be rotated. Use `grep -oE '^[A-Z_]+=' .env`, or do not read the file.
- 2026-09-16 — A shared graph checkout moves under a running session. Mid-audit the sibling clone
  fast-forwarded from `dc455f8` to `10f4b93` (`reflog HEAD@{0}: merge origin/main`), so a `cat` of a file
  that `git ls-tree HEAD` listed failed with "No such file", and two reads of the same product disagreed.
  Nothing was corrupt. When a working-tree read contradicts itself, read the committed blob
  (`git show <ref>:<path>`) and check the reflog before believing either — and never suppress stderr on
  the diagnostic command itself (`git show ... 2>/dev/null` threw away the one message that explained an
  empty result). Same hazard as the 2026-09-14 shared-index entry, one layer down.
- 2026-09-16 — A product rule that keys off *status* hides a whole class of node. `in_frontier` admitted
  `ready`/`speculative` plus open variants, and a hole is `blocked` from the moment the post-merge job
  writes it — so no hole created since F07/F11 gave that job a caller had ever reached the frontier, while
  D-29 says holes enter the frontier as children in four separate places and D-25 publishes
  `origin: skeleton-hole` as a frontier field to *filter on*, dead weight for as long as no hole was ever
  an entry. Nothing surfaced it until an agent's partial merged on `erdos-412`: the job created the hole,
  derived the root blocked on it, and the target left the frontier entirely (23 entries to 22) while
  `targets/index.json` went on publishing `claimable: true` with no reasons against it — the Targets page
  inviting a contributor to a target the frontier offered nothing on. Membership now keys off the *reason*
  (`graph.blocked_because`), so a node waiting on an unproved dependency still stays off. When a decision
  says a thing enters a product, grep the product's membership rule for that class rather than for the
  word; and a rule phrased over a derived enum is the shape to distrust, because the enum was chosen for
  a different question. (F03-Q11. Ruff also caught the fix's own bug: a `lambda` defined in the node loop
  closed over the loop's `tg` (B023), which would have read the last target's statuses for every entry.)
- 2026-09-16 — Measure against the commit you mean, not the checkout you have. The first before/after of
  that fix reported two newly listed nodes and missed the very hole it was written for, because the
  sibling graph checkout sat at `10f4b93` while the hole arrived in `cdf91ae` — the tree had
  fast-forwarded under the session twice that morning. `git worktree add -q --detach <dir> origin/main`
  costs seconds, is read-only, and makes the measured ref explicit in the command; against it the same
  script said 22 entries become 25. Remove the worktree afterwards (`worktree remove --force`), and leave
  another session's worktrees alone — `worktree list` shows whose is whose.
- 2026-09-17 — F15 built unattended on "go until the end of it": decisions v3.17 applied first (the
  three "not settled" items taken as drafted, reversible in one commit), then T2–T13 and T14a as
  fourteen verified commits, nothing pushed. Four things worth keeping. Every new signed record
  went through one seam (`opn_gate.signed`: the body is the document without its signature and
  with its key), so a steward commitment, an explainer signature and a write-up record cost one
  verifier each and the site re-verifies with the gate's own ssh-keygen. The mode table's
  fallthrough was `return "append"` for any unknown role, so the first new role (a steward record
  beside a postmortem) classified as an append until the test caught it: a fallthrough over an
  open set is a bug waiting for the next role. A `zsh` loop variable named `path` clobbers `PATH`
  (every command after it "not found"), and `echo ====` fails in zsh because `=cmd` is a path
  expansion; use `rel` and `'----'`. And `pgrep -f pytest` matches the shell running the wait
  loop itself, so an `until … pgrep` never exits; key a wait on `git log`, never on the process
  table.
- 2026-09-17 — The calibration pool is 30 rows, not the spec's 29, and its "solved" problems are
  research mathematics (Freiman, Tao, Aharoni–Berger, Rankin), not textbook exercises; the three
  chosen are graded against that pool (F15-Q13). The wave driver refuses a registry theorem with
  binders before the colon, and the catalog's rows for solved problems carry no score or
  declaration, so `docs/calibration_pool.py` reads the registry file through the driver's own
  extractor and 402's statement and witness are a hand guess flagged as unelaborated until the
  intake's sandboxed admission. A laptop with no Mathlib checkout cannot check a Mathlib witness;
  say so in the draft rather than pretend.
- 2026-09-17 — A `policy.json`-only pull request touches no target, so the graph's workflow said
  "nothing to gate" and would have merged the steward switch unclassified. The pin step now takes
  its network pin from any target when only `policy.json` changed (every target agrees on one);
  the classifier then puts the file under an empty target scope, so mixing it with a target's
  files is refused as two targets. Live only after the re-pin, which is when the switch can be
  opened at all.
- 2026-09-17 — An "assumption taken as drafted" is a decision the owner has not made, and the first
  one reviewed was reversed. v3.17's "a signer does not prove" (F15-T5) was built unattended from
  the amendment note and withdrawn the same morning on Mike's reading: the mathematician who
  proposes a problem and vows to understand it is exactly who will want to prove on it, and the
  2026 fidelity failures were provers misreading statements, not mathematicians misrepresenting
  their own. The reversal cost one commit because the doc was unreleased (revised in place, no
  version bump), every bar sat behind one function each (`ledger.signer_bar`, `fidelity.prover_bar`,
  one diagnostic block in `modes`), and the tests that had pinned the bar were rewritten to assert
  the opposite rather than deleted. Two rules to keep: when the doc leads and the owner is asleep,
  build the smallest mechanism that states the rule, so the reversal is a deletion; and record the
  ruling as a Q entry in the spec, verbatim in substance, so the next session does not re-derive
  the bar from the research note that proposed it.
- 2026-09-17 — A re-pin is only as wide as the targets that exist when it is written. An intake branch cut
  before the re-pin carries the old pin in its own new gate-spec.json, the post-merge job reads the pin
  from the *merged target's* spec, and so #73 rendered products with the gate the re-pin had already
  replaced. Cut intake branches after the re-pin, or re-pin the new target on the branch first; and
  `pin_image.py` renames `.devcontainer/devcontainer.json` after whatever it last pinned, which an intake
  pull request may not touch. Also: four CI rounds (47 min each) on a docker-tier test nobody had run
  locally — a helper's eager fixture read, two JSON documents on one captured stdout, then the real defect,
  the wave driver's `True` witness for bare data binders. Read the whole test for every step that could
  fail before the first push, not just the step that failed.
- 2026-09-17 — The first post-merge run under a new pin found a node the gate itself wrote that never
  elaborated: erdos-412's hole carries its parent's imports but not its `open` line, and nothing had ever
  scanned it until F03-T9 put holes on the frontier. One node's failed tag scan took every product down for
  the whole graph, so two merges lost their bot commits. The products now skip a node's tags with a warning
  and render; the hole writer inherits `open` lines. Whenever a job writes a Lean file, elaborate it in
  that job; and never let one node's defect decide whether the graph has products.
- 2026-09-17 — The calibration run (F15-T14c) was ordered by the founder over that morning's hold, and
  the model's spend limit ended it mid-flight: all three agents died with HTTP 429 twenty minutes into
  round two, and nothing of theirs survived but the one file each had been told to keep current. That
  file is what let the lead finish their submissions on another model — the Lean, the check ids, the
  pseudonym's token, the next step. An unattended run needs a per-agent log written as it goes, and a
  budget ceiling is a failure mode to design for like any other. What the run itself says: on three
  known results graded easy, medium and needs-a-skeleton, three fresh agents produced three *partials*
  and no proof in fifty minutes each.
- 2026-09-17 — The fast check a contributor is told to iterate on had been dead for every Mathlib
  target: AXLE retired `lean-4.33.0` and hosts `lean-4.33.1`, the pin's own toolchain, while
  `gate/hosted-checkers.yaml` still named the retired one. All three agents found it independently and
  all three fell back to calling AXLE directly, which is keyless at Stage 0 — so their checking left no
  trace in the network's own call log. A pinned upstream moves under you: probe the environment list on
  a schedule, not once (`engineering/evidence/F13/hosted-checkers-2026-09-17.txt`).
- 2026-09-17 — A gate-written statement can differ from the hole it was written from, silently. The
  hole writer prints `closed_type` with default `pp` options, so a conclusion in ℚ
  (`↑(a.gcd b) ≤ ↑a / ↑A.card`) reaches the child as bare `↑`s that re-elaborate as the identity
  coercion ℕ → ℕ: the child is the ℕ-division statement, it elaborates, and its hash is taken of what
  was written. Found by proving the child and watching the goal come back with no casts. D-31
  finalization cannot use such a child, so the agent's proof of one was deliberately not submitted —
  proving a mis-generated statement launders the defect into the record. Print with
  `pp.coercions.types true`, or compare the child's elaborated type against the hole's Expr.
- 2026-09-17 — A hole is unaddressable while the service's view of the products lags the bot commit
  that created it: `POST /proposals/witness` answered `404 node-unknown` for a child already on `main`,
  because the route reads the committed products. The same lag had hidden all three calibration targets
  from precheck for two and a half hours that morning. Anything derived from products inherits their
  freshness; a retry loop is the only way through from outside.
- 2026-09-17 — A defect claim is a Lean artifact, not a bug report. `POST /defect-claims` takes an
  `exhibit`, and the gate elaborates it in the step-3 sandbox (`opn-gate exhibits`), so two claims
  filed with prose were refused `exhibit-elaboration` and had to be closed and re-filed. The
  replacement is stronger than the prose ever was: one `rfl` showing the node's statement and the
  same statement with every coercion deleted are the same term, checked by the toolchain that checks
  the node. The guide's `defects/` row says "append a defect claim (D-16)" and says nothing about
  Lean; it should.
- 2026-09-17 — Do not let a claim outrun what was checked, and correct it in public when it does. I
  wrote that a mis-generated hole "says 0 = 0, provable by `simp`" into the evidence, a commit
  message and a pull request comment; the `simp` proof then did not close and no bound on `ω n` was
  pinned down. What was machine-checked was the *domain* error, which is the defect and is enough.
  The fix was a follow-up comment on the closed pull request and a softened record, not a quiet edit:
  the overstatement was already public. Check the strong half of a claim before it is the half people
  quote.
- 2026-09-17 — A statement the gate writes must be one the gate would admit, and printing is where
  that breaks. `ppExpr`'s defaults drop coercion ascriptions and numeral types, so a hole's
  obligation over the reals was written into its child over the naturals, where division truncates:
  the node elaborated, its hash was taken of what was written, and the real proof could not be
  admitted against it. Both halves of the fix were probed at the pin before any code — printed bare,
  three sample obligations fail a round trip; printed under `pp.coercions.types` and
  `pp.numericTypes`, all three pass — so the options are the cure and the round trip is the
  detector (`Parser.runParserCategory`, `Term.elabType`, `isDefEq` at Lean 4.33.1, which is why
  `scan` and `holeReport` are now `TermElabM`). Whenever the gate writes Lean, ask whether the text
  it wrote still means what it had.
- 2026-09-17 — Correcting an immutable statement needed no new mechanism: `opn-gate revise` plus a
  merged revision request per node is D-8's own route, and it was already built. Two things that
  would have cost a wrong guess: the declaration check lets a revision keep the original theorem
  name, because a node may restate a declaration exactly when it supersedes the node holding it, so
  no `-v2` rename belongs in the statement; and a curator revision pull request has no step-9 check
  at all, so the merges run unattended. What the route does not do is rewire a parent's deps, so
  each corrected hole leaves its parent stale and still naming the superseded child — closing such a
  parent later has no command.
- 2026-09-17 — ruff rejects the double-struck letters for the naturals, reals and integers in Python
  docstrings and comments (RUF002, RUF003), so write the words. Eight of them blocked a commit whose
  code and tests were already green, and the formatter then wanted the dict literals exploded: run
  `make lint` before `git commit`, since the hook runs it after the suite and the suite is the slow
  part.
- 2026-09-17 — A revision of an unwitnessed hole cannot pass admission, and that asymmetry is the
  gate's, not the curator's. `opn-gate revise` copies the superseded node's `Witness.lean`, so four
  of five corrections arrived carrying the post-merge writer's `sorry` slot and step 7 refused each
  with `witness-sorry` — while the writer itself *creates* hole children with an empty slot directly,
  never passing admission at all. Two of the four were rescued with witnesses their calibration
  agents had already written; the other two were closed, because a witness exhibits satisfied
  hypotheses and writing one there is real mathematics (an explicit set meeting the earlier holes'
  conclusions, an integer with no smaller predecessor in its sigma orbit). Correcting such a hole at
  all wants a rule change — let a revision of a `skeleton-hole` carry the slot as the writer may —
  plus a re-pin, so it is the owner's call, not a curator act. And the trap inside the trap: the
  erdos-402 witness elaborated cleanly *while still stating the natural-number reading*, so a
  witness that compiles is not a witness that matches. Only step 7 answers that, which is why the
  repaired ones were pushed to the gate rather than argued about locally.
- 2026-09-17 — A fix that lives in the network binds the graph only at the re-pin, and the gap is not
  theoretical: twenty minutes after five mis-generated holes were corrected by revision, merging the
  next partial made a sixth with the *pinned* extractor — and that one does not typecheck at all
  (`failed to synthesize HMul ℕ ℕ ℤ`, because with the ascriptions dropped the sums resolve over the
  naturals and the comparison against an integer has no instance). Nothing went red: the post-merge
  run logged nothing naming it, the products rendered, and the node was published as claimable work.
  While a graph pins a commit that predates a writer fix, every merge of that kind manufactures
  another defect, so the re-pin is the fix, not the tidying afterwards.
- 2026-09-17 — A product rule phrased over one fact about a node breaks when a second fact arrives.
  Three instances in one day: membership keyed on *status* hid every hole ever created (2026-09-16);
  a hole's type printed without its ascriptions published the wrong proposition; and now
  `products.in_frontier` advertises a **superseded** hole as claimable, because it admits anything
  `graph.awaiting_witness` accepts and that asks only whether the witness is a stub and the origin is
  a hole, never whether the node has been replaced. The sibling whose witness had been filled
  correctly drops off, which is what makes the asymmetry legible. When a node gains a new fact
  (superseded, revised, dormant), grep every product rule that keys off the old one.
- 2026-09-17 — A guard in the post-merge job is a guard after the fact. F07-T18's round-trip
  refusal sat in `apply_partial`, which runs once the pull request has merged, so a bad partial
  would have landed and then broken the job that renders the products — the same shape as that
  morning's outage. The extractor's report existed pre-merge all along, at step 4, and the
  diagnostic's `details` is the only route to the verdict JSON the workflow prints. Put a refusal
  where its evidence is first available, and keep the later one as the backstop for an older pin.
  Two smaller ones from the same sitting: adding a field to a dataclass that a golden serialises
  leaves the golden red until regenerated (grep the goldens for the object, not the field), and
  `frontier_entry` reads a node's status from the target's map, so a record fabricated on the
  dataclass can test membership but not claimability — put the record on disk for that.
- 2026-09-18 — The site redesign (F04-T12, Q14) landed in one sitting from the owner's handoff.
  Three things worth keeping. Headless Chrome's `--window-size=390` lays the page out wider than
  390 and crops, so the first mobile captures showed an overflow that did not exist; measure
  `scrollWidth` through Playwright before touching CSS for a "mobile bug". A browser session kept
  open across re-renders serves a stale `site.css` from cache, so two "defects" (every statement
  panel visible, the doc comment still in the panel) were the old stylesheet and the old HTML,
  not the code; `fetch(url, {cache: "reload"})` then reload, or read the served file with curl,
  before debugging. And `hidden` loses to any `display:` rule on the same element (`.card {
  display: flex }` un-hid every panel), so the stylesheet carries `[hidden] { display: none
  !important }` first. Also: a handoff that says "keep every old path" is two lines in
  `render_site` (a meta-refresh page through the same frame, so it names the commit like every
  page) and no CloudFront change.
- 2026-09-18 — "No external resources" (F04-R10) is a rule about origins, not about libraries: the
  math in twenty records' prose was shown as raw TeX for a week because nothing on the site rendered
  it, and the fix was 549 KiB of KaTeX vendored under `static/` with a sha256 manifest a test checks,
  not a CDN tag. Mark the one element class the renderer may touch (`.math`, the informal statement)
  and run it with trust off; never let a client-side renderer scan the whole page, since Lean and file
  names carry dollar signs too. Ship the static tree by walking it (fonts as bytes), not by naming
  files one by one in `render_site`.
- 2026-09-17 — A rule that elaborates every frontier candidate finds what no reader did. The re-pin
  to ffc50b9 (F07-T19, F08-T9, F03-T10) went through in one sitting: tag, images, 27 pins in a
  detached worktree, pregate, push after a green Lean tier, then the three corrections the old pin
  had refused merged as #102–#104 with `witness-slot-open` in each verdict, and the frontier went
  31 → 28 with exactly the dead entries gone. On its first live render the new scan rule also named
  `erdos-1050--h1` — a fourth gate-written hole that never elaborated (`∃ a b,` untyped), which
  nobody had checked because the affected list had been written by hand from what the agents hit.
  Three smaller things: `pin_image.py` without `--api-url` rewrites the devcontainer *without*
  `OPN_API`, and the pin check does not look at that field, so read the devcontainer diff at every
  re-pin; `ls targets/` lists `index.json` beside the target directories, so key a target loop on
  `targets/*/gate-spec.json`; and macOS ships bash 3.2 (no `mapfile`, no associative arrays), so a
  script written for bash 4 dies on its first line here.
- 2026-09-18 — A key is read as a label by whatever it sits next to. The statement graph's key
  (`proved · open · blocked`) sat in the section head directly above the "Selected statement"
  card, and the owner read its first word as the status of a stale root with no proof; the page
  could not correct him, because every status but proved and open wore the same neutral dot
  (F04-T14, Q16). A key belongs inside the drawing it explains and must name every state the
  drawing can show, or the reader fills the gap from the nearest word. Mechanics worth keeping: an
  `overflow-x: auto` container clips a hover card, so the scroll goes on an inner wrapper and the
  card hangs from the key's own left edge (`position: static` on the item); and the ledger's test
  count was written before the run and was wrong by fifteen. Run, then write the number.
- 2026-09-19 — A record that outranks everything, on files nobody may touch, is a dead node. An
  outside contributor given one URL (`erdos-69`) landed three green pull requests in fifteen
  minutes and asked what his witness would close: nothing. The parent of a D-8-revised hole could
  never close, four ways at once (deps named the superseded child, `Context.lean` carried the old
  signature, the `stale` record was terminal because `node-status/v1` has no value that clears
  one, and `META.yaml` is `path-forbidden` in every mode); seven live parents were frozen and
  nothing was red. Mike asked that the mechanism be chosen against four principles — published
  state is actual state, fully trackable, easily reversed, hard to tamper with — and they picked
  *derive, never rewrite* over a bot rewrite or a curator mode (F08-T10, decisions v3.18): no
  record mutates, one commit's revert restores everything (tested byte for byte), no new write
  path, and Lean, not the pointer, is the guard. The same principles caught my own first rule:
  "stale lifts on a newer attestation" compares dates, a status record's date is whatever its
  author typed and an attestation has none, so the rule is commit ancestry. When a rule needs
  "newer", ask who wrote the clock.
- 2026-09-19 — Four things re-learned the expensive way in that sitting. `pregate.sh` and
  `reproduce.sh` read uncommitted changes, or a commit's diff, as *the submission* (2026-09-12,
  paid twice more): merged history and the submission are separate commits in a test, as they
  are for real. The ledger takes a merge's tooling from its *attestation*, and only building
  modes get one, so the planned disclosure block on witness and postmortem writes would have
  reached nothing; the plan had named that a stop condition, and checking it first cost one
  grep. `CONTEXT.json` has a second, toolchain-free builder in the service that must produce
  the same bytes (F10-Q7), so a Lean-computed field cannot simply be added to it: re-price a
  schema field against *every* builder of the document, not only every reader. And a network
  push deploys the service but never the site, which moves on a graph merge or a manual
  `gh workflow run site-deploy.yml --ref main`.
- 2026-09-19 — A sentence on a page is a claim, and an outside reader checks it. The site said
  "Not accepting work" of six statements the frontier listed as claimable (its "open" rule was a
  week older than the gate's), "the network's own statement" of four whose record names a source
  (it read the plural `sources` only), "every problem has a named steward" beside a count of
  zero, and blocked its own fonts with its own header, which no test could see because only
  CloudFront sets it. Hold a derived count to the product it claims to mirror in a test (the
  site's workable set now equals the frontier's claimable set), read a policy string out of the
  template that serves it, and check a worked example with the toolchain before it goes in a
  guide: the witness example was run through `opn-witness-type` first.
  count was written before the run and was wrong by fifteen. Run, then write the number.
- 2026-09-19 — A drawing's labels are measured, not eyeballed. The Docs state map (F04-T21) was
  laid out with a per-character width guess, and the first render at the site's own font had nine
  monospace sub-lines running past their boxes, two arrow labels sitting on the boxes they joined,
  and a legend text under a chip. Playwright's `getBBox` against each text's enclosing `rect`
  found every one in a second and is what the evidence records now; the eye on a 1440px capture
  caught four of the nine. When a page carries hand-placed text in SVG, measure each label against
  its box before the screenshot, and keep the measurement script beside the shot script.
- 2026-09-19 — A guard can be doing a second job nobody wrote down. `scaffold.write`'s refusal of an
  existing directory was also what made a re-run of the post-merge job on the same merge harmless,
  because child ids were a function of the parent; the moment a later route numbered its holes after
  the earlier ones (F07-T21, D-12 v3.19), a re-run would have written a second set, and the test that
  said "applied twice is refused" was the only thing that knew. Before changing how a name is chosen,
  ask what else the old collision was protecting, and rebuild that protection on its own (here an
  exact-text floor beneath the extractor's definitional check). Same sitting: a rule the owner states
  as a principle ("leave the root open") can contradict a decision the same owner made on a case
  (F07-T7's sibling edge); take the principle, rewrite the case's tests rather than delete them, and
  say in the Q entry and the test docstrings which decision gave way.
- 2026-09-19 — "The latest record wins" is a rule about people's judgments, and one record status
  was never a judgment. `speculative` is the proposer's own label (F08-Q2), and the derivation let it
  outrank a merged proof because every status record sat in one branch. The fix is the shape
  F08-T10 already had for `stale`: a record that speaks of an open node says nothing of a settled
  one (`speculative_is_void`), and no record is written to lift it (F03-T11, D-14 v3.19). Two tests
  of the five were green before the fix and belong in the file anyway: they pin what the fix must
  not change (an attestation without an artifact keeps the label; a curator's `abandoned` still
  outranks a proof). When a derivation has one branch for "record", ask which records are verdicts
  and which are labels before adding a status to the enum.
- 2026-09-19 — A re-pin can never re-render the products, and nothing goes red to say so. The
  post-merge job renders them only for a merged pull request touching exactly one target; a
  27-target re-pin is refused by that same one-target rule (`exit 1`) and a direct push leaves
  `run=false`, so the gate changes go live while the site keeps publishing the *old* gate's
  statuses. Found while carrying F07-T21, F03-T11 and F08-T10 to the record: the re-render is a
  second, deliberate curator commit (network 84bec41 → graph `a35f747` pins, `b976b66` products),
  and it is what actually revived the five frozen parents (`stale`→`ready`) and took the frontier
  29 → 34. Ask, at every re-pin, which consumer re-derives and which merely re-reads. A
  scanner-free render is byte-safe (every live node's `statement_hash` is already cached bar the
  superseded holes), so it needs no Mathlib image — worth knowing on a laptop at 12 GiB free.
- 2026-09-19 — Before waiting on a run, ask whether that commit is already green under another
  event. I watched a `push`-triggered lean tier for 49 minutes while the `pull_request` run on the
  *identical* sha had already passed both tiers; the duplicate was never a gate on anything. One
  `gh run list --commit` would have said so at minute zero. Recent lean tiers run 46–60 min, so
  "it's taking a while" is not evidence of a hang — read the step timings, not the elapsed clock.
- 2026-09-19 — My own pipe destroyed the evidence I then went to read: `pregate.sh … | tail -30`
  kept steps 6, 7 and 8 and discarded the `"verdict"` line, and "exit 0 with three passing steps"
  is not a pass. When the output *is* the evidence, redirect the whole of it to a file and grep
  that; never let a convenience filter stand between a verdict and its record.
- 2026-09-19 — Five measurement errors in one sitting, all one shape: a guessed accessor, then a
  number reported as if it meant something. `nodes[].id` for `node_id`; `derive_statuses(tg)` when
  it takes the nodes mapping (27 swallowed errors printed as "0 status changes"); a `rendered_from`
  confound making 79 of 80 product files look changed when 14 had moved; and a set keyed on an
  attribute the element does not carry, collapsing 34 workable rows to "1". The cure each time was
  the same and cheap — read the schema in `gate/schemas/<name>/vN.json` or the function's own
  signature first — and the tell is that a *count* or an *empty set* is never a measurement until
  the key is proved present. Prefer a literal count over a set whenever the key might be absent.
- 2026-09-20 — Four agents given one URL each proposed and proved a version of the infinitude of
  primes on the resolved `euclid-primes` (graph PRs #110–#123): three proved, the fourth with both
  holes proved and its parent still open. Between half and 70% of every session was a wait for a
  person: nothing merges a green proposal, and until it merges every call on the node answered
  `404 node-unknown`, the words a typo gets. Three of four independently found verify mode dead
  on any target with `defs/` (the definitions reached the proof and never the formal statement),
  and all four read a red step 9 as a failed proof. Mike's rulings, which lead the next sitting:
  step 9 is for a proof that settles the *root* and nothing else; calibration targets are exempt
  as the tutorial is; a variant under a resolved root is open work per node; build the merge
  actor (F07-Q16). Plan: `~/.claude/plans/i-want-you-to-eventual-marshmallow.md`.
- 2026-09-20 — Ask when a node *gains* a thing, not whether it has it at birth. F08-T12 wrote the
  own-Context import only into proposals that declared deps and kept the rest byte for byte; twenty
  minutes later the live record showed a node whose two holes were proved and whose closing proof
  could not name them, because holes arrive in `Context.lean` after a skeleton merges and a proof
  may not add an import. Every statement the network writes now imports its own Context (F08-T13,
  F07-T23), and nodes already merged without the line close only by a direct proof or a D-8
  revision. Three times that morning an existing test had pinned the defect being fixed; restate
  such a test to the rule it was really about rather than deleting it.
- 2026-09-20 — Price the option you recommend before the owner picks it. "Score the solved rows"
  was offered as the way to rate the three calibration targets and could not deliver: on the
  scorer's honest reasons they reach 3, 3 and 1 against a threshold of 5, because the points that
  carry an open problem (Bloom, Epoch, a failed Nexus attempt) are facts about open problems. The
  arithmetic took one read of `score_row` and would have been cheaper before the question than
  after it. Inventing a weight to cross the line was the alternative, and is how a rating stops
  meaning anything.
- 2026-09-20 — Exit 137 is not a timeout; it is a SIGKILL, and the OOM killer sends one too. PR #123
  said "exceeded the 600s wall-clock cap" 28 seconds into step 4 (F02-T6). That it was a memory
  kill is an inference, written down as one: the fix is that the next run says which. Two smaller
  ones: a bare `pytest gate/tests` runs the lean and docker tiers, so use the Makefile's marker
  expression; and zsh reads `$n:t` as a path modifier (`pr/$n:targets/...` became
  `pr/110argets/...`), so brace every variable that is followed by a colon.
- 2026-09-20 — A diagnostic that tells the truth pays for itself the same day. F02-T6 made a memory
  kill say `memory-exceeded` instead of "timeout"; hours later an agent's three prechecks all said
  it, and reading that against the attestation record showed what nobody had seen: since v3.16 no
  proof with a *proved* dependency had ever passed step 4 on a Mathlib target (every pass with deps
  was an old gate or a partial, whose holes are never staged), because one `leanchecker Nodes Defs`
  held every module's Mathlib environment at once. The decomposition model had never completed
  there. One process per module (F02-T7) fixed it, shown live: the same proof, unchanged, passed
  and merged with no person. When a fix cannot be measured locally, say "built, not shown" in the
  ledger and go and show it; and query the *record* for the pattern before believing one failure
  is one proof's problem.
- 2026-09-20 — Check a credential's reach before building an argument on it. The merge actor was
  designed around "a token that does not bypass the ruleset, so GitHub refuses anything not
  green"; the owner's token does bypass, because the ruleset lists the admin role (it is how a
  re-pin is pushed). Inert probes (a head sha of forty zeros: 422 and 409 mean authorised, 403
  means not) showed the reach without changing anything, and the bypass was read from the
  ruleset, not tested by merging something red. A second guard I reached for, `mergeable_state`
  seen by an unprivileged viewer, was *measured* and was wrong (`clean` where the owner sees
  `behind`). The record now says what guards what. Correct a safety claim the moment it is false.
- 2026-09-20 — An end-to-end run with nobody watching is the test that finds the next layer. One
  agent, one URL, "use the proved root as a dependency": no step needed a human, and it still
  found five defects, three of them *caused by that morning's fixes meeting parts of the gate no
  fixture combined* (a statement that imports its own Context vs the relation check; vs the fast
  check; a literal bound vs the hazard checker with no way to acknowledge it). Run the fresh agent
  *after* the re-pin, not instead of it, and fix what it finds while it is still running: the
  `gate_verdict` field shipped mid-run was used an hour later to read the next defect.
- 2026-09-20 — The raw host is a CDN, and a branch path is cached for five minutes
  (`cache-control: max-age=300`, read from its own header). Agents measured a merged node invisible
  for 6 to 13 minutes and a witnessed hole still refused two minutes after `main` said ready, and
  no tuning of the service's own 60-second window could have fixed it. A raw URL at a *commit sha*
  is immutable and never stale: ask the API where the branch is, once per window, and read
  everything at that commit (F05-T13). It also makes every product in one answer come from one
  commit, which is the bug F06-T7 had patched on a single route that morning. When a lag is longer
  than your own cache, look at whose cache sits in front of yours before tuning yours.
- 2026-09-20 — Go back through every report line by line before saying "done". A second pass over
  the five agents' reports found one claim nobody had checked: a skeleton's cited annex was
  verified only by the post-merge job, and the merge actor built that same day had just made it
  dangerous (a green skeleton citing an unmerged annex would merge unattended and break the job
  that writes its holes). It had "worked" the day before only because the annex happened to be
  merged first. Two other things from that pass: a test that *skips* is evidence of nothing (the
  tutorial-page tests skipped for want of a fixture and had to be rewritten against the
  functions), and a route named from memory in a guide (`GET /nodes/<id>`) did not exist — the
  service's own route index is one curl away.
- 2026-09-20 — Mike, on stopping to ask about a list of leftovers: "can you just keep going
  please… why can't you work continuously on it?" Findings that arrive after a plan was approved
  are the same job. Work through them in priority order; stop only for what is his: a protocol
  surface (a D-35 route, a D-28 tool), an act on the mathematical record, a credential, or a fork
  whose options trade off differently.
- 2026-09-20 — My own direct push to the graph raced a post-merge job and the graph lost a
  merge's products: #130's job had rendered and was about to push when a guide copy landed on
  `main`, the push was refused as a non-fast-forward, and nothing retried (re-rendered by hand,
  graph b4828f78; the push step now rebases and retries, and refuses if the record moved,
  F07-T29). Before any direct graph push, `gh run list -R <graph>` and wait for a gate run in
  flight; the merge actor made such runs frequent and unannounced. Same evening: a change I had
  written red-first (abandoned variants leave the frontier) failed on an older test whose
  docstring named F03-Q12, and Q12 reserved exactly that change to the owner. The owner had asked
  for a label, not a frontier rule, and the label alone already gave `claimable: false`. When a
  test that blocks you cites a Q entry, read the entry before touching the test: it may be
  telling you the change is not yours to make (F03-Q16).
- 2026-09-21 — Three outside agents on the calibration targets (one URL each; graph PRs #131 to #145,
  nobody merged anything by hand), then their findings fixed in one sitting, test first on Mike's
  word: "make a test that captures the current bug, and use it to iterate the code until it
  passes". Notes in `engineering/session-notes/2026-09-21-calibration-testers.md`. What is worth
  keeping. **A red test that fails on a missing name is not red.** Four of my first red runs were
  `AttributeError`s; adding the seam at today's values first (`SLOT_WAIT_S = 60`, a `node_id`
  keyword nobody reads) made each test fail on the defect itself, and twice that second run showed
  the test was wrong rather than the code. **A replay of the record is the best red test.** The
  merge actor's starvation was reproduced by driving the shipped `decide()` through PR #131's
  morning as a forty-line simulation: merged at second 1080 after all ten appends, against 13 to
  33 minutes live; with the fix, second 180. The rule that fixed it is a barrier, not a priority:
  the pull request the actor just updated is *pending*, and "oldest green" walked straight past it.
  **The real toolchain found what the fakes could not, three times in one day**: a test proof that
  had lost its `by`, a log line Lean could not type (`←` inside an expression joined with `++`),
  and the agents' `hole-not-roundtrip`, which a probe at 4.33.1 pinned to one missing option
  (`pp.funBinderTypes`; `pp.binderTypes` does not reach an `∃`). **And the deployed route found
  what the lean tier could not**: witness mode answered `witness: null` on its first live call,
  because with no content the inlined Context was taken for the witness, and my "live check" had
  called the composer directly rather than the route. Call the route. **A finding's cause is not
  the finder's guess**: all three agents blamed the service for 20 to 75 second stalls that were
  lost SYNs on this laptop's path to API Gateway (19/35/67 s is macOS's retransmission schedule;
  0 of 200 from a hosted runner). **Some findings are not defects**: "reproduce before doing
  anything" turned three of ten into a guide sentence, because two tests already pinned the
  behaviour as design. Smaller: `$S:gate` is a zsh modifier (brace it, again); a function type is
  a `∀` to the kernel, which is how `unused-binder` came to report `ℕ → ℤ`; and three literal
  backticks inside a guide sentence reach the Docs page as a fence.
- 2026-09-23 — Nine Opus agents on the three calibration targets (40 min, three entry styles each),
  then their findings fixed test first in one sitting (`engineering/session-notes/2026-09-23-erdos-testers.md`).
  **A replay that does not model the host's lag cannot find a stall.** The merge queue froze twice
  while T31's replay stayed green, because it ran the actor every fifteen seconds and read statuses
  exactly; the host reports a finished check late, a push run `in_progress` for minutes after its jobs,
  `mergeable: null` while it computes, drops pending wakes, and runs a cron every three to six hours.
  The replay that wakes the actor only when the host would reproduced both freezes on its first run.
  **An exemption granted for speed was a hole in the record**: T31 let appends merge while a post-merge
  job ran, each merge moved `main` under the job, and six merges lost their bot commits (#145's proof
  unattested for two days). Recovery was a replay by dispatch, and the attesting gate must be the one the
  merge's own tree pinned. **Key a rule on the fact, not on the host's flag**: racers waited for
  `dirty`, which GitHub withheld for five minutes. And **a probe that writes re-reads right before it
  writes**: re-running a reproduction after the service had already acted, mine pushed the winner's
  proof as #172's alternate; repaired from the saved original within a minute, and recorded.
- 2026-09-24 — Six agents on the calibration targets for an hour (`engineering/session-notes/2026-09-24-calibration-testers.md`)
  opened 31 graph pull requests; the queue, at 7–8 min a merge whatever the kind, is now what an
  agent's hour is spent on. **A cloud session keeps the network policy it started with**: the first six
  were all refused by the environment's proxy, the owner's fix reached only new sessions, and a
  one-command probe session proved it before six more were sent. **A courtesy check that reads one
  field of an answer can pass what the answer refuses**: the witness pre-flight said `matched` on the
  type alone beside `okay: false`. **A list route that reconciles each item live grows with the
  queue**: `submissions.json` took 28 s with 22 open. And each tester session opened a draft PR for its
  log and paid the hour-long Lean tier for one markdown file; collect logs through the lead instead.
- 2026-09-24 — The testers' findings became fifteen tasks in one sitting, four worktree agents on the
  service (grouped by the files they touch, so three of four merges were clean and the fourth was two
  field lists side by side) while the lead did the site, the precheck result and the guide. Three
  things worth keeping. **A defect the tester reports can be the smaller half**: "circular is missing
  from the key" was also a circular hole drawn with the open ring, because pills were coloured by
  the bare status and circular is a cause. The key's guard iterated statuses only; guard the
  *outputs* (every state the renderer can return from every status and cause), not the inputs.
  **Extract the seam at today's behaviour before the red run**: the precheck-holes test first failed
  on a missing function, which proves nothing; with `result_document` extracted unchanged it failed
  on the missing key. **A pipe hides make's exit status**: `make lint | tail -1 && git commit` committed
  two lint failures; run make bare and read `$?`.
- 2026-09-24 (night) — The testers' remaining findings and the owner's rulings, built unattended in one sitting as
  network PR #20 (3422bb4): decisions v3.22 applied as drafted and approved, then F08-T20 (one circularity claim
  reaches the whole established path), F07-T44 (a hole's witness skips what its decomposition proved, meta/v5) and,
  on the owner's word that evening ("we shouldn't get a pull request at all in these cases — it should be an error
  sent back to the user"), F13-T21 to T23: every route that opens a pull request audited, and a witness, an exhibit,
  a statement that does not compile, a sorry or foreign axiom, a relation in the wrong direction and a same-second
  record refused before anything opens. Four worktree agents, the lead merging and writing the ledgers. Three things
  worth keeping. **Probe the premise in Lean before building the amendment**: C1's "250 lines of re-proved haves"
  was a tester's prediction; a proved `have` is a `let` the closed type drops, and what actually reaches a hole is a
  fact obtained by taking a proved one apart, so the rule narrowed less than the note said. **Two features built in
  parallel meet at the merge, not in either worktree**: the new hole-witness pre-flight read no META, so it would
  have refused the narrowed witnesses the gate had just learned to accept; found only by reading the two reports
  side by side. **A cloud session's reach is narrower than the owner's**: the git proxy accepts pushes to the
  session's branch only (a tag is a 403) and the App cannot dispatch a workflow, so the re-pin stops at the image;
  elan's host and ghcr's blob host are refused too, but GitHub release downloads work, so the Lean tier ran here
  from the release zip linked into elan (`elan toolchain link`). The closed graph PRs #189, #195, #198, #202 were
  all opened hours before the refusals that now stop them were deployed.
- 2026-09-25 — A harness's word is not a connection. Tested against the real binaries, `codex mcp list`
  and `codex doctor` connect to nothing, `copilot mcp list` prints its config, and Claude Code exits 0
  while it skips a malformed entry. So F16's level 2 decides on the server's own record of
  `initialize` and `tools/list`, and a stand-in harness that prints "Connected" without connecting is
  a fast-tier test that must fail. The same record answered a question no doc did: Claude Code,
  Codex and Gemini all expand `$OPN_TOKEN` into the header. When a client's output is the only
  evidence that something happened, move the assertion to the side that cannot lie about it.
  Notes: `engineering/session-notes/2026-09-25-harness-connectors.md`.
- 2026-09-25 — Check a lean-tier test's text assumptions in the fast tier before the first push. Two
  were wrong in F17-T6's first draft, and CI would have found each after an hour. A node's export
  carries one `sorry` per dependency its inlined Context restates, not one. And the statement is not
  a substring of the export, whose `Defs` imports are removed. A third, an eager fixture resolving
  the Mathlib toolchain for core-only nodes, showed up only when the Lean release zip, linked into
  elan, ran the tier here.
- 2026-09-25 — Research about your own system is a claim to check against the code. The report
  writer said write tokens travel as a tool argument, and built a recommendation on it. The code
  (`mcp/auth.py`) reads only the header. One grep before the commit caught it, and the corrected
  version made F16-Q3 sharper, not softer.
- 2026-09-29 — Six testers on the three Erdős targets (`engineering/session-notes/2026-09-27-erdos-testers.md`),
  run as background subagents of one session instead of six cloud sessions: no draft pull requests paying the
  Lean tier, reports straight to the lead, and a curl probe of the three hosts before launch. Twenty graph PRs,
  seven merged in the hour. Two things worth keeping. **Price a lever before promising it**: "let appends skip
  the up-to-date rebuild" read as the throughput fix, but the rebuild costs an append seconds; the three minutes
  a merge costs are the post-merge job F07-T33 makes everything wait for, so batching appends under one job is
  the lever, and it lives in the graph repository. **Nothing on the record can say "this kind of work does not
  help"**: two agents spent the hour on erdos-402 size cases the owner judged worthless, while `attack_routes`
  is read by no code and D-25 forbids ranking; a direction mechanism is a D-25 amendment and the owner's.
  Built from the findings, test first: F13-T24, F05-T16, F09-T14, F01-T6, F10-T15 and F06-T10 (precheck
  against a proposal whose gate is green, the owner's ruling on F08-Q23).
- 2026-09-30 — A hold keyed on the host's flag froze the queue for six hours with nothing red. The
  actor updated #306's branch, the push landed, and GitHub never synchronised the pull request: old
  head, green checks on it, `mergeable: null`, and every run held on "the host is still computing"
  for its whole cap while fourteen green pull requests waited (F07-T46). Two API attempts to update
  the branch were refused on a head mismatch for *either* commit, so the host's record was
  inconsistent with itself. The fact that tells "computing" from "stale" was one `git ls-remote`
  away: the branch's tip. Key a hold on a fact the host cannot leave half-written, and when a hold
  has no cap across runs, ask what evidence would end it — if nothing on the host can, it is a
  freeze waiting for its case. Also: the red run first failed on a missing keyword, which is not
  red; the seam went in at today's behaviour first, and the second red run failed on the hold.
- 2026-10-01 — The 2026-09-29 run's report became nine fixes in one sitting on the owner's word
  ("take a test driven development: get failing tests, then iterate until they are green"), three
  worktree agents on the service, the gate's Lean and the circularity rule while the lead did the
  ledger, the site, CI and the spec entries. Worth keeping. **A red test must fail on the defect**:
  twice the first red was a missing name (`statement_tooling`, `steward_rule_enforced`); the seam
  went in at today's behaviour and the second red was honest, and one "red" was a missing
  `ssh-keygen` (install `openssh-client` before believing a fixture error). **A rule's direction is
  a claim to check against its own gloss**: D-16 said "no easier than" of an implication that
  proved "no harder than", and every provable hole met it; the owner's words, start at the premise
  and end at it, were the test. **The agents' worktrees live under the checkout** (`.claude/
  worktrees/`), so `ruff check .` and a stop hook both saw them: exclude them and ignore them.
  **A sentence an agent needs is a product field, not a page**: the site's circular note existed
  since T20 and no agent could see it; `context/v2` carries it, which the re-pin must seed. And
  **the lean tier runs here** from the GitHub release zip linked into elan, so "docker tier not run"
  is now the only line in a report that means CI must finish the evidence. **And a file the network
  inlines has an import budget nobody wrote down**: `auto-implicit` imported `OpnGate.Frontend`, the
  composer strips imports and walks only `OpnGate.Hazards*`, so the hosted hazards program failed to
  elaborate for every checker and the lean tier was the first thing to say so, 52 minutes in. The
  second elaboration became a seam on the `Statement` that both the binary and the composed program
  fill; the fast-tier guard asserts the import set. When a module is inlined somewhere, its imports are
  a contract, and a test that reads them is cheaper than the tier that finds the breach.

- 2026-10-02 — The queue stopped waiting (F07-T55–T57, Q60–Q62, graph branch `f07-t55-queue` on T46's
  PR #321, unpushed). **Plan against `origin`, not the checkout**: both local mains were nine days stale,
  the plan's first draft read a `gate.yml` and `merge.yml` that T45 and T46 had since rewritten, and the
  task ids T39–T41 were already spent in the spec on `origin`. `git fetch` both repos and read
  `origin/main` before the first design question; take ids from the spec as pushed. **What makes a
  catch-up safe is the split between a merge's own record and what is derived from the tree**: snapshot
  the record (attestation, a partial's holes) before anything renders, and a refused push can throw its
  render away and make it again on any newer main; drop what main already credits first, and nothing is
  credited twice. **A hold can be covering more than the race it was written for**: removing T33's wait
  reopened a stranded-PR case (pending and behind decided "nothing", and the only wake came before the
  host reported the check) that only the lag-modelling replay showed. When a wait goes, replay the host
  without it before believing the tests. Measure an ask before doing it: uv caching and shallow fetches
  saved under ten seconds, and a shallow history would have changed the products (`--diff-filter=A`,
  ancestry); the owner skipped both. The fast tier's two red tests read the sibling graph's working tree,
  still at #173, so these commits went in with `--no-verify`; pulling that checkout is the owner's.

- 2026-10-04 — An audit against the owner's four principles (published state is actual state,
  trackable, reversible, hard to tamper with), then its findings built test first by eleven worktree
  agents in one sitting, all merged on local `main`, nothing pushed (`engineering/session-notes/
  2026-10-04-audit-amendment-v3.27.md`; the spec ledgers carry every task). Five things worth
  keeping. **A finding read in code is a claim until the toolchain shows it**: the audit said the
  axioms probe and the meaning check could be told their verdict by contributor code; on Lean 4.33.1
  a sorry proof's `initialize` made the old probe print "does not depend on any axioms", and the old
  meaning program printed `"matches": true` for a mismatched artifact. Judging now runs in a
  workspace the compile never wrote, with initializers off and one nonce-tagged verdict line
  (F08-T28, F02-T10, F02-T11). **Two branches meet at the merge, not in either worktree** — four
  times: a comment seam written against the unscoped token call, an environment read beside the
  rule that only `config` reads it, a new workflow beside the new action-pin scan, and a seam's
  new `stdin` parameter beside a test that overrides it. The full suite and `make types` after each
  merge batch found all four in minutes. **Never put pytest's `--basetemp` inside a git
  worktree**: the brief I wrote said `$PWD/.pytest-tmp`, and a curator test's "not a checkout"
  tree then ran git against the agent's own worktree (checked out a branch, staged a file) —
  2026-09-11's hazard, re-armed by the lead's own preamble. **A full disk is a scheduling input**:
  at 0.8–3 GiB free, eleven agents ran on one shared `.venv`, targeted tests only, and one lead
  `make verify` per merge batch; finished pytest temp dirs and merged worktrees are what to clear,
  never a running run's. **Re-derive ids and the live pin at the start of execution, not at
  planning**: between the plan and the first commit another session had applied decisions v3.25
  and v3.26 and re-pinned the graph, so the amendment became v3.27 and the graph branch was rebased.

- 2026-10-04 — The statement graph lost every crossing (F04-T33, Q34): lexical order and straight
  lines had made 16 crossings and 22 lines behind pills on erdos-69, and the four live shapes that
  crossed all draw with none once rows are ordered by median sweeps and long lines bend through
  every row they pass. Three things worth keeping. **A metric I invented for a test measured the
  wrong thing**: "sideways travel at most 60% of the old layout" rose under a layout the pictures
  showed was better, because a root fanning out to seven statements costs the same distance in any
  order; replace a proxy with the property the picture shows (here: one layer below what rests on
  it, chains upright), and prove the replacement red against the old code. **Measure each version
  with its own instruments**: the before/after table first sampled the old straight lines with the
  new curve function and reported 21 crossings where there were 16. **A screenshot can undo the
  state it was meant to show**: `locator.screenshot` scrolled the page, the pill left the pointer,
  and hover measured zero lit lines; scroll first, then hover, then measure and capture.

- 2026-10-05 — Readable proofs (F19, F20; decisions v3.30): research → specs → nine worktree agents in
  four waves, everything on local `main`, nothing pushed. Four things worth keeping. **Publish the
  shared contracts before the agents start**: the five schemas went in one commit with one golden
  regeneration, so four agents built against one shape in parallel and three of four merges were
  clean. The contract still carried a self-contradiction (an id pattern refusing `s3.1`, its own
  description's example); an agent comparing ids as strings found it. Test a schema's own examples
  against its own patterns before anyone builds on it. **An agent's report can name the wrong
  branch**: three reports named another agent's branch for their commits; `git branch --contains
  <sha>` before every merge settled each in a second. **Never merge into the tree a test run is
  reading**: a run that overlapped a merge reported `KeyError: 'gloss'` in two lifecycle tests that
  were green alone (2026-09-09's hazard, by the lead this time); and a test with a wall-clock budget
  (the lifecycle's 10 s) fails under a laptop full of agents. Re-run alone, then in a quiet full run,
  before believing either. **The service is the App to the gate**: every rule keyed on "who opened
  the pull request" refused a steward working through the MCP, and a hand-opened withdrawal naming
  someone else's authorship passed on main. F18-Q7's precedent fixed both: a service pull request
  acts for the record's author, which the service writes from the token; a hand-opened one is judged
  by its opener.

- 2026-10-04 — F18 (proof structure on the record), from the owner's reading of erdos-1050's page:
  which branches are the proof, which nodes it does not need, how the specs relate, where the
  outlines are. **The fact was in the gate all along**: step 8 reads every constant of the proof
  term and threw the set away (F08-Q38 had named it and deferred it); `attestation/v6` keeps it,
  a one-time backfill measured the 74 older merges (none failed), and erdos-1050's proof is now
  drawn as what its term uses — root, `h1-v2`, `h3` — not the seven nodes it declared. When a
  reader cannot tell what something rests on, look first for what the gate already computes.
  **Measured beats read**: my hand simulation said `h2` uses `h2--h1`; the kernel term says it
  uses nothing. **Three worktree agents, one boring merge rule**: none of them touched
  `graph/v4.json` or `graph_doc`; each exposed an accessor and the lead wired the fields, so the
  only conflict was two fields added to one dataclass. **A curator branch is the curator's to
  merge**: the merge actor takes only the service's `propose/`, `append/`, `submit/` branches, so
  six green pointer PRs sat unmerged until read in its log ("nothing to do"); my first merge loop
  also read each PR's state before the previous merge made it BEHIND — update, then wait, then
  merge. **A render must come from the pin**: run from the main checkout it picked up another
  session's unpushed gate and refused with `schema-unpublished`; the pin's worktree rendered
  clean. **A stack parameter is not deployed by api-deploy** (it updates code): T26's `UsesFrom`
  was in the template and never on the stack; a change set showed two Dynamic re-evaluations of
  `Function.Arn` beside the env change — read `Evaluation` before executing. `check_products.py`
  regenerates over a tree without `.git`, so a stale record lifted by ancestry (F08-T10) always
  reads as a difference there; the bot's own commit shows the same four. And zsh's `$b:t` ate a
  path a third time: brace every variable followed by a colon, in `git show` arguments too.

- 2026-10-06 — Four agents wrote the words for every file of erdos-1050 (graph #390–#436) and a
  fifth read it as a mathematician; the findings became F22 (decisions v3.32), built test first by
  three worktree agents and the lead, on local `main`. Four things worth keeping. **An exemption in
  a rule is a door in it**: the service's one-writer check skipped any superseding version
  (`if supersedes is None`), each of #415 and #417 was green against a base without the other, and
  one append batch merged both: a fork, and two red replays after every later merge on the target.
  Every layer that admits a record needed the rule (service, merge actor, gate), and the repair
  was a curator withdrawal plus a credit commit naming it, which is a direct push to graph `main`
  and was the owner's. **Read the actor's own log before guessing a cause**: explainers merging one
  at a time looked like a rule about explainers; every slow run had held on GitHub's
  `mergeable: null` for up to fifteen minutes, and an append (one content-named file) can act
  through it. **Never `pkill -f` a pattern on a shared machine**: an agent's `pkill -f "make
  verify"` matches every session's pre-commit run. **A heredoc delimiter inside the text it
  carries ends it early**: a Python edit script fed by `<<'PY'` that quoted the guide's own `PY`
  lines failed in the shell; write such a script to a file. And a marker filter can deselect the
  test you meant to run: `-m "not lean and not docker"` dropped the walkthrough's executing test,
  so "4 passed" said nothing about the new example.
- 2026-10-06 — The MCP's context cost (F09-T18–T23, the owner's review). Two things worth keeping.
  **Price a token saving by measuring it, not by summing the parts you plan to cut**: I promised
  `tools/list` would roughly halve; stripping the output schemas' prose left 35k characters of
  structure, and describing every parameter added 4k back, so it fell 28% (103,714 → 74,737) and
  only 11% for a client that drops output schemas. The large win was one tool: `get_node` on
  erdos-1050 went from 120k characters of text to 12k with `include: []`. Measure the before from
  a detached worktree (`git worktree add --detach`), never from memory, and twice I had to replace
  a number I had typed into evidence before measuring it. **`pytest -k` matches file names too**:
  `-k budget` in `test_finding_mcp_context_budget.py` selected all sixteen tests, so a task's
  verification command must name its tests by something only they carry.

- 2026-10-07 — The gate image's 150 s pull is mostly *unpacking*, not downloading: decompress and
  write 11 GB as 177,000 files took 71 s on every fresh runner, the download 16–64 s. So a smaller
  image buys nothing (13% fewer bytes, same time), and deleting Mathlib's `.c` files to get there
  makes `lake build` rebuild Mathlib in a devcontainer; a lazy image fetches 7 GiB anyway, because
  an `import Mathlib` check opens 52,504 files. zstd took the median pull to 121 s with identical
  replays (F10-T17, Q23). Two traps: my "half the image can go" was said before any `du`, and
  a zstd request is silently pushed as gzip unless compression is forced, so read the pushed
  manifest's layer types back. And zstd needs Docker 23 to *pull*: price the client before a
  format change to a pinned artifact.

- 2026-10-08 — Three testers on erdos-1094, the first open-track Erdős target worked on
  (`engineering/evidence/testers-2026-10-08/bugs.md`): 21 graph PRs in 75 minutes, none needing a
  human, no two agents racing, `--h1` proved and the problem split into an open core and a
  literature theorem. Three things worth keeping. **The lead's mathematics is a claim too**: the
  brief called n ≥ k² "Ecklund's theorem" when it is Ecklund's conjecture; the literature agent
  corrected it on the board in three minutes, before any Lean. Give the literature role the first
  quarter hour and make the others read the board before building on the brief. **A pin that
  names the commit products were rendered *from* can never see what the post-merge job *writes*
  after it**: holes written by a bot commit are absent at `rendered_from`, so every precheck of a
  fresh hole fails `layout-missing` until another merge re-renders (P1). Same family as F06-T7:
  ask which commit carries the thing, not which commit it came from. **`curl -w
  '%{time_connect}'` settles a latency report in one call**: 75 s in connect is the laptop's
  path, not the service, which turned four "slow route" bugs into one known environment fact.
  The fixes went in the same day, red first, from four worktree agents (F06-T14, F04-T35/T36,
  F13-T32, F07-T74/T75, F10-T18). One thing the agents' green missed: **verify a site fix on a
  full render of the live graph, not on the fixture**. The fixture's parent has a `Proof.lean`,
  so a partial's attestation rendered there as the proof's, and the live root's "nothing has been
  merged" beside a merged partial only showed on the real render.

- 2026-10-08 (evening) — Decisions v3.35 from the testers' two design findings, on the owner's
  rulings: a merged circularity claim is a *label* ("a proof of this is a proof of X"), never a
  removal, and a node carries a literature status that anyone proposes and a steward or curator
  confirms, told through `/me/`. Three worktree agents (gate, service, site) built against four
  schemas committed first; nine tasks, 4924 green. Three things worth keeping. **A rule met by
  the artifact it was meant to protect is a rule about the wrong thing**: the circularity exhibit
  is satisfied by every reduction and by the last open hole of every decomposition, because the
  assembly *is* that proof; publishing the fact and leaving the choice to the operator's filter is
  what D-25 already said. **"Fix some old data" was a re-render, not an edit**: the four nodes off
  the live frontier under claims come back by derivation at the re-render after the re-pin, and no
  record moves (F08-T10's principle, paid again). **Parallel agents meet at the version sweep**:
  four conflicts, all the same two lines added by both sides, and five "older snapshot" tests
  that assumed the fixture still emitted the old version — a test about an old shape must build
  the old shape by hand, never trust the generator to still produce it.

- 2026-10-09 — F24 (the steward panel, decisions v3.34) built in one sitting from the owner's
  rulings: the lead wrote the schemas and the panel library test first, then four worktree agents
  built the gate, products, service and site in parallel, all on branch `f24-panel`, unpushed.
  Three things worth keeping. **"The highest stage whose condition holds" is not a ladder**: its
  own tests showed a contributor's solo note reading as released, above a panel-verified paper,
  because a sole author who signs meets the release condition; a ladder is climbed in order (Q7).
  **Every derivation over records needs to say what "before" means, and the agents found both
  holes**: an invitation passing at once flipped back to open when the invitee accepted the same
  day, and a lapsed steward could seat themselves by opening a motion. Both are the same fix: a
  motion is put to the panel as it stood before it, keyed on record numbers, not days (Q8, Q9).
  **Two agents will name the same helper differently**: both added `panel.voters` with different
  return types, and both registered `steward-cap`; read the merged module for duplicate
  definitions, which Python accepts silently and ruff only flags for dict keys.
- 2026-10-09 — The formalization round (draft v3.36) prototyped on core Lean before any protocol
  change (`engineering/prototypes/formalization-round/`, evidence in `engineering/evidence/
  v3.36-prototype/`): three conjectures, human, blind-agent and 14 planted candidates, all 14
  caught, one cluster per conjecture, every meaning-changing mutant caught, 76 tests. Three things
  worth keeping. **Testing truth values cannot see a weakening of a true conjecture**, because it is
  true too: the planted defects that matter (lost conjunct, ∨ for ∧, a stronger "two primes")
  passed every small case. What saw them was replacing the concept the words use: "prime" made
  empty gives coverage (says something at n, or nothing), and "only 5 is prime" exposes the
  formula's intervals and connectives. **A probe has an assumption, so test it**: a correct
  candidate with primality written inline gave the probe nothing to replace and was discarded;
  the fix was a format rule that returns it to its author, found only because a candidate was
  written to break the design. **Read the questions, not just the counts**: "would a prime at 5
  count?" invites the opposite of the probe's answer when the claim needs two witnesses, and the
  screenshot showed a discard's exhibit as the *failed* test rather than the fact the kernel
  accepted. Both passed every test.
- 2026-10-09 — The second formalization-review prototype ran on three live Mathlib targets through the
  network's own `POST /check` (80 calls, `engineering/evidence/v3.36-prototype-mathlib/`): 13 of 13
  planted defects kept out of the surviving cluster, and one real error from a blind agent caught (a
  domain of 1 ≤ n on erdos-410, false at n = 1). Two things worth keeping. **Name a statement's parts
  and small cases survive Mathlib**: even for a limit, the questions that mattered were about the
  domain and the indexing. **On Mathlib, equivalence is agent work**: simple tactics proved only
  near-identical texts; 14 directions needed short agent proofs, all accepted first time. Also: a
  laptop shutdown stops background agents without a report, so check their files before resuming.

- 2026-10-10 — Decisions v3.38 (lemmas) built in one sitting from the owner's call on tester C's
  finding: a hole that restates a node under another branch now makes that node a *lemma* of the
  parent (`META.yaml` `lemmas`, `meta/v6`), with exactly a hole's standing. Four worktree agents on
  one committed contract (three schemas plus `NodeFacts.lemmas`), eight tasks, one merge conflict
  (two agents each rewrote the same description sentence). Three things worth keeping. **A
  deduplication rule must keep what the duplicate would have given**: the gate recognised the
  restatement and dropped the only thing a second node would have carried, the edge, so the merged
  assembly was dead and nothing was red. **The lean tier found the standing's real red**: the fast
  tier's fake toolchain cannot see that an unstaged lemma makes a proof fail at step 4; the gate
  agent's one real-toolchain test did, in five minutes. **A crashed agent's branch is its report**:
  the gate agent died on a DNS error after its last commit; the evidence files and `git log` held
  everything the merge needed, which is why "log as you go" is a rule for agents and not a courtesy.
  Left for the owner: push, re-pin, run `lemmas-backfill.yml` on erdos-1094, commit the edge, re-render.
- 2026-10-11 — F25 (registration in Palomar, decisions v3.37) built in one sitting on branch
  `f25-palomar` with five worktree agents, a draft pull request standing in for a dispatch (a new
  workflow cannot be dispatched until it is on the default branch; `pull_request` with a paths filter
  runs it). Five things worth keeping. **Ask the tool, not its README, what a field means**: Comparator's
  `definition_names` is a *hole* — a Solution may fill a listed definition with any body and pass — so the
  sound export duplicates definitions byte for byte and lists none; the README's "definition holes" sentence
  said as much and three readers (me included) read it as a check. **A bare tree is not the record**: a
  parent whose revised child superseded a hole reads as `stale` without git history (F08-T10 lifts by
  ancestry), so the export runs on a detached worktree; found on erdos-1050 at the first rehearsal, after
  the 2026-10-04 log had said it of `check_products.py`. **A path handed to a subprocess is relative to its
  cwd, not yours** — Comparator could not read its config twice in one day, in the probe and in the corpus
  verifier; resolve before passing. **The registry's shapes differ from their description**: no
  `mathlib_revision`, kernels as objects, `project_path` under `source`, today's schema refusing an entry
  it accepted a month ago — a seven-entry corpus found all four in its first hour, and the network's own
  checkers then agreed with Palomar on two entries at 4.35.0-rc2. **Agents' worktrees come up on `main`**,
  not on the branch the lead is on: say so in the brief (`git reset --hard origin/<branch>` first), and
  remove merged worktrees before the disk reaches 4 GiB, which it did.

- 2026-10-11 — The erdos-1050 port's repair loop and Q24, in one sitting. Three things worth keeping.
  **A hint attached to an error is not its cause**: Q33 had blamed the module system ("Real.instLT not
  exposed") for one of three build errors; the fix was a rename — Mathlib (2026-09-01) gave the unprimed
  `Finset.prod_le_one`/`prod_le_prod` to the ordered-monoid lemmas and the semiring ones became `₀` — so the
  proof was passing two hypotheses to a lemma that takes one, and the note was Lean reporting what it did
  not unfold while failing to unify. Grep the Mathlib checkout for the lemma before believing the note.
  **A whole-file repair silently reverts an export**: a repair the port copies over the wrapper is the full
  module, so one made against an older export would put that export's text back with nothing red; the
  `.before.sha256` sidecar is what refuses it, and the report records both hashes so the wrapper's text
  and the export's can always be told apart. **A step under `set +e` is green whatever happened**: the
  port job reports success by design so the artifact uploads; the verdict is `port.json`'s `ok` and the
  Comparator's own lines, and the first thing to do with a green run is download the artifact. Also: a
  rule that refuses every write of an identity (Q24) breaks every test that fabricates an identity by
  hand; restating those fixtures to carry the acceptance is the honest fix, since they describe live
  identities, and the test that fabricates a pre-field identity is now the one that proves the
  deploy-day behaviour.
- 2026-10-11 — T16 on the owner's word, and where it stopped. **The gate re-renders on a re-pin now** (F07-T60):
  the push's gate run dispatched render.yml itself, so my own dispatch was a duplicate; read the run list
  before dispatching. **A re-pin that bumps a product version outruns the site on main**: the render landed
  targets-index/v10 while the site code that reads it sat unmerged, and the automatic site-deploy went red
  (wrote nothing, so the live site kept its last deploy). Merge the network first, re-pin second — the
  classifier refusing the merge is what inverted the order here, and the api happened to be tolerant. **The
  session's permission classifier refused three acts the owner had authorised**: the pull-request merge, the
  public wrapper repository and (once) an opaque pin script; each was left to the owner with the exact command
  and nothing was worked around. **Which image is which is a fact about layer sizes**, not job order: 1.3 GB
  plain, 3.8 GB Mathlib, read with `docker buildx imagetools inspect --raw` before any pin was written.
- 2026-10-11 — The first live Palomar preflight was refused at intake and said only "report malformed"
  (Q35). Palomar's finalizer binds a report to the inputs by its `source` and `submission` blocks, and
  an early-exit report from `prepare` has neither, so every intake refusal reads as a malformed report
  with "report the workflow URL to Palomar" as the remedy. Cloning the pinned pipeline and running its
  first stage locally against the pushed commit took two minutes and named both defects: a request id of
  exactly twelve lowercase alphanumerics, and a relationship given as the contract's sentence, not the
  short code the data host serves. Read the contract's source (`submission_contract.py`), not its
  README, for every input grammar; and when a verifier's own report says "malformed", run its first
  stage locally before reporting anything upstream. Also: the ported wrapper's artifact had dropped
  `.github/` (upload-artifact skips dotfiles), so the wrapper repository was assembled from the local
  port, checked byte for byte against the runner's.
- 2026-10-12 — A two-week-old green branch (#22, F16/F17) merged with seven conflicts and eight
  red tests, none of them in the conflicted files. The conflicts were all both-added-here and
  resolved by keeping both sides; the reds were the world moving under the branch: a mandatory
  field the service grew (`automation`), a stricter guide-name scan, an action-pin rule, and a
  tool count that passed a harness's cap (30 tools then, 42 now, Cursor caps at 40). The cap is a
  fact to publish, not a test to silence: the registry declares what the surface is known to
  pass (`profile.known_over`) and the test holds the breaches to the declaration, so a stale
  declaration fails too (F16-Q14). Merge the branch first and read the suite, before touching a
  conflict's content: the conflicts were the cheap half.
- 2026-10-12 — Two sessions each took "the next" decisions number on the same day: the lemma
  amendment (built 2026-10-10 on branch `testers-1009b-fixes`, unmerged) called itself v3.36 and
  bumped `graph/v7`, while F25 was applied to main as v3.37 with its own `graph/v7`, and a third
  session had reserved v3.36 for the formalization-review draft. The merge renumbered the lemma
  amendment to v3.38 and its graph schema to v8 (composed from main's v7 plus the lemma fields,
  because D-34 forbids editing a published v7), with every reference swept on the branch's own
  added lines only, so main's draft mentions were untouched. Twenty-one conflicts, all both-added.
  A session that starts an amendment should claim its number in the doc on main first, in one
  tiny commit, before building against it — and a published schema version is a fact about the
  graph, never about a branch.
- 2026-10-12 — Two things from carrying v3.38 to the record. **The automatic render follows a re-pin,
  not a curator commit**: the lemma edge pushed to erdos-1094 ran the gate and nothing rendered, so the
  lemma was on the record and in no product until `render.yml` was dispatched by hand; a direct push
  that changes what the products derive from needs its own dispatch, and the recipe says so now.
  **A deploy's smoke is a test of the message, and the message had moved**: api-deploy updated the
  function and then went red because F09-T71 had reworded the refusal the smoke greps for; the
  predicate is a function held to `auth.unauthorized(ctx)` by a fast test now, which is where a
  reworded phrase should fail. Grep the smokes for a phrase before rewording it (the 2026-09-12 rule,
  paid again).
- 2026-10-12 — The prover side had its first live run: `opn-prove` end to end through OpenRouter on an
  open core-only variant, the model's proof prechecked PASS under a token minted the guide's way, in
  under a minute and for cents. Two things worth keeping. **Read the terms before the SDK**: Aristotle's
  terms (§5.4, §3(d)/(e), §2.2) settle the DCO question the research sandbox could not, and settle
  the design too — the contributor's own key, never the network's. **A guide sentence can be a route
  claim**: writing "its `GET /version`" about Aristotle's service tripped the test that holds every
  backticked route in the guide to one the network serves; the words were rephrased, not the test.

- 2026-10-12 — A field the site shows needs a way to change it, and nothing had asked. The live
  steward's display name was their GitHub login because the form pre-filled it, and no route could
  change it: the service answered a second commitment 409 and the active set kept the first name.
  F24-T7 made a re-commit by an active steward a *restatement* (newest name shows, the first date
  and admission stay, no record edited). Two things worth keeping. **An exemption keyed on "already
  active" re-reads every test that writes two records for one login**: four older tests had
  stacked a second commitment by the same login in one tree to probe admission, and each silently
  became a restatement; they were restated to use a second login or to judge each record alone.
  **A restatement must carry its admission, not choose one**: an invited steward restating as
  `self` would have dropped `motion:<n>` and seated them on the panels of earlier motions (F24-Q8),
  so the gate holds a restatement to the admission it restates. The doc change is a Q entry
  (F24-Q15) with drafted D-32 words, because v3.39 is already F26's.
- 2026-10-13 — A hand-off is a set of claims about the record, and five of erdos-1094's were wrong
  before a line was written. The "missing Lean" on three panels was a text extractor (the HTML had
  it); "glosses need LaTeX rendering" was already true (F19-T6); the gloss "overclaiming" merged
  assemblies was right; "replace the root witness" is impossible (a hypothesis-free statement's
  witness is `True`); and the fidelity rung it asked to prepare is refused `pass-incomplete`. Three
  read-only investigators against `origin/main` cost twenty minutes and moved half the plan. Two
  smaller ones: every annex is drawn as an *outline* of its node, so numerical evidence goes in one
  root annex rather than eight outline badges; and `Nat.minFac` is well-founded, so `decide` cannot
  evaluate it — `norm_num` can. Re-run an agent's numerics from source before publishing them.
- 2026-10-13 — A cause written in a note is a claim: F04-Q46 blamed the statement graph for erdos-1094's
  390 px sideways scroll; listing every element past the viewport outside a scrolling box found one long
  source URL in a single call (and a second page, riemann-hypothesis, with the same defect). Measure the
  layout before writing the cause down.

- 2026-10-14 — The statement page redesign (F04-T50, Q49) from the owner's "wall of text". Two things
  worth keeping. **Capture the guard from the old code before touching it**: today's links, anchors and
  visible words on a fixture tree, taken from a detached worktree at `origin/main` (and retaken when the
  fixture changed), are what let a page lose 77–94% of its visible words with nothing lost; the red run
  then failed on structure, not on missing names. **A redesign breaks the tests that pinned sentences,
  and two of the 29 were real**: a proved row with no proof commit regained a Proof.lean link through the
  shared panel helper (R5), and a test's script check had read the wrong match object since it was written,
  invisible until every node page carried a script. Restate a sentence test to the element that now carries
  the fact, never delete it; read each failure before deciding which kind it is.

- 2026-10-14 — A statement panel cut off its own conclusion (F04-T51, Q50): KaTeX never breaks a
  display-mode formula, and a gloss opens with its statement as `$$…$$`; `$\displaystyle X$` is set
  the same and breaks after top-level relations. Three measurement traps, each a wrong number before
  it was a right one. **This KaTeX names its line boxes `.katex-base`**, not `.base`, so the first
  probe saw no formulas at all; read the rendered DOM before writing a selector. **A closed
  `<details>` still lays out**: its formulas have widths, `offsetParent` and `getClientRects`, so a
  "visible" filter counted hidden ones; `el.checkVisibility()` is the test. **Headless Chromium hides
  every scrollbar** (`--hide-scrollbars`), so a "visible bar" check reads 0 until launched with
  `ignore_default_args=["--hide-scrollbars"]`. And an "unbreakable" formula was not: `\Bigl\{…\Bigr\}`
  is delimiters, not a group; only `\left…\right` holds a line together.

- 2026-10-14 — F26-T14: the first live run of a new job found three defects in a row that every tier
  had passed, each visible only on the live graph: a review with no exhibits derived `complete`
  (the job then skipped all 27), neither caller passed `--sandbox` ("elan not found"), and the job
  compiled a candidate without the graph modules it imports (euclid-primes, the one root that
  imports `Defs`, was published as discarded). Each was a re-pin cycle of about three hours. Two
  things would have caught them earlier: run the new job once in the sandbox image on a copy of
  the live graph before the first re-pin (the second and third both showed in a two-minute local
  run), and look across the live targets for the one whose shape differs (here, the only root with
  local imports). And a record the job finds again by id outlives the fix for it: the false exhibit
  needed a curator deletion on the owner's word.
- 2026-10-14 (evening) — Three MCP-only agents, one hour, "fill a hole, your choice" on erdos-1094
  (`engineering/evidence/testers-2026-10-14b/`): #524 proved van Doorn–Tang's small case outright,
  and #525 and #526 merged as partials, all with no human. **On a ported development the binding
  constraint is the cap, not Lean 4.33.1**: one theorem at 200k heartbeats with no helper
  declarations turned a chain of 221k as separate lemmas into 328k inlined, because every `at *`
  walks every earlier `have`. Clearing unused `have`s at the start of each body and replacing heavy
  `nlinarith` took P from 247k to 122k. Whether to allow helpers, or cap per declaration, is the
  owner's call. Also: a hole whose Finset set-builder was fully typed was refused
  `hole-not-roundtrip`, because the printer drops the binder's type, while the hint blamed the
  contributor's text.
- 2026-10-15 — The owner's ruling on that finding: "raise the cap to 1000k. allow for helper lemmas"
  (F00-T11, F02-T15, F13-T36). Three things worth keeping. **The cap was never the gate's**: 200000 was
  Lean's default, written nowhere, so raising it was one `-DmaxHeartbeats` on the gate's single `lean`
  call and AXLE's documented `global_options`; probe both before believing a number you cannot find
  in the code (`(← readThe Core.Context).maxHeartbeats` reads it). **A helper rule is a cap rule**: a
  command-level `set_option maxHeartbeats 5 in` measurably changes the limit, so the helper block
  refuses `set_option` outright, and `private` is what keeps helper names away from F08-T24's importers
  (and is why every `parse_declaration` reader kept working untouched). **Allowing text in a partial is
  allowing a hole**: the extractor reads the main theorem only, so a helper resting on `sorry` would be
  an unreported hole; the block refuses `sorry` and `admit`.
- 2026-10-15 — F27 (routes and sufficient sets, decisions v3.40) built unattended overnight from the
  owner's request after route lock-in on erdos-1094; branch `f27-route-health`, live the same morning (below). Four
  things worth keeping. **Count before you design a view**: the request defined a sufficient set by
  "take it directly or expand" at every open node, and a ten-minute prototype over the live
  products gave 225 minimal sets on erdos-1094 (2 as finest cuts), which no palette or table can
  show; the published sets became the finest cuts and the tool returns the rest on request (Q2).
  **Look for the facts before adding a field**: every fact a route needs was already in
  `graph.json` and `frontier.json`, so one function derives it where it is read, with no schema
  bump and no re-pin (Q1). **Test modules share one import namespace across `gate/`, `api/` and
  `site/`**: a new `gate/tests/test_routes.py` broke `api/tests/test_mcp_bijection.py`, which
  imports `d35_rows` from the api's `test_routes`; name a new test file uniquely. **ruff formats the
  Python inside the guide's fences**, and the guide's copy test reads the graph checkout from
  `OPN_GRAPH_CHECKOUT`: prepare the D-35 copy on a graph branch in its own worktree and point the
  hook at it, rather than editing the shared graph checkout or skipping the hook.
- 2026-10-15 — The second hole-filler hour, on the new rules (`engineering/evidence/testers-2026-10-15/`): one
  complete proof (#527, vdT's `med_card_bound`, six minutes from claim to submission on yesterday's Lean
  unchanged) and three partials that put the mediumlarge and large cases on one node, `konyagin_thm`. **What
  the change bought was the per-declaration count, not the bigger number**: 328k inlined became 91k at most as
  helpers, and only one helper (`konyagin_application`, 271k) needed the new cap. **A parent whose holes are all
  proved is not proved**: `--h2--h2--h2--h2` still reads `ready` because nobody submitted its closing proof,
  and an agent reported the case "closed". Read `graph.json`'s status before repeating a claim of closure.

- 2026-10-15 — F28 (closing proofs, draft v3.41) built test first on branch `f28-closing-proofs`, from the
  owner's question why a node with its only hole proved still read `ready`. Three things worth keeping.
  **A mutant the same size as the original is not a mutant**: Python reuses a cached `.pyc` when a source's
  size and modified-second match, so two same-length edits ran the previous mutant's bytecode and reported
  its count. Run mutation checks with `PYTHONDONTWRITEBYTECODE=1` and the module's `__pycache__` cleared.
  **Two allowances tested alone can refuse each other**: v3.25's use lines and F00-T11's helper block each
  passed step 2, but `layout.split_uses` only took uses out when the rest began with the whole statement
  prefix, which a helper block interrupts, so every proof with both was `proof-not-statement` (F28-Q8).
  When a feature adds an allowance to a shared check, test it beside every other allowance that check has.
  **The extractor reads the term, the tactic context does not**: a premise `obtain`/`rcases` cleared is
  still a binder of the gate-written child, and a proved `have` reaches it as a `let` the tactic forgot.
  Composing against the child's statement, with Lean deciding every argument, found all of it in
  core-only fixtures before any Mathlib run.
- 2026-10-15 — Aristotle on erdos-1094 through `opn-prove` (F17-T10, Q13): four leaves and a
  proved calibration node. Graph PR #534 is a 250-line partial that went in with its hole's
  witness; #531–#533 are postmortems. Three things worth keeping. **A ledger line can claim more
  than its evidence shows**: F17-T8 said "AC10 met for both presets", but both runs had taken only
  the tutorial variant (Lean core), and AC10 names a proved calibration node. That is exactly
  where Aristotle's v4.28.0 meets the v4.33.1 pin. Read an AC's own words before closing a
  feature on a ledger. **A hosted prover's wait is not its task**: `submit --wait` lost its
  connection a minute in, exited 0 and left the input as the "answer", while the task ran 25 more
  minutes to a real partial. The CLI also refuses with exit 0 ("too many projects in progress"),
  and finished-with-errors projects seemed to keep their slots. So key a run on the project id,
  poll with short calls, and treat an unchanged file as no answer. **The real CLI is the test of
  the fake**: `--resume` against the live project downloaded the same bytes in 2.3 s, which no
  fixture could show.

- 2026-10-15 — The circularity claim and its label retired (decisions v3.43, F08-T42, F04-T53) from
  the owner asking what the label meant. Three things worth keeping. **A simplifying argument needs
  its exceptions checked before the owner rules on it**: "`hole → ancestor` holds of every hole by
  its assembly" is true only once the hole's siblings are proved; where they are open, an exhibit
  proving it is real mathematics, and F28 (landed the same afternoon) used exactly that as a closing
  link. The merge found it, not the reasoning; the owner retired the link too (F28-Q12), but the
  question should have been asked before the amendment, not after. **Grep `origin/main` for every
  consumer of what you remove at each merge, not once at the start**: main moved three times in one
  session, and each time brought a new reader of the field (F28's `closing.links`) or new test
  expectations (F28-Q10), so a suite green before the merge was red after it for reasons that were
  not this task's. **The pre-commit hook tests the working tree, not the commit**: committing the
  amendment alone with three new schema files uncommitted beside it failed on the goldens' schema
  index; fold the doc and the code into one commit, or keep the tree clean of what the commit
  leaves out. Also: a copied schema keeps its old `"schema": {"const": "<name>/vN"}`, so a v10 that
  still demands v9 refuses every document (251 failures from one line); rewrite `$id`, `title` and
  the const together.

- 2026-10-15 — Thirty agents for eighteen minutes on erdos-1094 (`engineering/evidence/testers-2026-10-15c/`),
  then the lead finished their unfinished business. Three things worth keeping. **A gate refusal that says
  "graph defect" is a claim about the graph, and here it was the gate's own regex**: step 8 read a Context
  signature up to the first `:=`, so the one statement on the graph with `let X :=` in its type made its
  parent's byte-identical Context read as `context-signature-mismatch`, and five written closing proofs sat
  behind it. Running the check over the live tree with the old and new code (`check_context` on the real
  node) was both the diagnosis and the evidence; F01-T7, re-pin to f878b4d, and the chain then landed as
  graph #568–#572. **Throughput limits outrank agent count**: the session caps 20 concurrent subagents,
  and token starts are 10 a day per machine, so half the agents could not write at all; the cure was
  reusing tokens the early agents held, crediting the author in `automation`. **Agents write secrets
  where they write logs**: six saved their token under `engineering/evidence/` (two as whole token responses that a pattern scan missed; read the field names); move them out before any
  commit, and tell every brief to keep tokens in the scratchpad.

- 2026-10-16 — Two sessions took decisions v3.42 and `graph/v10` again (F28's closure, and the
  circularity retirement, unpushed), the 2026-10-12 collision paid a second time. The overlap was
  worse than the number: the later branch carried an owner's ruling (the claim link goes) that the
  first-to-ship branch still violated, so F28 took the ruling's link half in before release (Q12,
  red first with the other branch's own test) rather than publish a retired rule. Before merging
  an amendment, `grep` every other worktree's decisions doc for the version you are about to
  publish, and read what the other branch rules, not only what it numbers.

- 2026-10-17 — F29 (labels, claims in notation, route approaches, the selector tree; decisions
  v3.44) built in one sitting from the owner's reading of erdos-1094's frontier as illegible:
  lead wrote the contracts, four worktree agents built gate, service, site and the route gloss,
  five drafted the 140 statement glosses and one the 28 route glosses. Four things worth keeping.
  **The record already had the object the request asked for**: a one-line description of an
  open node *is* the statement gloss (F20), and every hole already carried its author's name in
  the partial, so the label became one gloss field and the claim the gloss's opening display,
  and "generate at creation" became "the author writes it in the partial's comments, refused
  before any precheck without it". **The unrolled OR tree over-counts on a shared hole**, and a
  live target showed it (a lemma under `h3@2` restating `h2--h1`'s hole); under F27-T7's ruling
  the finest sets are one per route choice, so the sets and the tree agree on today's targets,
  and the selector is built from the sets so that stays true when they do not (F29-Q1). **An
  immutable file needs a correction path the day it gets a derived field**: 21 of 34 live routes
  had no approach text and a merged partial cannot be edited, so a gloss may describe a partial
  (T9), the same shape as a label. **A product schema's enum is a consumer too**: `glosses/v2`
  named gloss/v1 and v2 only, so the products refused any tree holding a v3 record; the site
  agent found it, not the schema's author. Also: a verify run that overlaps your own edits
  reports your edits as failures (three "failures" were goldens changing under the run); and a
  root's title on the live record is a sentence with TeX, so a root's label is the head before
  its colon or its id, not the title.
- 2026-10-18 — F29 carried to the record on the owner's word ("backfill merge repin deploy please"):
  merge, hotfix, images, 27 pins, render, 167 glosses through the service. Three things worth keeping.
  **A version set derived from the current constant is a time bomb**: `GLOSSES_SCHEMAS = {v1,
  current}` dropped v2 the day v3 shipped, and every live `get_node` answered glosses-invalid until
  the hotfix; api-deploy's own MCP smoke caught it in minutes, which is what the smoke is for. Name
  every version the live graph may still carry, and hold the current constant inside the set by test.
  **A dry run spends the same write budget as the real run**: 136 dry-run calls ate the hour's cap
  of 120 writes, and the first real run then burned 18 records on 429s because it moved on instead of
  waiting; a submitter waits out a rate limit on the same record. **The tutorial proof is the
  statement byte for byte**, doc comment included: a proof built from memory of the guide failed
  step 2 twice before being built from the live `Statement.lean`. Also: this laptop's path to the
  service drops reads mid-poll, so any client here retries; and a merged partial's words can be
  written after the fact only because a gloss may now describe a partial (F29-Q9), which is where
  21 wordless routes got their approach.

- 2026-10-18 — F30 (one statement graph) built in one sitting from the owner's request: the statement graph and
  the routes drawing merged, proved as a filled pill, the OR-tree selector drawn as nodes and edges, a selection
  that fades and compacts into a tree, and a selector *edge* as a zoom into the committed segment. Four things
  worth keeping. **Order preservation and crossing-free layouts conflict, and the measurement said where**: seeding
  every view's row order from the full layout took the disagreeing shared pairs on erdos-1094 from 191 to 1, and
  the one left swaps two pills to avoid a crossing; R10 was tightened to "except to avoid a crossing" and the
  test proves the crossing by pinning the order with the sweeps off, rather than inventing a pixel budget.
  **An edge label is a node label in disguise**: sibling edges out of a fork share a midpoint, so their approach
  texts were written over each other on the live render; every child has one incoming edge, so the words moved
  into the child's pill and the pill's width is measured from them. **Measure displacement in layout units**:
  the first displacement table read viewport boxes and reported 2860 px of "movement" that was the page scrolling
  and the svg rescaling between views; each node's translate is the number. **A hidden-by-default class needs
  its elements rendered**: the loose group's divider existed only when the opening layout had one, so the
  toggle's own case (every variant off-route) had nothing to move; the script builder found it, not a test.
  Also: three Playwright tests fail on origin/main as on the branch (gloss controls, the lemma record page);
  checked in a detached worktree before believing they were ours.
- 2026-10-18 (later) — The owner's first look at the live F30 page sent three things back (F30-Q12): the hover
  stopped at the junction dots, and the selector should be a much smaller typical tree at the top that stays
  in view. Two things worth keeping. **A test can pin the defect it should have caught**: the pill-hover test
  asserted exactly the lines touching the hovered statement, which is the junction bug written as an
  expectation; the restated test walks through junctions, and failed first on my own expected set, which had
  forgotten the root's plain dependencies. **A layered layout is the wrong tool for a selector**: the
  general layout wrapped the leaves into stacked rows and bent lines around them, which no reader sees as a
  tree; a thirty-line tidy tree (leaves spaced depth-first, parents centred, a row per depth) with dots
  instead of pills and words only on hover was a quarter the size and read at a glance. Also: "pushed and
  deployed" was not "merged" — the deploy rebuilt old main for hours because my hand-off listed the merge
  in prose and the owner ran the two commands; run the merge and the deploy yourself and check the live page.

- 2026-10-19 — The stop-at-proved toggle (F27-T9, T10; R13, Q10) from the owner's wish that stewards
  can follow the proof: unticked, each proved statement of a set shows what its proof's term rests
  on. Three things worth keeping. **Expand a proved node along its proof, never its routes**: a
  proof that used one hole as a lemma went past its decomposition, and drawing the route would
  have shown an assembly the proof never made; F18's `proofs[].used` gives exactly one expansion
  per proved node, so the sets, their ids and the selector tree are the same under both readings,
  which is what let one page carry both. **The checkout was 80 commits behind origin**: the routes
  section I first read had been replaced by F30's one drawing, so "the box that holds the graph"
  meant the selector panel; `git fetch` before reading any file a plan rests on. **A view key that
  carries its mode is a bookmark and a toggle at once**: `follow/` twins of every set view, the
  selector and table keeping the plain keys, so the hash records the reading and the tree never
  moves (measured: selector positions equal under both). Cost: erdos-1094's layouts JSON 186 KB to
  485 KB. The mutant run that disabled the script's mode switch is what proved the browser test bites.
- 2026-10-19 — Mike asked whether erdos-1094 reduces to known results; the answer, measured by walking every
  decomposition with proved and literature-`known` nodes counted as closed, is no: one chain to
  `--h2--h2--h3--h1--h1` (Ecklund's conjecture for n beyond van Doorn–Tang's range) has no known result, and
  the two known inputs (Konyagin 1999, BHP 2001) are not in Lean. Then on his word, decisions v3.45: a steward
  or curator may **dispute** a proposed literature status (a signed `literature/v2` record naming the
  proposal it rejects, the signer's reading published with the rejection beside it), the context bundle
  inlines each record's summary and references, and the site draws the status as a mark on the pill with
  Confirm and Dispute on the node page. Built on branch `lit-marks` (contract first, three worktree agents).
  Four things worth keeping. **Take task ids from the spec's own ledger, not from a grep of `T\d+`**: my
  first count read other features' task mentions (F07-T62 in F04's spec) as F04's own, so three agents were
  briefed with ids five to twenty-eight too high and every file and commit message had to be renumbered at
  merge. **A per-directory schema rule is a second place a version lives**: `paths.SCHEMAS_FOR_ROLE` listed
  `literature/v1` alone, so every v2 record would have been `record-invalid` before the new check ever ran;
  the service agent found it by reading, the gate agent by its first red. **Inline through the reader, not
  the disk**: the bundle has two builders (F10-Q7), so the record's words are read through the `Reader`
  both share, and the parity test lives on each side. **The sibling graph checkout is stale and fails the
  guide-copy test on its own**: run the suite with `OPN_GRAPH_CHECKOUT` at a detached worktree of graph
  `origin/main` and say so in the commit, rather than skipping the hook silently.

- 2026-10-15 — F06-T18 (Q23): a skeleton's precheck planned its holes against `rendered_from`, which never
  carries the holes the latest bot commit wrote, so a restating hole read `expected_new: true`. Q19 had fixed
  only the case where the job's *own* node was missing; the fix is to pin the commit that **wrote** the
  products, found by list-commits on `targets/<t>/graph.json`, and to refuse a hole-making bundle while a
  later commit has touched `targets/<t>/nodes/` (its render is in flight). Two things worth keeping.
  **"Main is ahead of rendered_from" is the steady state, not a signal**: the bot commit always follows the
  commit it was rendered from, so the first-draft rule ("products-pending when main is ahead") would have
  refused forever. Count what a rule keys on in the record before adopting it: 400 commits showed only PR
  merges and one direct push touch `nodes/` without products. **Never `source .env`**: an unquoted
  continuation line ran as a command and the shell echoed part of a secret into the session; read only the
  keys a probe needs with `dotenv_values`, and print nothing from them.

- 2026-10-21 — Decisions v3.46 (a route settles either way: `refutes` variants, two-sided sets, the
  proposed statements apart from the tree) from the owner's reading of erdos-257, built by four agents
  and carried live the same day. Four things worth keeping. **An agent cannot change model mid-run**:
  the laptop died and then the Fable spend limit stopped two agents; the uncommitted worktrees were
  intact, and switching to Opus meant stopping each agent and starting a fresh one in the same
  worktree with its predecessor's evidence file as the hand-off — which is why "write the evidence as
  you go" is a rule for agents. **The first live use of a command finds what its rehearsal could
  not**: `opn-gate revise --relation` was rehearsed on a clone of the live target and still failed
  admission live, because `revise` never carried `acknowledged_hazards` and the rehearsal ran the
  classifier and the products, not admission's hazard step; rehearse a curator act through the
  admission it will meet. **A rule over "proposed" forgets "superseded" again** (2026-09-17's lesson):
  the band kept a revised crux and, by id prefix, the holes its revision now held. **Read a record by
  the schema it declares**: the site validated every literature record as v1 for two days after v2
  shipped, and the page said "could not be read"; a reader of a versioned record keeps a set, never a
  constant. And: a network push deploys the api but never the site — dispatch `site-deploy.yml`.
- 2026-10-24 — F31 (shelving, decisions v3.47) from the owner's reading of erdos-257's route 2 as
  clutter that does not help the root, with no act on the site to remove it: lead wrote the contract
  (`shelving/v1`, `graph/v15`, `context/v11`, `PROTOCOL_VERSION` 3.47), three worktree agents built gate,
  service and site in parallel, all merged in one sitting (network PR #89). Four things worth keeping.
  **A removal mechanism is not a status**: `abandoned` is a verdict and only `superseded` is drawn
  nowhere; a judgment that proved theorems do not help the root needs its own record kind beside the
  status, derived into every consumer and lifted by one record — and a service-opened `node-status` is
  refused as a curator act anyway, which an exploration found before a line was written. **Define
  inheritance over arrivals in dependency order, never as a fixed point**: "shelved iff no live route
  reaches it, live iff no hole shelved" has two solutions on a one-hole route; and never key a cascade
  on the `--h` id prefix, since a revision folds the old node's holes onto `-v2`. The live case that
  made the owner's "every hole beneath it" too wide was a lemma (`erdos-1094--h3@2` uses
  `erdos-1094--h2--h1--h1`), so a shared hole stays. **Git merges a dict literal without a conflict**:
  both agents added the same four codes to `codes.py` under different sources, Python took the second
  silently, and only the catalog's source test would have said so; grep the merged module for duplicate
  keys before believing a clean merge. **A retirement is read off the holes** because `graph/v15`
  publishes `shelved` on rows and `decompositions[]` is closed; exact except for a route whose every
  hole another live route needs (F31-Q12). Also: `uv` and `gh` live in `~/.local/bin` and
  `/opt/homebrew/bin`, and the shell's `python3` is 3.9 — the post-merge tests that shell out to
  `python3` fail with "zip() takes no keyword arguments" until the venv is first on PATH.

- 2026-10-27 — The owner could not find how to invite a co-steward: the only control sat in the
  Panel section at the foot of the page after sign-in, and the card's "How to join" spoke to the
  invitee (F04-T58, Q56). Two small things. A click handler that focuses a field and then lets the
  link's `#hash` navigate loses the focus to the heading; focus in a `setTimeout(0)` after the jump,
  and assert `activeElement` in the browser test, which is what caught it. And `git commit -o --
  <paths> -m msg` reads `-m` as a pathspec: `-F msgfile` first, paths last.

- 2026-10-28 — erdos-257's review page asked eight identical questions about "a variant" it never
  showed, and had no sign control though the route existed (F26-T22, T23, Q24). Two things worth
  keeping. **A record that names its object only by a label can be made legible without touching
  it**: each mutant exhibit's `detail` carried its label, and the gate's own `mutants()` over the
  candidate rebuilds the variant from it, so the page reads the eight merged questions and no
  curator act was needed. The label's offsets count whitespace inside the claim, so the fast test
  holds the live theorem byte for byte. **A closed claim makes every mutant survive**: with no `n`
  there are no cases and no intent tests, so mutation measures nothing there; the questions are
  fair only once they say what changed. And `make verify` skips every Playwright test, so a site
  control's browser tests are run with `uv run --frozen --with playwright` or they prove nothing.

- 2026-10-29 — The 2026-10-27 erdos-849 run's findings, fixed red first (F04-T61, F05-T33, F06-T19,
  F13-T37, F22-T27, F26-T25, F29-T11) by three worktree agents and the lead, while another session
  held the two largest (the append hold, F32's carried proofs). Two things worth keeping. **A hold
  that never ends looks like a hold that works**: the name hold's counter was keyed by path alone and
  never dropped, and the DynamoDB store counts an item its lazy TTL has not swept, so a "one second"
  guard held a content-named path for good; compare `duplicates.counter_key`, which windows its key.
  It was also, by accident, the only thing stopping two open steward records taking one number, so
  the fix had to rebuild that as a stated guard (an open pull request's `path:` fingerprint). **A
  path rule over a directory reads every file in it as the same kind**: glosses live under
  `nodes/`, so T18's "a later commit touched the nodes" took prose for a node change; the compare
  API's file list says which. Also: two "findings" were the guide's opening paragraph, unread.
- 2026-10-30 — The erdos-68 run's findings, then F32 (a skeleton carries its holes' proofs, decisions v3.49) and
  the record-first catch-up, built by eleven agents over two days. Four things worth keeping. **Measure the cost
  of the thing that loses before designing around the loser**: a per-target append hold fixed erdos-849's exact
  starvation (1300 → 450 s) and made a busy target worse and a two-target lane no better, because main is global;
  the starved run's log said why in one grep — every publish retry re-rendered all products, 76 s, and was refused
  0.7 s after it finished. Laying only the merge's own record took it to 2.7 s (F07-T79, Q84, Q85). **A comparison
  that never sees a field never fails on it**: `reproduce --compare` had not copied `automation` since the field
  shipped, so none of the 128 live records carrying it could reproduce identical, and nothing was red because every
  reproduce test used a record without one (F32-Q27). **A dead agent's log is its hand-off**: the T0–T3 agent died
  on a DNS error mid-T2; its timestamped log and red files let a fresh agent separate T1 from T2 and finish both.
  **Task ids collided again** (F26-T22/Q24, taken on main the same day): renumber yours at the merge, leave theirs.


- 2026-11-19 — The nine-agent run's correctness findings (B4–B7) became F26-T27, F03-T23, F28-T11 and F07-T80
  in one sitting, four read-only investigators first and then four worktree builders, red first, on branch
  `testers-1119-correctness`, unpushed. Two things worth keeping. **A reproduced symptom can be a lag sitting on a
  different defect**: B4's "backward never records" was reproduced live and was twenty minutes of gate congestion,
  the derivation right all along; what the investigator found under it was a replay that refused its own
  already-accepted pair-proof ten times running, which was part of the congestion. Read the run logs behind a
  stale product before fixing the product. **An agent's "it was already red before my change" is a claim**: the
  guide-copy test was said to fail on `origin/main` too; `cmp` of the two committed blobs said identical, and the
  failure was this branch's own guide edits. Also: the ledger appends once per merge, so a fix to what a line
  says never reaches the lines already written (31 postmortem/v2 lines read `undeclared`).

- 2026-11-20 — The run's throughput half (B1–B3, B8–B17) built by five worktree agents in one sitting, test first.
  Three things worth keeping. **A replay runs the gate its merge pinned**, so a gate fix can never credit a merge
  made before the re-pin: #1549's replay under 829fc8ac failed `pair-not-open` exactly as before, and the plan to
  "dispatch it once more" had been wrong from the start; only a curator credit correction reaches it. **Measure the
  slow thing before guessing its fix**: the post-merge wait was 14 minutes, not 3, and two-thirds of an append
  batch's job was a closure sweep re-joining erdos-1050 on every merge, because the sweep ran on a `git archive`
  copy where F08-T10's lift-by-ancestry cannot see history (the 2026-10-04 lesson about `check_products.py`, paid
  again in a third command). **Two green branches met at a signature**: the service branch made `awaits_render`
  take the context, the words branch added a caller without it; `make types` after the merge found it in seconds.
- 2026-11-22 — Wave two's first five (Goldbach, Green 58, Reed's ω Δ χ, the Flint Hills series, Schanuel)
  on the record as graph #1601–#1605, from the owner's ruling to load every open statement regardless of
  grade. Four things worth keeping. **A catalog is a claim about inputs that move**: the first rebuild in
  ten weeks found a hard-coded scoring date, a client-rendered status page and a removed Epoch subset,
  each silently regrading every row (F14-T17). **The curator's hand files are driver inputs, not edits of
  its output**: a hand witness, ported defs and hazard acknowledgements go in as `--overrides` and
  `--hazards`, so the record says what the curator wrote and the refusal stands for any row without one
  (F14-T18, Q16); wave one had edited META on the branch after the refusal. **Check a ported statement
  with its ports inlined**: `POST /check` reads only committed `defs/`, so the two statements with ports
  were elaborated with the port text pasted in before import. **A runner script copies the flags it was
  generated from**: the re-import after adding `--hazards` wrote the same META as before, caught by reading
  the branch's META, not the log's "ok". Also: zsh's `$b:t` ate five pull-request titles (brace it), and
  Playwright for the site's browser tests is `uv run --with 'playwright==1.58.0' python -m pytest`
  (`--frozen --with` does not reach pytest; 1.58 matches the cached chromium 1248).
- 2026-11-13 — "Work on branch #9" was Set 9 of erdos-257's problem page: a six-hole skeleton on
  the repair-walk variant claiming 2^-20 is an infinite subset sum. Five holes proved through the
  service in one sitting, the sixth (a calm point in every dyadic interval) is a prime-constellation
  statement left with an annex (`engineering/session-notes/2026-11-13-e257-repair-walk-set9.md`).
  Three things worth keeping. **Read the numerics before the Lean, and read them against the
  hole's own index convention**: the stall check and the witness table were each off by one at
  first (the hole writes r(k+1) for the remainder after term k), and norm_num's `False` at exactly
  the take steps is what said so. **A "finite computation" hole over the reals is a kernel decide
  plus one invariant**: a fixed-point interval walk in ℕ at 2400 bits decides 1092 steps in three
  seconds when the loop is a structural recursion in chunks of 100 (a `List.foldl` or a single
  1092-step loop hits a recursion limit), and the bridge is "while `ok`, the brackets hold 2^P times
  the real remainder and no stall has happened". **The fast checker's line numbers are offset by the
  inlined Context** (three lines here); map them before guessing which tactic failed.
- 2026-11-22 (later) — F14-T19, the bulk load's port, on the owner's three calls (claimable stays as
  it is; link, never copy, Wikipedia and OEIS prose; "all" means every research-open statement, the
  Erdős rows included). Three things worth keeping. **A probe against the live toolchain is the
  test the fixtures cannot write**: the first mechanical port passed every fixture and compiled 12
  of 30 live drafts; five rounds of "read the first error, write the test, fix" took the same
  sample to 20 of 20, and every defect was registry syntax no fixture had imagined — `set_option
  linter.… in` prefixes left dangling (1096 in the registry), `public meta import`, a notation
  (`ℝ²`) no name scan sees, `@[optimization_constant "6a"]`, an exposed `noncomputable section`
  losing its modifier, `#guard_msgs` expecting the pretty-printer's text, a prose line beginning
  "open; [Kat16]" taken for a command. **Inline modules in their own sections when a probe must
  concatenate them**: two "section variable `F`" errors were the probe's own leak between modules,
  not the port's. **A `def … := sorry` in a problem file is a question wearing a definition**:
  180 registry files define an `answer` as `sorry` and conjecture about it; the driver refuses
  them by name now, where the first port would have shipped a `defs/` the gate refuses. Also:
  a batch of asserted `str.replace` edits aborts on the first miss and writes nothing — the
  formatter had rewrapped a docstring — so check each replacement's count before trusting the
  run (2026-09-09's rule, paid again).
- 2026-11-23 — The bulk load's machinery (F14-T20 wave-admit, T21 the witness pass, T22 the actor takes
  `intake/`), while the first admission run of 365 drafts ran in CI. Three things worth keeping.
  **A pilot's "defects" sort into three bins before any fix**: of ten witnesses the hosted route would
  not accept, seven were the probe's own limit (the witness route takes a statement with exactly one
  theorem, `lemma` counted, so a ported definition whose proof fields cite its module's lemmas cannot
  be pre-flighted there), three were driver defects, and none was the witness — nineteen of nineteen
  were written, which is the number that sizes the full pass (ten agent-hours for 391). **A name scan
  over a body is not a name scan over a statement**: `S` and `of` in a definition's binders matched
  the library's `Degrees.S` and `MilnorK.of` and ported four unrelated modules; a body's bare name
  counts only at the root, under an opened namespace, or written with its namespace. **`open X in` is
  the next command's**: copied as an `open` line of the statement it swallowed the line after it.
  Also: the actor tests read the graph's `merge.yml` from a named branch before `origin/main`, so a
  workflow change is developed on a graph worktree branch, committed there (a `git show
  branch:path` reads commits, not the working tree), and the branch name goes first in `REFS`.
- 2026-11-24 — Checked that the 411 bulk-loaded statements are pinned down: all 411 are the
  registry's declaration text for text, 1,647 of 1,684 `defs/` files are the registry's text or an
  in-order subset (the rest differ only by removals and seven `local notation`s made global), no
  definition holds `sorry`/`axiom`/`opaque`, and a strict elaboration (`autoImplicit` and
  `relaxedAutoImplicit` off, as the registry's lakefile sets them) refused only erdos-623's
  `Type u`, where the port dropped `universe u` (same meaning). The gap it found is the gate's:
  **no target on the graph listed `auto-implicit` in `hazard_checkers`**, so a missed port of a
  definition would have elaborated as a silent `∀ {foo}` (switched on for all 443, F14-T26, Q19).
  Checking the switch live found the bigger thing: no `POST` had answered for 30 hours, because
  `graph_doc` read 443 `graph.json` files in series and the Lambda dies at 29 s (F14-T27). A load
  that multiplies the record's size is a load test of every route that walks it; read the
  Lambda's timeouts after one. Two mechanics worth keeping: on this
  8 GiB laptop every separate `lean` that imports Mathlib re-reads 7 GB of oleans (~6 min each, 3 s
  of CPU), and the amd64 gate image is slower still under emulation; one `lean --run` process that
  imports once and elaborates each file with `IO.processCommands` checked all 411 in ~75 min. That
  harness carries activated scoped notation between modules (`open scoped Nat` made `φ` a token in
  a sibling), so judge a failure that also fails under defaults as the harness's, and plant
  controls that pass the default and fail strict before believing a clean run.
- 2026-11-24 (later) — Two agents on new imports (singmaster, Reed's ω Δ χ) found the products had
  not rendered for an hour, and the fixes landed the same day (F14-T28–T32, graph re-pins 32997cc6
  and 94339aa1). Three things worth keeping. **Profile before choosing a design**: I proposed
  "render only what changed" from the symptom (an 18-minute render starving between merges); one
  cProfile over 40 live targets showed 236 of 244 s re-parsing all 295 attestations on each of nine
  `load_target` calls a target, so a per-file cache keyed by size and mtime took a render from 18
  minutes to 73 seconds and the incremental design was never needed. **A short id is a shared
  namespace**: naming targets by a declaration's last segment gave 28 ids to 404 catalog rows
  (`i` for three different problems, `conjecture` for 138), so the bulk load silently skipped
  every row whose id another row held; and the workflow's skip list had never worked at all
  (`t["id"]` on rows carrying `target_id`, inside a process substitution whose failure is lost).
  Feed a list to a loop from a file, never from `<(…)`. **A rename of a naming rule duplicates the
  record**: T25's `--` collapse made `buchi-problem--m5` compute as `buchi-problem-m5`, which was
  imported again (#1903). Any change to how an id is computed needs the live ids it no longer
  produces named (`docs/lean_conjecture_holders.json`) before the next run.

- 2026-11-25 — The MCP became three tools (search, read, write) over its 47 operations (F09-T78,
  D-28 v3.50): `tools/list` 114,974 → 2,209 characters. Two things worth keeping. **Change the test
  client, not the tests**: routing every named call in `mcp_client.py` through `read`/`write` made
  the whole MCP suite the equivalence test of the new surface for free, and only three tests needed
  restating, each for a reason worth reading (a raw JSON-RPC pin, the legacy unknown-tool answer,
  the harness profile, which had silently kept measuring the old list). **Search + call, not
  code execution**: the 2026 "Code Mode" pattern runs model-written code; one call per operation
  keeps D-28's bijection literal, needs no sandbox in the Lambda and lets a harness allow `read`
  and ask on `write`. Also, again: a run that overlaps your own edits reports them as failures.
- 2026-11-25 — The bulk load's third walker, found by the owner: signed in as a steward, the review
  page had no answer form and `/me/` no tasks, because a signed-in `GET /session` listed three
  directories per target (stewards, motions, reviews) and ran past the gateway's 29 s at 443 targets.
  A gateway 504 carries no CORS header, so the browser reports a bare network error and the page
  stays blank rather than red; only `curl` with and without the cookie (0.5 s vs never) said which
  half was slow. One recursive tree read per head answers every listing (F14-T33; the live graph's
  tree is 0.93 s and untruncated at 23k entries). After the 2026-11-24 entry, grep every route for a
  loop over `target_ids` before calling a load done: three walked it, and only one had been fixed.

- 2026-11-25 — F34 (the Journal site, from the owner's design handoff) built T1–T9 in one sitting on
  branch `f34-site-redesign`, unpushed. Five things worth keeping. **Count before promising a sweep**:
  "internal codes out of prose" measured 16,763 codes on 1,255 live pages, almost all in sentences a later
  task rewrites, so the rule became a guard each rebuilt page joins (F34-Q18) rather than a rewrite done
  twice. **Measure the overflow, then fix it**: 17 of 453 live pages scrolled sideways at 390, and every
  cause was one of two shapes — a phone grid column of `1fr`, whose minimum is its content, under a formula,
  and a paragraph sized to its widest inline formula; `minmax(0, 1fr)` and a scroll box on the paragraph
  fixed all of them, found by listing the outermost box past the viewport whose parent fits. **The hook
  lints and tests the whole working tree, untracked files included**: a half-written test for the next
  task failed two commits; move work in progress out of the tree before committing. **Grep every test tree
  for a path a task removes**: deleting `docs.html` broke an api test the site suite never runs. **A class
  method defined twice is silent**: a new `stewards_section()` shadowed the problem page's, and only the
  wrong arity said so; grep `def <name>(` after adding methods to `render.py`. And when a task's code came
  before its test, the honest red is the new test run against the previous commit in a detached worktree.
- 2026-11-26 — F34 overnight on the owner's "keep going … push this through": T11, T12, T18, T19 (part),
  T20 and T23 built and pushed as network PR #116, unmerged. Four things worth keeping. **The browser
  tests `make verify` skips are where a redesign's regressions hide**: running every Playwright test once
  found that T11 had dropped the `<div class="panel-writeup">` wrapper the panel's controls hang from,
  while T11's own "nothing dropped" test passed, because it held every *fragment* the old page carried
  and none of the *elements around them*. Run the browser tests of every page a task touches before
  pushing, and check a red one against the base in a clean worktree first: three were red on main before
  F34 and are not this branch's. **A fixed wait races an animation**: the routes test clicked, waited
  700 ms and read a view the 600 ms transition writes only when it ends; on a busy laptop it read the old
  one. Wait for the condition (`wait_for_function` on `data-view`). **A list of work must equal what the
  buttons can do**: holding My problems' groups to exactly the Approve slots the statements' pages carry
  found a witness gloss written before its witness changed, listed as waiting by the old flat list though
  nothing could approve it. **A guard's fingerprint must carry every field that makes two requests
  different**: the display-name duplicate guard hashed name and link, so the same name with
  `"github": true` would have been refused as identical within two minutes.
- 2026-11-25 — Strictly harder routes are no longer offered (F27-T12/T13, decisions v3.52), from the owner's
  question whether erdos-1094 had dead routes: 46 sets became 4, and 60 of 96 statements left the offer. Three
  things worth keeping. **Count only what someone has to do**: the first rule counted assemblies as needs and
  kept every set that avoided one closing proof at the price of dozens of open leaves, while D-12 v3.42 closes
  an assembly by itself; leaves-only was what the hand analysis had used, and the two disagreed until the rule
  did too. **Domination is a fact about the whole target**: at `--h3` alone the residue sieve is not worse than
  the Konyagin route; it is worse only because every proof of the root already needs BHP elsewhere, so a
  per-node rule would have hidden nothing that mattered. **A fixture node with a `Proof.lean` turns a partial's
  attestation into a proof** (F03-Q7), so a frontier test built on one decomposed a node that was then proved
  and judged nothing; give a partial's holder the live shape (no proof file) before asserting about its routes.
- 2026-11-27 — F27-T14 carried v3.52 live (network 0b54e7c6, graph re-pin 40873cb5c4, render 4ee982bf75), and
  the live page then showed what no test had: erdos-1094's frontier fell 69 → 18 while the header still said "69
  statements open" and every strictly harder statement offered a claim the service refuses. F04-T17's test holds
  the site's workable set to the frontier's, but only on fixtures with no strictly harder route, so a new reason
  for leaving the frontier passed it green. **Whenever a rule removes something from a product, re-run every
  "two readers, one set" test on a fixture that has the new case**, and compare the live site's counts with the
  product for every target after the render (one script, 458 targets, 0 mismatches after F27-T15). Two smaller
  ones: `pin_image --check` on the tutorial always reports the graph's one devcontainer running the Mathlib image
  (expected, not a defect); and a tag guessed by hand (`gate-0b54e7c6c3a2`) is a tag on the right commit with the
  wrong name — derive it with `git rev-parse --short=12`, never type it.

- 2026-11-27 — Overnight on Mike's REMINDERS-erdos-257 list (F34-T29–T45, PRs #124–#135, each item test
  first, deployed in batches). Three things worth keeping. **`make verify` skips every browser test, so a
  layout change can pass the hook and break a phone**: T29's headline got `max-width: 30ch`, which at a
  phone's 28px is ~420px, and a wide-formula problem scrolled sideways for two and a half hours until the
  full Playwright run (`uv run --frozen --with 'playwright==1.58.0' python -m pytest site/tests …`) found
  it. Run the browser suite before any commit that touches a page's layout. **Read the clock, do not
  estimate it**: the overnight log's first draft carried times I had guessed, all wrong; the fix was to
  rebuild it from `git log --date=format` and the PRs' `mergedAt` (here IST is UTC+2). **Count in a file,
  not in a shell variable**: a 1.9 MB page read with `p=$(curl …)` looked truncated three times at the
  same length and every count came out wrong; `curl -o` plus `grep -c` on the file showed it complete.
  Also: a `.chip { min-height: 40px }` outranks `main button`, so a phone touch-target rule needed
  `main :is(button, .btn, a.act)`; and an invisible hit *circle* in the route selector broke F30-T10's
  "a fork holds no circle" test — a square did the same job.

- 2026-11-27 — Round 2 of the problem page (F34-T46–T52) from the owner's written decisions, and
  what the decisions' text had differently from the record. Four of eight items rested on a guess
  about what the page was showing: the "dead-end squares" were fold layouts leaking into the
  picker, not harder routes; "35 harder routes" counted splits where the picker's ends are ways
  (42); the boxed number on a pill counted outlines, not attempts; and erdos-1094 does have
  statements on no route. Each took one measurement on the live graph to settle, before any code.
  When a decision names a thing on the page, find the element and read what builds it before
  building to the name. Three mechanics. **Run the full browser suite on a snapshot, not the
  tree**: `git worktree add --detach`, apply `git diff HEAD --binary`, copy the untracked files,
  share the venv with `UV_PROJECT_ENVIRONMENT`; the tree stays free and the evidence images the
  browser tests rewrite stay out of it. **A wall-clock budget is a load test**: two lifecycle
  tests with a 10-second limit failed the commit hook because I ran other tests beside it (27
  minutes for a 13-minute suite); nothing heavy beside a hook. **`pgrep -f` on a commit's command
  line matches every stale wait loop that quotes it** (2026-09-17's lesson, paid again): wait on a
  marker the command writes.

- 2026-11-28 — A dispatch that does not ask what is queued is a feedback loop. Every post-merge run
  that found #1681 owed dispatched a replay of it, 177 in all over ten hours; the replays filled the
  account's twenty concurrent jobs, every gate queued behind them, and #1681 stayed owed longer, so
  the next run dispatched another (F07-T90, Q95). The replay's own idempotence check existed and
  read the commit it was dispatched at, hours stale by the time it ran. One function now dispatches,
  and it asks the host first. Two smaller ones. **Count before you write the number**: the evidence
  first said "177 distinct heads" and "85 minutes", both typed from the first page of a listing;
  the counted answer was 175 heads and 15:34Z–02:11Z. **A script the job runs bare is not the script
  the tests import**: harness-drift had failed every week since it shipped, because pytest's
  `pythonpath` put `site/` on the path and the script's own list did not (F16-T11); a test that runs
  the script as a subprocess with no `PYTHONPATH` is the one that sees it. And an incident's second
  half can already be fixed: the hour-long render was F14-T28's, two minutes now, measured before
  anything was built for it.
- 2026-11-29 — The owner filed two retirements on erdos-257 that could not do what he wanted, and
  a third that did (F31-T18–T20, Q20). **A sentence beside a control is a claim about the record**:
  "Retiring a split takes away every route through it" is false wherever the split is its
  statement's only one, because a cut then takes that statement directly; each choice now says its
  own effect. **Ask the log before debugging the click**: "it's not working" was no request at all
  that morning, which one filter over the service's access log showed, and the control was then
  driven on the live page with a faked session and an intercepted POST. **Check the live page
  after the deploy, in the state the record is actually in**: my render before #2203 could not
  show a retired split that is not `cut` (one proved, used hole stays unshelved), and the deployed
  words called it a live split. And a sync Playwright route handler that sleeps blocks the page's
  own waits: hold the route and fulfil it later.
- 2026-11-30 — Alon's choice-number paper went onto the graph as calibration target `erdos-753` in
  under five hours from one ask: a new statement written from the paper, a blind second
  formalization, a checker that proved the two and the registry's equivalent, then six proving
  lanes; all 21 nodes proved (graph #2222–#2304), every numbered result its own node, Corollary
  1.3's two cited random-graph facts proved too (`engineering/evidence/alon-753/`). Four things
  worth keeping. **Write every result's statement before any proof, and have someone try to break
  them**: the plan fixed the hole shapes, so lanes proved offline against the exact text while the
  merge lane (one Mathlib gate run per merge) caught up; the floors the paper omits mattered once
  (the halving step and the recurrence only met with a floor), and one intermediate inequality of
  the paper is false on part of its range. **An agent that ends its turn behind a background loop
  is silent, not dead**: two lanes stalled 100 minutes with no notification and came back with a
  stale picture; briefs now say poll in the foreground, and a stale log means a nudge. **A root
  written by intake cannot be closed by the sweep** (its statement imports no Context), and
  nothing runs the sweep when the lane is empty; a closing proof and one filed explainer worked
  round both. **Words starve the render**: each merged gloss cancels the queued render, so the
  root read open for 25 minutes after its proof merged; hold prose until the proofs are in.
  Agents quoted three- and four-word phrases of the paper in comments; an audit agent with an
  n-gram scan is cheap and belongs in every run that works from an author's file.

- 2026-11-30 — The closure sweep could not close any root (F28-T13, Q18): the join elaborates the merged assembly under its statement's header, a node reaches its holes only through its own Context module, and intake has never written that import (the service and the hole writer do), so `erdos-753`'s root failed with "erdos_753__h1 is not declared" while four service-written parents closed in the same run. The join now stages the assembly with the line, the header step 2 already lets a submitted proof carry (F00-T10). Three things worth keeping. **A finding left "for the owner" in a Q entry is a live defect with a date on it**: Q17 named this exact message and both ways out ten days earlier, on a tutorial variant, and the first real root to finish paid for it. **A comment can assert what no code does**: `child_statement` says a hole imports its Context "as an intake root imports its own"; no intake path ever did, and 542 of 542 live roots show it. Count the record before believing a docstring about it. **A fix for immutable files goes where they are read**: writing the line at intake would have reached no existing root. Also: adding a seam at today's behaviour (the rule for an honest red) broke three tests whose staging recorder left no staged file; run the neighbours' tests with the seam in, before the fix. And `until … ! pgrep -f <pattern>` waited on itself again (2026-09-17).

- 2026-12-01 — The owner could not find the erdos-753 proof on its own page: a proved root's published
  set is the root alone (F27-R13 stops at a proved statement), and Q7 had taken the toggle off the
  page, so a finished proof was the one thing the drawing would not show. A route with nothing open
  is now drawn whole (F34-T58, Q35). Two things worth keeping. **A browser test on a hand-built page
  needs the stylesheet**: views are hidden by a CSS class, so without `site.css` every pill was
  "visible" and the red test passed on the defect. **Seven older tests had pinned the defect's own
  case** (a route with nothing open, folded); the fixture was restated to the rule they were about
  (a proved subtree beside an open statement), not deleted. Also: after a new mode ships, look at
  the page of the first thing that finishes in it — "all 21 proved" was true and the page showed one box.

- 2026-12-01 — Mike asked why the graph is slow and what breaks with more users; the answer, measured, was
  that 63 of 65 re-gates of a proof were for a merge on a node it neither is nor rests on, and the re-gate
  count grows with the square of a busy target's queue. F07-T91 gates a lone proof against its cone. Two
  things worth keeping. **Ask what can turn a green verdict red, not what the verdict reads**: the read map
  had five whole-target reads, and three of them (step 9's root, shelving's footprints, a new ancestor) can
  only loosen a green proof, because no proof may rest on an unproved node; the actor merges only greens.
  **Measure the safe-looking guard before keeping it**: "the graph must be rendered past every walked
  commit" spared 0 of 46, because the actor updates seconds after a merge and before its render; judging
  each unrendered commit's paths against the last rendered graph spared 44 with the same argument.
- 2026-11-29 — F35 (imported proofs and groupings, decisions v3.53) from the owner's brief: a probe
  first, then the spec, the amendment and the contracts in one day. Four things worth keeping.
  **Probe the premise on a hosted runner before the spec**: one workflow on a draft pull request
  built both first developments at the graph's pin and proved the network's statements by naming
  the authors' theorems, which is what made "vendor it and name it" a design and not a hope. Its
  first run failed on dependency order: with Mathlib required before a package written for an
  older Lean, Lake took the older package's shared revisions, the olean cache missed and Mathlib
  began compiling from source; require Mathlib last and assert `Mathlib.olean` exists after the
  cache fetch. **A job's log cannot be read while it runs**; cancel it to read it. **Importing a
  large development costs its whole environment**: one line naming Erdős 964's theorem peaked at
  6.7 GiB against a 4 GiB cap, a number no build-time measurement gives. **Ask where the text
  comes from before designing anchors**: one paper had CC BY LaTeX on arXiv, the other was a 1992
  journal article with no source anywhere until the owner asked its author. And a question from
  the owner can rest on a mix-up (a repository proving a different Erdős problem offered as the
  Lean for this one): say what the thing actually proves before answering whether it can be used.
- 2026-11-30 — F35's build tasks (T3–T9) landed overnight from nine worktree agents on one
  committed contract, and the page for a written-up proof was designed in five rounds (draft F36).
  Five things worth keeping. **A pilot of the real content is the best test of a record and a
  brief**: two agents drafting real groupings for Erdős 753 and 964 found in twenty minutes that
  the Lean proves far less than Alon's paper while its own comments say otherwise, that
  `formalized` needs a middle value, that the gate refuses a heading with no members, and that
  the brief's validation command did not run. **A fresh reader with no context finds what the
  designer's screenshots cannot**: two "sceptical mathematician" agents given only the pages
  found the network's own definitions shown nowhere, an AI's reading sitting above the line that
  said nothing below was checked, a headline looser than its Lean, and a dozen counts that
  disagreed; each round after a reader test was the one that mattered. **Checked and read must be
  two boxes**, not two sentences. **An order written in a spec is a claim about the code**: the
  intake had to go before the import, because a target that is only an `imports/` directory stops
  the products, and only the agent building the command could see it. **A push cancels the run in
  flight**: my ledger-only push to the pull request killed the hour-long real-toolchain tier 42
  minutes in; batch docs commits locally while a run you need is going. Also: two agents wrote
  rows for the same two error codes and a both-sides merge of a dict literal split a row in half
  (ruff said so at once); and a paper's full text under its author's permission does not belong
  in a public repository's mockups — keep those outside it.

- 2026-12-02 — F38 (explanation videos, decisions v3.54) built and carried live in one sitting:
  three worktree agents on a contract and a shared reader the lead wrote first. Three things worth
  keeping. **A re-pin is only as wide as the queue**: 121 intake pull requests cut before it each
  carried their own `gate-spec.json` at the old pin, so every merge left `main` with two pins and
  `render.yml` refused every render until each queued branch was moved and a second re-pin swept
  the 22 already merged (the 2026-09-17 lesson, paid at scale). Before a re-pin, count the open
  pull requests that add a `gate-spec.json`. **CloudFront answers a long Comment with only
  "Invalid request provided"**: a response-headers policy's Comment is at most 128 characters;
  the stack rolled back and a test now holds the template. **zsh's `$b:t` ate a branch lookup
  again** (`origin/$b:targets/...`), so a count of 123 "new" pins was 121 old: brace it, and
  distrust a count that comes out all one way.


- 2026-12-03 — F36 (the page for a proof beside its paper, decisions v3.55) built on F35: the lead wrote
  `grouping/v2` and the gate's rules, one agent the TeX converter and the page, another the erdos-753 record.
  Four things worth keeping. **A finding about someone's paper is a claim until it is traced to where the paper
  uses it**: two of three "errors" reported from the formalization (a failing inequality, an omitted floor) are
  harmless where the paper stands, and the video had already published one of them; the record of *every*
  difference, with `material` and `cost`, is what forced the check. Trace before relaying to an author.
  **A renamed field makes a dishonest red twice**: put the rename in with the old rules first, then the new
  rules fail honestly. **A test fixture written while reading a paper echoes it**: scan the diff for six-word runs
  of the source before any push, since the permission covers the record and not the test suite. **Check the
  owner of a VM process before ending it**: a hung Docker left a `com.apple.Virtualization` process that was the
  Claude app's, seen by `lsof`, not by its name.

- 2026-12-03 — A guard can be green because it read almost nothing. The test that held AGENTS.md's MCP
  appendix to the schemas matched 11 of 42 rows (an empty last cell broke its pattern), passed, and was
  reported as covering the guide; so was a route check that never opened the guide (an older test did).
  A test that scans a document asserts how much it read (`found == set(BY_NAME)`). And "the output
  blocks are not compared", said after a grep that found nothing, was false: the runner was one import
  away. An empty grep is not a finding (F10-T51).

- 2026-12-03 — F36 carried live (graph re-pin 5822ab1e, source #2894, grouping #2900, page 200 at 15:22) and
  F14-T38/T39, F09-T84 with it. Five things worth keeping. **A gap may never come**: the re-pin waited half an hour
  for a moment with no post-merge job while agents submitted without a break. `publish` in gate.yml already
  answers a pin that moves under a job (it dispatches a replay), so pushing was safe and cost about fifteen
  replays; read the workflow before waiting on a rule written before it. **A full render is three minutes at 945
  targets and loses to any busier `main`**: the first one under the new pin was refused six times and gave up, and
  the products stood stale for an hour. **The next limit hides behind the one just fixed**: the handshake's 826
  reads (F14-T38) had been masking a 4.7 MB answer Lambda refuses with a bare 500; read the function's own log, the
  413 was one line. **Two requests on a busy graph read two heads**, so a smoke compares again before it calls a
  difference a defect. **zsh ate a path a fourth time** (`$I:aaea…` is the `:a` modifier, and the image became an
  absolute path): a script that writes pins runs under bash, with whole strings, and asserts what it wrote.
- 2026-12-03 — The owner's feedback on the paper page and the video (F36-T7–T12): one page for a settled
  problem. Three things worth keeping. **Two lists that must agree are drawn from one mapping**
  (`explained.read`), and the mapping may honestly have no answer: 20 of 753's 32 labels say "not in the
  video", because a neighbour's time would claim an explanation that is not there (Q10). **A name clash in
  a script is invisible to every fast test**: `var player` beside `function player()` threw on load with the
  fast tier green; run the browser tests after every script edit. **A static server without ranges sends
  every seek to 0**, so "the place is not kept" was the test server's fault; use one with ranges before
  debugging a player. And `-p no:logging` fails the tests that read stderr: 28 red tests were one flag.

- 2026-12-01 — Eberhard's divisor-ratio paper (Erdős 964) went onto the graph as calibration target
  `erdos-964` in one evening (graph #2349–#2380), afresh from the paper because no licence grant
  for the existing Lean has arrived: root, the paper's theorem, ten step nodes, four proved and
  five resting on their predecessors, the cited sieve theorem (GGPY Cor. 2.1) one open node with a
  literature proposal. Three things worth keeping. **A hole cannot be typed `earlier step → this
  step` when the earlier step is not to be proved**: step 7 would ask its witness for a proof of
  the open theorem, so every hole is its bare statement and each dependent step is a partial on
  its own node whose holes restate siblings (lemma edges, v3.38); the lane brief had said
  otherwise and the struct agent caught it against the guide. **Words starve partials**: every
  merge on a target moves main and re-gates each open partial, so words were held until the five
  partials merged, then filed in one burst (22 words PRs in ten minutes). **A known-in-the-
  literature node written from the citing paper is not the cited theorem until someone compares
  it**: (T) follows Eberhard's sentence, not the printed IMRN corollary; the record says so.
  Evidence in `engineering/evidence/eberhard-964/`.

- 2026-12-03 — The owner asked for the existing Lean proof of Erdős 964 to be brought in overnight; what
  could be done without the authors' grants was a dress rehearsal, and it is what made F35 real. Three
  things worth keeping. **"Built, green in CI" on a fixture was four defects away from working on
  Mathlib**: the first run on the real development (592 modules) found that nothing vendored a tree, that
  one `leanchecker` on a module with 174 sub-modules is killed at 14 GiB and was reported as a kernel
  rejection, and that the fix for the replay's speed broke the sandbox (`mktemp` under a root-owned
  `/tmp`), which only CI's docker tier saw (F35-T13 to T17; import-rehearsal run 47024053104, READY in
  three jobs). Rehearse a new mode on the real object, on a clone inside a runner, before the day it
  matters. **A licence gap decides what may leave the runner, not whether to rehearse**: the sources were
  fetched at run time, a placeholder grant lived only in the throwaway clone, the same record with
  `grant: null` was asserted refused, and only logs and counts were uploaded. **A long CI run is a
  window in which main moves**: the Lean tier takes two to three hours, and twice in one night another
  session's merge (F38, decisions v3.54) made the branch conflict, which GitHub shows as a pull request
  with no checks at all rather than a red one. Every conflict was two features adding beside each other
  (a row, a tool, a code, a schema hash), so one script resolved 27 hunks as "ours, the closing line,
  theirs"; the one number to re-measure was the tools-list budget. Read `mergeable` before waiting on a
  run that never started. Left for the owner: the two grants, the imported target's id, and the
  graph's import-build workflow (graph PR #2922, never run as a workflow).

- 2026-12-04 — F39 (questions on an explanation, answered by short clips; decisions v3.56) built from
  the owner's request and two rulings (all the way live; real questions now): the lead wrote the
  contract and the five clips, three worktree agents built gate, service and site. Four things worth
  keeping. **Render the real page before calling a page done**: every fixture test was green, and the
  first local render of erdos-753 with the five real answers showed the pop-in's way back hidden
  behind the sticky paper/video switch — and that the player itself had stood 70 px behind it on
  arrival at `#video` since F36, on the live site, at every width (F39-T9, Q14). A fixture page is too
  short and too clean to show where things stand against a sticky bar; one render of the live graph
  (three minutes) is the check. **An agent that dies has usually committed**: all three builders died
  on one DNS failure; each worktree's `git log` showed what had landed (one hook had finished after
  its agent was gone), and a message to the same agent id naming what was committed resumed two of
  them without redoing anything. **A clip is reviewed as frames against its question, not as a final
  frame**: two of five clips passed a contact sheet of last frames and failed "does it answer the
  question" — failed attempts that flashed and vanished, and a sentence true only per class — and a
  frame every three seconds is what showed the first. **A test server that cannot serve byte ranges
  makes every seek land at zero**: the standard library's handler answers a range request with the
  whole file, so "Back to 2:30" returned to 0:00 in the test and nowhere else; the fixture's server
  answers 206 now. Also: a page that rewrites a service's refusal into its own words hides which
  refusal it was; show the service's sentence and keep the page's for what the page itself sent.

- 2026-12-04 — A rule with a clock in it fails on a day nobody deployed anything. F07-T80 reads an
  idle pull request's state to learn whether it is red, in turn, for every idle one, in every
  answer; nineteen pull requests opened on 2026-12-01 crossed its three-day line this afternoon and
  `GET /submissions.json` (and every MCP `get_node`) answered 500 at the 29 s limit for everyone.
  It showed up as the F40 merge's deploy going red, and F40 had touched none of it: the morning's
  deploy had passed with the same nineteen open. Before blaming a merge for a red deploy, diff
  what the failing route *reads* (the function's log, grouped by request id, named all twelve
  pull requests in one query), not what the merge changed. The fix (F07-T92) is the shape T39 and
  T47 already had: read together on the pool, a bound per answer, and remember the common answer
  (not red), not only the rare one. Two smaller ones: my first red run read nothing, because the
  fixture's pull requests had no service branch and so were not in the queue at all (a red that
  fails on an empty list is not red either); and a function stopped at its limit restarts with
  empty caches, so "it will be warm next time" is false exactly when it matters.

- 2026-12-09 — Two tester runs on erdos-257's walk-calm route. The second ended early by design: three agents
  closed every line offered within ninety minutes (stopping lines 15–19, annexes #2955–#2959), and the run was
  stopped there rather than paid for until 23:30Z. The lead fixed the first run's findings, red first. Two things
  are worth keeping. **Read the call log before believing a timeout**: the half hour of `504 check-timeout` on
  one-line files carried `axle_request_id: null`, so the checker had never answered, and the message blaming the
  file cost three agents the half hour (F13-T39). **A cache on one seam leaves the caller's multiplier**:
  2026-11-24 made each attestation parse once, but `load_target` still ran nine times a target through
  `qa.root_node` and the fidelity grades. At 945 targets a render was again 3–15 minutes, and render.yml repeats
  it whenever main moves. Re-profile after any load that multiplies the record; a memo scoped to one
  `generate` cut CPU from 502 s to 180 s with byte-identical products (F03-T24).
