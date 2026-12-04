"""F07-T5: the ledger's two lines and its exclusions (R12; AC16, AC17).

D-19's ledger is a record of artifacts with no weights, so the only judgment in it is *which*
merges earn an entry. That is what these tests pin.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from opn_gate import ledger, schemas

TARGET = "propositional"
NODE = "and-reassoc"
MERGE = "1" * 40
DATE = "2026-09-10T12:00:00Z"


def proof(**kw: object) -> ledger.Entry | None:
    args: dict[str, object] = {
        "identity": "alice",
        "target": TARGET,
        "node": NODE,
        "artifact_type": "proof",
        "artifact": "Proof.lean",
        "merge_commit": MERGE,
        "date": DATE,
    }
    args.update(kw)
    return ledger.proof_entry(**args)  # type: ignore[arg-type]


def postmortem(doc: dict[str, object], **kw: object) -> ledger.Entry | None:
    args: dict[str, object] = {
        "identity": "alice",
        "target": TARGET,
        "node": NODE,
        "route_class": "induction",
        "artifact": "attempts/2026-09-10-alice.yaml",
        "merge_commit": MERGE,
        "date": DATE,
    }
    args.update(kw)
    return ledger.postmortem_entry(doc, **args)  # type: ignore[arg-type]


def empty() -> dict[str, object]:
    return {"schema": ledger.SCHEMA, "identity": "alice", "entries": []}


# --- the proof line (R12; D-12, D-19) ------------------------------------------------------------


@pytest.mark.parametrize("artifact_type", ledger.PROOF_ARTIFACTS)
def test_every_kernel_checked_artifact_earns_the_proof_line(artifact_type: str) -> None:
    """R12: proofs, counterexamples, vacuity certificates and partial assemblies all count.

    D-12 calls a root-level counterexample a research result, so paying only for proofs would
    price the record dishonestly.
    """
    entry = proof(artifact_type=artifact_type)
    assert entry is not None
    assert entry.line == "proof"
    assert entry.status == "active"
    assert schemas.violations(ledger.append(empty(), entry), ledger.SCHEMA) == []


def test_an_annex_or_approach_record_earns_nothing() -> None:
    """D-31, D-14: an annex is input and earns nothing ever; an approach record is paid
    retroactively on demonstrated reuse, which is not a thing a merge can see."""
    assert proof(artifact_type="annex") is None
    assert proof(artifact_type="approach-record") is None
    assert proof(artifact_type="explainer") is None


def test_tutorial_off_ledger() -> None:
    """AC17, D-27: the tutorial node mints identities, so paying for it would make minting one
    a way to be paid."""
    assert proof(tutorial=True) is None
    assert postmortem(empty(), tutorial=True) is None


# --- the attempts line (R12; D-13) ---------------------------------------------------------------


def test_first_per_route_class(tmp_path: Path) -> None:
    """AC16: the first postmortem of a route class on a node earns; the second does not."""
    doc = empty()
    first = postmortem(doc)
    assert first is not None and first.line == "attempts" and first.route_class == "induction"
    doc = ledger.append(doc, first)

    assert postmortem(doc) is None  # same node, same class

    # A different class on the same node earns, and so does the same class on another node.
    other_class = postmortem(doc, route_class="case-split")
    assert other_class is not None
    doc = ledger.append(doc, other_class)
    other_node = postmortem(doc, node="tutorial-and-swap")
    assert other_node is not None

    assert [e["line"] for e in ledger.entries_of(doc)] == ["attempts", "attempts"]
    assert schemas.violations(doc, ledger.SCHEMA) == []


def test_first_is_per_identity_not_per_graph() -> None:
    """D-13: two contributors may each be first to a class they were first to; the ledger a
    question is asked of is the one being written."""
    alice = ledger.append(empty(), postmortem(empty()))  # type: ignore[arg-type]
    bob: dict[str, object] = {"schema": ledger.SCHEMA, "identity": "bob", "entries": []}
    assert postmortem(alice) is None
    assert postmortem(bob) is not None


# --- reading and writing (R12: append-only, bot-owned) -------------------------------------------


def test_record_appends_and_never_rewrites(tmp_path: Path) -> None:
    entry = proof()
    assert entry is not None
    path = ledger.record(tmp_path, "alice", entry)
    assert path == tmp_path / "ledger" / "alice.json"
    assert path is not None

    again = ledger.record(tmp_path, "alice", proof(artifact_type="counterexample"))
    assert again is not None
    doc = ledger.load(tmp_path, "alice")
    assert [e["artifact"] for e in ledger.entries_of(doc)] == ["Proof.lean", "Proof.lean"]
    assert [e["line"] for e in ledger.entries_of(doc)] == ["proof", "proof"]
    assert schemas.violations(doc, ledger.SCHEMA) == []


def test_earning_nothing_writes_nothing(tmp_path: Path) -> None:
    """C7: a merge that pays for nothing leaves no file behind, so an empty ledger never appears."""
    assert ledger.record(tmp_path, "alice", proof(tutorial=True)) is None
    assert not (tmp_path / "ledger").exists()


def test_contributions_reads_active_entries(tmp_path: Path) -> None:
    """What the site consumes (D-36): every entry per identity, revoked ones included (D-18)."""
    ledger.record(tmp_path, "alice", proof())
    revoked = ledger.Entry(
        line="proof",
        target=TARGET,
        node=NODE,
        artifact="Proof.lean",
        merge_commit=MERGE,
        date=DATE,
        status="revoked",
    )
    ledger.write(tmp_path, ledger.append(ledger.load(tmp_path, "alice"), revoked))
    ledger.record(tmp_path, "bob", proof(identity="bob"))

    found = ledger.contributions(tmp_path)
    assert sorted(found) == ["alice", "bob"]
    # D-18 revokes by marking, not by deleting: the entry is still there, labelled.
    assert [e["status"] for e in found["alice"]] == ["active", "revoked"]
    assert ledger.contributions(tmp_path / "nowhere") == {}


def test_tooling_defaults_to_undeclared() -> None:
    """R13: a hand-opened pull request declares nothing, and the record says so rather than
    pretending it knows."""
    entry = proof()
    assert entry is not None and entry.tooling == ledger.UNDECLARED
    declared = proof(tooling="claude-opus-5 claude-code")
    assert declared is not None and declared.as_dict()["tooling"] == "claude-opus-5 claude-code"


# --- F08-T5 / AC17: the statement line (R13; D-19, D-31) --------------------------------------


def statement(**kw: object) -> ledger.Entry | None:
    args: dict[str, object] = {
        "identity": "alice",
        "target": TARGET,
        "node": "spec-4d055448",
        "origin": "authored",
        "merge_commit": MERGE,
        "date": DATE,
    }
    args.update(kw)
    return ledger.statement_entry(**args)  # type: ignore[arg-type]


def test_statement_line_scope() -> None:
    """AC17: merged proposals of a variant and a speculative node earn statement entries; a
    hole's witness earns nothing (D-31); nor does a revision (D-19) or the tutorial (D-27)."""
    variant = statement(node="variant-1a2b3c4d", origin="variant")
    crux = statement(origin="authored")
    assert variant is not None and crux is not None
    assert variant.line == crux.line == "statement"
    assert variant.artifact == "Statement.lean"
    assert schemas.violations(ledger.append(empty(), variant), ledger.SCHEMA) == []

    assert statement(node="and-reassoc--h1", origin="compiler-derived") is None
    assert statement(node="and-reassoc--h1", origin="skeleton-hole") is None
    assert statement(node="and-reassoc-v2", supersedes="and-reassoc") is None
    assert statement(tutorial=True) is None


def test_an_origin_the_ledger_does_not_know_earns_nothing() -> None:
    """Fail closed: a META origin outside D-3's set is never paid for."""
    assert statement(origin="") is None
    assert statement(origin="Authored") is None
    assert statement(origin="hole") is None


# --- the ledger is a record, so a broken one is a defect, never a fresh start (D-19, C7) ---------


def test_a_malformed_ledger_is_a_graph_defect_not_a_fresh_start(tmp_path: Path) -> None:
    """Losing entries silently is the one thing credit must never do: a ledger that does not
    parse or validate stops the writer and the reader, and the file is left as it was."""
    path = ledger.ledger_path(tmp_path, "alice")
    path.parent.mkdir()
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(schemas.SchemaError):
        ledger.load(tmp_path, "alice")
    with pytest.raises(schemas.SchemaError):
        ledger.record(tmp_path, "alice", proof())
    assert path.read_text() == "{not json"
    with pytest.raises(schemas.SchemaError):
        ledger.contributions(tmp_path)

    # Valid JSON that is not a ledger — an entry with a line D-19 does not have — is the same.
    bad = {"schema": ledger.SCHEMA, "identity": "alice", "entries": [{"line": "bonus"}]}
    path.write_text(json.dumps(bad), encoding="utf-8")
    with pytest.raises(schemas.SchemaError):
        ledger.record(tmp_path, "alice", proof())
    assert json.loads(path.read_text()) == bad

    # Another identity's ledger being broken does not stop this identity's from being written,
    # but the site's reader, which reads every ledger, still refuses.
    ledger.record(tmp_path, "bob", proof(identity="bob"))
    assert ledger.entries_of(ledger.load(tmp_path, "bob"))
    with pytest.raises(schemas.SchemaError):
        ledger.contributions(tmp_path)


def test_append_refuses_an_entry_the_schema_rejects() -> None:
    """Every entry is validated on the way in, so a bad merge commit, date or identity never
    reaches a file."""
    with pytest.raises(schemas.SchemaError):
        ledger.append(empty(), ledger.Entry("proof", TARGET, NODE, "Proof.lean", "abc", DATE))
    with pytest.raises(schemas.SchemaError):
        ledger.append(
            empty(), ledger.Entry("proof", TARGET, NODE, "Proof.lean", MERGE, "2026-09-10")
        )
    with pytest.raises(schemas.SchemaError):
        ledger.append(
            empty(), ledger.Entry("proof", TARGET, "Not-An-Id", "Proof.lean", MERGE, DATE)
        )
    with pytest.raises(schemas.SchemaError):
        ledger.append(empty(), ledger.Entry("proof", TARGET, NODE, "", MERGE, DATE))


def test_write_refuses_an_identity_outside_the_pseudonym_grammar(tmp_path: Path) -> None:
    """R2's ``<pseudonym>`` is the file name and the schema's identity; a name with a slash or a
    space in it is refused before a path is built from it (conventions §4)."""
    for identity in ("../escape", "two words", "", "x" * 40):
        doc = {"schema": ledger.SCHEMA, "identity": identity, "entries": []}
        with pytest.raises(schemas.SchemaError):
            ledger.write(tmp_path, doc)
    # No file lands anywhere — not under ledger/, and not where `../escape` would have put one.
    # (The empty ledger/ directory itself is created before validation: invisible to git.)
    assert [p for p in tmp_path.rglob("*") if p.is_file()] == []


def test_entries_that_are_not_objects_are_not_entries() -> None:
    doc = {"schema": ledger.SCHEMA, "identity": "alice", "entries": ["proof", 3, None]}
    assert ledger.entries_of(doc) == []
    assert ledger.entries_of({"entries": "none"}) == []
    assert ledger.earns_attempts(doc, NODE, "induction")


def test_a_refused_write_leaves_no_ledger_directory(tmp_path: Path) -> None:
    """C7, F08-Q18: the ledger is validated before ledger/ is made, so a refusal writes nothing."""
    doc = {"schema": ledger.SCHEMA, "identity": "two words", "entries": []}
    with pytest.raises(schemas.SchemaError):
        ledger.write(tmp_path, doc)
    assert not (tmp_path / ledger.LEDGER_DIR).exists()
    assert list(tmp_path.iterdir()) == []


def test_a_refused_record_over_a_bad_entry_creates_no_directory(tmp_path: Path) -> None:
    """The other order is right: `record` validates the appended entry before `write` runs, so
    an entry the schema rejects leaves neither a file nor a directory."""
    with pytest.raises(schemas.SchemaError):
        ledger.record(
            tmp_path, "alice", ledger.Entry("proof", TARGET, NODE, "Proof.lean", "abc", DATE)
        )
    assert not (tmp_path / ledger.LEDGER_DIR).exists()


# --- F11-T2: D-21, the curator earns no proof credit on their own target (AC16) -----------------


def test_curator_earns_no_proof_credit_on_own_target() -> None:
    """AC16, D-21, F11 §7: the curator chose the statement, its decomposition and its difficulty,
    so a proof of one of its nodes is not a result they competed for. Anyone else's is, and the
    bar is on the proof line alone — D-13's attempts line is deliberately inclusive, and a
    curator who writes up a failed route has told everyone something true."""
    assert proof(identity="curator", curator="curator") is None
    reason = ledger.curator_bar(identity="curator", curator="curator", line="proof", target=TARGET)
    assert reason is not None and "D-21" in reason and TARGET in reason

    other = proof(identity="bob", curator="curator")
    assert other is not None and other.line == "proof"

    # A postmortem by the curator on their own target is written: D-21 bars proof credit, not
    # attempts, and the whole point of the attempts line is that it pays for honest failure.
    entry = postmortem(empty(), identity="curator")
    assert entry is not None and entry.line == "attempts"
    assert (
        ledger.curator_bar(identity="curator", curator="curator", line="attempts", target=TARGET)
        is None
    )


def test_a_target_with_no_curator_on_record_bars_nobody() -> None:
    """A pre-F11 target has no target.yaml and so no curator; D-21 then has nothing to say."""
    assert proof(identity="curator", curator=None) is not None
    assert ledger.curator_bar(identity="a", curator=None, line="proof", target=TARGET) is None


# --- F07-T15: which line each mode's merge earns (R12; D-19, D-13, D-25, F08-R13) ----------------


def test_merge_line_table() -> None:
    """Every classified mode, and the one line its merge can earn (``None``: nothing, ever, at
    merge). An alternate is credited at write-up (D-25 v3.13), not when it merges. The explainer
    mode earns the write-up line, but only when it merges a signature, and then for the signed
    version's author, never the signer (F21-R3); a gloss or explainer itself earns nothing (R4)."""
    import typing  # noqa: PLC0415

    from opn_gate import modes  # noqa: PLC0415

    expected: dict[str, str | None] = {
        "proof": "proof",
        "partial": "proof",
        "alternate": None,
        "append": "attempts",
        "explainer": "write-up",  # F21-R3: on a signature, to the version's author (D-19 v3.31)
        "proposal": "statement",
        "curator": None,
        "intake": None,
        "fidelity": None,
        "steward": None,  # F15: a commitment is a stake, not an artifact (D-32 v3.17)
        "proposed-for": None,  # F18-T6: a pointer, not an artifact (D-14 v3.26)
        "registration": "upstreaming",  # F25-T4 (D-19 v3.37): the registering curator
        "display-name": None,  # F25-T4: a name is not an artifact
        # F26-T1 (D-9 v3.39): nothing at merge; a surviving candidate is credited when the review
        # completes (T2); answers and signatures are judgements; the job's records are the gate's.
        "review": None,
        "candidate": None,
        "review-answer": None,
        "review-signature": None,
        "review-job": None,
        "pair-proof": "review",  # F26-T16 (R8, Q22): a settled pair direction is review work
        "import": None,  # F35-T3: vendoring an imported development earns nothing
        "source": None,  # F35-T7 (D-37 v3.53): a paper's source text is not an artifact
    }
    assert set(expected) == set(typing.get_args(modes.Mode))
    assert getattr(ledger, "MERGE_LINES", None) == expected


# --- F15-T5 as reversed by Q14: a signer earns the proof line (D-9, D-21 v3.17) ----------------


def test_a_signer_earns_the_proof_line(tmp_path: Path) -> None:
    """AC5 as rescinded: an identity holding a counting signature on the target's root earns the
    proof line when their proof merges, like anyone but the curator; the bar drafted as R5 was
    withdrawn before release (Q14), so the ledger has no ``signer_bar``."""
    from harness import copy_graph, take_in  # noqa: PLC0415

    from opn_gate import cli, fidelity, modes  # noqa: PLC0415
    from opn_gate.paths import Change  # noqa: PLC0415

    assert not hasattr(ledger, "signer_bar")
    root = copy_graph(tmp_path)
    take_in(root, "euclid-primes")
    target = root / "targets" / "euclid-primes"
    fidelity.attest(
        target, "root", "screened-and-signed", attestor="alice", date="2026-09-16", evidence="read"
    )
    node = "targets/euclid-primes/nodes/and-reassoc"
    classification = modes.classify([Change("A", f"{node}/Proof.lean")])
    earned, skipped, _doc = cli._merge_entries(
        root, classification, identity="alice", commit="a" * 40, date="2026-09-16T00:00:00Z",
        tooling=ledger.UNDECLARED, doc=empty() | {"identity": "alice"},
    )  # fmt: skip
    assert [e.line for e in earned] == ["proof"] and skipped == []
    # The curator's bar is untouched (D-21).
    earned, skipped, _doc = cli._merge_entries(
        root, classification, identity="curator", commit="a" * 40, date="2026-09-16T00:00:00Z",
        tooling=ledger.UNDECLARED, doc=empty() | {"identity": "curator"},
    )  # fmt: skip
    assert earned == [] and "D-21" in skipped[0]


# --- F25-T4 (D-19 v3.37): a registration merge earns the curator the upstreaming line ---------


def test_a_registration_merge_earns_the_upstreaming_line(tmp_path: Path) -> None:
    """The curator who registered the target in Palomar is credited once, on the upstreaming
    line, for the record's file; anyone else's identity on the merge earns nothing (the gate holds
    the record to its actor, so the two coincide on a merged pull request)."""
    import samples  # noqa: PLC0415
    import yaml  # noqa: PLC0415
    from harness import copy_graph, take_in  # noqa: PLC0415

    from opn_gate import cli, modes  # noqa: PLC0415
    from opn_gate.paths import Change  # noqa: PLC0415

    root = copy_graph(tmp_path)
    take_in(root, "euclid-primes")
    rel = "targets/euclid-primes/registrations/2026-10-12-1.yaml"
    (root / rel).parent.mkdir()
    (root / rel).write_text(
        yaml.safe_dump(
            samples.registration(
                target="euclid-primes",
                submitted_by="curator",
                proof={"node": "and-reassoc", "attestation": "000001"},
            )
        ),
        encoding="utf-8",
    )
    classification = modes.classify([Change("A", rel)])
    assert classification.mode == "registration"
    earned, skipped, doc = cli._merge_entries(
        root, classification, identity="curator", commit="a" * 40, date="2026-10-12T00:00:00Z",
        tooling=ledger.UNDECLARED, doc=empty() | {"identity": "curator"},
    )  # fmt: skip
    assert [e.line for e in earned] == ["upstreaming"] and skipped == []
    assert (
        earned[0].artifact == "registrations/2026-10-12-1.yaml" and earned[0].node == "and-reassoc"
    )
    assert doc["entries"][0]["line"] == "upstreaming" and doc["entries"][0]["automation"] is None
    earned, skipped, _ = cli._merge_entries(
        root, classification, identity="someone-else", commit="a" * 40, date="2026-10-12T00:00:00Z",
        tooling=ledger.UNDECLARED, doc=empty() | {"identity": "someone-else"},
    )  # fmt: skip
    assert earned == [] and "names curator" in skipped[0]


# --- F07-T66 (D-18, D-19 v3.27): a curator's credit correction ----------------------------------
#
# The live ledger credits the owner with two attempts another contributor made (graph PRs #68,
# #69) and has no file for the contributor PR #71 names; ``ledger/`` is no path a mode accepts and
# nothing wrote the ``revoked`` status ledger/v1 defines. A correction names the line, the identity
# credited and the one that should be (or none); applying it revokes the old entry and writes the
# corrected one. Nothing is deleted, and applying twice changes nothing.


def correction(**kw: object) -> dict[str, object]:
    doc: dict[str, object] = {
        "schema": "credit-correction/v1",
        "merge_commit": MERGE,
        "line": "proof",
        "node": NODE,
        "artifact": "Proof.lean",
        "from": "alice",
        "to": "bob",
        "reason": "the merge credited the merger; bob's commit is the submission (PR #71)",
        "author": "founder",
        "date": "2026-10-04",
    }
    doc.update(kw)
    return doc


def credited_to_alice(tmp_path: Path) -> dict[str, object]:
    entry = proof()
    assert entry is not None
    ledger.record(tmp_path, "alice", entry)
    return entry.as_dict()


def test_a_correction_revokes_the_wrong_entry_and_credits_the_right_identity(
    tmp_path: Path,
) -> None:
    original = credited_to_alice(tmp_path)
    written = ledger.apply_correction(tmp_path, correction(), target=TARGET)
    alice = ledger.entries_of(ledger.load(tmp_path, "alice"))
    bob = ledger.entries_of(ledger.load(tmp_path, "bob"))
    assert alice == [{**original, "status": "revoked"}], "kept, marked, never deleted"
    assert bob == [{**original, "status": "active"}]
    assert sorted(p.name for p in written) == ["alice.json", "bob.json"]


def test_applying_a_correction_twice_changes_nothing(tmp_path: Path) -> None:
    credited_to_alice(tmp_path)
    ledger.apply_correction(tmp_path, correction(), target=TARGET)
    before = {p.name: p.read_bytes() for p in (tmp_path / ledger.LEDGER_DIR).iterdir()}
    assert ledger.apply_correction(tmp_path, correction(), target=TARGET) == []
    after = {p.name: p.read_bytes() for p in (tmp_path / ledger.LEDGER_DIR).iterdir()}
    assert after == before


def test_a_correction_to_nobody_only_revokes(tmp_path: Path) -> None:
    original = credited_to_alice(tmp_path)
    written = ledger.apply_correction(tmp_path, correction(to=None), target=TARGET)
    assert ledger.entries_of(ledger.load(tmp_path, "alice")) == [{**original, "status": "revoked"}]
    assert [p.name for p in written] == ["alice.json"]
    assert sorted(p.name for p in (tmp_path / ledger.LEDGER_DIR).iterdir()) == ["alice.json"]


def test_a_correction_touches_only_the_line_it_names(tmp_path: Path) -> None:
    credited_to_alice(tmp_path)
    other = proof(node="and-swap-reassoc")
    assert other is not None
    ledger.record(tmp_path, "alice", other)
    ledger.apply_correction(tmp_path, correction(), target=TARGET)
    statuses = [(e["node"], e["status"]) for e in ledger.entries_of(ledger.load(tmp_path, "alice"))]
    assert statuses == [(NODE, "revoked"), ("and-swap-reassoc", "active")]


def test_a_correction_naming_no_entry_writes_nothing(tmp_path: Path) -> None:
    credited_to_alice(tmp_path)
    before = (tmp_path / ledger.LEDGER_DIR / "alice.json").read_bytes()
    assert ledger.apply_correction(tmp_path, correction(node="ghost"), target=TARGET) == []
    assert (tmp_path / ledger.LEDGER_DIR / "alice.json").read_bytes() == before
    assert not (tmp_path / ledger.LEDGER_DIR / "bob.json").exists()


def test_an_attempts_correction_matches_the_route_class(tmp_path: Path) -> None:
    doc = empty()
    for route in ("induction", "contradiction"):
        entry = postmortem(doc, route_class=route)
        assert entry is not None
        doc = ledger.append(doc, entry)
    ledger.write(tmp_path, doc)
    ledger.apply_correction(
        tmp_path,
        correction(
            line="attempts", artifact="attempts/2026-09-10-alice.yaml", route_class="contradiction"
        ),
        target=TARGET,
    )
    alice = ledger.entries_of(ledger.load(tmp_path, "alice"))
    assert [(e["route_class"], e["status"]) for e in alice] == [
        ("induction", "active"),
        ("contradiction", "revoked"),
    ]
    assert [e["route_class"] for e in ledger.entries_of(ledger.load(tmp_path, "bob"))] == [
        "contradiction"
    ]
