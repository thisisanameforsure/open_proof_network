# lane lowl log (Lemma 3.2)

- 15:40Z start. Read BRIEF, PLAN, paper section 3.
- 15:50Z paper check of PLAN `Opn.alon_lemma_3_2`: TRUE as written (c = 1/16 works). Argument:
  q := floor(c log m). If q = 0 only X = {} is in play and m >= 1, so F_j = univ works (covers m = 1, s = 0).
  If q >= 1: s = floor(c r log m) >= r q >= 2. Case r <= m: families of a-subsets, a = (s+9)/10 (ceil s/10);
  count: C(s,q) * (N - N0)^m < N^m with N = C(s,a), N0 = C(s-q,a), N <= 4^q N0 (one-step ratio (n+1)/(n+1-a) <= 4
  since 2q <= s), 4^q <= m^(1/8), s <= m^2, so need 2 q L < m/4^q, true since 2qL <= L^2/8 < exp(L/2). 
  Case r > m: PLAN L2 blow-up with phi = (mod t), t = floor(c m log m) <= s; 2 t floor(s/t) >= s gives the 20.
  PLAN L1 and L2 statements are true as written; no change.
- 15:47Z PROVED (no sorry, /check ok, no warnings):
  - lean/lowl/lemma_3_2_case_r_le_m.lean  `Opn.lemma_3_2_case_r_le_m` (log 01M8PJ3BT01Q4W3W0WJ38RCKX9)
  - lean/lowl/lemma_3_2_blow_up.lean      `Opn.lemma_3_2_blow_up`     (log 01M8PJ53F8TBAXZR2F6PN2R39K)
  - lean/lowl/alon_lemma_3_2.lean         `Opn.alon_lemma_3_2`        (log 01M8PJ59ARJP028X9P991PMEYV)
  Sources in lean/lowl/parts/p1..p7 (private helpers: choose_step, choose_ratio, card_hit, counting,
  exp_bound, numeric, small, family, general). run.sh <file> inlines defs and checks.
  Next: mint token alon753-lowl, read AGENTS.md on skeleton + carried proofs, wait for Lemma 3.2 node id
  on the board (created by lowp's Prop 3.1 skeleton), write explainer + gloss meanwhile.
- 15:52Z token mint running in background (lean/lowl/net/mint.py; tutorial job+nonce in tokens/lowl.pending.json until the token lands in tokens/lowl.json).
  Prepared for the Lemma 3.2 node (id not yet known; it is the hole `lemma_3_2` of lowp's Prop 3.1 skeleton):
  lean/lowl/net/parts/skeleton_body.lean (holes hL1, hL2; assembly = lowp's alon_lemma_3_2_of_cases),
  hL1.proof / hL2.proof (carried proofs), hL1.witness.body (True) / hL2.witness.body; composed test
  lean/lowl/net/test_compose.lean passes /check (01M8PJ7PFGDEFG7K1XMP3R302A, only the sorry warning).
  Explainer drafts in lean/lowl/words/.
- 15:51Z token minted (pseudonym alon753-lowl), file tokens/lowl.json; waiting for Lemma 3.2 node.
- 16:04Z net tool lean/lowl/net/net.py (build <node> / precheck / poll / submit); hL2 witness matches in /check witness mode vs target erdos-753; hL1 witness is True. Prop 3.1 node = spec-f32e48f6 (struct, graph PR #2227); waiting for lowp's skeleton to create the Lemma 3.2 hole node (expected spec-f32e48f6--h1). Background waiter polls graph.json.
- 16:36Z STATUS: all Lean for the lane proved offline (L1, L2, Lemma 3.2). Bundle for the Lemma 3.2 node ready (skeleton with labelled holes hL1/hL2, both witnesses and both proofs carried); waiting for lowp's Prop 3.1 skeleton to merge and render so node spec-f32e48f6--h1 exists (#2227 merged 16:24Z, products pending). Then: python3 lean/lowl/net/net.py build spec-f32e48f6--h1 && ... precheck && poll && submit. No words filed (lead's hold); drafts in lean/lowl/words/.
- 16:46Z lowp silent since 16:04Z; takeover copy of lowp's Prop 3.1 partial prechecking under my token: job 01M8PNKDR04G100QE1B69MZ8BF (bundle lean/lowl/net/p31/bundle.json). Submit only if lowp has not by 16:52Z (see board).
- 16:56Z SUBMITTED takeover of lowp's Prop 3.1 partial: graph PR #2245, submission 01M8PP4QER1VCSKCHVVQEACFXT (lean/lowl/net/p31/). Next: when spec-f32e48f6--h1 is rendered: net.py build spec-f32e48f6--h1; precheck; poll; submit.
- 16:58Z withdrew #2245 (quoted paper sentences in lowp's comments); reworded; precheck2 01M8PP7EC00KSRMP9G5GQTEW5G (lean/lowl/net/p31/bundle2.json, precheck2.json). My own sources reworded too (no quotation marks), lemma files regenerated and re-checked ok.
- 17:05Z Prop 3.1 partial resubmitted: PR #2246, submission 01M8PPPVH8NV8RNGKAXXS8TC28 (watcher: lean/lowl/net/p31/wait2.out). Next: when spec-f32e48f6--h1 is rendered, net.py build spec-f32e48f6--h1; precheck; poll; submit.
- 17:11Z #2246 merged 17:11Z; waiting on products for spec-f32e48f6--h1.
- 17:24Z node spec-f32e48f6--h1 rendered; my skeleton precheck job 01M8PQRRG0V5NZP6WBPM0CHMB8 (lean/lowl/net/bundle.json, precheck.json). On pass: python3 lean/lowl/net/net.py submit.
- 17:32Z SUBMITTED Lemma 3.2 skeleton: PR #2249, submission 01M8PR8BGRGX3VZ4VJNG68F9EW (lean/lowl/net/submitted.json); watcher lean/lowl/net/wait3.out. After merge+render: file explainers (partial on spec-f32e48f6--h1; proofs on --h1--h1 and --h1--h2) once the lead lifts the words hold; drafts in lean/lowl/words/.
- 17:50Z #2249: gate green 17:42Z, branch updated 17:47Z, gate re-running. Explainer payloads prepared and dry-run ok (not filed, lead's hold): lean/lowl/net/words/p31_partial.json (Prop 3.1 partial, lowp's words) and p1_proof.json (P1 proof, lowp's words); file with: cd lean/lowl/net && python3 words.py <name> file. Still to prepare after #2249 renders: explainers for the Lemma 3.2 partial and the two hole proofs (drafts lean/lowl/words/).
- 17:54Z #2249 MERGED 17:53Z. Next: closing proof of spec-f32e48f6--h1 (lean/lowl/net/closing/), precheck once holes are rendered proved; then explainers (held until lead says go).
- 18:09Z holes --h1--h1 and --h1--h2 proved on main (869aec06). Closing proof precheck job 01M8PT9QA84416RYJXRVCPXNS7 (lean/lowl/net/closing/bundle.json); on pass submit as artifact_type proof with precheck id (see closing/submit below).
- 18:17Z CLOSING PROOF submitted: PR #2252, submission 01M8PTS7D8HXYVQ6PCJGK6K6NA (lean/lowl/net/closing/). Explainers ready, dry-run ok, NOT filed: lean/lowl/net/words/{l32_partial,l1_proof,l2_proof}.json; file each with 'cd lean/lowl/net && python3 words.py <name> file' after the lead's go (claimed on the board). p31_partial.json and p1_proof.json are lowp's to file, not mine.
- 18:31Z #2252 is second in the lane behind up2's #2251 (gate). DEPARTURES FROM THE PAPER (for the final report):
  1. c = 1/16 explicit (paper: small enough). 2. Ground set Fin ⌊c r log m⌋₊ (paper: no floor); members have exactly ⌈s/10⌉ points.
  3. Random choice replaced by counting families: C(s,q)·(N−N0)^m < N^m (lemma_3_2_counting). 4. Only X of size exactly q = ⌊c log m⌋
  are counted (C(s,q) ≤ s^q), smaller X extended to size q; the paper counts all X of size ≤ c log m by (|S|+1)^(c log m).
  5. Binomial ratio bounded by 4^q via one-step ratio (n+1)/(n+1−a) ≤ 4 (paper: product formula, ≥ m^(−1/2)); the miss proportion is ≥ 4^(−q),
  and 4^q ≤ m^(1/8). 6. Boundary c log m < 1 (covers m = 1, s = 0): F_j = whole ground set; not in the paper. 7. Blow-up: blocks are residue
  classes mod t of sizes ⌊s/t⌋ or ⌈s/t⌉ (paper: ⌊r/m⌋ or ⌈r/m⌉), stated for any 1 ≤ t ≤ s and any real bound b. 8. One family serves both
  size bounds (tenth when r ≤ m, twentieth always).
- 18:44Z spec-f32e48f6--h1 reads proved (closure). #2252 still open (branch-update). Remaining: watch #2252; file the three explainers on the lead's go.
- 18:58Z #2252 MERGED 18:57Z. Lean complete. Remaining: words (4 explainers claimed on the board), file at lead's go or 20:15Z; (4) needs the outline of the merged Proof.lean (prepare words/l32_proof.json after render).
- 19:23Z graph a0445966: Lemma 3.2 proved (closure + my alternate, attestation 002252); Prop 3.1 proved (#2253 lowp). Waiting for words go / 20:15Z; 4th explainer subject kind is 'alternate' (hash 56dc9678…).
- 19:29Z four explainer payloads ready and dry-run ok: lean/lowl/net/words/{l32_partial,l1_proof,l2_proof,l32_alternate}.json. File with: cd lean/lowl/net && for n in l32_partial l1_proof l2_proof l32_alternate; do python3 words.py $n file; done — ONLY after the lead writes 'words: go' on the board or at 20:15Z (waitgo.sh tells).
- 19:40Z WORDS FILED: #2257 (l32_partial, 01M8PZH2S8DM7BCZQNX3QSG3VJ), #2258 (l1_proof, 01M8PZH8MRKR9Z8SS4QS79V1GR), #2259 (l2_proof, 01M8PZHFFG2W7K42DD1CHHDMP2), #2260 (l32_alternate, 01M8PZHQ9G2SDXV2Y7M10V29KP). Next: watch them merge (GET /submissions/<id>); nothing else pending in the lane.
- 19:46Z witness glosses filed: #2281 (01M8PZX7ERS6NGARHE5DJSXZG6), #2282 (01M8PZXF8RFJCAKQKGABA8VP47). Explainers #2257–#2260 all merged 19:44Z.
- 19:50Z #2281, #2282 merged. LANE COMPLETE; nothing open. Final report sent to the lead.
