"""F35-T14: the import rehearsal (``gate/tools/import_rehearsal.py``) on the fixture.

The rehearsal plays an import as the graph's workflows would, on a clone, and reports each
step as pass, fail or not attempted. The first real use of it is Erdős 964 on Mathlib in CI
(``.github/workflows/import-rehearsal.yml``); here the same driver runs on the three-module
fixture: without a toolchain up to the import's pull request in the fast tier, and with the
real one through the build, the proofs, the gate, the post-merge record and the render in the
lean tier, the step-3 sandbox stood in by the local toolchain and the olean cache served
over https from the test.
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml
from conftest import FIXTURE_NETWORK_PIN
from import_build_support import ENTRY, NAME
from test_intake_import_proof import (
    CURATOR,
    ROOT,
    SECOND,
    SECOND_RELATION,
    SECOND_STATEMENT,
    SECOND_TERM,
    SECOND_WITNESS,
    STATEMENT,
    TARGET_ID,
    WITNESS,
    new_graph,
    record_doc,
    stage_import,
)

from opn_gate import cli, sandbox, schemas, toolchain

TOOLS = Path(__file__).resolve().parents[1] / "tools"


def load_tool() -> Any:
    spec = importlib.util.spec_from_file_location("import_rehearsal", TOOLS / "import_rehearsal.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def git(repo: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.org", *args],
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout.strip()


def clone_of_fixture(tmp_path: Path) -> Path:
    """The fixture graph as a git clone would hold it: one commit on ``main``."""
    root = new_graph(tmp_path)
    git(root, "init", "--quiet", "--initial-branch", "main")
    git(root, "add", "-A")
    git(root, "commit", "--quiet", "-m", "the fixture graph")
    return root


def write_inputs(tmp_path: Path, **changes: Any) -> Path:
    """The inputs directory of a rehearsal of the fixture import: a root, one further node that
    resolves it, a proof of each."""
    inputs = tmp_path / "inputs"
    (inputs / "root").mkdir(parents=True)
    (inputs / "nodes" / SECOND).mkdir(parents=True)
    (inputs / "target.yaml").write_text(yaml.safe_dump(record_doc()), encoding="utf-8")
    (inputs / "root" / "Statement.lean").write_text(STATEMENT, encoding="utf-8")
    (inputs / "root" / "Witness.lean").write_text(WITNESS, encoding="utf-8")
    node = inputs / "nodes" / SECOND
    (node / "Statement.lean").write_text(SECOND_STATEMENT, encoding="utf-8")
    (node / "Witness.lean").write_text(SECOND_WITNESS, encoding="utf-8")
    (node / "Relation.lean").write_text(SECOND_RELATION, encoding="utf-8")
    doc: dict[str, Any] = {
        "target": TARGET_ID,
        "root": ROOT,
        "curator": CURATOR,
        "record": "target.yaml",
        "statement": "root/Statement.lean",
        "witness": "root/Witness.lean",
        "nodes": [f"nodes/{SECOND}"],
        "proofs": [
            {"node": ROOT, "theorem": ENTRY},
            {"node": SECOND, "theorem": ENTRY, "term": SECOND_TERM},
        ],
    }
    doc.update(changes)
    (inputs / "rehearsal.yaml").write_text(yaml.safe_dump(doc), encoding="utf-8")
    return inputs


def write_grouping(inputs: Path) -> None:
    """A draft grouping over the fixture import: one group that resolves against the index the
    build writes, and one over a file the vendored tree does not hold, which rehearsal.yaml
    names to be dropped."""

    def group(gid: str, member: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": gid,
            "title": f"The group {gid}",
            "summary": "A group of the fixture draft.",
            "kind": "plumbing",
            "parent": None,
            "members": [member],
            "anchor": None,
            "coverage": "full",
            "covered_by": None,
            "why": None,
            "route": None,
            "basis": "read",
            "short": None,
        }

    doc = {
        "schema": "grouping/v2",
        "target": "some-other-target",
        "title": "The fixture development, grouped",
        "summary": "The fixture, grouped.",
        "leads": ROOT,
        "documents": [],
        "groups": [
            group("main", {"import": NAME, "declaration": ENTRY}),
            group("not-vendored", {"import": NAME, "modules": ["Fix.NeverVendored"]}),
        ],
        "comparisons": [
            {
                "group": "main",
                "member": {"node": ROOT},
                "document_says": "the fixture's statement",
                "lean_says": "the same statement",
                "relation": "equal",
                "material": False,
                "cost": None,
            }
        ],
        "author": CURATOR,
        "drafted_with": None,
        "date": "2026-12-03",
        "supersedes": None,
    }
    (inputs / "grouping.yaml").write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")


def rows(report: dict[str, Any]) -> dict[str, str]:
    return {str(row["step"]): str(row["status"]) for row in report["steps"]}


def said(report: dict[str, Any]) -> str:
    return json.dumps(report, indent=1, ensure_ascii=False)[:20000]


# --- fast tier: no toolchain, up to the import's pull request ------------------------------------


def unlicensed_plan(tmp_path: Path, staged: Path) -> Path:
    """A vendoring plan whose one source states no licence, over a repository holding the
    fixture development."""
    repo = tmp_path / "source-repo"
    shutil.copytree(staged / "src", repo)
    git(repo, "init", "--quiet")
    git(repo, "add", "-A")
    git(repo, "commit", "--quiet", "-m", "the development")
    plan = {
        "target": TARGET_ID,
        "name": NAME,
        "title": "A three-module fixture development",
        "curator": CURATOR,
        "entry_modules": ["Fix.Main"],
        "module_roots": ["Fix"],
        "options": {},
        "entry_theorems": [ENTRY],
        "formal_authors": [{"name": "A. Fixture", "kind": "person"}],
        "informal_authors": ["A. Fixture"],
        "sources": [
            {
                "id": "fixture",
                "url": "https://example.org/fixture",
                "commit": git(repo, "rev-parse", "HEAD"),
                "path": "",
                "roots": ["Fix"],
                "licence": None,
                "grant": None,
            }
        ],
    }
    path = tmp_path / "plan.yaml"
    path.write_text(yaml.safe_dump(plan), encoding="utf-8")
    return repo


def test_without_a_grant_the_import_is_shown_refused_and_with_the_placeholder_it_is_staged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The order the command prints, each pull request classified by the gate in its mode, and
    the unlicensed import refused by its code before the placeholder grant is put in. A run
    that stops early, or cannot render, is never reported ready."""
    tool = load_tool()
    graph = clone_of_fixture(tmp_path)
    repo = unlicensed_plan(tmp_path, stage_import(tmp_path))
    inputs = write_inputs(tmp_path, plan="../plan.yaml")
    monkeypatch.setattr(tool.vendor_import, "clone", lambda _url, _commit, _dest, _patterns: repo)
    rehearsal = tool.Rehearsal(
        inputs,
        graph,
        tmp_path / "work",
        sandbox=False,
        image=None,
        cache=None,
        placeholder_grant=True,
        no_toolchain=True,
        until="import",
    )
    report = rehearsal.run()
    got = rows(report)
    for name in (
        "with no grant the import is refused: import-unlicensed",
        "vendor the import",
        "intake import-proof, classified as an intake",
        "merge the intake",
        "the import pull request with no grant is refused: import-unlicensed",
        "the import pull request, classified in mode import",
        "merge the import",
    ):
        assert got.get(name) == "pass", said(report)
    assert report["counts"]["fail"] == 0, said(report)
    # Not ready: the renders were not attempted and the run stopped at the import.
    assert report["ready"] is False and report["counts"]["not-attempted"] >= 1
    intake_row = next(r for r in report["steps"] if r["step"].startswith("intake import-proof"))
    assert [line.split(" (")[0] for line in intake_row["plan"]] == [
        "1. intake",
        f"2. import {NAME}",
        f"3. import build {NAME}",
        f"4. node {SECOND}",
        f"5. proof {ROOT}",
        f"6. proof {SECOND}",
    ]
    # The placeholder is in the clone's record, says what it is, and is named among the stand-ins.
    record = yaml.safe_load(
        (graph / "targets" / TARGET_ID / "imports" / NAME / "import.yaml").read_text()
    )
    assert record["sources"][0]["grant"]["grantor"] == tool.PLACEHOLDER
    assert any("placeholder grant" in line for line in report["stand_ins"])
    # Nothing of the clone's history is the unlicensed record's.
    assert "no-grant" not in git(graph, "branch", "--list")


def test_without_the_flag_an_unlicensed_import_stops_the_rehearsal_there(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tool = load_tool()
    graph = clone_of_fixture(tmp_path)
    repo = unlicensed_plan(tmp_path, stage_import(tmp_path))
    inputs = write_inputs(tmp_path, plan="../plan.yaml")
    monkeypatch.setattr(tool.vendor_import, "clone", lambda _url, _commit, _dest, _patterns: repo)
    rehearsal = tool.Rehearsal(
        inputs,
        graph,
        tmp_path / "work",
        sandbox=False,
        image=None,
        cache=None,
        placeholder_grant=False,
        no_toolchain=True,
    )
    report = rehearsal.run()
    got = rows(report)
    assert got["with no grant the import is refused: import-unlicensed"] == "pass"
    assert got["vendor the import"] == "not-attempted" and report["ready"] is False
    assert not (graph / "targets" / TARGET_ID).exists()


# --- lean tier: the whole flow on the real toolchain ---------------------------------------------


@pytest.mark.lean
def test_real_rehearsal_of_the_fixture_import_passes_every_step(
    tmp_path: Path,
    real_toolchain: toolchain.LocalToolchain,
    lean_pkg: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Intake with real admission, the import, the import build, its signature, the further
    node's proposal and admission, each proof written by the helper, prechecked, gated, merged,
    re-derived, signed, rendered and credited: every row passes, and the rendered state is the
    one an import should leave."""
    tool = load_tool()
    # The cache is the rehearsal's own: a directory served over https from this process with a
    # certificate made here, read back through the gate's unchanged `HttpStore`.
    served = tool.CacheServer(tmp_path / "served", tmp_path / "tls", 0)
    served.start()
    monkeypatch.setenv("SSL_CERT_FILE", str(served.bundle))
    seam = toolchain.LocalToolchain(real_toolchain.elan, lean_pkg)
    monkeypatch.setattr(toolchain.LocalToolchain, "from_settings", classmethod(lambda _c, _s: seam))

    class LocalSandbox(toolchain.LocalToolchain):
        """The step-3 sandbox's place, taken by the local toolchain: same calls, no container."""

        def __init__(self, image: str, caps: sandbox.Caps, **_mounts: Any) -> None:
            super().__init__(real_toolchain.elan, lean_pkg)
            self.image, self.caps = image, caps

        def scoped(self, **_mounts: Any) -> LocalSandbox:
            return self

    monkeypatch.setattr(sandbox, "SandboxToolchain", LocalSandbox)
    monkeypatch.setattr(cli, "ensure_image", lambda _spec, *, build: "local")
    graph = clone_of_fixture(tmp_path)
    inputs = write_inputs(tmp_path, grouping="grouping.yaml", grouping_drop=["not-vendored"])
    write_grouping(inputs)
    rehearsal = tool.Rehearsal(
        inputs,
        graph,
        tmp_path / "work",
        sandbox=False,
        image=None,
        cache=served,
        placeholder_grant=False,
        staged_import=stage_import(tmp_path),
        # conftest tells every in-process run it runs, clean, at the fixtures' pin (F07-T65); a
        # reproduction is identical only from the commit the target's spec pins.
        network_commit=FIXTURE_NETWORK_PIN,
    )
    try:
        report = rehearsal.run()
    finally:
        served.stop()
    bad = {name: status for name, status in rows(report).items() if status != "pass"}
    assert not bad, said(report)
    assert report["ready"] is True and report["verdict"] == "READY"
    # The draft grouping resolves against the index the build wrote, once the group over a
    # file the import does not vendor is dropped, and the report says which was.
    grouped = next(r for r in report["steps"] if r["step"].startswith("the drafted grouping"))
    assert grouped["dropped_groups"] == ["not-vendored"] and grouped["groups"] == 1
    assert grouped["index_loaded"] is True and grouped["problems"] == {}
    published = next(r for r in report["steps"] if r["step"].startswith("publish the oleans"))
    assert published["url"].startswith("https://localhost:") and published["objects"]
    state = next(r for r in report["steps"] if r["step"].startswith("the rendered state"))
    assert state["statuses"] == {ROOT: "proved", SECOND: "proved"}
    assert state["origin"] == "imported"
    merged = [r for r in report["steps"] if r["step"].endswith("merged, re-derived, signed")]
    assert [m["imports"][0]["used"] for m in merged] == [[ENTRY], [ENTRY]]
    # Each proof's ledger line is the upstreaming line and names the import's authors (Q27).
    lines = [r for r in report["steps"] if r["step"].endswith("the ledger's line")]
    assert [line["line"] for line in lines] == ["upstreaming", "upstreaming"]
    assert all(line["imported"][0]["developments"][0]["name"] == NAME for line in lines)
    reproduced = [r for r in report["steps"] if "reproduce" in r["step"]]
    assert len(reproduced) == 2
    # The root's proof was recorded with a simulated review, and the report says so.
    assert any("simulated approving review" in line for line in report["stand_ins"])
    for record in sorted((graph / "attestations").glob("9*.json")):
        doc = schemas.load_json(record)
        assert doc["verdict"] == "pass" and doc["signature"]["kind"] == "gate"
