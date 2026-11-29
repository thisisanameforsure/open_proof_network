"""The fixture development of F35-T4's tests: three small Lean modules on Lean core alone, and a
graph that holds them as an import. Shared by the fast tier and the lean tier, so the fake seam
and the real toolchain are driven over the same tree."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import yaml
from harness import GRAPH, TARGET

from opn_gate import config, import_build

NAME = "fix"
MODULES = ["Fix.Basic", "Fix.Main", "Fix.Order"]
ENTRY = "Fix.main_theorem"

BASIC = """\
namespace Fix

/-- Twice a number. -/
def double (n : Nat) : Nat := n + n

structure Pt where
  x : Nat
  y : Nat

theorem double_eq (n : Nat) : double n = 2 * n := by
  unfold double
  omega

end Fix
"""

ORDER = """\
import Fix.Basic

namespace Fix

private theorem step (n : Nat) : n ≤ n + n := by omega

theorem le_double (n : Nat) : n ≤ double n := by
  unfold double
  exact step n

instance : Inhabited Pt := ⟨⟨0, 0⟩⟩

end Fix
"""

MAIN = """\
import Fix.Basic
import Fix.Order

namespace Fix

theorem main_theorem (n : Nat) : n ≤ 2 * n := by
  rw [← double_eq]
  exact le_double n

end Fix
"""

#: The same development with a `sorry` two modules below the entry theorem.
ORDER_SORRY = ORDER.replace(
    "private theorem step (n : Nat) : n ≤ n + n := by omega",
    "private theorem step (n : Nat) : n ≤ n + n := by sorry",
)
#: … and with an axiom of its own there instead.
ORDER_AXIOM = ORDER.replace(
    "private theorem step (n : Nat) : n ≤ n + n := by omega",
    "axiom cheat : ∀ n : Nat, n ≤ n + n\n\nprivate theorem step (n : Nat) : n ≤ n + n := cheat n",
)

FILES = {"Fix/Basic.lean": BASIC, "Fix/Order.lean": ORDER, "Fix/Main.lean": MAIN}


def record(tree: str, **changes: Any) -> dict[str, Any]:
    doc: dict[str, Any] = {
        "schema": "import/v1",
        "target": TARGET,
        "name": NAME,
        "title": "A three-module fixture development",
        "sources": [
            {
                "id": "fixture",
                "url": "https://example.org/fixture",
                "commit": "1" * 40,
                "path": "",
                "dest": ["Fix/"],
                "licence": "Apache-2.0",
                "grant": None,
            }
        ],
        "patches": [],
        "module_roots": ["Fix"],
        "options": {"relaxedAutoImplicit": False, "maxSynthPendingDepth": 3},
        "entry_theorems": [ENTRY],
        "formal_authors": [{"name": "A. Fixture", "kind": "person"}],
        "informal_authors": ["A. Fixture"],
        "tree_sha256": tree,
        "curator": "thisisanameforsure",
        "date": "2026-11-29",
    }
    doc.update(changes)
    return doc


def make_graph(
    tmp_path: Path, files: dict[str, str] | None = None, **changes: Any
) -> tuple[Path, Path]:
    """A graph directory holding the fixture import under the propositional target, its record's
    tree hash computed from the files written. Answers ``(graph root, import directory)``."""
    root = tmp_path / "graph"
    target = root / "targets" / TARGET
    target.mkdir(parents=True)
    spec = json.loads((GRAPH / "targets" / TARGET / "gate-spec.json").read_text())
    (target / "gate-spec.json").write_text(json.dumps(spec, indent=2, sort_keys=True) + "\n")
    directory = import_build.import_dir(root, TARGET, NAME)
    for rel, text in (files or FILES).items():
        path = directory / "src" / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    write_record(directory, **changes)
    return root, directory


def write_record(directory: Path, **changes: Any) -> None:
    tree = import_build.tree_hash(directory / "src")
    (directory / "import.yaml").write_text(
        yaml.safe_dump(record(tree, **changes), sort_keys=True), encoding="utf-8"
    )


def commit_all(root: Path) -> str:
    """The graph as a git repository at one commit; the attestation names it."""

    def git(*args: str) -> str:
        # A hook exports GIT_DIR; a child git aimed elsewhere must not inherit it (2026-09-11).
        done = subprocess.run(
            ["git", "-C", str(root), *args],
            capture_output=True,
            text=True,
            check=True,
            env=config.child_environment(drop=config.GIT_REPO_VARIABLES),
        )
        return done.stdout.strip()

    git("init", "-q")
    git("add", "-A")
    git(
        "-c", "user.name=fixture", "-c", "user.email=fixture@example.org", "commit", "-q", "-m", "x"
    )
    return git("rev-parse", "HEAD")
