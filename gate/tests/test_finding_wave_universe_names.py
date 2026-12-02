# ruff: noqa: RUF001 — the registry fixtures are Lean source, with its double-struck letters
"""F14-T45: a definition with explicit universes (`def chromaticCardinal.{u}`) is declared by name.

Admission run 3 (46971683886) refused erdos-75, -111, -918, -1068 and -1175 for "The environment
does not contain `SimpleGraph.chromaticCardinal`": the library writes
`noncomputable def chromaticCardinal.{u} {V : Type u} (G : SimpleGraph V) : Cardinal`, and the
declaration pattern allows `.` in a name, so it indexed `chromaticCardinal.` — a name no statement
uses. The hypergraph's `chromaticCardinal` was ported in its place.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from test_wave import HEADER, catalog_doc, load_tool, registry_file, write_registry

COLORING = (
    f"{HEADER}module\n\npublic import Mathlib.Order.Basic\n\n@[expose] public section\n\n"
    "namespace SimpleGraph\n\n/-- The chromatic cardinal. -/\n"
    "noncomputable def chromaticCardinal.{u} {V : Type u} (G : SimpleGraph V) : ℕ := 0\n\n"
    "end SimpleGraph\n"
)
USES = registry_file(7113, " : ∀ G : SimpleGraph ℕ, G.chromaticCardinal = 0 ∨ True")


def test_a_universe_suffixed_definition_is_indexed_by_its_name(tmp_path: Path) -> None:
    fc, catalog, _doc = write_registry(tmp_path)
    lib = fc / "FormalConjecturesForMathlib" / "Combinatorics" / "Coloring.lean"
    lib.parent.mkdir(parents=True, exist_ok=True)
    lib.write_text(COLORING, encoding="utf-8")
    (fc / "FormalConjectures" / "ErdosProblems" / "7113.lean").write_text(USES, encoding="utf-8")
    doc: dict[str, Any] = catalog_doc()
    base = dict(doc["rows"][0])
    doc["rows"].append(
        {
            **base,
            "key": "erdos:7113",
            "file": "FormalConjectures/ErdosProblems/7113.lean",
            "decl": "erdos_7113",
            "statements": ["erdos_7113"],
            "nexus_attempted": ["erdos_7113"],
        }
    )
    catalog.write_text(json.dumps(doc), encoding="utf-8")
    out = tmp_path / "wave"
    argv = ["--catalog", str(catalog), "--fc", str(fc), "--out", str(out), "--key", "erdos:7113"]
    assert load_tool().main(argv) == 0
    report = (out / "REPORT.md").read_text(encoding="utf-8")
    assert "`erdos:7113` → `erdos-7113/` (port: CombinatoricsColoring)" in report, report


FP = (
    f"{HEADER}module\n\npublic import Mathlib.Order.Basic\n\n@[expose] public section\n\n"
    "/-- The vector space `𝔽₂ⁿ`. -/\nabbrev 𝔽₂ (n : ℕ) := Fin n → ZMod 2\n"
)
USES_FP = registry_file(7114, " : ∀ n : ℕ, ∀ A : Finset (𝔽₂ n), A.card ≤ 2 ^ n ∨ True")


def test_a_definition_named_in_unicode_is_indexed(tmp_path: Path) -> None:
    """F14-T46: eight rows of run 3 (green-32, -40, -50, -52, -53, balister-gyori-schelp,
    f-eq-one-for-all, f-two-eq-one) refused "Function expected at 𝔽₂": the library's
    `abbrev 𝔽₂` (Data/ZMod/Fp.lean) was never indexed, because the declaration pattern required
    an ASCII first letter. Twenty-five registry declarations are named so (`δ`, `ω`, `χ`)."""
    fc, catalog, _doc = write_registry(tmp_path)
    lib = fc / "FormalConjecturesForMathlib" / "Data" / "Fp.lean"
    lib.parent.mkdir(parents=True, exist_ok=True)
    lib.write_text(FP, encoding="utf-8")
    (fc / "FormalConjectures" / "ErdosProblems" / "7114.lean").write_text(USES_FP, encoding="utf-8")
    doc: dict[str, Any] = catalog_doc()
    base = dict(doc["rows"][0])
    doc["rows"].append(
        {
            **base,
            "key": "erdos:7114",
            "file": "FormalConjectures/ErdosProblems/7114.lean",
            "decl": "erdos_7114",
            "statements": ["erdos_7114"],
            "nexus_attempted": ["erdos_7114"],
        }
    )
    catalog.write_text(json.dumps(doc), encoding="utf-8")
    out = tmp_path / "wave"
    argv = ["--catalog", str(catalog), "--fc", str(fc), "--out", str(out), "--key", "erdos:7114"]
    assert load_tool().main(argv) == 0
    report = (out / "REPORT.md").read_text(encoding="utf-8")
    assert "`erdos:7114` → `erdos-7114/` (port: DataFp)" in report, report
