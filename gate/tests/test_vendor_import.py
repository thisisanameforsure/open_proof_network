"""F35-T13 (R1; Q30): ``gate/tools/vendor_import.py`` stages an import from pinned commits.

The first real development (Erdős 964) showed what a hand-made staging directory gets wrong:
its repository holds six modules under the entry theorem's own prefix that the proof never
imports and nobody built at the pin, and ``import-build`` compiles every module under the
record's roots. The tool copies the import closure of the entry modules and nothing else,
records each patch it applied, and holds what it staged to the import mode's own checks.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

from opn_gate import import_build, imports, intake, schemas

TOOL = Path(__file__).resolve().parents[1] / "tools" / "vendor_import.py"
TARGET_ID = "imp-vendored"
NAME = "dev"

MAIN = "import Dev.Util\nimport Lib.Core\n\ntheorem Dev.main : True := Lib.core\n"
UTIL = "/- a block comment\n   over two lines -/\nimport Dev.Util.Deep\n\ndef Dev.util := 1\n"
DEEP = "def Dev.deep := 2\n"
#: Under the root, imported by nothing the entry module reaches, and not Lean that compiles.
STRAY = "import Dev.Util\n\nthis module was never built at the pin\n"
CORE_OLD = "theorem Lib.core : True := by\n  trivial_old\n"
CORE_NEW = "theorem Lib.core : True := by\n  trivial\n"
PATCH = """\
--- a/pkg/Lib/Core.lean
+++ b/pkg/Lib/Core.lean
@@ -1,2 +1,2 @@
 theorem Lib.core : True := by
-  trivial_old
+  trivial
"""


def load_tool() -> Any:
    spec = importlib.util.spec_from_file_location("vendor_import", TOOL)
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


def make_repo(path: Path, files: dict[str, str]) -> str:
    """A git repository holding ``files``, and the commit that holds them."""
    path.mkdir(parents=True)
    git(path, "init", "--quiet")
    for rel, text in files.items():
        dest = path / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text, encoding="utf-8")
    git(path, "add", "-A")
    git(path, "commit", "--quiet", "-m", "fixture")
    return git(path, "rev-parse", "HEAD")


@pytest.fixture
def sources(tmp_path: Path) -> dict[str, Any]:
    """Two source repositories: the development (with a stray module and the patch it ships
    for its dependency) and the dependency it patches, under a sub-directory, with a licence."""
    dev = tmp_path / "dev-repo"
    dev_commit = make_repo(
        dev,
        {
            "lean/Dev/Main.lean": MAIN,
            "lean/Dev/Util.lean": UTIL,
            "lean/Dev/Util/Deep.lean": DEEP,
            "lean/Dev/Stray.lean": STRAY,
            "lean/patches/lib.patch": PATCH,
            "README.md": "not vendored\n",
        },
    )
    lib = tmp_path / "lib-repo"
    lib_commit = make_repo(
        lib,
        {
            "pkg/Lib/Core.lean": CORE_OLD,
            "pkg/Lib/Unused.lean": "def Lib.unused := 0\n",
            "LICENSE": "Apache\n",
        },
    )
    return {"dev": dev, "dev_commit": dev_commit, "lib": lib, "lib_commit": lib_commit}


def plan_doc(sources: dict[str, Any], **changes: Any) -> dict[str, Any]:
    doc: dict[str, Any] = {
        "target": TARGET_ID,
        "name": NAME,
        "title": "A two-source fixture development",
        "curator": "thisisanameforsure",
        "entry_modules": ["Dev.Main"],
        "module_roots": ["Dev", "Lib"],
        "options": {"maxSynthPendingDepth": 3},
        "entry_theorems": ["Dev.main"],
        "formal_authors": [{"name": "A. Fixture", "kind": "person"}],
        "informal_authors": ["A. Fixture"],
        "sources": [
            {
                "id": "dev",
                "url": "https://example.org/dev",
                "commit": sources["dev_commit"],
                "path": "lean",
                "roots": ["Dev"],
                "licence": "MIT",
                "grant": None,
            },
            {
                "id": "lib",
                "url": "https://example.org/lib",
                "commit": sources["lib_commit"],
                "path": "pkg",
                "roots": ["Lib"],
                "licence": "Apache-2.0",
                "grant": None,
                "notice": "Lib, Apache-2.0",
                "licence_files": ["LICENSE"],
            },
        ],
        "patches": [
            {
                "source": "lib",
                "from": "dev",
                "file": "lean/patches/lib.patch",
                "description": "the dependency moved to the pin",
            }
        ],
    }
    doc.update(changes)
    return doc


def run_tool(
    tmp_path: Path,
    sources: dict[str, Any],
    plan: dict[str, Any],
    capsys: pytest.CaptureFixture[str],
) -> tuple[int, dict[str, Any], str]:
    plan_path = tmp_path / "plan.yaml"
    plan_path.write_text(yaml.safe_dump(plan), encoding="utf-8")
    argv = ["--plan", str(plan_path), "--out", str(tmp_path / "staged"), "--date", "2026-12-02"]
    argv += ["--checkout", f"dev={sources['dev']}", "--checkout", f"lib={sources['lib']}"]
    code = load_tool().main(argv)
    captured = capsys.readouterr()
    report = json.loads(captured.out) if captured.out.strip() else {}
    return code, report, captured.err


def staged_files(tmp_path: Path) -> list[str]:
    src = tmp_path / "staged" / NAME / "src"
    return sorted(p.relative_to(src).as_posix() for p in src.rglob("*") if p.is_file())


def test_only_the_import_closure_of_the_entry_modules_is_vendored(
    tmp_path: Path, sources: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    """The stray module under the root, and the dependency's unused one, are left behind: a
    module nobody built at the pin would refuse the whole import at the import build."""
    code, report, err = run_tool(tmp_path, sources, plan_doc(sources), capsys)
    assert code == 0, err
    assert staged_files(tmp_path) == [
        "Dev/Main.lean",
        "Dev/Util.lean",
        "Dev/Util/Deep.lean",
        "Lib/Core.lean",
        "Lib/LICENSE",
    ]
    assert report["modules"] == {"Dev": 3, "Lib": 1} and report["files"] == 5
    # What the import build would compile is exactly what was copied.
    src = tmp_path / "staged" / NAME / "src"
    assert sorted(import_build.modules_of(src, ["Dev", "Lib"])) == [
        "Dev.Main",
        "Dev.Util",
        "Dev.Util.Deep",
        "Lib.Core",
    ]


def test_the_files_are_the_sources_bytes_and_the_patched_text_where_a_patch_applies(
    tmp_path: Path, sources: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    code, report, err = run_tool(tmp_path, sources, plan_doc(sources), capsys)
    assert code == 0, err
    src = tmp_path / "staged" / NAME / "src"
    assert (src / "Dev/Util.lean").read_text() == UTIL
    assert (src / "Lib/Core.lean").read_text() == CORE_NEW
    assert report["patches"] == [
        {
            "source": "lib",
            "origin": f"https://example.org/dev/blob/{sources['dev_commit']}/lean/patches/lib.patch",
            "sha256": hashlib.sha256(PATCH.encode()).hexdigest(),
            "description": "the dependency moved to the pin",
        }
    ]


def test_the_record_is_import_v1_names_the_tree_and_passes_the_import_modes_checks(
    tmp_path: Path, sources: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    code, report, err = run_tool(tmp_path, sources, plan_doc(sources), capsys)
    assert code == 0, err
    directory = tmp_path / "staged" / NAME
    record = schemas.load_yaml(directory / "import.yaml", "import/v1")
    assert record["tree_sha256"] == imports.tree_hash(directory / "src") == report["tree_sha256"]
    assert [(s["id"], s["path"], s["dest"]) for s in record["sources"]] == [
        ("dev", "lean", ["Dev/"]),
        ("lib", "pkg", ["Lib/"]),
    ]
    assert record["sources"][1]["notice"] == "Lib, Apache-2.0"
    assert record["patches"] == report["patches"] and report["problems"] == []
    # `intake import-proof --import` takes the directory as staged.
    assert intake.read_import(directory, target_id=TARGET_ID) == record


def test_a_source_with_no_licence_and_no_grant_is_staged_and_reported_unlicensed(
    tmp_path: Path, sources: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    """The tool stages what the plan says and says what the gate will say: exit 1, by code."""
    plan = plan_doc(sources)
    plan["sources"][0]["licence"] = None
    code, report, _err = run_tool(tmp_path, sources, plan, capsys)
    assert code == 1
    assert [p["code"] for p in report["problems"]] == ["import-unlicensed"]
    assert (tmp_path / "staged" / NAME / "import.yaml").is_file()


def test_a_recorded_grant_is_what_lets_an_unlicensed_source_pass(
    tmp_path: Path, sources: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    plan = plan_doc(sources)
    plan["sources"][0].update(
        licence=None,
        grant={
            "grantor": "A. Fixture",
            "date": "2026-12-01",
            "licence": "Apache-2.0",
            "scope": "the repository",
            "kept": "a message",
        },
    )
    code, report, err = run_tool(tmp_path, sources, plan, capsys)
    assert code == 0, err
    assert report["problems"] == []


def test_a_checkout_at_another_commit_or_with_local_changes_is_refused(
    tmp_path: Path, sources: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    plan = plan_doc(sources)
    plan["sources"][1]["commit"] = "0" * 40
    code, _report, err = run_tool(tmp_path, sources, plan, capsys)
    assert code == 2 and "is at" in err and not (tmp_path / "staged" / NAME).exists()
    (sources["dev"] / "lean/Dev/Util.lean").write_text(UTIL + "-- edited\n", encoding="utf-8")
    code, _report, err = run_tool(tmp_path, sources, plan_doc(sources), capsys)
    assert code == 2 and "local changes" in err and not (tmp_path / "staged" / NAME).exists()


def test_an_import_no_file_answers_and_a_patch_that_does_not_apply_are_named(
    tmp_path: Path, sources: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    plan = plan_doc(sources, entry_modules=["Dev.Missing"])
    code, _report, err = run_tool(tmp_path, sources, plan, capsys)
    assert code == 2 and "Dev.Missing" in err
    plan = plan_doc(sources)
    plan["patches"][0]["source"] = "dev"  # the patch is for the other source's files
    code, _report, err = run_tool(tmp_path, sources, plan, capsys)
    assert code == 2 and "does not apply" in err


def test_a_root_two_sources_claim_or_none_supplies_is_refused(
    tmp_path: Path, sources: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    plan = plan_doc(sources)
    plan["sources"][1]["roots"] = ["Dev"]
    code, _report, err = run_tool(tmp_path, sources, plan, capsys)
    assert code == 2 and "both" in err
    plan = plan_doc(sources, module_roots=["Dev", "Lib", "Other"])
    code, _report, err = run_tool(tmp_path, sources, plan, capsys)
    assert code == 2 and "Other" in err


def test_one_repository_under_two_grants_is_two_sources_and_every_file_has_one(
    tmp_path: Path, sources: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    """F35-Q3: the main file of Erdős 964 and the modules beneath it are one repository at one
    commit with two rights holders. A source may name the modules it supplies, taking them out
    of the root another source supplies, and each file of the tree still falls under exactly
    one source's ``dest``."""
    plan = plan_doc(sources)
    grant = {
        "grantor": "A. Second",
        "date": "2026-12-01",
        "licence": "MIT",
        "scope": "one file",
        "kept": "a message",
    }
    main_file = {**plan["sources"][0], "id": "dev-main", "licence": None, "grant": grant}
    del main_file["roots"]
    main_file["modules"] = ["Dev.Main"]
    plan["sources"].insert(1, main_file)
    plan_path = tmp_path / "plan.yaml"
    plan_path.write_text(yaml.safe_dump(plan), encoding="utf-8")
    argv = ["--plan", str(plan_path), "--out", str(tmp_path / "staged"), "--date", "2026-12-02"]
    argv += ["--checkout", f"dev={sources['dev']}", "--checkout", f"dev-main={sources['dev']}"]
    argv += ["--checkout", f"lib={sources['lib']}"]
    code = load_tool().main(argv)
    captured = capsys.readouterr()
    assert code == 0, captured.err + captured.out
    record = schemas.load_yaml(tmp_path / "staged" / NAME / "import.yaml", "import/v1")
    assert [(s["id"], s["dest"]) for s in record["sources"]] == [
        ("dev", ["Dev/Util.lean", "Dev/Util/"]),
        ("dev-main", ["Dev/Main.lean"]),
        ("lib", ["Lib/"]),
    ]
    assert record["sources"][1]["grant"] == grant
    assert json.loads(captured.out)["problems"] == []
