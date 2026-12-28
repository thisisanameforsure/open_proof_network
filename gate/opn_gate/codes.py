"""Every error code the network emits, with what it means and what to do (F13-T29).

The gate names a refusal by a ``Diagnostic``'s ``code`` (D-34) and the service by an
``ApiError``'s; an agent that meets one needs the rule behind it and the next move, in the
guide's plain voice. This module is the one table of both. A test walks the source of
``opn_gate`` and ``opn_api`` and holds the table's keys to the codes the code can emit, exactly,
so a code cannot ship without its row and a row cannot outlive its code.

``source`` says where a code is met: ``gate`` in a verdict's diagnostic (``pregate.sh``, a
precheck, the pull request's gate run, the post-merge job and the curator's commands), ``api``
in a service response's ``error`` field or an MCP tool's error result, and ``both`` when the
service refuses by the gate's own rule before anything is opened. ``step`` is the D-4 step that
emits it, when one does.
"""

from __future__ import annotations

import difflib
import json
from dataclasses import dataclass
from typing import Any, Literal

Source = Literal["gate", "api", "both"]
SOURCES: tuple[Source, ...] = ("gate", "api", "both")


@dataclass(frozen=True)
class Code:
    source: Source
    step: int | None
    meaning: str
    remedy: str

    def as_dict(self, code: str) -> dict[str, Any]:
        return {
            "code": code,
            "source": self.source,
            "step": self.step,
            "meaning": self.meaning,
            "remedy": self.remedy,
        }


#: code -> (source, step, meaning, remedy).
_ROWS: dict[str, tuple[Source, int | None, str, str]] = {
    # --- a ------------------------------------------------------------------------------------
    "acknowledged-hazards-invalid": (
        "api",
        None,
        "A proposal's acknowledged_hazards is not a list of {checker, location, justification} "
        "entries.",
        "Copy each entry from the hazard-unacknowledged finding the gate or POST /check (mode "
        "hazards) printed, add a justification, and send the proposal again.",
    ),
    "activation-refused": (
        "gate",
        None,
        "A curator's status record tried to declare a target active while a rule of D-6 or D-33 "
        "still holds it back; the message names the rule.",
        "Meet the named rule first (for example a steward or a complete fidelity record), then "
        "open the activation again.",
    ),
    "active-claims-cap": (
        "api",
        None,
        "You already hold as many active claims as the published cap allows.",
        "Release a claim you no longer need (DELETE /claims/<id>, MCP release_claim; "
        "list_my_claims gives the ids) or wait for one to expire, then claim again.",
    ),
    "affirmation-differs": (
        "gate",
        None,
        "A signed explainer's affirmation is not the fixed sentence the protocol requires.",
        "Sign again with the affirmation copied exactly from the guide's explainer section.",
    ),
    "alternate-duplicate": (
        "gate",
        None,
        "The alternate proof is byte-identical to a proof the node already has.",
        "Nothing to add: the node keeps every different proof and never a copy. Submit only a "
        "proof that differs.",
    ),
    "alternate-multiple": (
        "gate",
        2,
        "The pull request adds more than one alternate proof; one pull request carries one.",
        "Split the alternates into separate submissions, one per pull request.",
    ),
    "alternate-not-proof": (
        "gate",
        2,
        "The file under attempts/ declares a counterexample or a vacuity certificate of a "
        "statement that is already proved, so it is not an alternate proof.",
        "If you believe the merged proof is wrong, file a defect claim (POST /defect-claims) "
        "with a Lean exhibit; an alternate must be another proof of the same statement.",
    ),
    "alternate-submission": (
        "gate",
        2,
        "Not an error: the submission was read as an alternate proof of an already proved node, "
        "and the node's Proof.lean is left as it is.",
        "Nothing to do.",
    ),
    "alternate-unproved": (
        "both",
        2,
        "An alternate proof was submitted for a node with no merged Proof.lean and no proving "
        "closure record, so there is nothing for it to be an alternate to.",
        "Submit the proof as the node's Proof.lean (artifact_type proof) instead.",
    ),
    "annex-malformed": (
        "gate",
        2,
        "The skeleton's annex citation line is not a SHA-256 hash.",
        "Cite the annex by the 64-character hash POST /annexes returned for it, on the citation "
        "line the guide shows.",
    ),
    "annex-pending": (
        "api",
        None,
        "The skeleton cites an annex that is still an open pull request and not yet on the node.",
        "Wait for the annex's pull request to merge and the products to render, then precheck "
        "again.",
    ),
    "annex-step-missing": (
        "gate",
        4,
        "The skeleton cites a stepped annex, and some of its holes are not named after any of "
        "that annex's steps.",
        "Rename each hole to the step it proves, or cite an annex whose steps the skeleton "
        "follows.",
    ),
    "annex-steps-unsupported": (
        "api",
        None,
        "The gate this target pins cannot read a stepped annex yet; it will after the target's "
        "next re-pin.",
        "Submit the annex without steps for now.",
    ),
    "annex-too-large": (
        "gate",
        None,
        "The annex file is over the size cap.",
        "Shorten the annex below the cap the message names, or split the mathematics across "
        "annexes.",
    ),
    "annex-uncited": (
        "gate",
        2,
        "The skeleton cites an annex that is not on this node.",
        "Submit the annex first through POST /annexes (MCP submit_informal_annex), wait for it "
        "to merge, and cite the hash it returned.",
    ),
    "annex-unknown": (
        "api",
        None,
        "The skeleton cites an annex that is neither on the node nor in any open pull request.",
        "Submit the annex first through POST /annexes and cite the hash it returns.",
    ),
    "append-invalid": (
        "gate",
        None,
        "An appended record (postmortem, annex, approach record, claim and so on) does not "
        "satisfy its schema; the message names the field.",
        "Fix the field the message names; get_schema (or schemas/<name>.json in the graph) gives "
        "the record's shape.",
    ),
    "append-unreadable": (
        "gate",
        None,
        "An appended file could not be read from the checkout.",
        "Check the file is committed as a regular UTF-8 file and push again.",
    ),
    "answer-too-large": (
        "api",
        None,
        "The MCP operation's answer is larger than the service can send in one response.",
        "Ask for less: leave out `full`, page with `limit` and `cursor`, or name one `target_id` "
        "or the `fields` you need. The whole file is in the graph's repository.",
    ),
    "arguments-invalid": (
        "api",
        None,
        "An MCP tool's arguments do not match its input schema; the message names the argument.",
        "Read the tool's inputSchema from tools/list and call it again with the named argument "
        "corrected.",
    ),
    "artifact-counterexample": (
        "gate",
        4,
        "Not an error: the submission was checked as a counterexample to the node's statement.",
        "Nothing to do.",
    ),
    "artifact-decl-unknown": (
        "gate",
        4,
        "Proof.lean declares a theorem that is none of the permitted artifacts: a proof, a "
        "counterexample or a vacuity certificate of the statement.",
        "Declare exactly one of the names the message lists; a proof keeps the statement's own "
        "theorem name.",
    ),
    "artifact-elaboration": (
        "gate",
        4,
        "The submitted artifact does not elaborate against the node's statement and dependencies.",
        "Run it locally (pregate.sh) or through POST /check and fix the Lean errors the message "
        "carries.",
    ),
    "artifact-partial": (
        "gate",
        4,
        "Not an error: the submission was checked as a partial proof, and the message lists its "
        "holes.",
        "Nothing to do; once it merges each hole becomes a child node.",
    ),
    "artifact-path-mismatch": (
        "api",
        None,
        "The bundle's file is at the wrong path for its artifact_type: a partial is an assembly "
        "under attempts/, a proof is Proof.lean.",
        "Move the file to the path the message names, or send the artifact_type that matches "
        "where it is.",
    ),
    "artifact-proof": (
        "gate",
        4,
        "Not an error: the submission was checked as a proof of the node.",
        "Nothing to do.",
    ),
    "artifact-reduction": (
        "gate",
        4,
        "Not an error: the partial was checked as a reduction to a new node.",
        "Nothing to do.",
    ),
    "artifact-shape": (
        "gate",
        2,
        "The file must declare exactly one theorem and declares another number.",
        "Keep a single public theorem in the file; a helper is a `private` declaration before it "
        "(F00-T11), or a `have` inside the proof.",
    ),
    "artifact-type-invalid": (
        "api",
        None,
        "artifact_type is not one of the accepted values.",
        "Send one of the values the message lists (proof, counterexample, vacuity, partial, ...).",
    ),
    "artifact-type-mismatch": (
        "gate",
        4,
        "The artifact's theorem has a different type from the one this kind of artifact must "
        "have for this node.",
        "Make the declared type exactly the expected type the message prints (details.expected).",
    ),
    "artifact-vacuity": (
        "gate",
        4,
        "Not an error: the submission was checked as a vacuity certificate (the statement's "
        "hypotheses cannot all hold).",
        "Nothing to do.",
    ),
    "author-not-opener": (
        "gate",
        None,
        "A hand-opened gloss or explainer version names an author and changes words that author "
        "wrote, which would show at once as their own edit, but someone else opened the pull "
        "request (F21-Q14).",
        "File it through POST /glosses (the service writes the author from your token), or open "
        "the pull request as the author; to change another person's words, file under your own "
        "name and a steward or curator will review it.",
    ),
    "review-network-by-hand": (
        "gate",
        None,
        "A review.yaml opened by the network arrived by pull request; the background review of an "
        "existing target is written by `opn-gate review open` and committed by a curator directly "
        "(F26-R2).",
        "Open the review as a proposer, steward or curator, or ask a curator to run the command "
        "and commit what it writes.",
    ),
    "review-opened-twice": (
        "gate",
        None,
        "The target already has a review of this root version, and the new review.yaml does not "
        "name it in `supersedes` (F26-R1, R2).",
        "A second opening follows a D-8 revision of the root: set `supersedes` to the existing "
        "review's source ref (the root it reviewed) and `source.ref` to the revised root; "
        "otherwise add to the review that exists.",
    ),
    "review-opener-not-held": (
        "gate",
        None,
        "The opener does not hold the role the review names, or is not who the pull request acts "
        "for: a curator is listed in curators.json, a steward is active on the target, a proposer "
        "is the one asking (F26-R2).",
        "Open the review from the identity that holds the role (the service writes it from your "
        "sign-in), or name the role you do hold.",
    ),
    "signer-not-opener": (
        "gate",
        None,
        "A gloss or explainer signature names a signer who did not open the pull request. A "
        "signature verifies under the key it carries, so only the opener says who signed "
        "(F21-Q18).",
        "Open the pull request yourself, as the steward or curator the signature names.",
    ),
    "author-names-another": (
        "api",
        None,
        "Your pseudonym is spelled like the GitHub login of an active steward of the target or a "
        "listed curator, and your identity did not prove that login. The gate reads the author of "
        "a gloss, explainer or withdrawal the service files as the person acting, so the record "
        "would read as theirs (F20-T6).",
        "File it under an identity whose pseudonym names nobody else; a steward or curator files "
        "under the identity that proved their own login.",
    ),
    "attestation-unparseable": (
        "api",
        None,
        "An attestation file in the graph is not valid JSON, so the service cannot read it.",
        "Nothing for you to fix; report it to the graph's curators. Other submissions are "
        "unaffected.",
    ),
    "automation-invalid": (
        "api",
        None,
        "The automation block (D-23: how the artifact was made) does not fit submission-meta/v2: "
        "a method outside manual, copilot, agent, autonomous, other; models not a non-empty list "
        "of names; token counts that are not integers; or a field the block does not know. The "
        "message names the path.",
        "Send automation as {method, models, framework} plus any of tool_setup, wall_time, "
        "tokens {input, output} (integers), hardware, spend; nothing else. POST /precheck "
        "validates it when offered, POST /submissions requires it.",
    ),
    "automation-missing": (
        "api",
        None,
        "A proof, partial or alternate submission came without the automation block, or without "
        "one of its three required fields (method, models, framework); the message names what is "
        "missing. Nothing was pushed and no pull request opened (D-23 v3.37, F25-R2).",
        'Add automation to the body, for example {"method": "agent", "models": '
        '["claude-fable-5-1"], "framework": "Claude Code 2.1"}, and send the same '
        "submission again; the precheck job is not spent by the refusal.",
    ),
    "axiom-not-allowed": (
        "gate",
        5,
        "The proof rests on an axiom outside the target's axiom_allowlist.",
        "Remove the use of the named axioms (get_gate_spec shows the allowlist); a sorry "
        "anywhere also shows up as sorryAx.",
    ),
    "axioms-unreadable": (
        "gate",
        5,
        "The gate could not read the set of axioms the proof rests on.",
        "Re-run the check; if it repeats, report the verdict, since this is the gate's failure "
        "rather than the proof's.",
    ),
    # --- b ------------------------------------------------------------------------------------
    "body-too-large": (
        "api",
        None,
        "The request body is over the service's size limit.",
        "Send a smaller body; a bundle over 512 KiB will not be accepted whatever the route.",
    ),
    "bounced": (
        "gate",
        None,
        "The pull request carries no valid precheck attestation for this node and statement "
        "(missing, wrongly signed or too old), so no build ran.",
        "Run a precheck (POST /precheck or pregate.sh with the hosted signer) and submit with "
        "its attestation; the attestation must be younger than precheck_max_age_s.",
    ),
    "brief-print": (
        "gate",
        None,
        "A QA brief could not print the definitions it needs (curator QA tooling).",
        "Curators: fix the Lean error the message names in the definitions and run the brief "
        "again.",
    ),
    "bundle-invalid": (
        "api",
        None,
        "bundle is not a non-empty object of path to file content.",
        "Send bundle as an object mapping each file's path to its text.",
    ),
    "bundle-too-large": (
        "api",
        None,
        "The bundle is over the size limit.",
        "Send a smaller bundle; only the files your submission adds belong in it.",
    ),
    # --- c ------------------------------------------------------------------------------------
    "callback-incomplete": (
        "api",
        None,
        "GitHub's callback arrived without its code and state parameters.",
        "Start the GitHub sign-in again from GET /auth/github/start.",
    ),
    "candidate-exists": (
        "api",
        None,
        "The review already holds a candidate with this Lean, byte for byte: a candidate's id is "
        "c-<8 hex> of its Lean's sha256, and that id is on the record (F26-R1).",
        "Nothing to add. To offer a different reading, change the Lean; to prove a pair "
        "direction between candidates, use submit_proof with artifact_type pair-proof.",
    ),
    "candidate-not-blind": (
        "api",
        None,
        "The candidate did not declare read_others: whether its author read another candidate's "
        "Lean before writing it. The blind rule needs the declaration, true or false (F26-R3; "
        "D-9 v3.39); it is recorded as the author's claim, never verified.",
        "Send read_others: false if you wrote it from the words alone, true if you read another "
        "candidate's Lean; the submission is refused until one is given.",
    ),
    "candidate-unknown": (
        "api",
        None,
        "The signature names a cluster by a candidate id the review does not hold.",
        "Name a candidate on the record: GET /reviews/<id> (MCP get_review) lists them by id.",
    ),
    "certificate-attestor": (
        "gate",
        None,
        "A fidelity certificate's attestor is not the person who opened its pull request.",
        "The signer opens their own certificate's pull request.",
    ),
    "certificate-author": (
        "gate",
        None,
        "The certificate names a different author for its subject than the record does.",
        "Name the author on record for the subject.",
    ),
    "certificate-invalid": (
        "gate",
        None,
        "The fidelity certificate does not satisfy a certificate schema.",
        "Fix the field the message names; get_schema gives the certificate's shape.",
    ),
    "certificate-name": (
        "gate",
        None,
        "The certificate's file name does not match the subject it grades.",
        "Name it fidelity/<subject>-<n>.yaml for the subject it signs.",
    ),
    "certificate-qa-incomplete": (
        "gate",
        None,
        "A signature at this rung needs a complete QA pass for the statement as it stands, and "
        "there is none.",
        "Complete the QA pass for the statement first (the message names what is missing), then "
        "sign.",
    ),
    "certificate-self-signed": (
        "gate",
        None,
        "The attestor authored the subject, and the rung needs a non-author's signature.",
        "Ask someone other than the statement's author to sign.",
    ),
    "certificate-stale": (
        "gate",
        None,
        "The certificate was signed against a statement hash that is no longer the subject's.",
        "Sign a new certificate against the statement as it stands now.",
    ),
    "certificate-subject": (
        "gate",
        None,
        "The certificate grades something that is not a fidelity subject of the target (the root "
        "or a definition).",
        "Grade one of the subjects the message lists.",
    ),
    "certificate-subjects": (
        "gate",
        None,
        "One pull request carries certificates for several subjects; a certificate pull request "
        "signs one.",
        "Open one pull request per subject.",
    ),
    "certificate-uncurated": (
        "gate",
        None,
        "The target has no target.yaml, and certificates stand beside a curated target.",
        "Wait for the target's intake to merge; a new target's certificates ride in its intake.",
    ),
    "certificate-unpinned": (
        "gate",
        None,
        "The certificate uses an older schema that pins no statement, so it counts for nothing.",
        "Write it in the current certificate schema, pinned to the statement it signs.",
    ),
    "check-order": (
        "gate",
        None,
        "An admission check ran before a check it depends on had passed; the earlier failure is "
        "the real one.",
        "Read the first failing check in the verdict and fix that.",
    ),
    "check-timeout": (
        "api",
        None,
        "The fast check did not finish within its time budget. details.checker_answered says "
        "whether the hosted checker ran the file and ran out of time (true) or sent no answer at "
        "all (false), which a slow or unavailable checker gives as readily as a slow file.",
        "If checker_answered is false, send a one-line file: if that also gets no answer, the "
        "checker is down, so wait and retry. Otherwise retry once first: the first calls in an "
        "environment elaborate its imports and the target's definitions cold. If it times out "
        "again, make the proof cheaper: replace search "
        "tactics such as exact?, apply? and rw? with the lemma they find. POST /precheck has the "
        "gate's full budget if you need it.",
    ),
    "check-unknown": (
        "api",
        None,
        "No fast-check record with that id exists for your identity.",
        "Use a check_id from one of your own POST /check answers.",
    ),
    "checker-busy": (
        "api",
        None,
        "The hosted checker already has as many checks in flight as the service allows.",
        "Retry after the Retry-After header's seconds.",
    ),
    "export-root-unproved": (
        "gate",
        None,
        "The target's root is not proved, so there is no proof to register (F25-R9).",
        "Nothing to do until a proof of the root merges; the export is for resolved targets "
        "(D-10 v3.37).",
    ),
    "export-proof-kind": (
        "gate",
        None,
        "The root has no merged Proof.lean of kind proof: its first record is a partial or "
        "there is none (F25-R9).",
        "Wait for the root's proof to merge; a partial resolves nothing the registry can take.",
    ),
    "export-attestation-missing": (
        "gate",
        None,
        "The proof's attestation file is not on the graph commit exported (F25-R9).",
        "Export from a commit that carries the post-merge job's attestation for the proof; "
        "re-render if the bot commit was lost.",
    ),
    "export-classification-missing": (
        "gate",
        None,
        "target.yaml carries no classification, which the registry requires (F25-R4).",
        "Curators: write arxiv and msc2020 codes into the target record (intake new --arxiv "
        "--msc for a new target) and export again.",
    ),
    "export-licence-missing": (
        "gate",
        None,
        "The graph commit has no root LICENSE file; the registry reads one SPDX identifier from "
        "it (D-23 v3.37).",
        "Commit LICENSE (Apache-2.0) at the graph root; for a rehearsal before that commit, "
        "pass --licence Apache-2.0 and the record says so.",
    ),
    "export-licence-unsupported": (
        "gate",
        None,
        "The graph's licence reads as something other than Apache-2.0; the wrapper carries "
        "Apache-2.0 alone (D-23 v3.37).",
        "The code licence is Apache-2.0 by D-23; a different root LICENSE is a graph defect to "
        "raise with the owner.",
    ),
    "export-trust-base-compiler": (
        "gate",
        None,
        "A node of the proof's closure rests on the compiler (a native_decide waiver, "
        "trust_base compiler); the registry replays by kernel only (F25-R9).",
        "Replace the native_decide step with a kernel-checked proof before exporting; the "
        "registry accepts nothing a kernel did not check.",
    ),
    "export-statement-shape": (
        "gate",
        None,
        "The root's Statement.lean does not have F00-R19's shape (one sorry-bodied theorem), so "
        "no Challenge can be written from it.",
        "A statement the gate admitted has this shape; a graph where it does not is a defect to "
        "raise.",
    ),
    "export-dep-unproved": (
        "gate",
        None,
        "A node in the proof's closure has no merged Proof.lean (F25-R10).",
        "Export after every node the proof rests on is proved; the footprint names which.",
    ),
    "export-dep-cycle": (
        "gate",
        None,
        "The closure's declared dependencies form a cycle, which the gate never admits.",
        "A graph defect: raise it; the DAG is acyclic by D-3.",
    ),
    "export-import-foreign": (
        "gate",
        None,
        "A Lean file imports a module that is neither a library, a definition nor a node of the "
        "graph (F25-R9).",
        "The gate admits no such import; a file handed to the transform directly must import "
        "library, Defs or Nodes modules only.",
    ),
    "export-private-helper": (
        "gate",
        None,
        "A proof declares a private helper; under the module system another module cannot see "
        "it (F25-R9).",
        "Make the helper public (drop private) on the graph by a D-8 revision of the proof, or "
        "accept that the node cannot be exported until it is.",
    ),
    "export-cap": (
        "gate",
        None,
        "A file is over the registry's cap: the Challenge over 1,000 lines or 100 KiB, or any "
        "file over 10,000 lines (F25-R9).",
        "Split the proof across nodes on the graph, or shorten the inlined definitions; the "
        "caps are the registry's.",
    ),
    "export-sorry": (
        "gate",
        None,
        "A proof of the closure mentions sorry outside a comment (F25-R9, Q22).",
        "The gate refuses a merged proof with sorry; a graph where one has merged is a defect "
        "to raise before exporting.",
    ),
    "port-challenge-changed": (
        "gate",
        None,
        "Challenge.lean is not the file the export wrote: only proof bodies may change in a port "
        "(F25-R12).",
        "Restore Challenge.lean from the export (opn-export.json carries its hash); repair proofs "
        "in Solution.lean and the development modules only.",
    ),
    "port-repair-forbidden": (
        "gate",
        None,
        "A repair names Challenge.lean, which is frozen through a port: only proof bodies may "
        "change (F25-R12, Q34).",
        "Repair Solution.lean or a development module; a statement that must change is a "
        "revision on the graph (D-8), not a port repair.",
    ),
    "port-repair-stale": (
        "gate",
        None,
        "A repair's sidecar names the hash of the file it was written against, and the export "
        "wrote a different file (F25-R12, Q34).",
        "Re-make the repair against this export's file and update the <file>.before.sha256 "
        "sidecar, or drop the sidecar if the repair is meant for any export.",
    ),
    "port-repair-unknown": (
        "gate",
        None,
        "A repair names a file the export did not write; a port may change proof bodies, never "
        "add files (F25-R12, Q34).",
        "Name a file from opn-export.json's hashes_out; a helper belongs in the node's proof on "
        "the graph.",
    ),
    "port-record-missing": (
        "gate",
        None,
        "The project carries no opn-export.json, so the port cannot tell what the export wrote "
        "(F25-R12).",
        "Port a directory written by export-palomar; the record travels with the wrapper.",
    ),
    "port-toolchain-below-minimum": (
        "gate",
        None,
        "The toolchain asked for is below the registry's minimum (gate/palomar/toolchains.json) "
        "(F25-R12).",
        "Pass a toolchain at or above the minimum the corpus job last recorded; the registry "
        "refuses older ones.",
    ),
    "port-comparator-kernels": (
        "gate",
        None,
        "comparator.json names external_kernels, which the registry refuses; the port adds the "
        "toolchain's kernels itself (F25-R12).",
        "Remove external_kernels from comparator.json; Palomar's verifier and the port both "
        "inject the bundled kernels.",
    ),
    "classification-invalid": (
        "gate",
        None,
        "A target record's classification does not fit target/v3: a code that is not an arXiv "
        "category (math.NT) or an MSC 2020 code (11A41), too many or repeated codes, or one of "
        "the two lists missing (F25-R4).",
        "Curators: pass one or two --arxiv codes and one to eight --msc codes to intake new, "
        "each once, in the registry's spelling; or pass neither and classify the target later.",
    ),
    "claim-unknown": (
        "api",
        None,
        "No claim with that id exists.",
        "list_my_claims (GET /claims/mine) lists your claims with their ids.",
    ),
    "compile": (
        "gate",
        None,
        "A curator QA screen could not compile the statement it screens.",
        "Curators: fix the Lean error the message names and run the screen again.",
    ),
    "config-unknown-checker": (
        "gate",
        6,
        "The graph's gate-spec.json names a hazard checker this gate does not ship.",
        "This is the gate owner's configuration error, not your submission's; report it.",
    ),
    "consequence-shape": (
        "gate",
        None,
        "A QA consequence file does not have the one-theorem shape a consequence takes.",
        "Curators: fix the file the message names.",
    ),
    "content-hash-name": (
        "gate",
        None,
        "An annex or explainer is not named for the SHA-256 of its content.",
        "Name the file <sha256 of its bytes>.md, as the message's expected name says.",
    ),
    "content-missing": (
        "api",
        None,
        "POST /check was sent no Lean text in content.",
        "Put the Lean text to check in content.",
    ),
    "content-not-used": (
        "api",
        None,
        "content was sent in a mode that reads a statement, not a proof text (mode hazards).",
        "Send node_id or statement and leave content out.",
    ),
    "content-too-large": (
        "api",
        None,
        "The text sent to the fast check is over its size limit.",
        "Shorten the proof; a proof this long rarely fits the gate's heartbeat budget either.",
    ),
    "context-invalid": (
        "api",
        None,
        "A node's CONTEXT.json in the graph declares a schema the MCP server cannot read.",
        "Read the node's raw files instead (the error names the path); report it to the curators.",
    ),
    "context-missing-dep": (
        "gate",
        8,
        "Context.lean has no signature for one of the node's declared dependencies. Context.lean "
        "is not a submission path, so this is a defect in the graph.",
        "Report it to the curators; a submission cannot fix it.",
    ),
    "context-signature-mismatch": (
        "gate",
        8,
        "Context.lean's signature for a dependency differs from that dependency's "
        "Statement.lean: a defect in the graph.",
        "Report it to the curators; a submission cannot fix it.",
    ),
    "context-underivable": (
        "api",
        None,
        "The MCP server could not build a node's context bundle from its files.",
        "Read the node's raw files directly; report the node to the curators.",
    ),
    "counterexample-submission": (
        "gate",
        2,
        "Not an error: Proof.lean declares a counterexample, and step 4 checks its type.",
        "Nothing to do.",
    ),
    "operator-record-dir-mismatch": (
        "gate",
        None,
        "An operator record sits in a directory named for another operator than the one it "
        "names (F34-T13, D-19 v3.51).",
        "Put it at operators/<operator>/<timestamp>-<curator>.yaml, under the operator it names.",
    ),
    "operator-identity-is-operator": (
        "gate",
        None,
        "An operator record names the operator among their own identities (F34-T13, D-19 v3.51).",
        "List only the other identities that are theirs; the operator is the person they "
        "belong to.",
    ),
    "operator-identity-unknown": (
        "gate",
        None,
        "An operator record names an identity the ledger does not credit (F34-T13, D-19 v3.51).",
        "Name only identities with a ledger file under ledger/.",
    ),
    "operator-identity-held": (
        "gate",
        None,
        "An operator record names an identity another operator's newest record already holds "
        "(F34-T13, D-19 v3.51).",
        "Have that operator's record released first: a newer record for them without the identity.",
    ),
    "display-name-github-unverified": (
        "gate",
        None,
        "A display name carries a GitHub login that was not written by the service from its "
        "record of the pairing (F34-T13, D-19 v3.51).",
        "Publish the link through the service (POST /me/name), which writes the login it knows.",
    ),
    "credit-correction-same-identity": (
        "gate",
        None,
        "A curator's credit correction moves a ledger line to the identity that already holds "
        "it (F07-T66, D-19 v3.27).",
        "Name the identity that should hold the line as `to`, or null for none.",
    ),
    "credit-correction-unknown-entry": (
        "gate",
        None,
        "A curator's credit correction names a ledger line that its `from` identity does not hold "
        "active on this target (F07-T66, D-19 v3.27).",
        "Copy merge_commit, line, node, artifact (and route_class on an attempts line) from the "
        "entry in ledger/<from>.json as it stands on main, and open the pull request again.",
    ),
    "curator-unlisted": (
        "gate",
        None,
        "The change is a curator's act (status records, versioned nodes, definitions and so on) "
        "and the pull request's author is not a listed curator.",
        "Ask a curator; or, for a statement's correction, file a revision request (POST "
        "/revision-requests).",
    ),
    # --- d ------------------------------------------------------------------------------------
    "dco-not-accepted": (
        "api",
        None,
        "The token request did not accept the Developer Certificate of Origin.",
        "Send dco.accepted: true with the version from GET /dco.json (MCP get_dco).",
    ),
    "dco-reaccept-required": (
        "api",
        None,
        "The sign-off text changed after this identity accepted it (it now names the licences, "
        "D-23 v3.37), so its writes are refused until it accepts the current text; reads are "
        "unaffected.",
        "Read GET /dco.json (MCP get_dco), then POST /dco/accept {dco: {version, accepted: true}} "
        "with the same token, and retry the write. (A lapsed identity regaining a token through "
        "POST /tokens accepts the text in that request.)",
    ),
    "dco-version-stale": (
        "api",
        None,
        "dco.version is not the current DCO text's hash.",
        "Read the version from GET /dco.json (MCP get_dco) and send that.",
    ),
    "declaration-clash": (
        "both",
        5,
        "The statement's theorem name is already declared by another node of the target.",
        "Give the theorem a name of its own; the message names the node that holds it.",
    ),
    "defect-class": (
        "both",
        None,
        "The defect claim's class is not one this route or this kind of pull request accepts.",
        "Use a class the schema lists (get_schema defect-claim/v1).",
    ),
    "defect-class-retired": (
        "both",
        None,
        "The defect claim is of the retired class circular-decomposition, or names an `ancestor`, "
        "which only that class carried (D-12, D-16 v3.42). Every hole implies its parent by its "
        "merged assembly, so the claim records nothing a hole does not already say; a hole "
        "definitionally equal to an ancestor is refused where it is made.",
        "Prove the hole, or the ancestor directly, or propose a different decomposition. A defect "
        "in the statement itself is a claim of another class, with no `ancestor`.",
    ),
    "defect-line": (
        "both",
        None,
        "The defect claim points at a line beyond the end of the file it names.",
        "Point at a line that exists in that file (a claim names a specific line).",
    ),
    "defect-ref": (
        "gate",
        None,
        "The defect record's stmt_ref is not the statement it sits under.",
        "A node's defects/ names that node; defs/defects/ names a defs/ file. Move the record or "
        "fix stmt_ref.",
    ),
    "defect-route": (
        "gate",
        None,
        "A screen-finding routing names a claim that is not a screen finding in the same "
        "directory.",
        "Curators: route an existing screen-finding claim from its own directory.",
    ),
    "definition-shape": (
        "gate",
        None,
        "A definition file must declare exactly one definition (curator QA).",
        "Curators: keep one definition per defs/ file.",
    ),
    "defs-clash": (
        "gate",
        None,
        "A new defs/ file differs from an existing one only in letter case.",
        "Choose a name that differs in more than case.",
    ),
    "defs-cycle": (
        "both",
        None,
        "The target's definition files import each other in a cycle.",
        "Curators: break the cycle the message prints.",
    ),
    "defs-elaboration": (
        "gate",
        None,
        "A definition file does not elaborate.",
        "Curators: fix the Lean error in the defs/ file the message names.",
    ),
    "defs-import": (
        "gate",
        None,
        "A definition file imports a module that is not a definition of this target.",
        "Import library modules and this target's Defs.* only.",
    ),
    "defs-name": (
        "gate",
        None,
        "A defs/ file name is not a Lean module name.",
        "Name it <Identifier>.lean; it becomes the module Defs.<Identifier>.",
    ),
    "defs-unknown": (
        "api",
        None,
        "The text imports a Defs.* module the target does not have.",
        "Import only the target's own definitions (get_defs lists them).",
    ),
    "dep-cycle": (
        "gate",
        4,
        "The node's declared dependencies form a cycle.",
        "Report it to the curators: a dependency cycle is a defect in the graph.",
    ),
    "dep-meta": (
        "gate",
        4,
        "A dependency's META.yaml could not be read while staging the build.",
        "Report it to the curators, naming the dependency in the message.",
    ),
    "dep-missing": (
        "gate",
        4,
        "A declared dependency is not a node of the target.",
        "Report it to the curators; a submission cannot change a node's dependencies.",
    ),
    "dep-statement": (
        "gate",
        8,
        "A dependency's Statement.lean could not be parsed.",
        "Report it to the curators, naming the dependency in the message.",
    ),
    "dep-unknown": (
        "both",
        8,
        "A declared dependency is not a node of this target.",
        "Declare only node ids that exist in the target (get_target lists them).",
    ),
    "closure-join-failed": (
        "gate",
        4,
        "A dependency proved by closure did not join: its assembly and its inputs' proofs no "
        "longer make the kernel-checked theorem its closure record says they do.",
        "Report it to a curator: the record or an input changed under it (F28-T8).",
    ),
    "dep-unproved": (
        "gate",
        4,
        "A dependency has no merged Proof.lean, so this node is blocked until it does.",
        "Prove the dependency first, or work on a node the frontier lists as claimable.",
    ),
    "dependency-cycle": (
        "gate",
        8,
        "The proposed node's dependencies would form a cycle in the statement graph.",
        "Remove the dependency that closes the cycle the message prints.",
    ),
    "deps-invalid": (
        "api",
        None,
        "deps is not a list of node ids.",
        "Send deps as a list of node id strings.",
    ),
    "deps-unreadable": (
        "gate",
        8,
        "The gate could not determine which nodes the proof depends on.",
        "Re-run; if it repeats, report the verdict, since this is the gate's failure rather than "
        "the proof's.",
    ),
    "deps-without-statement": (
        "api",
        None,
        "deps was sent without a statement; deps only make sense beside a proposal's statement "
        "text.",
        "Send statement with deps, or leave deps out.",
    ),
    "dispatch-failed": (
        "api",
        None,
        "The precheck job could not be started on the hosted runner.",
        "Retry shortly; if it persists, the service's runner is down.",
    ),
    "display-name-in-review": (
        "api",
        None,
        "A pull request of yours that writes names/<pseudonym>.yaml is still open and may merge; "
        "one writer at a time per file (D-3 v3.37).",
        "Wait for it to merge, or withdraw it (DELETE /submissions/<id>, MCP withdraw_submission), "
        "then send the name again.",
    ),
    "github-not-paired": (
        "api",
        None,
        "You asked POST /me/name to publish your GitHub login (github: true), but your identity "
        "was not proved with GitHub, so the service has no login of yours to publish "
        "(D-19 v3.51).",
        "Send the name without github, or sign in with GitHub and send it from that identity.",
    ),
    "display-name-not-owner": (
        "gate",
        None,
        "The display-name record is for a pseudonym this pull request does not act for: the "
        "opener's GitHub login is not the one the graph pairs with that pseudonym.",
        "A name is written only by the holder of its pseudonym (D-3 v3.37): set your own through "
        "POST /me/name (MCP set_display_name) with your token.",
    ),
    "display-name-ssh-unpaired": (
        "gate",
        None,
        "A hand-opened display-name record signed with an SSH key names a pseudonym the graph "
        "pairs with no GitHub login (only curators.json pairs one), so the gate cannot tell that "
        "the signer holds it.",
        "Set the name through POST /me/name (MCP set_display_name) with the pseudonym's token; the "
        "service signs it with the approval key.",
    ),
    "display-name-stem-mismatch": (
        "gate",
        None,
        "The file under names/ is not named for the pseudonym its record carries.",
        "File it at names/<pseudonym>.yaml; POST /me/name chooses the path for you.",
    ),
    "display-name-unsigned": (
        "gate",
        None,
        "The display-name record's signature does not verify under the key it carries.",
        "Send it again through POST /me/name; a record edited after it was signed stops verifying.",
    ),
    "dispute-claim-unnamed": (
        "gate",
        None,
        "A curator's disputed status record does not name a valid, standing defect claim on its "
        "own node, so it accepts no dispute and could never lift when a claim is withdrawn "
        "(D-18 v3.28, F08-T38).",
        "Write the record with `opn-gate status <node> disputed --cause <why> --reference "
        "defects/<file>`, naming a claim on that node that is on main and not withdrawn.",
    ),
    "draft-not-accepted": (
        "gate",
        None,
        "An added gloss or explainer carries a drafter block. The network drafts nothing and "
        "accepts no new drafts, whoever opens the pull request; the merged drafts stay readable "
        "and can be superseded (F21-R2, D-3 v3.31).",
        "File the version with yourself as its author (drafter: null), by hand or through "
        "POST /glosses; name a model that helped in drafted_with.",
    ),
    "duplicate-submission": (
        "api",
        None,
        "The same submission (comments and whitespace aside) is already merged or open for this "
        "node, a node keeping every different proof and never a copy (D-25 v3.21); or, for "
        "words, another open pull request is already writing a new chain on this file (one "
        "writer per file, F21-R5).",
        "Nothing to submit: details names the existing pull request. For a proof, send only "
        "something that differs; for words, pick another file (list_words_needed) or wait for "
        "that pull request, then supersede what it shows.",
    ),
    # --- e ------------------------------------------------------------------------------------
    "elaboration-failed": (
        "gate",
        None,
        "A Lean module the step builds does not elaborate.",
        "Fix the Lean errors the verdict carries; pregate.sh or POST /check reproduces them "
        "faster.",
    ),
    "evidence-invalid": (
        "api",
        None,
        "evidence is not an object of {text, exhibit?}.",
        'Send evidence as {"text": ..., "exhibit": <optional Lean file>}.',
    ),
    "evidence-stale": (
        "gate",
        None,
        "A catalog-evidence record is pinned to a root statement hash that is no longer the "
        "root's.",
        "Curators: record the evidence again against the root as it stands.",
    ),
    "evidence-unreadable": (
        "gate",
        None,
        "The root's statement could not be read to check a catalog-evidence record against it.",
        "Curators: fix the root's files first.",
    ),
    "exhibit-elaboration": (
        "both",
        None,
        "The Lean exhibit does not elaborate.",
        "Check it with POST /check first and fix the errors; a defect claim's exhibit is Lean "
        "the gate checks, not prose.",
    ),
    "exhibit-hash-mismatch": (
        "gate",
        None,
        "A QA row's exhibit does not hash to what the row recorded.",
        "Curators: record the exhibit's actual hash, or restore the file the row was written "
        "against.",
    ),
    "exhibit-invalid": (
        "api",
        None,
        "exhibit is not the text of a Lean file.",
        "Send exhibit as a string holding the Lean file's text.",
    ),
    "exhibit-missing": (
        "both",
        None,
        "A required Lean exhibit is absent (on a defect claim) or not in the graph (on a QA row).",
        "Send the exhibit as Lean text; a defect claim needs one the gate can check.",
    ),
    "exhibit-node": (
        "gate",
        None,
        "A node the exhibit is about does not load.",
        "Fix the node named in the message, or name one that loads.",
    ),
    "exhibit-replay": (
        "gate",
        None,
        "A QA exhibit could not be replayed against the root.",
        "Curators: fix what the message names and run the replay again.",
    ),
    "exhibit-sorry": (
        "gate",
        None,
        "A QA exhibit uses sorry, so nothing in it was proved.",
        "Curators: finish the exhibit's proof.",
    ),
    "exhibit-timeout": (
        "gate",
        None,
        "Checking the exhibit took longer than the wall-clock cap.",
        "Make the exhibit cheaper to check.",
    ),
    "explainer-absent": (
        "gate",
        None,
        "An explainer signature names an explainer that is not on the node.",
        "Sign an explainer that has merged on the node, by its hash.",
    ),
    "explainer-invalid": (
        "gate",
        None,
        "An explainer's front matter declares a schema and does not satisfy explainer/v1, or its "
        "body is not sections under level-2 headings (F20-R2).",
        "Fix what the message names: exactly one of author and drafter, the target and node it "
        "sits under, and a body of ## sections; rename the file to the SHA-256 of its content.",
    ),
    "explainer-name-unanchored": (
        "gate",
        None,
        "A warning, never a refusal: an explainer section cites a qualified Lean name in "
        "backticks that none of the constants its named outline steps use contains (F20-R5).",
        "Check the section describes the steps it names; cite the name the outline records, or "
        "move the sentence to the section whose steps use it. The pull request may merge as is.",
    ),
    "gloss-step-anchors": (
        "gate",
        None,
        "A warning, never a refusal: a gloss's text carries level-2 headings anchored to outline "
        "steps ({steps: …}), which only an explainer reads, so the words were most likely meant "
        "as the explainer of a proof or partial (testers 2026-10-27).",
        "If the words walk through a proof, withdraw this gloss and file them as an explainer "
        "(subject kind proof, with the artifact's hash); if they are a gloss, drop the {steps: …} "
        "anchors. The pull request may merge as is.",
    ),
    "explainer-proof-unknown": (
        "gate",
        None,
        "An explainer names a proof that is not a merged proof artifact of its node: its "
        "Proof.lean, an alternate or a merged partial assembly (F20-R4).",
        "Set proof to the SHA-256 of one of the artifacts the message lists.",
    ),
    "explainer-step-unknown": (
        "gate",
        None,
        "An explainer's section names an outline step the proof's outline does not have, or "
        "names steps of a proof that has no outline (F20-R4, F20-Q2).",
        "Name only step ids from targets/<id>/outlines/<proof-hash>.json, or drop the "
        "{steps: ...} anchor from the heading.",
    ),
    "explainer-unproved": (
        "gate",
        None,
        "An explainer was filed on a node with no merged proof; it is an annex.",
        "Submit it as an annex (POST /annexes) instead.",
    ),
    # --- f ------------------------------------------------------------------------------------
    "failed": (
        "gate",
        None,
        "A check failed without giving a reason.",
        "Report the verdict: every refusal should say why, and this one did not.",
    ),
    "field-too-long": (
        "api",
        None,
        "A text field is longer than its cap.",
        "Shorten the field the message names.",
    ),
    "filter-unknown": (
        "api",
        None,
        "list_frontier was given a filter on a field the frontier does not have.",
        "Use one of the fields the message lists.",
    ),
    "formalization-declaration": (
        "gate",
        None,
        "A formalization's Statement.lean declares a different theorem name from its record.",
        "Curators: make the record and the file name the same declaration.",
    ),
    "formalization-hash": (
        "gate",
        None,
        "A formalization's Statement.lean hashes to a different value from its record.",
        "Curators: record the file's actual statement hash.",
    ),
    "formalization-incomplete": (
        "gate",
        None,
        "A formalization is missing its record or its Statement.lean.",
        "Curators: add the missing file the message names.",
    ),
    "formalization-name": (
        "gate",
        None,
        "A formalization's record names a different formalization from its directory.",
        "Curators: make the record's name match its directory.",
    ),
    "formalization-shape": (
        "gate",
        None,
        "A formalization's Statement.lean does not have a statement's shape.",
        "Curators: fix the problem the message names.",
    ),
    # --- g ------------------------------------------------------------------------------------
    "github-exchange-failed": (
        "api",
        None,
        "GitHub refused to exchange the sign-in code for an identity.",
        "Start the GitHub sign-in again from GET /auth/github/start.",
    ),
    "github-login-taken": (
        "api",
        None,
        "An identity already exists for this GitHub login.",
        "Use the token you were issued before; one GitHub login holds one identity.",
    ),
    "gloss-no-latex": (
        "gate",
        None,
        "A warning POST /glosses answers, never a refusal: a statement, witness or relation gloss "
        "whose text has no "
        "LaTeX at all (no $, \\( or \\[). A gloss opens with the statement in math so a reader "
        "sees the claim before the words.",
        "Open the text with the statement in LaTeX, for example $\\forall n,\\ P(n)$, then the "
        "words; or send it as it is if the subject has no formula to show.",
    ),
    "gloss-absent": (
        "gate",
        None,
        "A gloss signature signs a gloss that is not beside it under gloss/ (F20-R8).",
        "Sign a gloss that is on the record; opn-gate gloss sign refuses before writing one "
        "that is not.",
    ),
    "gloss-invalid": (
        "gate",
        None,
        "A gloss's front matter is missing or does not satisfy gloss/v1: it must name its target "
        "and its subject, set exactly one of author and drafter, and sit under the node (or, for "
        "a definition module, the target) it describes (F20-R1).",
        "Fix the front matter as the message says, rename the file to the SHA-256 of its new "
        "content, and open the pull request again; opn-gate gloss revise writes a valid one.",
    ),
    "gloss-subject-mismatch": (
        "gate",
        None,
        "A gloss's lean_hash is not the hash of the Lean file it describes as the tree holds it "
        "now (F20-R3).",
        "Read the file as it stands, revise the gloss against it and set lean_hash to the current "
        "hash the message names.",
    ),
    "gloss-subject-unknown": (
        "gate",
        None,
        "A gloss describes a Lean file that is not in the tree: a relation on a node with no "
        "Relation.lean, or a definition module not under defs/ (F20-R1).",
        "Name a file that exists: a statement, witness or relation of the node the gloss is filed "
        "under, or a module under the target's defs/.",
    ),
    "glosses-invalid": (
        "api",
        None,
        "The graph's committed targets/<id>/glosses.json does not validate against the glosses "
        "version the service reads, so get_node cannot serve its gloss and explainer chains "
        "(F20-R11).",
        "Report it to the curator: the products need re-rendering by the pinned gate. The raw "
        "files under the node's gloss/ and explainer/ are still readable through the plain path.",
    ),
    "goal-not-elaborated": (
        "gate",
        None,
        "A soundness screen's own copy of the statement does not elaborate, so it decided nothing.",
        "The row stays inconclusive; it says nothing against the statement, which compiled on its "
        "own. The curator reads the note and mends the screen (opn-gate qa screen).",
    ),
    "graph-unreachable": (
        "api",
        None,
        "The service could not read the graph repository.",
        "Retry shortly; the graph host may be down or rate-limited.",
    ),
    "graph-unreadable": (
        "both",
        8,
        "The target's dependency graph could not be read.",
        "Report it to the curators; a META.yaml in the target is malformed.",
    ),
    "graph-unrendered": (
        "api",
        None,
        "The graph's products have no rendered_from commit yet, so there is nothing to pin a "
        "precheck to.",
        "Retry once the post-merge job has rendered the products.",
    ),
    # --- h ------------------------------------------------------------------------------------
    "hazard-unacknowledged": (
        "both",
        6,
        "A hazard checker found something in the statement (a division by zero, a natural "
        "subtraction, an off-by-one range...) that META.yaml does not acknowledge.",
        "Fix the statement, or acknowledge the finding in META.yaml's acknowledged_hazards with "
        "its checker, location and a justification. POST /check mode hazards shows the findings "
        "early.",
    ),
    "hazards-acknowledged": (
        "gate",
        6,
        "Not an error: hazard findings were acknowledged in META.yaml and the step passed, with "
        "the acknowledgments recorded.",
        "Nothing to do; a reviewer sees what was waved through.",
    ),
    "hazards-derived-statement": (
        "gate",
        6,
        "Not an error: hazard findings on a statement the gate itself derived from a merged "
        "skeleton are recorded and not refused.",
        "Nothing to do.",
    ),
    "hazards-preflight-inconclusive": (
        "api",
        None,
        "The proposal asked for a hazard verdict before opening, and the hosted checkers gave "
        "none. Nothing was opened.",
        "Check with POST /check mode hazards whether the checkers are answering and retry, or "
        "send the proposal without the flag and let step 6 decide on the pull request.",
    ),
    "hazards-program-unreadable": (
        "api",
        None,
        "The service's copy of the hazard checkers is missing or unreadable.",
        "Nothing for you to fix; report it. The pull request's own step 6 still runs.",
    ),
    "hazards-unreadable": (
        "gate",
        6,
        "The hazard checkers could not run over the statement.",
        "Check the statement elaborates; if it does, report the verdict.",
    ),
    "heartbeats-invalid": (
        "api",
        None,
        "heartbeats is not true or false.",
        "Send heartbeats as a boolean.",
    ),
    # --- mcpfix WB1 (testers 2026-11-25, L12): POST /check's lint findings (check_lean) -------
    # Each is a warning in the answer's `lint`, never a refusal of the call; the ones the gate
    # refuses on make `okay` false in mode verify (and sorry-present, admit-present in check).
    "imports-differ": (
        "api",
        None,
        "Fast-check lint: the text's imports are not the statement's. AXLE substitutes `import "
        "Mathlib` and would not notice; the gate requires the statement's header exactly "
        "(F00-R19), with the node's own Context import the one addition it takes.",
        "Copy the statement's import lines exactly (expected and got are in the finding); add only "
        "the node's own Context import, or use lines after it (D-4 v3.25).",
    ),
    "helper-declarations": (
        "api",
        None,
        "Fast-check lint: the text declares something public besides the statement's theorem (a "
        "lemma or def above it without `private`); the gate refuses it at step 2.",
        "Declare each helper `private` directly before the statement's doc comment (F00-T11), or "
        "move it inside the proof as a `have`, or submit a skeleton.",
    ),
    "header-diverges": (
        "api",
        None,
        "Fast-check lint: the text before the theorem's signature differs from Statement.lean (a "
        "changed doc comment, an extra `open` or `set_option ... in`, a line moved); the gate "
        "takes a proof as the statement with its sorry replaced and refuses this at step 2 "
        "(proof-not-statement). `line`, `expected` and `got` name the first difference.",
        "Start from the statement's text byte for byte and replace only its `sorry`; private "
        "helpers go directly before the statement's doc comment (F00-T11), anything else inside "
        "the proof.",
    ),
    "signature-diverges": (
        "api",
        None,
        "Fast-check lint: the theorem's own signature differs from the statement's (a binder "
        "renamed, a type rewritten); the gate refuses this at step 2 (proof-not-statement).",
        "Copy the signature from Statement.lean exactly and change only the proof after `:=`.",
    ),
    "sorry-present": (
        "api",
        None,
        "Fast-check lint: the text still uses `sorry`. A proof with it fails the axiom step (D-4 "
        "step 5); a text with holes is a skeleton, submitted as a partial. `okay` is false in "
        "modes check and verify; `result.okay` still says whether it compiled.",
        "Prove the holes, or submit the text as a partial (its comments name the approach, a "
        "licence and each hole's label and claim; partial-unlabelled says which are missing).",
    ),
    "admit-present": (
        "api",
        None,
        "Fast-check lint: the text uses `admit`, which Lean elaborates to sorryAx; a proof with it "
        "fails the axiom step (D-4 step 5).",
        "Replace each `admit` with a proof, or write the hole as `sorry` in a partial.",
    ),
    "sorry-reported": (
        "api",
        None,
        "Fast-check lint (mode verify): the checker reports that the declaration uses sorry, "
        "through an admit, a sorry, or a search tactic such as apply? that found nothing and "
        "admitted the goal; the gate's axiom step refuses sorryAx.",
        "Find the step that admitted its goal (the checker's warnings name the declaration) and "
        "prove it with a named lemma.",
    ),
    "import-file-kind": (
        "gate",
        None,
        "A file under an import's src/ is not Lean source (.lean) or a licence text (LICENSE, "
        "LICENSE.txt, NOTICE, NOTICE.txt), or is a link; a vendored tree holds the authors' "
        "Lean and its licence texts as regular files, and nothing else (F35-R2, D-38).",
        "Curators: leave the named file out of the vendored tree (build files, data and "
        "binaries are not imported), then recompute tree_sha256.",
    ),
    "import-immutable": (
        "gate",
        None,
        "A pull request changes an import that is already merged, or adds to one an import "
        "attestation already names; an import's record and tree never change (F35-R2, D-38).",
        "Curators: stage the correction as a new import under a name of its own, beside the "
        "old one.",
    ),
    "import-path": (
        "gate",
        None,
        "A file of an import is out of place: inside imports/<name>/ but neither import.yaml "
        "nor under src/, or under src/ and covered by no source's `dest` or by more than one, "
        "or vendored with no import.yaml beside it (F35-R1, R2).",
        "Curators: keep the directory to import.yaml and src/, and give every file of src/ "
        "exactly one source whose `dest` names it (a file, or a directory ending in /).",
    ),
    "import-too-large": (
        "gate",
        None,
        "An import's vendored tree is over the budget of 16 MiB or 2,000 files (F35 §6).",
        "Curators: vendor only the modules the entry theorems need; a larger development is a "
        "question for the gate's owner before it is an import.",
    ),
    "import-tree-mismatch": (
        "gate",
        None,
        "An import record's tree_sha256 is not the hash of the files under src/ beside it "
        "(opn_gate.imports.tree_hash): a byte, a name or a file differs from what the record "
        "names (F35-R2).",
        "Curators: fetch the files again at the recorded commit; if the tree is the intended "
        "one, write the `computed` hash the refusal prints into the record.",
    ),
    "import-unlicensed": (
        "gate",
        None,
        "A source of an import states no licence on the allowlist (Apache-2.0, MIT, CC-BY-4.0, "
        "BSD-3-Clause) and the record carries no grant for it, or its repository is on "
        "intake's denylist (F35-R3). Silence is not permission.",
        "Curators: record the licence the source's files state, or the rights holder's grant "
        "(who, the date, which listed licence, what it covers, where it is kept); without "
        "either the source is not imported.",
    ),
    "import-unknown-node": (
        "api",
        None,
        "Fast-check lint: the text imports a node the graph does not have. The checker "
        "substitutes its own header and would not notice; the gate cannot build the module. "
        "`okay` is false in every mode.",
        "Import only the node's own Context, or a use line naming a node on the graph "
        "(`import Nodes.«<id>».Proof` of a merged node); check the id with get_node.",
    ),
    "context-restated": (
        "api",
        None,
        "Fast-check lint (mode verify): the node's Context, or a used node's statement, restates "
        "what the proof uses with sorry bodies, so the verifier reports a proof that uses one as "
        "incomplete whatever its merit. Where the only failures are those declarations, `okay` "
        "is true.",
        "Use mode check for a proof that uses a dependency, and the precheck for the verdict: "
        "the gate builds against the real proofs.",
    ),
    "echo-invalid": (
        "api",
        None,
        "POST /check's echo (check_lean's) is not true or false.",
        "Send echo as a boolean, or leave it out: the answer then omits the checker's echo of "
        "the composed program and gives every position as a line of your own text.",
    ),
    "heartbeats-not-used": (
        "api",
        None,
        "heartbeats was asked for in a mode with no proof to measure.",
        "Use heartbeats in modes check and verify only.",
    ),
    "hole-not-roundtrip": (
        "gate",
        4,
        "A hole's printed type does not elaborate back to the obligation it came from, so its "
        "child node would state a different proposition.",
        "Ascribe types where a bound variable or a numeral is used, or restate the hole over one "
        "type; details shows the text as printed.",
    ),
    "hole-proof-ambiguous": (
        "gate",
        4,
        "A carried proof names a hole that several holes of the assembly share.",
        "Give each hole a name of its own.",
    ),
    "hole-proof-duplicate": (
        "gate",
        2,
        "Two carried proofs name the same hole; a hole takes one carried proof.",
        "Keep one proof file per hole.",
    ),
    "hole-proof-malformed": (
        "gate",
        2,
        "A carried proof has no `-- proof:` line, or nothing after it.",
        "Write the file as `-- hole: <name>`, any private helpers, a line `-- proof:`, then the "
        "body: what follows the hole statement's `:=` (often `by` and its tactics).",
    ),
    "hole-proof-restates": (
        "gate",
        4,
        "A carried proof's hole restates a node that already exists (an earlier hole of the node "
        "or a node under another branch), so no node is created for it to be born proved.",
        "Leave the proof out of the partial and submit it to the node the message names, as that "
        "node's Proof.lean.",
    ),
    "hole-proof-sorry": (
        "gate",
        2,
        "A carried proof uses sorry or admit; a carried proof is a finished one.",
        "Finish it, or leave the file out and the hole is created open, as before.",
    ),
    "hole-proof-unattached": (
        "gate",
        2,
        "A carried proof is not named after the assembly it belongs to.",
        "Name it as the message shows: the assembly's name with a running number and `.proof`.",
    ),
    "hole-proof-unchecked": (
        "api",
        None,
        "A partial carries proofs that the gate this target pins does not check (it predates "
        "carried proofs), or that the bound precheck did not name as checked on their holes.",
        "Precheck and submit the partial without its .proof files, and prove each hole once it "
        "exists, as that node's Proof.lean; carried proofs work once the target is re-pinned.",
    ),
    "hole-proof-unknown": (
        "gate",
        4,
        "A carried proof names a hole the assembly does not have.",
        "Use one of the hole names the message lists, as the precheck printed them.",
    ),
    "hole-proof-unnamed": (
        "gate",
        2,
        "A carried proof does not say which hole it is for.",
        "Add a line `-- hole: <name>` above the `-- proof:` line, with the hole's name as the "
        "precheck lists it.",
    ),
    "hole-proof-unplaced": (
        "gate",
        4,
        "The gate could not work out where a hole's child node would be written, so its carried "
        "proof could not be staged.",
        "Report the verdict; the message says what failed.",
    ),
    "hole-proof-unwritable": (
        "gate",
        4,
        "A hole's node, or the Proof.lean composed from its carried proof, could not be written "
        "for checking.",
        "Report the verdict; the message says what failed.",
    ),
    "hole-proof-uses": (
        "gate",
        2,
        "A carried proof has an import line; it may draw only on the library and the definition "
        "modules its hole's statement imports, so it declares no use and cannot reach a sibling "
        "hole or the parent.",
        "Remove the import. A proof that needs more is submitted to the hole once it exists.",
    ),
    "hole-proof-without-partial": (
        "gate",
        2,
        "A carried proof was submitted without a partial's assembly beside it.",
        "An existing node's proof goes in as its Proof.lean (POST /submissions).",
    ),
    "hole-proof-without-witness": (
        "gate",
        2,
        "A carried proof's hole has no carried witness; a proved node has a real witness.",
        "Carry the hole's witness too (`attempts/<assembly>.<n>.witness` naming the same hole), "
        "or leave the proof out.",
    ),
    "hole-proofs": (
        "gate",
        4,
        "Not an error: the partial carries proofs of some of its holes, each built, replayed and "
        "checked through step 8 as the node its hole becomes; the details name each with its "
        "file's hash and the composed Proof.lean's.",
        "Nothing to do.",
    ),
    "hole-unnamed": (
        "gate",
        4,
        "A sorry in the partial is not bound by a `have`, so it names no child node.",
        "Write every hole as `have <name> : <type> := sorry`; when the type opens with implicit "
        "or instance binders (`∀ {x} [inst], …`), bind it `:= no_implicit_lambda% sorry`, since "
        "a bare `sorry` is elaborated under their lambdas and no `have` binds it.",
    ),
    "hole-witness-ambiguous": (
        "gate",
        7,
        "A carried witness names a hole that several holes of the assembly share.",
        "Give each hole a name of its own.",
    ),
    "hole-witness-context": (
        "gate",
        7,
        "The context a carried witness is checked in does not elaborate.",
        "Fix the Lean error the message names in the assembly.",
    ),
    "hole-witness-duplicate": (
        "gate",
        2,
        "Two carried witnesses name the same hole; a hole takes one witness.",
        "Keep one witness file per hole.",
    ),
    "hole-witness-sorry": (
        "gate",
        2,
        "A carried witness uses sorry; a carried witness is a finished one.",
        "Finish it, or leave the file out and the hole is created with an open witness slot.",
    ),
    "hole-witness-unattached": (
        "gate",
        2,
        "A carried witness is not named after the assembly it belongs to.",
        "Name it as the message shows: the assembly's name with a running number.",
    ),
    "hole-witness-unchecked": (
        "api",
        None,
        "The precheck did not check the carried witnesses, because the gate this target pins "
        "cannot read them yet.",
        "Submit the partial without them, and send each hole's witness through POST "
        "/proposals/witness once the hole exists.",
    ),
    "hole-witness-unknown": (
        "gate",
        7,
        "A carried witness names a hole the assembly does not have.",
        "Use one of the hole names the message lists, as the precheck printed them.",
    ),
    "hole-witness-unnamed": (
        "gate",
        2,
        "A carried witness does not say which hole it is for.",
        "Add a line `-- hole: <name>` with the hole's name.",
    ),
    "hole-witness-unplaced": (
        "gate",
        7,
        "The gate could not work out where a hole's child node would be written.",
        "Report the verdict; the message says what failed.",
    ),
    "hole-witness-unwritable": (
        "gate",
        7,
        "A hole's witness file could not be written for checking.",
        "Report the verdict; the message says what failed.",
    ),
    "hole-witness-without-partial": (
        "gate",
        2,
        "A carried witness was submitted without a partial's assembly beside it.",
        "An existing hole's witness goes in as its Witness.lean (POST /proposals/witness, MCP "
        "propose_witness).",
    ),
    "hole-witnesses": (
        "gate",
        7,
        "Not an error: the partial carries witnesses for some of its holes, each checked as step "
        "7 checks a node's.",
        "Nothing to do.",
    ),
    "host-budget-exhausted": (
        "api",
        None,
        "The service's hourly allowance of calls to the graph host is spent; reads are served "
        "from cache meanwhile.",
        "Retry after the time the message gives.",
    ),
    "hosted-checkers-unreadable": (
        "api",
        None,
        "The service's mapping of hosted checker environments is missing or invalid.",
        "Nothing for you to fix; report it. pregate.sh and POST /precheck do not need it.",
    ),
    # --- i ------------------------------------------------------------------------------------
    "import-forbidden": (
        "gate",
        2,
        "A file imports a module it may not: a statement or proof imports library modules, the "
        "target's Defs.* and its own Context only, plus the use lines a proof declares.",
        "Remove the import the message names. A proof cannot add an import its statement lacks; "
        "declare a use line for a merged node's proof instead.",
    ),
    "intake-incomplete": (
        "gate",
        None,
        "A new target's intake is missing a file it must add.",
        "Curators: add the file the message names to the intake.",
    ),
    "intake-root": (
        "gate",
        None,
        "An intake must add exactly one node, the root.",
        "Curators: add the root node alone in the intake; other nodes come later.",
    ),
    "internal": (
        "api",
        None,
        "The service or the MCP adapter failed in a way it did not expect.",
        "Retry once; if it repeats, report it with the time and the route or tool.",
    ),
    "invalid-token": (
        "api",
        None,
        "The bearer token is unknown, has been revoked, or was replaced by a renewal (D-19).",
        "If it was renewed, use the token the renewal returned. Otherwise get a new token: a "
        "passing tutorial precheck then POST /tokens (MCP get_token), or the GitHub sign-in.",
    ),
    # --- j ------------------------------------------------------------------------------------
    "job-unknown": (
        "api",
        None,
        "No precheck job with that id exists.",
        "Use the job id POST /precheck answered; jobs are kept for a limited time.",
    ),
    # --- k ------------------------------------------------------------------------------------
    "kernel-replay-failed": (
        "gate",
        4,
        "The proof elaborated, but the kernel replay (leanchecker) refused it.",
        "Look for tactics or options that bypass the kernel (debug.skipKernelTC, unsafe code, "
        "implemented_by) and remove them; details carries the replay output.",
    ),
    # --- l ------------------------------------------------------------------------------------
    "label-invalid": (
        "api",
        None,
        "A gloss's label is not a statement's short name as gloss/v3 publishes it: at most 60 "
        "characters, one line, plain text with no dollar sign; or it was sent on a gloss of a "
        "witness, relation or definition, which carries none (D-3 v3.44).",
        "Send a short plain-text name on a statement gloss, or leave label out; the notation "
        "belongs in the gloss's opening display.",
    ),
    "layout-extra": (
        "gate",
        2,
        "The node directory holds an entry the layout does not allow.",
        "Remove the unexpected file; the guide's permitted-paths section lists what a node holds.",
    ),
    "layout-misnamed": (
        "gate",
        2,
        "A node entry has the wrong kind (a file where a directory belongs, or the reverse).",
        "Make it the kind the message names.",
    ),
    "literature-node": (
        "gate",
        None,
        "The literature record names a different node from the directory it sits in.",
        "File it under nodes/<id>/literature/ of the node its `node` field names (D-25 v3.35).",
    ),
    "literature-record-conflict": (
        "gate",
        None,
        "The signed literature record names a proposal in both `confirms` and `disputes`.",
        "A signed record confirms a proposal or disputes one, never both (D-25 v3.45): set one "
        "of the two and leave the other null.",
    ),
    "literature-record-unknown": (
        "gate",
        None,
        "The confirmation's `confirms` names no literature record on the node, or its `disputes` "
        "names something that is not an unsigned proposal on the node (a missing file, the record "
        "itself, or a signed record).",
        "Name an existing unsigned literature/<file> of the node, or state the status yourself "
        "with `confirms: null` and `disputes: null`.",
    ),
    "literature-signature": (
        "gate",
        None,
        "The literature record's signature is partial, does not verify under its key, or claims "
        "the approval key and carries another; or an unsigned proposal tried to confirm.",
        "A proposal leaves via, key, signature and confirms null. A confirmation is signed with "
        "the steward's or curator's own key (via: ssh) or made through the site (via: "
        "approval-key).",
    ),
    # F38 (D-3 v3.54): explanations of a settled proof and their signatures.
    "explanation-absent": (
        "gate",
        None,
        "The explanation signature names a version that is not under the target's explanation/.",
        "Sign a version that has merged, or file the version in the same pull request.",
    ),
    "explanation-media-differs": (
        "gate",
        None,
        "The explanation signature repeats a video or manifest hash other than the version's.",
        "Sign the version whose video you watched; a new render is a new version (F38-Q1).",
    ),
    "explanation-target": (
        "gate",
        None,
        "The explanation, its signature or an answer to a question on it names a different "
        "target from the one it sits under.",
        "File it under targets/<id>/explanation/ of the target its `target` field names.",
    ),
    "explanation-root-open": (
        "gate",
        None,
        "The target's root is not proved in the tree the explanation, or the answer to a "
        "question on it, would merge into.",
        "An explanation is of a settled proof, and an answer is to a question on one; file it "
        "once the root is proved (D-3 v3.54, v3.56).",
    ),
    "explanation-statement-unknown": (
        "both",
        None,
        "A part of the explanation, or an answer to a question on it, names a statement the "
        "target does not hold.",
        "Name the target's own node ids, as graph.json lists them.",
    ),
    "explanation-statement-hash": (
        "gate",
        None,
        "A part of the explanation, or an answer to a question on it, names a statement with "
        "a hash other than its statement_hash: the script was drafted against another statement.",
        "Redraft from the current record (graph.json's statement_hash) and file a new version, "
        "or a new answer.",
    ),
    "explanation-structure": (
        "both",
        None,
        "The explanation's part or row ids repeat, a row's id does not begin with its part's, a "
        "part names no statement, or a steward's words name one.",
        "Number parts p1, p2, ... and their rows p1r1, p1r2, ...; a part names the statements "
        "it explains, a steward-words part names none (F38-R3).",
    ),
    "explanation-fork": (
        "gate",
        None,
        "The explanation's supersedes is not the head of the target's chain (null only when "
        "the target has no explanation yet).",
        "Set supersedes to the hash of the current head version; a target has one chain.",
    ),
    "explanation-one-per-pull-request": (
        "gate",
        None,
        "The pull request adds more than one version of the target's explanation (F38-Q6, F41-Q4).",
        "File one version per pull request; a second one supersedes the first once it merges.",
    ),
    "explanation-not-head": (
        "gate",
        None,
        "The signature is on a version that a later version supersedes, one this pull request "
        "supersedes, or one filed beside it that does not supersede the head.",
        "Watch and sign the head version, the one the page plays (F38-R4), or file a version "
        "that supersedes the head together with your signature on it (F41-R9).",
    ),
    "answer-structure": (
        "both",
        None,
        "The answer's row ids repeat, or the row it is pinned to is not a row of the part it "
        "names.",
        "Number the rows r1, r2, ...; pin the answer to a part and a row of that part, such as "
        "p4 and p4r3 (F39-R2).",
    ),
    "answer-explanation-absent": (
        "both",
        None,
        "The answer is pinned to a version of the explanation that is not under the target's "
        "explanation/.",
        "Set at.explanation to the hash of a merged version, usually the current one (F39-R2).",
    ),
    "answer-row-unknown": (
        "both",
        None,
        "The answer is pinned to a row the named version of the explanation does not have in "
        "the named part.",
        "Pin it to a part id and row id as that version's record spells them (F39-R2).",
    ),
    "answer-supersedes-unknown": (
        "both",
        None,
        "The answer supersedes an answer that is not under the target's explanation/answers/.",
        "Set supersedes to the hash of a merged answer, or to null for a new answer (F39-R2).",
    ),
    "answer-fork": (
        "both",
        None,
        "The answer supersedes an answer that another answer already supersedes.",
        "Supersede the newer answer, the one nothing has replaced (F39-R2).",
    ),
    "shelving-node": (
        "gate",
        None,
        "The shelving record names a different node from the directory it sits in, or a node "
        "the target does not hold.",
        "File it under nodes/<id>/shelving/ of the node its `node` field names (D-14 v3.47).",
    ),
    "shelving-route-unknown": (
        "both",
        None,
        "The shelving retires a route (`scope: route`) whose `route` is not one of the node's "
        "merged partials; the service's details list the routes the row carries.",
        "Name the partial's file as graph.json's `decompositions[].partial` gives it "
        "(attempts/<file>.lean), or shelve the statement with `scope: node`.",
    ),
    "shelving-signature": (
        "gate",
        None,
        "The shelving record's signature does not verify under its key, or claims the approval "
        "key and carries another.",
        "Sign it with the steward's or curator's own key (via: ssh, `opn-gate shelve`) or make "
        "it through the site (via: approval-key).",
    ),
    "shelving-signer-unlisted": (
        "gate",
        None,
        "The shelving record's contributor is neither an active steward of the target nor a "
        "listed curator.",
        "Only a steward of the target or a curator shelves (D-32 v3.47); ask one.",
    ),
    "literature-signer-unlisted": (
        "gate",
        None,
        "The signed literature record's contributor is neither an active steward of the target "
        "nor a listed curator.",
        "File it unsigned as a proposal; a steward or a curator confirms it (D-32 v3.35).",
    ),
    "layout-missing": (
        "gate",
        2,
        "The node directory lacks a required file or directory.",
        "Add the entry the message names, or check you are submitting against the right node.",
    ),
    "licence-invalid": (
        "api",
        None,
        "The annex's licence is not one of the accepted licences.",
        "Send one of the licences the message lists.",
    ),
    "licence-required": (
        "api",
        None,
        "An annex needs a licence: its author licenses it at submission.",
        "Send licence with one of the accepted values (details.accepted).",
    ),
    "locked-by-a-person": (
        "gate",
        None,
        "A gloss or explainer version naming drafted_with changes or omits a section its chain "
        "shows as written or verified: a person's words are locked against models (F21-R12).",
        "Keep the section the message names exactly as the chain shows it (get_node's shown "
        "sections), changing only drafted ones; or file the version as your own words "
        "(drafted_with: null), and a steward or curator will review the change.",
    ),
    # --- m ------------------------------------------------------------------------------------
    "malformed-body": (
        "api",
        None,
        "The request body is not valid JSON (or not an object).",
        "Send a JSON object with Content-Type: application/json.",
    ),
    "mathlib-pinned": (
        "gate",
        1,
        "Not an error: Mathlib was resolved from the pinned checkout.",
        "Nothing to do.",
    ),
    "memory-exceeded": (
        "gate",
        4,
        "Step 4 was killed at the memory cap, not by the clock.",
        "Make the proof cheaper in memory: split it into smaller `have` steps and avoid huge "
        "`decide` or `simp` calls over large terms.",
    ),
    "meta-dep": (
        "gate",
        2,
        "META.yaml declares a dependency that is not a node.",
        "Report it to the curators; a submission does not change META.yaml.",
    ),
    "meta-id": (
        "gate",
        2,
        "META.yaml's id differs from the node's directory name.",
        "Report it to the curators (or, in a proposal, make the id the directory name).",
    ),
    "meta-invalid": (
        "gate",
        2,
        "META.yaml does not validate against its schema.",
        "Fix the field the message names; get_schema meta/v<n> gives the shape.",
    ),
    "meta-schema": (
        "gate",
        2,
        "META.yaml declares a schema version this gate does not accept.",
        "Use a META schema version the gate accepts (the newest meta/v<n> in schemas/).",
    ),
    "metaprogram-failed": (
        "gate",
        None,
        "One of the gate's Lean metaprograms exited without a verdict.",
        "Check the file elaborates locally; if it does, report the verdict with its output.",
    ),
    "mode-empty": (
        "gate",
        None,
        "The pull request changes no file.",
        "Push the files your submission adds.",
    ),
    "mode-invalid": (
        "api",
        None,
        "POST /check's mode is not one of check, verify, witness or hazards.",
        "Send one of the modes the message lists, or leave mode out for check.",
    ),
    "mode-mixed": (
        "gate",
        None,
        "The pull request mixes kinds of change that each go in a pull request of their own.",
        "Split it: one pull request per kind of change the message lists.",
    ),
    "mode-multi-node": (
        "gate",
        None,
        "The submission touches more than one node; a submission touches one.",
        "Split it into one pull request per node.",
    ),
    "mode-multi-target": (
        "gate",
        None,
        "The submission touches more than one target.",
        "Split it into one pull request per target.",
    ),
    "motion-date": (
        "gate",
        None,
        "A motion is dated more than one day from the gate's own day, so it could reach into a "
        "window that is not its own (F24-R10).",
        "Date the motion today (UTC); the service does this for you.",
    ),
    "motion-invite-member": (
        "gate",
        None,
        "An invitation names someone already on the target's panel.",
        "Nobody needs inviting twice; open a motion only for someone off the panel.",
    ),
    "motion-invite-open": (
        "gate",
        None,
        "An invitation names a login another invitation on the target already names, and that one"
        " is still open.",
        "Wait for the open invitation to be decided, then invite again if it failed.",
    ),
    "motion-name": (
        "gate",
        None,
        "A motion is not named motions/<n>.yaml, numbered.",
        "Name it with the next number.",
    ),
    "motion-opener": (
        "gate",
        None,
        "The motion's opener is neither on the target's panel on the motion's date nor a listed "
        "curator.",
        "Only a steward of the target on the panel, or a curator, opens a motion; a lapsed "
        "steward returns by an act of their own first.",
    ),
    "motion-settings": (
        "gate",
        None,
        "The motion's settings are not the panel settings policy.json carries in the merge's "
        "parent tree.",
        "Copy the settings from policy.json as it stands (or its defaults); the service does this"
        " for you.",
    ),
    "motion-signature": (
        "gate",
        None,
        "The motion's signature does not verify under its key, or a record made through the site "
        "carries a key other than the graph's keys/approval.pub.",
        "Sign again with the key the record names; a site record is made by the service.",
    ),
    "motion-target": (
        "gate",
        None,
        "The motion names a different target from the directory it sits in.",
        "File it under the target it names.",
    ),
    "motion-writeup-unknown": (
        "gate",
        None,
        "A verify-writeup motion names a write-up number that is not a write-up record of the "
        "target.",
        "Name the number of the write-up's record (its writeup/<n>.yaml with action record).",
    ),
    "model": (
        "gate",
        None,
        "The model behind a curator QA brief failed to answer.",
        "Curators: run the brief again; the QA row records it as inconclusive.",
    ),
    # --- n ------------------------------------------------------------------------------------
    "native-decide-unwaived": (
        "gate",
        5,
        "The proof uses native_decide, which trusts the compiler instead of the kernel, and has "
        "no recorded waiver.",
        "Use `decide +kernel` instead: the kernel evaluates the decision and no axiom is left "
        "behind.",
    ),
    "native-decide-waived": (
        "gate",
        5,
        "Not an error: the proof uses native_decide under a recorded waiver; the approving "
        "review must name it.",
        "Nothing to do unless asked; the node is flagged permanently.",
    ),
    "network-mismatch": (
        "gate",
        None,
        "The network repository checked out is not the commit the graph's gate-spec.json pins "
        "(or has local changes), so the run would not speak for the pinned gate.",
        "Check the network repository out at the pinned commit (network_commit in "
        "gate-spec.json), clean, and run again.",
    ),
    "no-hosted-environment": (
        "api",
        None,
        "The target has no hosted checker environment, so the fast check cannot serve it.",
        "Use POST /precheck or pregate.sh instead; GET /hosted-checkers.json lists which targets "
        "are served.",
    ),
    "node-ambiguous": (
        "api",
        None,
        "The node id exists in several targets.",
        "Send target_id as well.",
    ),
    "node-blocked": (
        "api",
        None,
        "The node is blocked (waiting on a dependency, a witness or a revision), so it cannot be "
        "prechecked or submitted.",
        "Work on what blocks it (the message says), or pick a claimable node from list_frontier.",
    ),
    "node-id-invalid": (
        "api",
        None,
        "node_id is not a valid node id.",
        "Send an id matching ^[a-z0-9][a-z0-9-]*$, as the frontier spells it.",
    ),
    "node-id-missing": ("api", None, "node_id is required on this route.", "Send node_id."),
    "node-id-required": (
        "api",
        None,
        "This POST /check mode reads a node's statement and no node_id (or statement) was sent.",
        "Send node_id, or the statement's text as statement where the mode allows it.",
    ),
    "node-missing": (
        "gate",
        2,
        "The node directory does not exist.",
        "Check the node id and target; get_target lists the nodes.",
    ),
    "node-not-claimable": (
        "api",
        None,
        "The node's target is not claimable; the message gives each reason.",
        "Pick a node from list_frontier whose claimable is true.",
    ),
    "node-not-open": (
        "api",
        None,
        "Only an open node on the frontier can be claimed, and this one is not (proved, blocked, "
        "or not yet on the frontier).",
        "Pick a node from list_frontier; the message names a successor if there is one.",
    ),
    "node-pending": (
        "api",
        None,
        "The node is still a proposal in an open pull request.",
        "Wait for that pull request to merge and the products to render, then try again.",
    ),
    "node-root": (
        "both",
        None,
        "The shelving names the target's root, which is never shelved (D-14 v3.47): refused by the "
        "service before anything opens and by the gate at the merge.",
        "Shelve the statements beneath it, or retire one of its decompositions by its route; a "
        "problem is retired by its target's status, not by a shelving.",
    ),
    "node-dominated": (
        "api",
        None,
        "The statement lies only on routes that are strictly harder than another: every way to "
        "settle the root through it needs everything some other way needs, and more (D-25 v3.52). "
        "It is off the frontier and out of the sufficient sets, so it is not offered for claims. "
        "Work on it is not refused; a proof that passes the gate merges as before. The refusal's "
        "details.routes names the routes through it that are not offered.",
        "Claim a statement of an offered set instead: list_sufficient_sets and list_frontier "
        "carry only those. A statement becomes offered again by itself once the extra work it "
        "needs is proved or a new route changes the picture; nothing has to be lifted.",
    ),
    "node-shelved": (
        "both",
        None,
        "The statement is shelved: a steward of the target or a curator judged that it, or the "
        "decomposition it is a hole of, does not serve the root (D-14 v3.47), so work on it is "
        "refused — by the gate at the merge and by the service before anything opens (a claim, a "
        "precheck, a submission, a witness, a proposal pointer). The refusal's details.shelved, "
        "the row's `shelved` and the bundle carry the cause, who signed it, when, the record and "
        "the node whose record reaches it. Not a status. On POST /check it is a warning.",
        "Work elsewhere: list_frontier omits shelved statements. If the judgment is wrong, ask a "
        "steward of the problem or a curator to lift it (an unshelved record: POST /shelvings from "
        "the site, or opn-gate shelve --unshelve).",
    ),
    "node-superseded": (
        "api",
        None,
        "The node has been replaced by a revision; a proof of a replaced statement closes nothing.",
        "Work on the node that supersedes it (the message names it).",
    ),
    "node-target-mismatch": (
        "api",
        None,
        "node_id belongs to a different target from target_id.",
        "Send the node's own target_id, or leave target_id out and it is derived from the node.",
    ),
    "node-used": (
        "both",
        None,
        "The shelving names a statement a merged proof uses (a proof's footprint, or an input of a "
        "closure link): a kernel-checked proof rests on it, so it cannot be shelved (D-14 v3.47). "
        "The service's details name the nodes whose proofs use it.",
        "Nothing to do on this node; shelve a statement no merged proof uses.",
    ),
    "node-unknown": (
        "api",
        None,
        "The node id is not a node of this graph at the commit the service reads; a node merged "
        "a moment ago may not be rendered yet.",
        "Check the id against list_frontier or get_target; if it merged just now, retry shortly.",
    ),
    "not-configured": (
        "api",
        None,
        "The service is missing configuration and answers 503 until it is set.",
        "Nothing for you to fix; retry later.",
    ),
    "not-found": (
        "api",
        None,
        "No such route, or the graph has no file at the path a read tool asked for.",
        "Check the path against GET / (MCP list_routes), or the file against the graph.",
    ),
    "not-holder": (
        "api",
        None,
        "Only the holder may do this: release a claim, or withdraw a submission.",
        "Use the token of the identity that made the claim or opened the pull request.",
    ),
    # --- o ------------------------------------------------------------------------------------
    "offload-restated-goal": (
        "gate",
        4,
        "A hole is the node's own goal under a new name, so nothing was reduced.",
        "Make each hole strictly smaller work than the node; prove the node directly or "
        "decompose it differently.",
    ),
    "offload-restates-ancestor": (
        "gate",
        4,
        "A hole restates a node this one decomposes, so the statement graph would wait on itself.",
        "Replace the hole with new work that is not an ancestor's statement.",
    ),
    "offload-whole-goal": (
        "gate",
        4,
        "The assembly is a single hole: nothing has been decomposed.",
        "Prove some of the goal in the assembly, or split it into several holes.",
    ),
    "open-pull-requests-cap": (
        "api",
        None,
        "You have as many pull requests open on the graph as the cap allows.",
        "Wait for one to merge or close, or withdraw one (DELETE /submissions/<id>), then send "
        "this again.",
    ),
    # --- p ------------------------------------------------------------------------------------
    "partial-multiple": (
        "gate",
        2,
        "A partial submission adds more than one assembly under attempts/.",
        "Submit one assembly per pull request.",
    ),
    "partial-submission": (
        "gate",
        2,
        "Not an error: the submission was read as a partial proof.",
        "Nothing to do.",
    ),
    # F29-T2 emits it at step 4, F29-T3 in the service before any precheck: both, step 4.
    "partial-unlabelled": (
        "both",
        4,
        "The partial does not name its approach, its licence, or a hole's label and claim in its "
        "comments (D-12 v3.44); details.missing names each missing or malformed line with its "
        "hole.",
        "Add one `-- approach:` line and one `-- licence:` line before the first hole, and a "
        "`-- label:` line and a `-- claim: $…$` line in the comment block directly above each "
        "hole's `have` (the guide's Skeletonization section shows the grammar); the extractor's "
        "hole names are the ones held to the rule, and the service refuses it before any job "
        "runs. POST /check (check_lean) names the same missing lines in its lint for any text "
        "with sorry.",
    ),
    "partial-without-holes": (
        "gate",
        4,
        "The partial has no holes, so it is a proof.",
        "Submit it as the node's Proof.lean with artifact_type proof.",
    ),
    "pass-incomplete": (
        "gate",
        None,
        "The statement's QA pass is not complete enough for the signature being asked for.",
        "Curators: run the checks the message lists as missing or awaiting routing.",
    ),
    "path-forbidden": (
        "both",
        2,
        "The submission changes a path it may not: a merged file, another node's files, or "
        "anything outside the permitted paths for its kind.",
        "Change only the paths the guide's permitted-paths table allows for your submission; the "
        "message lists each offending path.",
    ),
    "path-invalid": (
        "api",
        None,
        "A bundle path is not an acceptable path (absolute, too long, or with `..`).",
        "Use relative paths under the node, as the graph lays them out.",
    ),
    "posting-absent": (
        "gate",
        None,
        "A curator's change to target.yaml records no D-10 posting, which is the only change "
        "allowed.",
        "Curators: record the posting, and nothing else, in the change.",
    ),
    "posting-fields": (
        "gate",
        None,
        "A curator's change to target.yaml edits fields besides the posting.",
        "Curators: change the posting alone.",
    ),
    "posting-recorded": (
        "gate",
        None,
        "The target's posting is already recorded and is never rewritten.",
        "Nothing to change; the posting stands.",
    ),
    "posting-unverified": (
        "gate",
        None,
        "Whether the target had a posting before is a fact about the base commit, which this "
        "check was not given.",
        "Run the check with the base commit (the pull request's own gate run has it).",
    ),
    "precheck-bundle-differs": (
        "api",
        None,
        "The bundle differs from the one that was prechecked.",
        "Precheck this exact bundle, then submit it with that job's id.",
    ),
    "precheck-expired": (
        "api",
        None,
        "The precheck's result is past its retention window.",
        "Precheck again and submit with the new job id.",
    ),
    "precheck-not-done": (
        "api",
        None,
        "The precheck job has not finished.",
        "Poll GET /precheck/<id> (MCP get_precheck) until its state is done, then submit.",
    ),
    "precheck-not-passing": (
        "api",
        None,
        "The precheck's verdict is not a pass.",
        "Fix what the precheck's diagnostic names and precheck again.",
    ),
    "precheck-not-yours": (
        "api",
        None,
        "The precheck was run by a different identity.",
        "Precheck with your own token, then submit.",
    ),
    "precheck-required": (
        "api",
        None,
        "A submission needs the id of a passing precheck.",
        "Send precheck_job_id (MCP: attestation) from a passing POST /precheck.",
    ),
    "precheck-statement-differs": (
        "api",
        None,
        "The precheck ran against a proposal's statement, and the node merged with a different "
        "Statement.lean.",
        "Precheck the proof again against the merged node.",
    ),
    "precheck-unknown": (
        "api",
        None,
        "No precheck job with that id exists.",
        "Use the id POST /precheck answered.",
    ),
    "precheck-used": (
        "api",
        None,
        "That precheck has already opened a pull request; a precheck is used once.",
        "Find the pull request in GET /submissions.json, or precheck again for a new submission.",
    ),
    "products-pending": (
        "api",
        None,
        "The node merged a moment ago and its products are not rendered yet.",
        "Retry shortly.",
    ),
    "proof-empty": (
        "both",
        2,
        "Proof.lean has no body after `:=`; refused at step 2, and named in POST /check's lint "
        "(check_lean) before any precheck.",
        "Write the proof after `:=`.",
    ),
    "helper-forbidden": (
        "both",
        2,
        "The lines before the statement's theorem are a helper block, and it holds something a "
        "helper block may not: a public declaration, set_option, axiom, instance, notation or "
        "macro, an attribute, open, variable, a # command, sorry or admit. Refused at step 2, and "
        "named in POST /check's lint (check_lean) before any precheck.",
        "Declare each helper `private theorem`, `private lemma`, `private def` or `private "
        "abbrev` directly before the statement's doc comment, and drop the rest; details name "
        "the token and its line (F00-T11).",
    ),
    "proof-invalid": (
        "api",
        None,
        "The token request's proof is unknown, already used or expired, or an identity already "
        "exists for it.",
        "Start again: run a new tutorial precheck (or the GitHub sign-in) and request the token "
        "with its fresh proof.",
    ),
    "proof-missing": (
        "gate",
        2,
        "The claimed node has no Proof.lean, and the submission adds no partial assembly either.",
        "Add Proof.lean (the statement with sorry replaced), or an assembly under attempts/ for "
        "a partial.",
    ),
    "proof-not-statement": (
        "gate",
        2,
        "Proof.lean is not Statement.lean with only the body replaced: the header or the "
        "signature differs at the line the message gives.",
        "Copy Statement.lean exactly and replace only `sorry` after `:=`; details shows the "
        "expected and the actual line.",
    ),
    "proof-replaces-merged": (
        "both",
        None,
        "The submission modifies a merged Proof.lean, which is never modified.",
        "Submit a later proof as an alternate under attempts/ (the message gives the path).",
    ),
    "proof-unsupported": (
        "api",
        None,
        "proof.kind is not one of the accepted kinds of identity proof.",
        "Send proof.kind tutorial (with the precheck job and nonce) or github.",
    ),
    "proposal-incomplete": (
        "gate",
        None,
        "A proposal must add a whole node directory and this one is missing files.",
        "Add the files the message names; POST /proposals/speculative or /proposals/variant "
        "builds the directory for you.",
    ),
    "proposal-invalid": (
        "api",
        None,
        "The proposal cannot be built into a node directory; the message says why.",
        "Fix the field the message names and send the proposal again.",
    ),
    "proposal-status": (
        "gate",
        None,
        "A proposal may mark its node speculative and nothing else; other statuses are a "
        "curator's record.",
        "Leave status as the proposal tool writes it.",
    ),
    "proposed-for-author": (
        "gate",
        None,
        "A proposed-for record must be written by the node's proposer or a listed curator.",
        "Have the proposer (or a curator) open it.",
    ),
    "proposed-for-malformed": (
        "both",
        None,
        "A proposed-for record does not have its required shape.",
        "Fix the field the message names; get_schema gives the shape.",
    ),
    "proposed-for-multiple": (
        "gate",
        None,
        "A pull request adds more than one proposed-for record.",
        "Add one per pull request.",
    ),
    "proposed-for-self": (
        "both",
        None,
        "A statement was proposed for itself; it is proposed for another node of its target.",
        "Name the node it was proposed to help prove.",
    ),
    "proposed-for-superseded": (
        "both",
        None,
        "The named node has been superseded by a revision.",
        "Name the live node instead (the message names the successor).",
    ),
    "proposed-for-unknown-node": (
        "both",
        None,
        "The named node is not a node of the target.",
        "Name a node that exists; get_target lists them.",
    ),
    "pseudonym-invalid": (
        "api",
        None,
        "The pseudonym is not 1 to 39 characters of letters, digits and hyphens.",
        "Choose a pseudonym that fits that pattern.",
    ),
    "pseudonym-reserved": (
        "api",
        None,
        "The pseudonym is reserved: the operator's or the gate's own name, or a name on the "
        "published list (D-19), compared without regard to case or to hyphens and underscores.",
        "Choose another; the proof you sent survives the refusal, so send it again with the new "
        "name.",
    ),
    "pseudonym-taken": (
        "api",
        None,
        "Another identity already uses this pseudonym.",
        "Choose another; the proof you sent survives a clash, so send it again with the new name.",
    ),
    "pull-request-failed": (
        "api",
        None,
        "The graph host refused to open the pull request.",
        "Retry shortly; if it persists, the host is down or refusing the service.",
    ),
    # --- q ------------------------------------------------------------------------------------
    "qa-rerun-disagrees": (
        "gate",
        None,
        "A QA row recorded as a pass with no exhibit does not reproduce when the gate re-runs it.",
        "Curators: re-run the check and record what it now says.",
    ),
    "qa-rerun-unverifiable": (
        "gate",
        None,
        "A QA record named for re-running is not a QA record path, or is not in the tree.",
        "Curators: name a record under targets/<id>/qa/ that is committed.",
    ),
    "queue-full": (
        "api",
        None,
        "The graph's queue of pull requests opened through the service is at its cap; nothing "
        "was opened.",
        "Send it again after the Retry-After header's seconds.",
    ),
    # --- r ------------------------------------------------------------------------------------
    "rate-limited": (
        "api",
        None,
        "You reached a rate limit; the message names which, and its window.",
        "Wait for the Retry-After header's seconds. GET /info.json gives the limits in force.",
    ),
    "record": (
        "gate",
        None,
        "A QA record cannot be written or read as evidence (curator QA tooling); the message "
        "says why.",
        "Curators: fix what the message names.",
    ),
    "record-invalid": (
        "both",
        None,
        "A record does not validate against its schema, or is not parseable YAML or JSON.",
        "Fix the field the message names; get_schema gives the record's shape.",
    ),
    "record-not-head": (
        "both",
        None,
        "A gloss or explainer supersedes a version that is not the current head of a chain of "
        "its own subject: one already superseded, withdrawn, of another file or proof, or not "
        "on the record (F20-R6, F21-R13, D-3 v3.31); or an explanation's supersedes is not the "
        "head of its target's chain, null exactly when the chain is empty (F38-R3, D-3 v3.54).",
        "Supersede the head the message names (opn-gate gloss revise writes it), or set "
        "supersedes to null to start a chain of your own.",
    ),
    "record-name-taken": (
        "api",
        None,
        "Another request is opening, or an open pull request (named) already adds, the file "
        "this record would add.",
        "For a <timestamp>-<pseudonym> file, send it again after Retry-After: a second later its "
        "name is its own. For a file named by its content or numbered, wait for the named pull "
        "request to merge or be withdrawn, or change the text.",
    ),
    "relation-axiom": (
        "both",
        9,
        "A variant's relation proof rests on axioms outside the allowlist.",
        "Prove the relation without them.",
    ),
    "registration-attestation-mismatch": (
        "both",
        None,
        "The registration's proof.attestation is not a passing attestation of proof.node: it "
        "attests another node, its verdict is not pass, or the file does not read.",
        "Name the attestation of the merge that proved the node (attestations/<n>.json, the "
        "number get_submission shows for that merge) with verdict pass.",
    ),
    "registration-attestation-unknown": (
        "both",
        None,
        "No attestations/<n>.json on the graph carries the number the registration names.",
        "Name the attestation of the merge that proved the node (get_submission shows its number "
        "once merged); a merge whose products are still rendering has none yet.",
    ),
    "registration-commit-unknown": (
        "gate",
        None,
        "The registration's graph_commit is not in the graph's history.",
        "Name the commit the wrapper was exported from, as its opn-export.json records it.",
    ),
    "registration-name": (
        "gate",
        None,
        "A registration record is registrations/<date>-<n>.yaml: the date it was filed and a "
        "number from 1.",
        "Name the file YYYY-MM-DD-<n>.yaml; POST /registrations chooses the name for you.",
    ),
    "registration-not-curator": (
        "gate",
        None,
        "The registration's submitted_by is neither a listed curator nor an active steward of the "
        "target (F25-R5).",
        "A registration is a curator's or steward's record (D-10 v3.37): ask one of them, or "
        "become the problem's steward first.",
    ),
    "registration-not-opener": (
        "gate",
        None,
        "A hand-opened registration's submitted_by is not the GitHub login that opened the pull "
        "request.",
        "Open it from the login submitted_by names, or send it through POST /registrations, which "
        "writes submitted_by from your sign-in.",
    ),
    "registration-proof-unknown": (
        "both",
        None,
        "The registration's proof.node is not a node of the target it is filed under.",
        "Name the node whose merged proof was exported (get_target lists the target's nodes).",
    ),
    "review-exists": (
        "api",
        None,
        "The target has a review already, merged on the graph or opened in a pull request of the "
        "service's that may still merge; a target has one review per root version (F26-R1).",
        "Submit to the review that exists (POST /reviews/<id>/candidates, MCP submit_candidate). "
        "A D-8 revision of the root is what opens a new one.",
    ),
    "review-incomplete": (
        "gate",
        9,
        "The proof would settle the target's root, and the target's formalization review is not "
        "complete: a question waits, more than one reading survives, or the grade is below "
        "screened-and-signed; no recorded catalog evidence scores five or more (D-4 v3.39, "
        "F26-R12). Work that settles nothing never waits for the review.",
        "Read the review's state in the verdict and on the review page (GET /reviews/<id>, MCP "
        "get_review); answer or sign what waits if that is yours, then re-run the gate on the pull "
        "request once the review is complete.",
    ),
    "review-job-record": (
        "gate",
        None,
        "A pull request carries a review record only the gate's review job writes (an intent test, "
        "a question, a pair or an exhibit; F26-R13).",
        "Remove it; a pull request may add a candidate, an answer or a signature, and the job "
        "writes the rest from them.",
    ),
    "pair-proof-template-mismatch": (
        "gate",
        None,
        "A pair proof's file differs from its direction's template outside the two regions the "
        "contributor fills, the helper region and the proof region (F26-R8, F26-T16).",
        "Start again from the template list_open_pairs gives for the direction, and change only "
        "the lines between the two helper markers and the lines after the proof marker.",
    ),
    "pair-proof-forbidden": (
        "gate",
        None,
        "A pair proof's helper region holds something other than private theorem, lemma, def or "
        "abbrev declarations, or its proof region is empty, holds sorry, admit, set_option or "
        "native_decide, or has a line at column 0 (F26-R8, F26-T16).",
        "Keep helpers private and free of options and new axioms; write the proof as an indented "
        "tactic block that closes the goal.",
    ),
    "pair-proof-multiple": (
        "gate",
        None,
        "A pull request adds more than one pair-proof record; each settles one direction and is "
        "a pull request of its own (F26-R8, F26-T17).",
        "Open one pull request per direction.",
    ),
    "pair-proof-name": (
        "gate",
        None,
        "A pair-proof record's file name is not <a>--<b>--<direction>--<stamp>-<author>.yaml for "
        "its own a, b, direction, date and author, or its a is not the lexically smaller id "
        "(F26-R8, F26-T17).",
        "Name the pair as pair/v1 does (smaller id first, direction saying which way) and the "
        "file from the record's own fields; the service does both for you.",
    ),
    "pair-proof-not-author": (
        "gate",
        None,
        "A pair-proof record names an author who is not the one the pull request acts for: its "
        "opener, or the signed-in identity when the service opened it (F26-R8, F18-Q7).",
        "File it through the service, which writes the author from your token, or open it "
        "under your own identity.",
    ),
    "pair-proof-no-review": (
        "gate",
        None,
        "A pair-proof record is filed under a target with no formalization review, so there is "
        "no pair to settle (F26-R8).",
        "Read the target's open pairs (list_open_pairs) and file against one of those.",
    ),
    "pair-candidate-unknown": (
        "gate",
        None,
        "A pair-proof record names a candidate the target's review does not hold, or whose Lean "
        "file is missing (F26-R8, F26-T17).",
        "Copy a and b from list_open_pairs.",
    ),
    "pair-candidate-mismatch": (
        "gate",
        None,
        "A pair-proof record's statement_hashes are not the candidates' statement_hash on "
        "record, so it is not bound to the texts it says it settles (F26-R8, F26-T17).",
        "Copy both hashes from the candidates' records (list_open_pairs carries them).",
    ),
    "pair-candidate-not-surviving": (
        "both",
        None,
        "A pair-proof record names a candidate that is discarded, returned or not yet compiled "
        "by the review job; only a pair of surviving candidates has directions to settle "
        "(F26-R8).",
        "Choose an open pair between surviving candidates (list_open_pairs).",
    ),
    "pair-not-open": (
        "both",
        None,
        "A pair-proof record settles a direction that is not open on the pair record in force: "
        "the job has not compared the pair, or the direction is already proved or refuted "
        "(F26-R8).",
        "Only an open direction takes a pair proof; read list_open_pairs again.",
    ),
    "pair-proof-settled": (
        "both",
        None,
        "An earlier merged pair-proof record already settles the same direction at the same "
        "statement hashes; the review job writes the pair from it (F26-R8, F26-T17).",
        "Choose another open direction.",
    ),
    "pair-proof-kind": (
        "gate",
        None,
        "A pair-proof record's kind and case do not fit its direction: a proof names no instance, "
        "a refutation names a natural number n, a closed direction cannot be refuted, and the "
        "claims' shapes must be ones the review compares (F26-R8, F26-T16).",
        "For a proof set case to null; for a refutation give case.n, and only between indexed "
        "claims.",
    ),
    "pair-proof-elaboration": (
        "both",
        None,
        "A pair proof's filled template does not elaborate: Lean reported an error, or left no "
        "compiled module (F26-R8, F26-T17).",
        "Run the file through POST /check (or lean) and fix the first error in the helper or "
        "proof region; the rest of the file is the gate's and elaborates as written.",
    ),
    "pair-proof-sorry": (
        "both",
        None,
        "A pair proof elaborates only with sorry, reported by Lean or found among its theorem's "
        "axioms (sorryAx), for example through a helper (F26-R8, F26-T17).",
        "Prove every helper and the direction outright; a settled direction is a whole proof.",
    ),
    "pair-proof-axiom": (
        "both",
        None,
        "A pair proof's theorem depends on an axiom other than propext, Classical.choice and "
        "Quot.sound, native_decide's Lean.ofReduceBool among them (F26-R8, F26-T17).",
        "Replace native_decide with decide or a kernel proof, and drop whatever introduced the "
        "named axiom; the details list each one.",
    ),
    "pair-proof-degenerate": (
        "both",
        None,
        "A pair proof still proves with its hypothesis cleared right after the gate's intro, so "
        "it never uses the first claim, and the degenerate guard refuses it as a proof of the "
        "direction (F26-R7, R8, F26-T17).",
        "A proof of the direction must use the first claim. If the second claim holds outright, "
        "say so to the review's curator or steward rather than filing it as a pair proof.",
    ),
    "pair-proof-replay": (
        "gate",
        None,
        "The kernel replay rejected a pair proof's compiled module: something in it was added "
        "to the environment without passing the kernel (F26-R8, F26-T17).",
        "Remove the metaprogramming that adds declarations by hand; write ordinary helpers and "
        "tactics.",
    ),
    "pair-proof-meaning": (
        "gate",
        None,
        "A pair proof's theorem, or a candidate declaration its type reaches, compiled to "
        "something other than the gate's own unfilled template: code in a region changed what "
        "the gate-written text means (F26-R8, F26-T17).",
        "Keep the regions to helpers and tactics that do not change the environment the "
        "template's declarations were compiled in.",
    ),
    "pair-proof-unchecked": (
        "gate",
        None,
        "A pair proof could not be checked: a call timed out or was killed, the toolchain or a "
        "metaprogram gave no verdict, or the direction's own template did not build. Nothing "
        "was decided, and the gate does not accept what it could not check (F26-R8, F26-T17).",
        "Try again later; a proof that needs more than the budget can be split into helpers. "
        "If the template itself does not build, tell the review's curator.",
    ),
    # F26-T19 (R8): a pair proof submitted through the service, refused before anything opens
    "pair-unknown": (
        "api",
        None,
        "No pair record names the two candidates: the review job has not compared them yet "
        "(F26-R13).",
        "Wait for the review job's next run, or take a direction list_open_pairs lists.",
    ),
    "pair-proof-pending": (
        "api",
        None,
        "A pull request of the service's already settles this direction and may still merge.",
        "Watch it with get_submission; if it closes unmerged, submit again.",
    ),
    "pair-proof-no-template": (
        "api",
        None,
        "The direction cannot take the kind asked: a proof needs two claims of the same shape the "
        "review compares, a refutation two indexed claims (an instance n); or a candidate's Lean "
        "cannot be read as the job reads it (F26-T16).",
        "Read the direction's template_note and refutation in list_open_pairs and submit the kind "
        "it can take.",
    ),
    "pair-proof-not-prechecked": (
        "api",
        None,
        "A precheck was asked for artifact_type pair-proof; a pair proof is not a node artifact "
        "and has no precheck.",
        "Submit it directly with submit_proof (POST /submissions), artifact_type pair-proof, a "
        "pair and the filled lean: it is checked on submission. Iterate with check_lean.",
    ),
    "review-not-intent-signer": (
        "api",
        None,
        "The login is not the review's intent signer: the proposer the opening names, or, for a "
        "review the network, a steward or a curator opened, an active steward of the target "
        "(F26-R9; D-9 v3.39). Only the intent signer answers a question. The message says who it "
        "is, or that the target has no steward yet (F26-Q5).",
        "Leave the question to the intent signer; if the target has none, a steward is what it "
        "needs (POST /stewards).",
    ),
    "review-not-signer": (
        "api",
        None,
        "The login may not sign in the role it chose: intent is the intent signer's alone, and "
        "the intent signer cannot also be the independent signer (F26-R9).",
        "Sign in the role you hold, or leave the slot to the person who does.",
    ),
    "review-opener-not-allowed": (
        "both",
        None,
        "The role the review was opened in may not open one: policy.json's `review_openers` does "
        "not list it (F26-R2; the default lists proposer, steward and curator), or, at the "
        "service, the login holds no role that may (curator, active steward, or the proposer "
        "saying role: proposer) or claimed one it does not hold. The details name the roles "
        "allowed.",
        "Ask one of the listed roles to open it (a curator, a steward of the target, or, if you "
        "proposed the problem, send role: proposer), or change the setting by a curator pull "
        "request on policy.json, dated with its reason.",
    ),
    "review-question-answered": (
        "api",
        None,
        "The question is answered already: an answer record on the graph names it, or a pull "
        "request of the service's that may still merge does (F26-R7).",
        "Nothing to do; the answer becomes an intent test at the next run. To change an answer, "
        "ask the review for a new question through a send-back signature.",
    ),
    "review-question-unknown": (
        "api",
        None,
        "The review has no question with that id.",
        "Name a waiting question: GET /reviews/<id>/questions (MCP list_review_questions) lists "
        "them.",
    ),
    "review-signer-wrote-candidate": (
        "api",
        None,
        "The login authored a candidate on the record, by pseudonym or by login, and the "
        "independent signer wrote no candidate (F26-R9). The details name the candidates.",
        "Leave the independent slot to someone who wrote no candidate.",
    ),
    "review-target-mismatch": (
        "gate",
        None,
        "A review record names a target other than the one it sits under (F26-R1).",
        "Set the record's target to the directory's target id.",
    ),
    "registration-target-mismatch": (
        "gate",
        None,
        "The registration record's target is not the target directory it sits under.",
        "File it under targets/<target>/registrations/ of the target it names; POST /registrations "
        "does.",
    ),
    "review-unknown": (
        "api",
        None,
        "The target has no review on the graph, so there is nothing to submit a candidate, an "
        "answer or a signature to, and nothing to read.",
        "Open one with POST /reviews if your role allows (curator, steward of the target, or the "
        "proposer), or wait for the network's background review of the target (F26-R2).",
    ),
    "relation-decl": (
        "both",
        9,
        "Relation.lean declares the wrong theorem.",
        "Declare the one relation theorem the message names.",
    ),
    "relation-direction": (
        "both",
        9,
        "A variant's relation proof proves the implication the wrong way round for its label.",
        "A `resolves` variant proves variant → root; a `partial` one proves root → variant; "
        "a `refutes` one proves variant → ¬root (v3.46). "
        "Prove the one the message names.",
    ),
    "relation-elaboration": (
        "both",
        9,
        "A variant's relation proof does not elaborate.",
        "Fix the Lean errors in the message; POST /check checks it first.",
    ),
    "relation-invalid": (
        "api",
        None,
        "relation is not one of the accepted labels.",
        "Send one of the labels the message lists.",
    ),
    "relation-not-a-variant": (
        "gate",
        9,
        "Relation.lean belongs to variants only, and this node is not one.",
        "Remove Relation.lean, or propose the node as a variant.",
    ),
    "relation-program-unreadable": (
        "api",
        None,
        "The service's copy of the relation checker is missing or unreadable.",
        "Nothing for you to fix; report it. Admission still checks the relation on the pull "
        "request.",
    ),
    "relation-proof-required": (
        "api",
        None,
        "A variant whose label claims an implication needs a relation_proof.",
        "Send relation_proof: a Lean proof of the implication the message names.",
    ),
    "relation-root-context": (
        "gate",
        9,
        "The root's context does not elaborate, so the root's statement cannot be read to check "
        "the relation.",
        "Report it to the curators.",
    ),
    "relation-root-invalid": (
        "gate",
        9,
        "The target's root node does not load.",
        "Report it to the curators.",
    ),
    "relation-root-unknown": (
        "gate",
        9,
        "The target's root is not known, so there is nothing to relate the variant to.",
        "Report it to the curators; a target declares its root.",
    ),
    "relation-sorry": (
        "both",
        9,
        "The relation proof uses sorry, so the implication is claimed, not proved.",
        "Finish the relation proof, or propose the variant with a label that claims no "
        "implication.",
    ),
    "relation-unlabelled": (
        "gate",
        9,
        "Relation.lean is present but claims nothing.",
        "Add a `-- relation: partial`, `-- relation: resolves` or `-- relation: refutes` line, "
        "or drop the file.",
    ),
    "relation_proof-invalid": (
        "api",
        None,
        "relation_proof is not the text of a Lean file.",
        "Send relation_proof as a string holding the Lean file's text.",
    ),
    "require-hazards-preflight-invalid": (
        "api",
        None,
        "The flag asking for a hazard pre-flight is not true or false.",
        "Send it as a boolean, or leave it out.",
    ),
    "row-incoherent": (
        "gate",
        None,
        "A QA row contradicts itself (an exhibit without a finding, or the reverse).",
        "Curators: fix the row the message names.",
    ),
    # --- s ------------------------------------------------------------------------------------
    "section-duplicate": (
        "gate",
        None,
        "An explainer has two sections with the same key: the same set of outline steps named in "
        "two headings, or two unanchored sections beside anchored ones (F21-R11, Q8).",
        "Give each set of steps one section: merge the two, or name different steps; keep one "
        "unanchored overview section.",
    ),
    "service-error": (
        "api",
        None,
        "A service route an MCP tool called refused without naming a code.",
        "Read the message and status; call the plain route (list_routes) to see its full answer.",
    ),
    "signature-invalid": (
        "gate",
        None,
        "An explainer signature does not verify under the record's key.",
        "Sign again with the key the record names.",
    ),
    "signature-section-unknown": (
        "gate",
        None,
        "A gloss or explainer signature approves a section the signed version does not have "
        "(F21-R13): a gloss is one section, whole; an explainer's are overview and steps: keys.",
        "Name only sections the version has (its keys are in glosses.json), or omit sections to "
        "approve them all.",
    ),
    "signature-name": (
        "gate",
        None,
        "An explainer signature's file is named for a different explainer than it signs.",
        "Name the signature file after the explainer it signs.",
    ),
    "signature-node": (
        "gate",
        None,
        "An explainer signature names a different node from the one it sits under.",
        "File the signature under the node it signs.",
    ),
    "signer-unlisted": (
        "gate",
        None,
        "The signer is neither an active steward of the target nor a listed curator.",
        "At Stage 0 only a steward or a curator signs; ask one.",
    ),
    "state-invalid": (
        "api",
        None,
        "The GitHub sign-in's state is unknown, used or expired.",
        "Start the sign-in again from GET /auth/github/start.",
    ),
    "statement-axiom": (
        "gate",
        5,
        "The proposed statement rests on axioms outside the allowlist.",
        "Remove whatever brings them in (a sorry in a definition shows as sorryAx).",
    ),
    "statement-axioms-unreadable": (
        "gate",
        5,
        "The gate could not read the statement's axioms.",
        "Check the statement elaborates; if it does, report the verdict.",
    ),
    "statement-command-forbidden": (
        "both",
        2,
        "A Statement.lean or Context.lean holds a command other than its imports, open, "
        "namespace and end lines, doc comments and sorry-bodied theorems: an attribute, "
        "instance, notation, set_option, #eval, initialize and the like. The checks import "
        "these files as modules of record, so nothing in them may run or change meaning "
        "(D-3 v3.28). The message names the file, the line and the command.",
        "Delete the command the message names. State any definition the statement needs in the "
        "target's defs/ through its curators, and write the theorem without attributes or "
        "modifiers.",
    ),
    "statement-elaboration": (
        "gate",
        5,
        "The proposed Statement.lean does not elaborate.",
        "Fix the Lean errors; POST /check with the statement's text shows them first.",
    ),
    "statement-fails": (
        "api",
        None,
        "The hosted fast checker found Lean errors in the proposed statement, which admission "
        "would refuse; nothing was opened.",
        "Fix the statement's errors (check it with POST /check) and propose it again.",
    ),
    "statement-hash": (
        "gate",
        2,
        "Statement.lean does not hash to META.yaml's statement-hash: the statement was changed.",
        "Never edit Statement.lean; restore it from the graph. A correction is a revision "
        "request (POST /revision-requests).",
    ),
    "statement-invalid": (
        "api",
        None,
        "statement is not the text of a Lean file.",
        "Send statement as a string holding the Lean file's text.",
    ),
    "statement-meaning-changed": (
        "gate",
        4,
        "With the artifact's use lines, its text states a different proposition from the node's "
        "own statement.",
        "Remove the use line that changes the meaning (an instance, a notation or a clashing "
        "name); a use may only add names to prove with.",
    ),
    "statement-meaning-unreadable": (
        "gate",
        4,
        "The gate could not compare the artifact's statement with the node's.",
        "Check the artifact elaborates; if it does, report the verdict.",
    ),
    "statement-missing": (
        "api",
        None,
        "statement is required on this route.",
        "Send statement: the Lean text of the statement you propose.",
    ),
    "statement-not-used": (
        "api",
        None,
        "statement is read in modes witness and hazards only.",
        "Check a statement's text as content in mode check, or switch mode.",
    ),
    "statement-shape": (
        "gate",
        2,
        "Statement.lean must declare exactly one theorem, with sorry as its body.",
        "Keep one sorry-bodied theorem in the file.",
    ),
    "statement-unparsable": (
        "api",
        None,
        "A node's Statement.lean in the graph has no single sorry-bodied theorem.",
        "Report the node to the curators.",
    ),
    "statement-with-node": (
        "api",
        None,
        "Both node_id and statement were sent; a node's statement is its own.",
        "Send one of them.",
    ),
    "step-order": (
        "gate",
        None,
        "A gate step ran without the steps it needs having passed; the earlier failure is the "
        "real one.",
        "Read the first failing step in the verdict and fix that.",
    ),
    "steward-admission": (
        "gate",
        None,
        "A steward record's admitted_by disagrees with policy.json's steward_admission: under "
        "open it must be self; under reviewed, a curator listed in curators.json.",
        "Under open, file the record as self-admitted; under reviewed, a listed curator names "
        "themselves in admitted_by and merges it.",
    ),
    "steward-cap": (
        "both",
        None,
        "The commitment would take its login over steward_cap unlapsed stewardships of other "
        "targets (policy.json).",
        "Step down from another target first, or wait until one lapses.",
    ),
    "steward-invitation": (
        "gate",
        None,
        "A commitment admitted by motion:<n> names a motion that does not exist, is not an "
        "invitation of this login, or has not passed.",
        "Wait until the invitation naming you has passed, then accept it with its number.",
    ),
    "steward-invitation-required": (
        "gate",
        None,
        "A self-admitted commitment on a target that already has a panel: every later steward "
        "comes by invitation or by a curator.",
        "Ask a steward of the target to open an invitation for you, or a curator to admit you.",
    ),
    "steward-key": (
        "gate",
        None,
        "A steward's step-down is signed with a different key from the one they committed with.",
        "Sign the step-down with the commitment's key.",
    ),
    "steward-login": (
        "gate",
        None,
        "The steward record's login is not a GitHub login.",
        "Use the steward's GitHub login.",
    ),
    "steward-name": (
        "gate",
        None,
        "A steward record is not named stewards/<n>.yaml, numbered.",
        "Name it with the next number.",
    ),
    "steward-not-active": (
        "both",
        None,
        "A step-down names someone with no counting commitment to step down from.",
        "Only an active steward steps down.",
    ),
    "steward-sentence": (
        "gate",
        None,
        "The steward record's sentence is not the fixed one for its action.",
        "Copy the commitment or step-down sentence exactly from the guide.",
    ),
    "steward-signature": (
        "gate",
        None,
        "The steward record's signature does not verify under its key, or a record made "
        "through the site carries a key other than the graph's keys/approval.pub.",
        "Sign again with the key the record names; a site record is made by the service.",
    ),
    "steward-target": (
        "gate",
        None,
        "The steward record names a different target from the directory it sits in.",
        "File it under the target it names.",
    ),
    "steward-uncurated": (
        "gate",
        None,
        "A steward commits to a curated target, and this one has no target.yaml.",
        "Wait for the target's intake to merge.",
    ),
    "stmt-ref-invalid": (
        "api",
        None,
        "stmt_ref is not a node id or <target>/defs/<file>.lean.",
        "Send the node id, or the defs/ path, of the statement the record is about.",
    ),
    "stmt-ref-missing": ("api", None, "stmt_ref is required.", "Send stmt_ref."),
    "stmt-ref-unknown": (
        "api",
        None,
        "stmt_ref names a file the graph does not have.",
        "Name an existing node or defs/ file.",
    ),
    "subject-invalid": (
        "api",
        None,
        "POST /glosses's subject is not one the route takes: an object of kind, node_id, "
        "target_id, module, proof and lean_hash, its kind a statement, witness, relation, "
        "definition, partial, alternate or proof, an explainer's naming the artifact's hash "
        "(F20-R10); or a gloss's subject with words that name outline steps, which only an "
        "explainer reads (F22-T29).",
        "Send {kind, node_id} for a node's Lean file, {kind: definition, target_id, module} for a "
        "definition module, {kind: partial, node_id, module} for a partial's route words, or "
        "{kind, node_id, proof} for an explainer, kind as list_words_needed's row gives it and "
        "proof the row's lean_hash; the author is your token's identity and is never sent.",
    ),
    "submission-id-invalid": (
        "api",
        None,
        "The submission id is neither a ULID the service issued nor a pull-request number.",
        "Use the id POST /submissions answered, or the pull-request number.",
    ),
    "submission-merged": (
        "api",
        None,
        "The pull request has merged; a merged submission is part of the record and cannot be "
        "withdrawn.",
        "To correct it, file a revision request or a defect claim.",
    ),
    "submission-unknown": (
        "api",
        None,
        "The id is neither a pull request the service opened nor one the graph has attested.",
        "Check the id against GET /submissions.json (MCP list_submissions).",
    ),
    # --- t ------------------------------------------------------------------------------------
    "target-id-invalid": (
        "api",
        None,
        "target_id is not a valid target id.",
        "Send an id matching ^[a-z0-9][a-z0-9-]*$, as list_targets spells it.",
    ),
    "target-id-missing": ("api", None, "target_id is required on this route.", "Send target_id."),
    "target-id-required": (
        "api",
        None,
        "POST /check needs to know the target.",
        "Send target_id, or a node_id and the node's own target is used.",
    ),
    "target-unknown": (
        "api",
        None,
        "The id is not a target of this graph.",
        "Use an id from list_targets (targets/index.json).",
    ),
    "text-missing": ("api", None, "text is required.", "Send text."),
    "timeout": (
        "gate",
        None,
        "A step exceeded its wall-clock cap.",
        "Make the proof cheaper (name lemmas instead of searching, split heavy steps); the "
        "gate-spec's step caps are fixed.",
    ),
    "token-expired": (
        "api",
        None,
        "The write token lapsed after a long stretch without use: 180 days at the pilot "
        "(OPN_API_TOKEN_IDLE_DAYS); a token in use never lapses (D-19 v3.29).",
        "A GitHub identity proves the same login again (GET /auth/github/start, then POST /tokens "
        "with the same pseudonym) for a new token. A tutorial identity has no second proof yet, "
        "so it is gone: earn a new one through the tutorial.",
    ),
    "too-many-holes": (
        "gate",
        4,
        "The partial has more holes than the cap allows.",
        "Prove more inside the assembly, or decompose in stages.",
    ),
    "tool-unknown": (
        "api",
        None,
        "The MCP server has no tool by that name.",
        "Call tools/list for the tool names: search, read and write (or the named tools at "
        "/mcp?surface=v1).",
    ),
    # F09-T78 (D-28 v3.50): the three-tool surface.
    "operation-unknown": (
        "api",
        None,
        "The MCP server has no operation by that name.",
        "Call search with what you want to do, or with no arguments for every operation.",
    ),
    "operation-kind-mismatch": (
        "api",
        None,
        "A write operation was called through read, or a read operation through write.",
        "Call it through the tool its kind names (search gives each operation's kind).",
    ),
    "toolchain-missing": (
        "gate",
        1,
        "The pinned Lean toolchain (or Mathlib) is not installed where the gate runs.",
        "Install it with $NETWORK/gate/scripts/install-toolchain.sh, or use the devcontainer.",
    ),
    "tooling-invalid": (
        "api",
        None,
        "The tooling field is not a string.",
        "Send model_and_tooling (or tooling) as a short string naming what you used.",
    ),
    "ttl-above-cap": (
        "api",
        None,
        "ttl_hours is above the published cap.",
        "Ask for at most the cap the message names.",
    ),
    "ttl-invalid": (
        "api",
        None,
        "ttl_hours is not a positive integer.",
        "Send a whole number of hours.",
    ),
    # --- u ------------------------------------------------------------------------------------
    "unauthenticated": (
        "api",
        None,
        "This route or tool needs a bearer token and none was sent.",
        "Send `Authorization: Bearer <token>`; the guide's token section says how to get one "
        "without an account.",
    ),
    "undeclared-dependency": (
        "gate",
        8,
        "The proof uses a theorem from another node that META.yaml does not declare as a "
        "dependency.",
        "Prove it without that node, or declare a use line for that node's merged proof.",
    ),
    "unexpected-error": (
        "gate",
        None,
        "The gate raised an error it did not expect.",
        "Report the verdict with its details; it is the gate's failure, not the proof's.",
    ),
    "unknown-field": (
        "api",
        None,
        "The request has fields this route does not accept.",
        "Send only the fields the message lists.",
    ),
    "unknown-task": (
        "api",
        None,
        "A direct invocation of the service's function named a scheduled task it does not run "
        "(F26-Q17); only `review-notice` exists. A direct invocation reaches the function only "
        "through IAM, never through the public route.",
        'Invoke it with {"opn_task": "review-notice"}, as review-notice.yml does.',
    ),
    "unparseable": (
        "api",
        None,
        "A graph file an MCP read tool fetched is not a record it can parse.",
        "Read the raw file instead; report it to the curators.",
    ),
    "upstream-unavailable": (
        "api",
        None,
        "The hosted fast checker did not answer.",
        "Retry shortly, or use POST /precheck, which does not depend on it.",
    ),
    "use-ancestor": (
        "gate",
        2,
        "The proof uses a node that itself rests on this node, so the statement graph would wait "
        "on itself.",
        "Prove the node from what lies beside or below it, never from a node it was written to "
        "help prove.",
    ),
    "use-duplicate": (
        "gate",
        2,
        "The header imports the same module twice, or a module the statement already imports.",
        "Name each used module once.",
    ),
    "use-redundant": (
        "gate",
        2,
        "The used node is already a dependency, reached through the node's Context.",
        "Remove the use line; the dependency's theorem is already available.",
    ),
    "use-self": ("gate", 2, "The proof uses its own node's proof.", "Remove the use line."),
    "use-superseded": (
        "gate",
        2,
        "The used node has been replaced by a revision.",
        "Use the successor's proof (the message names it).",
    ),
    "use-unknown-defs": (
        "gate",
        2,
        "The proof uses a definition module the target does not have.",
        "Use only definitions already on the graph; a new definition is a curator's pull request.",
    ),
    "use-unknown-node": (
        "gate",
        2,
        "The proof uses a node that does not exist in the target.",
        "Use only nodes of the target; get_target lists them.",
    ),
    "use-unproved": (
        "gate",
        2,
        "The proof uses a node that has no merged proof.",
        "Wait for that node's Proof.lean to merge, or prove without it.",
    ),
    "use-unused": (
        "gate",
        8,
        "The header declares a use the proof term does not make.",
        "Remove the unused use line.",
    ),
    "used-constants": (
        "gate",
        None,
        "The gate could not list the constants a QA subject uses (curator QA tooling).",
        "Curators: check the subject elaborates and run the QA step again.",
    ),
    # --- v ------------------------------------------------------------------------------------
    "vacuity-submission": (
        "gate",
        2,
        "Not an error: Proof.lean declares a vacuity certificate, and step 4 checks its type.",
        "Nothing to do.",
    ),
    # --- w ------------------------------------------------------------------------------------
    "waiver-invalid": (
        "gate",
        5,
        "The native_decide waiver file does not validate against its schema.",
        "Fix the waiver file the message names, or replace native_decide with `decide +kernel` "
        "and drop the waiver.",
    ),
    "waiver-unapproved": (
        "gate",
        None,
        "The proof merged using native_decide under a waiver, but no approving review names the "
        "waiver.",
        "The reviewer adds the line the message gives to their approval.",
    ),
    "waiver-unneeded": (
        "gate",
        5,
        "A waiver file is present but the proof does not use native_decide.",
        "Remove the waiver file.",
    ),
    "withdraw-failed": (
        "api",
        None,
        "The pull request could not be closed; it is still open.",
        "Retry shortly.",
    ),
    "withdrawal-unknown-record": (
        "gate",
        None,
        "A withdrawal names a record that is not a valid status record or defect claim of the "
        "withdrawal's own node, nor a gloss or explainer version beside it (F08-T31, D-18 v3.27; "
        "F20-R7).",
        "Name the record as status/<file>, defects/<file>, gloss/<hash>.md or "
        "explainer/<hash>.md of the node (or, for a definition gloss, the target) the withdrawal "
        "is filed under, as it stands on main, and open the pull request again.",
    ),
    "withdrawal-unauthorized": (
        "gate",
        None,
        "A gloss or explainer version is withdrawn by someone who is neither its author, an "
        "active steward of the target nor a listed curator (F20-R7, D-3 v3.30).",
        "Ask the version's author, a steward of the target or a curator to withdraw it, or file a "
        "chain of your own.",
    ),
    "vote-date": (
        "gate",
        None,
        "A vote is dated more than one day from the gate's own day, so it could be written into a"
        " closed window (F24-R10).",
        "Date the vote today (UTC); the service does this for you.",
    ),
    "vote-motion-unknown": (
        "gate",
        None,
        "The vote names a motion the target does not have.",
        "Name the motion's number, from targets/<id>/motions/<n>.yaml.",
    ),
    "vote-name": (
        "gate",
        None,
        "A vote is not named votes/<n>.yaml, numbered.",
        "Name it with the next number.",
    ),
    "vote-not-member": (
        "gate",
        None,
        "The voter was not on the target's panel on the motion's date, and is no curator whose "
        "vote counts on it.",
        "Only the panel as it stood when the motion opened votes on it.",
    ),
    "vote-signature": (
        "gate",
        None,
        "The vote's signature does not verify under its key, or a record made through the site "
        "carries a key other than the graph's keys/approval.pub.",
        "Sign again with the key the record names; a site record is made by the service.",
    ),
    "vote-target": (
        "gate",
        None,
        "The vote names a different target from the directory it sits in.",
        "File it under the target it names.",
    ),
    "vote-window": (
        "gate",
        None,
        "The vote is dated outside its motion's window: before the motion, or after it closed "
        "under the motion's own settings.",
        "Vote while the motion is open; a closed motion is decided.",
    ),
    "witness-axiom": (
        "both",
        7,
        "Witness.lean rests on axioms outside the allowlist.",
        "Build the witness without them.",
    ),
    "witness-completion-unverified": (
        "gate",
        None,
        "Whether the witness slot was still open is a fact about the base commit, which this "
        "check was not given.",
        "Run the check with the base commit (the pull request's own gate run has it).",
    ),
    "witness-elaboration": (
        "gate",
        7,
        "Witness.lean does not elaborate.",
        "Fix the Lean errors; POST /check mode witness shows the expected type and the errors "
        "first.",
    ),
    "witness-fails": (
        "api",
        None,
        "The witness has the type step 7 wants but does not compile on the hosted checker; "
        "nothing was opened.",
        "Fix the errors (POST /check mode witness) and send it again.",
    ),
    "witness-filled": (
        "gate",
        None,
        "The node already has a real witness, and a witness is immutable once it is real.",
        "Nothing to add; a different witness is a different node.",
    ),
    "witness-invalid": (
        "api",
        None,
        "witness is not the text of a Lean file.",
        "Send witness as a string holding the Lean file's text.",
    ),
    "witness-missing": (
        "both",
        7,
        "The node has no Witness.lean, or the request sent no witness.",
        "Supply the witness: POST /proposals/witness (MCP propose_witness) for an open slot.",
    ),
    "witness-not-a-hole": (
        "gate",
        None,
        "Only a hole's witness slot is filled in after the node exists; any other witness is "
        "immutable.",
        "Nothing to add here; propose a new node if the statement needs a different witness.",
    ),
    "witness-not-missing": (
        "api",
        None,
        "The node's witness slot is not open; only a hole blocked for want of a witness takes one.",
        "Check the node's status and cause with get_node.",
    ),
    "witness-program-unreadable": (
        "api",
        None,
        "The service's copy of the witness-type program is missing or unreadable.",
        "Nothing for you to fix; report it. Step 7 still runs on the pull request.",
    ),
    "witness-shape": (
        "gate",
        7,
        "Witness.lean does not declare the one theorem named `witness`.",
        "Declare `theorem witness : <expected type>`; POST /check mode witness prints the "
        "expected type.",
    ),
    "witness-slot-open": (
        "gate",
        7,
        "Not an error: a revision of a hole carries the hole's unfilled witness slot and is "
        "admitted blocked until a witness is supplied.",
        "Supply the witness through POST /proposals/witness once it is admitted.",
    ),
    "witness-sorry": (
        "both",
        7,
        "Witness.lean rests on sorry, directly or through a Context declaration it uses.",
        "Finish the witness; a carried or proposed witness must be complete.",
    ),
    "witness-type-mismatch": (
        "both",
        7,
        "The witness's type is not the one the statement's hypotheses need.",
        "Make the witness's type exactly the expected type; POST /check mode witness prints it.",
    ),
    "writeup-date": (
        "gate",
        None,
        "A writeup/v2 act is dated more than one day from the gate's own day (F24-R10).",
        "Date the act today (UTC); the service does this for you.",
    ),
    "writeup-name": (
        "gate",
        None,
        "A write-up record is not named writeup/<n>.yaml, numbered.",
        "Name it with the next number.",
    ),
    "writeup-not-author": (
        "gate",
        None,
        "A write-up act after its record is signed by someone not among the record's authors.",
        "Only a listed author signs, posts, submits or withdraws a write-up; record a new write-"
        "up to change the authors.",
    ),
    "writeup-signature": (
        "gate",
        None,
        "The write-up record's signature does not verify under its key.",
        "Sign again with the key the record names.",
    ),
    "writeup-signed-twice": (
        "gate",
        None,
        "An author signs a write-up they have already signed (the record's own signer has signed "
        "by making it).",
        "Nothing to do: one signature per author is what counts.",
    ),
    "writeup-signer": (
        "gate",
        None,
        "The write-up's signer is neither an active steward of the target nor a listed curator.",
        "Have a steward or a curator sign it.",
    ),
    "writeup-target": (
        "gate",
        None,
        "The write-up record names a different target from the directory it sits in.",
        "File it under the target it names.",
    ),
    "writeup-unknown": (
        "both",
        None,
        "A writeup/v2 act names a write-up number that is not a write-up record of the target.",
        "Name the number of the write-up's record (its writeup/<n>.yaml with action record).",
    ),
    # --- y ------------------------------------------------------------------------------------
    "yaml-invalid": (
        "api",
        None,
        "The yaml field is not parseable YAML, or not a mapping.",
        "Send the record as a YAML mapping (or a JSON object).",
    ),
    "approval-key-missing": (
        "api",
        None,
        (
            "The service holds no approval signing key, so it cannot sign a steward record or an "
            "approval (F23)."
        ),
        (
            "Report it to the operator; nothing you send will change it. A steward with an SSH key"
            " can use opn-gate steward meanwhile."
        ),
    ),
    "github-login-required": (
        "api",
        None,
        (
            "Steward records and approvals are made as a GitHub login, and this identity was "
            "proved without one (F23-R8; D-32 v3.33)."
        ),
        (
            "Sign in with GitHub on the site, or prove a GitHub identity for a token (GET "
            "/auth/github/start)."
        ),
    ),
    "identity-revoked": (
        "api",
        None,
        "The operator revoked this identity's tokens, so it cannot sign in on the site.",
        "Ask the curators why; a revoked identity is not restored by signing in again.",
    ),
    "no-curator": (
        "api",
        None,
        "Steward admission is reviewed and curators.json lists no curator to name in admitted_by.",
        "Report it to the owner; a reviewed graph needs at least one curator.",
    ),
    "not-steward-or-curator": (
        "api",
        None,
        "Only an active steward of the target or a listed curator may do this: approve words "
        "(D-3 v3.33), confirm a literature status (D-25 v3.35), record a registration "
        "(D-10 v3.37) or shelve a statement (D-14 v3.47).",
        (
            "Become the problem's steward at /steward/<target>/, or ask one of its stewards or a "
            "curator to do it."
        ),
    ),
    "return-invalid": (
        "api",
        None,
        "The sign-in return address must be a path on the site itself, not a URL.",
        "Start sign-in from a page on the site, or pass return=/a/path/.",
    ),
    "site-origin-unset": (
        "api",
        None,
        (
            "The service does not know the site's origin, so it cannot return a browser to the "
            "site after sign-in."
        ),
        "Report it to the operator (OPN_API_SITE_ORIGIN).",
    ),
    # --- F31-R5, R6 (D-14 v3.47): shelving — the service's own refusals; node-shelved, node-root,
    # node-used and shelving-route-unknown are emitted by the gate and the api alike (source both)
    "already-shelved": (
        "api",
        None,
        "The row already says what this record would: the node is shelved by its own record, or "
        "every hole of the named route is already retired through it.",
        "Nothing to do; to change the cause, lift the shelving (action unshelved) and shelve "
        "again.",
    ),
    "not-shelved": (
        "api",
        None,
        "An unshelved record was sent for a node whose row carries no shelving at all (its own "
        "or inherited), so there is nothing to lift.",
        "Nothing to do; read `shelved` on the node's graph.json row before lifting one.",
    ),
    # --- F24-R8: the panel's routes refuse by name what the gate would refuse at the merge ---
    "already-signed": (
        "api",
        None,
        "This login has already signed the write-up; a second signature by the same author changes "
        "nothing (D-32 v3.34).",
        "Nothing to do: the write-up counts the signature already on the record.",
    ),
    "invitation-invalid": (
        "api",
        None,
        "The motion named in the commitment is not a passed invitation of this login: it does not "
        "exist, invites someone else, or is still open or failed (D-32 v3.34).",
        "Accept the invitation from the problem's page once it has passed; GET /session lists "
        "the invitations awaiting you.",
    ),
    "invitation-open": (
        "api",
        None,
        "That login already has an open invitation on this problem; a second is refused "
        "(D-32 v3.34).",
        "Vote on the open invitation instead, or wait for it to be decided.",
    ),
    "invitation-required": (
        "api",
        None,
        "The problem already has a steward panel, so a new steward joins only by an invitation "
        "the panel passed, never by their own word (D-32 v3.34).",
        "Ask a steward of the problem to open an invitation for you (POST /motions), then "
        "accept it with its motion number.",
    ),
    "invitee-already-member": (
        "api",
        None,
        "The login to be invited already sits on the problem's panel.",
        "Nothing to do.",
    ),
    "motion-decided": (
        "api",
        None,
        "The motion has already been decided (it passed at once, or its window closed), so no "
        "vote on it would count.",
        "Read the motion's state on the problem's row of targets/index.json.",
    ),
    "motion-unknown": (
        "api",
        None,
        "The problem has no motion with that number.",
        "Read the motions on the problem's page, or its row of targets/index.json.",
    ),
    "not-an-author": (
        "api",
        None,
        "Only a listed author of a write-up may sign it or record its arXiv, journal or "
        "withdrawal acts (D-32 v3.34).",
        "Ask an author to act, or record a new write-up that lists you.",
    ),
    "not-panel-member": (
        "api",
        None,
        "Only a member of the problem's steward panel (an active steward who has not lapsed) or "
        "a listed curator may open a motion (D-32 v3.34).",
        "Ask a steward of the problem to open it.",
    ),
    "voter-not-eligible": (
        "api",
        None,
        "The login was not on the problem's panel when the motion was opened (nor a curator "
        "counted in its place), so the gate would not read the vote (D-32 v3.34).",
        "Only the panel as it stood on the motion's date votes on it.",
    ),
    "window-closed": (
        "api",
        None,
        "The motion's voting window has closed; a vote now would not count (D-32 v3.34).",
        "Read the result on the problem's page.",
    ),
    "version-unknown": (
        "api",
        None,
        "No gloss or explainer version with that hash exists on the node or target.",
        "Read the version hash from the page or get_node, and approve a version that has merged.",
    ),
    # --- F35-T7 (D-37 v3.53): groupings, and the source text of the papers they anchor to -------
    "grouping-absent": (
        "both",
        None,
        "A grouping signature signs a grouping that is not under its target's groupings/ "
        "(F35-R10); the service answers 404 before it signs one.",
        "Sign a grouping that is on the record: the signature names it by the SHA-256 that is "
        "its file name.",
    ),
    "grouping-anchor-unresolved": (
        "gate",
        None,
        "A group's anchor names a \\label or a line range that the held source's main file does "
        "not contain, or anchors by label or lines to a document whose text is not held "
        "(F35-R9).",
        "Anchor to a \\label that is in the source's main file, or to a line range inside it "
        "(lines count from 1); a document cited only (source: null) takes a section and a page.",
    ),
    "grouping-group-empty": (
        "gate",
        None,
        "A group has no members, is no other group's parent, names no group that carries it and is "
        "not marked coverage: none (F35-R9; F36-R2).",
        "Give the group the nodes or declarations it holds, name the group that carries it in "
        "covered_by, or set coverage: none with the reason in why.",
    ),
    "grouping-invalid": (
        "gate",
        None,
        "A grouping is not a readable grouping/v2 record of the target it sits under, or two of "
        "its groups or documents share an id (F35-R8).",
        "Fix the field the message names; get_schema gives grouping/v2.",
    ),
    "grouping-leads-uncompared": (
        "gate",
        None,
        "No comparison of the grouping has as its member the node named in leads, the statement "
        "that opens the page (F36-R2).",
        "Compare that statement with the document: add a comparison whose member is the leads "
        "node, with relation equal when they say the same.",
    ),
    "grouping-member-twice": (
        "gate",
        None,
        "A node or declaration is in two groups neither of which is the other's ancestor; a "
        "module prefix counts as every declaration under it (F35-R9).",
        "Keep each node and declaration in one group, or make one of the two groups the "
        "other's parent.",
    ),
    "grouping-member-unknown": (
        "gate",
        None,
        "A member does not resolve: a node the target does not have, an import with no "
        "declaration index, a declaration that index does not list, or a module prefix matching "
        "no module of it (F35-R9).",
        "Name nodes by their id and declarations by their full Lean name as "
        "targets/<id>/imports/<name>/declarations.json lists them.",
    ),
    "grouping-parent-cycle": (
        "gate",
        None,
        "The parents of a group lead back to the group itself (F35-R9).",
        "Make the groups a forest: follow parent from any group and reach a group with parent "
        "null.",
    ),
    "grouping-parent-unknown": (
        "gate",
        None,
        "A group names a parent that is not a group of the same record (F35-R9).",
        "Set parent to the id of another group of the record, or to null.",
    ),
    "grouping-quote-forbidden": (
        "gate",
        None,
        "A group quotes a document whose text may not be quoted: it is cited only (source: "
        "null), or held under no listed licence and no recorded permission (F35-R9, R11).",
        "Drop the quote and anchor by section and page; or have a curator hold the source "
        "under its licence or the author's recorded permission, and name it in the document's "
        "source.",
    ),
    "grouping-quote-unresolved": (
        "gate",
        None,
        "A quoted phrase is not in the held source at its anchor: within the anchor's lines "
        "when it names lines, anywhere in the main file otherwise (F35-R9).",
        "Copy the phrase from the source's main file exactly; runs of white space are compared "
        "as one space.",
    ),
    "grouping-reference-unknown": (
        "gate",
        None,
        "An anchor names a document, or a difference names a group, that the record does not "
        "list (F35-R9).",
        "Use the id of an entry of the record's own documents or groups.",
    ),
    "grouping-source-unknown": (
        "gate",
        None,
        "A document names a source that is not held on the target (targets/<id>/sources/"
        "<sha256>/source.yaml) (F35-R9, R11).",
        "Name the sha256 of a source a curator has added, or set the document's source to null "
        "and anchor by section and page.",
    ),
    "grouping-superseded": (
        "gate",
        None,
        "A grouping supersedes one that another grouping already supersedes (F35-R9).",
        "Supersede the newer record the message names, or file the grouping with supersedes: "
        "null: any number of groupings of a target coexist.",
    ),
    "grouping-supersedes-unknown": (
        "gate",
        None,
        "A grouping supersedes something that is not a grouping on the record of its target "
        "(F35-R9).",
        "Set supersedes to the SHA-256 file name of a merged grouping of the same target, or to "
        "null.",
    ),
    "grouping-too-large": (
        "gate",
        None,
        "A grouping is over the size cap of 256 KiB (F35 section 6).",
        "Shorten the summaries, or split the reading into two groupings.",
    ),
    "source-archive-unsafe": (
        "gate",
        None,
        "source fetch-arxiv will not unpack the e-print: it is not gzip data, its stream is "
        "damaged, or a member is a link, a device, or names a path outside the directory "
        "(F35-R14).",
        "Nothing was written. Check the identifier and version; if the e-print really is so "
        "packed, cite the document by URL (source: null) instead of holding its text.",
    ),
    "source-exists": (
        "gate",
        None,
        "source fetch-arxiv found the e-print already held under its hash; a source is "
        "immutable (F35-R11).",
        "Nothing to do: name the existing sha256 in the grouping's document.",
    ),
    "source-fetch-failed": (
        "gate",
        None,
        "source fetch-arxiv could not download the e-print or its listing.",
        "Check the identifier and the network, then run the command again; nothing was written.",
    ),
    "source-file-kind": (
        "gate",
        None,
        "A source directory holds a file that is not a text kind (.tex, .bbl, .bib, .sty, "
        ".cls, .txt), or a link (F35-R11).",
        "Remove the file; figures and compiled output are not held.",
    ),
    "source-hash": (
        "gate",
        None,
        "A source directory is not named for its record's sha256, or its single supplied file "
        "does not hash to it (F35-R11).",
        "Name the directory for the SHA-256 of the archive or file as received, and hold the "
        "file byte for byte.",
    ),
    "source-invalid": (
        "gate",
        None,
        "A source record is not a readable source/v1 record of its target: an arXiv source "
        "without its version or listing, a supplied one with a version, a curator other than "
        "the pull request's author, or a main file that is not a .tex file of the directory "
        "(F35-R11).",
        "Fix the field the message names; get_schema gives source/v1.",
    ),
    "source-listing-unread": (
        "gate",
        None,
        "source fetch-arxiv could not read the paper's title or authors from its arXiv listing.",
        "State them with --title and --author (repeatable), and run the command again.",
    ),
    "source-main-ambiguous": (
        "gate",
        None,
        "source fetch-arxiv could not tell which .tex file is the top-level one: none or "
        "several carry a \\documentclass, or --main names a file the e-print does not have "
        "(F35-R14).",
        "Name it with --main, from the files the message lists.",
    ),
    "source-no-latex": (
        "gate",
        None,
        "The arXiv e-print carries no LaTeX source: it is a PDF, or holds no .tex file (F35-R14).",
        "The text cannot be held. Cite the document by URL in the grouping (source: null) and "
        "anchor by section and page.",
    ),
    "source-not-whole": (
        "gate",
        None,
        "A pull request adds a file under a source directory without that directory's "
        "source.yaml: a source arrives whole and is never added to afterwards (F35-R11).",
        "Add the record and every file in one pull request; a changed text is a new source "
        "under its own hash.",
    ),
    "source-too-large": (
        "gate",
        None,
        "A source, or the e-print it comes from, is over the size caps (2 MiB and 200 files of "
        "text held; 16 MiB as downloaded or decompressed).",
        "Hold a smaller text, or cite the document by URL (source: null).",
    ),
    "source-unlicensed": (
        "gate",
        None,
        "A paper's text is offered under no licence on the allowlist and with no recorded "
        "permission from its rights holder (F35-R11; intake's rule for statements, F11-Q24).",
        "Record the author's written permission in the source record, or do not hold the "
        "text: cite the document by URL (source: null) and anchor by section and page.",
    ),
    "source-version-missing": (
        "gate",
        None,
        "source fetch-arxiv was given an arXiv identifier without its version (F35-R14).",
        "Name the version: 2505.00727v2, never 2505.00727.",
    ),
    # --- F35-T4: the import build (D-38 v3.53; grouped, not in letter order) -------------------
    "import-axiom-foreign": (
        "gate",
        None,
        "The import build found that an entry theorem of an imported development depends on an "
        "axiom outside the gate-spec's allowlist; the message names the theorem and the axiom.",
        "The development cannot be attested as it is. Take a version of the source whose "
        "theorem rests on the listed axioms only, vendor it as a new import name, and build "
        "that.",
    ),
    "import-build-failed": (
        "gate",
        None,
        "A module of an imported development did not compile at the target's pinned toolchain "
        "and Mathlib with the options its record names, or the build left no compiled module "
        "for it; the details name the module and Lean's messages.",
        "Check the record's options against the source's own build file and the pin against "
        "the Lean the source was written for. A source that needs changes to build at the pin "
        "is vendored again under a new import name, with each change recorded as a patch.",
    ),
    "import-declarations-failed": (
        "gate",
        None,
        "The import build could not read the declaration index from the development's "
        "compiled modules.",
        "Read the output in the details; a module compiled with Lean's module system is not "
        "read yet. Nothing was attested.",
    ),
    "import-entry-missing": (
        "gate",
        None,
        "An entry theorem the import's record names is declared by no module of the import.",
        "Correct entry_theorems in a new import record (the full name, namespaces included).",
    ),
    "import-module-reserved": (
        "gate",
        None,
        "An import's module root is a name the gate keeps for a library it trusts as built "
        "(Mathlib, Lean, Std and the like) or for the graph's own modules (Nodes, Defs).",
        "An import cannot supply modules under those names; leave the library to the pin and "
        "vendor only the development's own module roots.",
    ),
    "import-replay-failed": (
        "gate",
        None,
        "The kernel replay (leanchecker, one process per module) rejected a compiled module of "
        "the import, or did not answer for every module.",
        "The development does not pass the kernel as built; read the output in the details. "
        "Nothing was attested.",
    ),
    "import-sorry": (
        "gate",
        None,
        "An entry theorem of an imported development rests on sorry: a sorry or an admit is "
        "somewhere in what it uses. The message names the theorem.",
        "An import is a finished proof. Take a version of the source with no sorry under the "
        "entry theorem and vendor it as a new import name.",
    ),
    # --- F35-T5: a node that names an import (D-4 v3.53; grouped, not in letter order) ---------
    "import-cache-missing": (
        "gate",
        4,
        "A node lists an imported development whose compiled modules the olean cache does not "
        "hold for this tree at this pin (or the graph names no cache, or the cache did not "
        "answer). A node's gate run fetches an import's modules and never rebuilds them.",
        "Nothing is wrong with the proof. The gate's owner runs the import build for that "
        "import again with its upload step (opn-gate import-build --upload); then submit again.",
    ),
    "import-olean-mismatch": (
        "gate",
        4,
        "A compiled module fetched from the olean cache for an imported development is missing "
        "or does not hash to what the import's attestation names; the details name the module "
        "and both hashes. A cached module is used only at the attested hash.",
        "Nothing is wrong with the proof. The cache's copy is damaged or is not the attested "
        "build: the gate's owner publishes the attested build again (opn-gate import-build "
        "--upload); then submit again.",
    ),
    "import-unattested": (
        "gate",
        4,
        "A node lists an imported development that has no attestation the node's proof can rest "
        "on: none on the tree, one of another vendored tree, or one built at another toolchain "
        "or Mathlib commit than the target's gate-spec pins. The details name the field.",
        "The gate's owner runs the import build for that import at the target's pin (opn-gate "
        "import-build), which writes and signs its attestation; then submit again. After a "
        "re-pin every import needs a build at the new pin.",
    ),
    "proof-import-undeclared": (
        "gate",
        2,
        "A proof, an alternate or a partial's assembly imports a module of an imported "
        "development its node's META.yaml does not list, or, on a node that lists one, a module "
        "that belongs to no imported development of the target.",
        "Import only modules of the developments listed under `imports` in the node's "
        "META.yaml, in the lines directly after the statement's own imports. The list is "
        "written by a curator at intake and is not something a submission can change.",
    ),
    "statement-imports-import": (
        "gate",
        2,
        "A Statement.lean, Witness.lean, Context.lean, Relation.lean or a defs/ module imports "
        "a module of an imported development. A statement stands on the library and the "
        "target's defs/ alone; only a proof may name an import.",
        "State the theorem over Mathlib and the target's own definitions, and remove the "
        "import; the proof is where the development's theorem is named.",
    ),
    # --- F38-T3: POST /explanations and explanation approvals (R5; D-3, D-35 v3.54) -----------
    "author-not-bearer": (
        "api",
        None,
        "The author of an explanation record, or of an answer to a question on one, is not the "
        "pseudonym of the token that sent it; the service files a record for the identity that "
        "sends it and no other (F38-R5, F39-R4).",
        "Set author to your own pseudonym (the message names it), or send the record with the "
        "author's own token.",
    ),
    "explanation-target-differs": (
        "api",
        None,
        "An explanation record, or an answer to a question on one, names a target other than "
        "the one it is filed under (F38-R2, F39-R2).",
        "Send target_id equal to the record's target, or correct the record's target.",
    ),
    "explanation-root-unproved": (
        "api",
        None,
        "The target's root is not proved in the published graph.json; an explanation is of a "
        "settled proof, and an answer is to a question on one (F38-R2, F39-R2; D-3 v3.54, "
        "v3.56).",
        "File the explanation, or the answer, once the root is proved; graph.json's root and its "
        "status say when.",
    ),
    "explanation-hash-differs": (
        "api",
        None,
        "A part of an explanation, or an answer to a question on one, names a statement at a "
        "hash other than the statement_hash the target's graph.json publishes: it was drafted "
        "against another statement (F38-R2, F39-R2).",
        "Redraft the part or the answer from the graph as it stands, with the hash in "
        "details.published, and re-render if what it says changed.",
    ),
    "version-superseded": (
        "api",
        None,
        "An approval names an explanation version that a later version supersedes; a signature "
        "names the head of the chain (F38-R4).",
        "Watch the head version the message names (details.head) and sign that one.",
    ),
    # F39-T3: viewers' questions on an explanation, the service's soft state.
    "not-signed-in": (
        "api",
        None,
        "A route for a person signed in on the site was called without a web session: no "
        "session cookie, a session that has ended, or a request that did not come from the "
        "site's own page.",
        "Sign in with GitHub on the site and try again. A write token is not a sign-in: these "
        "routes are for people on the site, and no agent tool asks a question.",
    ),
    "question-invalid": (
        "api",
        None,
        "A question about an explanation breaks a rule of asking: its text is 10 to 300 "
        "characters on one line with no control characters, t is a second of the video from 0 "
        "to its length, and row is a line's id. The message says which rule; details.field "
        "names the field.",
        "Correct the field the message names and ask again.",
    ),
    "question-unknown": (
        "api",
        None,
        "The id names no question of this target, or one that has been hidden.",
        "Read the list again (GET /explanations/questions?target_id=) and use an id from it.",
    ),
    "row-unknown": (
        "api",
        None,
        "A question names a line that is not in the current version of the target's explanation.",
        "Read the current explanation (details.explanation is its hash) and ask at one of its "
        "lines.",
    ),
    "no-explanation": (
        "api",
        None,
        "The target has no explanation video on the record, so there is no line to ask about.",
        "Nothing to do until an explanation is merged for the target.",
    ),
    "answer-unknown": (
        "api",
        None,
        "A hash names no merged answer of this target: the answer a question follows up, the "
        "answer recorded as answering questions, or the answer a verdict is about.",
        "Use the hash of an answer on the target's record: the name of a file under "
        "targets/<id>/explanation/answers/.",
    ),
    "not-yours": (
        "api",
        None,
        "Only the person who asked a question, a steward of the target or a curator can hide it.",
        "Sign in as the person who asked it, or ask a steward of the problem or a curator.",
    ),
    "not-a-steward": (
        "api",
        None,
        "Only a steward of the target or a curator can record which answer answers a question.",
        "Ask a steward of the problem or a curator; GET /session says which roles the person "
        "signed in holds.",
    ),
    # --- F40-T2 (R19; D-3 v3.57): a signature on an answer, at the gate -------------------------
    "answer-absent": (
        "gate",
        None,
        "The signature names an answer that is not under the target's explanation/answers/ in "
        "the tree the pull request merges into, and the pull request does not file it.",
        "Sign an answer that has merged, or file the answer in the same pull request as its "
        "signature (F40-R19).",
    ),
    "answer-media-differs": (
        "gate",
        None,
        "The signature on an answer repeats a video or manifest hash other than the answer's.",
        "Sign the answer whose clip you watched, repeating its media.video and media.manifest; "
        "a new render is a new answer.",
    ),
    "answer-superseded": (
        "gate",
        None,
        "The signature is on an answer that a later answer supersedes.",
        "Watch and sign the answer that replaced it, the one the page can show (F40-R19).",
    ),
    # F40-T3, T4: the Steward Studio's drafts, the service's soft state.
    "draft-unknown": (
        "api",
        None,
        "The id names no draft answer of this target.",
        "Read the target's questions again (GET /studio?target_id=) and use a draft id from it.",
    ),
    "draft-exists": (
        "api",
        None,
        "The question already has a draft that has not been declined, failed or discarded; "
        "details.id names it.",
        "Open that draft, or discard it and start the question's draft again.",
    ),
    "drafts-capped": (
        "api",
        None,
        "No drafting job may start now: the target has had its drafts for the day, the month's "
        "recorded drafting spend has reached its ceiling, or drafting is turned off. The "
        "message and details.cap (day, month or off) say which.",
        "Wait: the day's count is of the last 24 hours and the ceiling is per calendar month. "
        "The operator sets both.",
    ),
    "draft-invalid": (
        "api",
        None,
        "A change to a draft breaks a rule: the question is 10 to 300 characters on one line, "
        "the written answer at most 4000, a request at most 500, an edited row is a row of the "
        "draft, a kept warning is one in its list with a reason, and a draft holds at most 50 "
        "versions. The message says which; details.field names the field.",
        "Correct what the message names and send it again.",
    ),
    "draft-busy": (
        "api",
        None,
        "A job is making a change to the draft, or someone else changed it in the same moment.",
        "Read the draft again (GET /studio/draft) and wait until nothing is pending.",
    ),
    "draft-not-ready": (
        "api",
        None,
        "The draft is not in a state for this: it is still being made, was declined, failed, "
        "discarded or published, a change to it is pending, its current version has no clip, or "
        "a warning of its clip is neither gone nor kept with a reason.",
        "Read the draft's state and warnings; keep each warning with a reason or ask for a "
        "change, and start a declined or failed draft again.",
    ),
    "head-moved": (
        "api",
        None,
        "The target's explanation has a newer version on the record than the one this video "
        "draft was opened from, so publishing it would not supersede the head (F41-R8).",
        "Discard the draft, open the video again (POST /studio/video) and make the change "
        "on the new head.",
    ),
}

CATALOG: dict[str, Code] = {code: Code(*row) for code, row in _ROWS.items()}


def document(prefix: str | None = None) -> dict[str, Any]:
    """The catalog as one JSON document, in code order; ``prefix`` keeps the codes that start
    with it (``witness-`` for every witness refusal)."""
    rows = [
        CATALOG[code].as_dict(code)
        for code in sorted(CATALOG)
        if prefix is None or code.startswith(prefix)
    ]
    return {
        "about": "Every error code the Open Proof Network emits: where it is met, what it "
        "means and what to do about it.",
        "prefix": prefix,
        "count": len(rows),
        "codes": rows,
    }


def close_matches(code: str, n: int = 5) -> list[str]:
    """The catalog's codes closest to ``code``, nearest first: the lookup's answer to a near
    miss (mcpfix WA2), so a misspelt code names the one meant rather than nothing."""
    return difflib.get_close_matches(code, sorted(CATALOG), n=n, cutoff=0.6)


def render_json(prefix: str | None = None) -> str:
    """``document`` as the bytes ``GET /errors.json`` serves: sorted keys, UTF-8, a newline."""
    return json.dumps(document(prefix), ensure_ascii=False, indent=2, sort_keys=True) + "\n"
