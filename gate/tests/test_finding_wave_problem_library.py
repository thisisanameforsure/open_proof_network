# ruff: noqa: RUF001 — the registry fixtures are Lean source, with its double-struck letters
"""F14-T50: a ported problem file imports the library modules its own definitions use.

Admission run 4 (46993200975) refused erdos-668 `defs-elaboration` with "unexpected token '²'":
668.lean imports ErdosProblems/90.lean, whose definitions write `Finset ℝ²`, Geometry/2d.lean's
scoped notation. The registry's problem files reach the helper library through the
`FormalConjecturesUtil` hub, which the port collapses into `import Mathlib`, so the port of 90.lean
imported Mathlib alone: the scan for the library's names and notations ran over the file being
drafted and never over a problem file it imports.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from test_wave import HEADER, MODULE_HEAD, catalog_doc, load_tool, registry_file, write_registry

PLANE = (
    f"{HEADER}module\n\npublic import Mathlib.Analysis.InnerProductSpace.PiL2\n\n"
    "@[expose] public section\n\n"
    'scoped[EuclideanGeometry] notation "ℝ²" => EuclideanSpace ℝ (Fin 2)\n'
)
DOUBLING = (
    f"{HEADER}module\n\npublic import Mathlib.Order.Basic\n\n@[expose] public section\n\n"
    "namespace Lib\n\n/-- Twice. -/\ndef double (n : ℕ) : ℕ := 2 * n\n\nend Lib\n"
)
#: 90.lean's shape: definitions over the library's notation and names, and a conjecture.
DEFINES = (
    f"{MODULE_HEAD}open scoped EuclideanGeometry\n\nnamespace Erdos7121\n\n"
    "/-- No points. -/\ndef Pts (n : ℕ) : Set ℝ² := ∅\n\n"
    "/-- Twice, by the library. -/\ndef Dbl (n : ℕ) : ℕ := Lib.double n\n\n"
    "/--\nA question about 7121.\n-/\n@[category research open, AMS 11]\n"
    "theorem erdos_7121 : ∀ n : ℕ, Dbl n ≤ 2 * n := by\n  sorry\n\nend Erdos7121\n"
)
USES = registry_file(7122, " : ∀ n : ℕ, Erdos7121.Pts n = ∅ ∧ Erdos7121.Dbl n = n + n").replace(
    "public import FormalConjecturesUtil\n",
    "public import FormalConjecturesUtil\npublic import FormalConjectures.ErdosProblems.«7121»\n",
)
STEM = "ProblemErdosProblems7121"


def run(tmp_path: Path) -> tuple[Path, str]:
    fc, catalog, _doc = write_registry(tmp_path)
    lib = fc / "FormalConjecturesForMathlib"
    for rel, text in {"Geometry/2d.lean": PLANE, "Data/Lib.lean": DOUBLING}.items():
        (lib / rel).parent.mkdir(parents=True, exist_ok=True)
        (lib / rel).write_text(text, encoding="utf-8")
    problems = fc / "FormalConjectures" / "ErdosProblems"
    for n, text in {7121: DEFINES, 7122: USES}.items():
        (problems / f"{n}.lean").write_text(text, encoding="utf-8")
    doc: dict[str, Any] = catalog_doc()
    base = dict(doc["rows"][0])
    doc["rows"].append(
        {
            **base,
            "key": "erdos:7122",
            "file": "FormalConjectures/ErdosProblems/7122.lean",
            "decl": "erdos_7122",
            "statements": ["erdos_7122"],
            "docstring": "A question about 7122.",
            "nexus_attempted": ["erdos_7122"],
        }
    )
    catalog.write_text(json.dumps(doc), encoding="utf-8")
    out = tmp_path / "wave"
    argv = ["--catalog", str(catalog), "--fc", str(fc), "--out", str(out), "--key", "erdos:7122"]
    assert load_tool().main(argv) == 0
    return out, (out / "REPORT.md").read_text(encoding="utf-8")


def test_a_ported_problem_file_imports_the_library_notation_it_writes(tmp_path: Path) -> None:
    out, report = run(tmp_path)
    assert "`erdos:7122` → `erdos-7122/`" in report, report
    port = (out / "erdos-7122" / "defs" / f"{STEM}.lean").read_text(encoding="utf-8")
    assert "import Defs.Geometry2d\n" in port, port
    assert (out / "erdos-7122" / "defs" / "Geometry2d.lean").is_file()


def test_a_ported_problem_file_imports_the_library_names_it_uses(tmp_path: Path) -> None:
    out, _report = run(tmp_path)
    port = (out / "erdos-7122" / "defs" / f"{STEM}.lean").read_text(encoding="utf-8")
    assert "import Defs.DataLib\n" in port, port
    assert "erdos_7121" not in port, port
