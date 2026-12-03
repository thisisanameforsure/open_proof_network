# ruff: noqa: RUF001 — the registry fixtures are Lean source, with its symbols
"""F14-T49: a library notation whose pattern opens with a variable is the library's vocabulary.

Admission run 4 (46993200975) refused erdos-14, -80, -749, -1109, green-9-ii and green-9-iii
`statement-elaboration` with "expected token": their statements write the registry's Vinogradov
notation, `f ≪ g` and `f ≫ g`, which Analysis/Asymptotics/Basic.lean declares as
`notation g " ≪ " f => …`. The driver's notation index read only a pattern whose first item is
the literal (`notation "ℝ²" => …`), so an infix one was never indexed and its module never ported.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from test_wave import HEADER, catalog_doc, load_tool, registry_file, write_registry

ASYMPTOTICS = (
    f"{HEADER}module\n\npublic import Mathlib.Analysis.Asymptotics.Defs\n\n"
    "@[expose] public section\n\n"
    'notation f " ≫ " g => Asymptotics.IsBigO Filter.atTop (g : ℕ → ℝ) (f : ℕ → ℝ)\n'
    'notation g " ≪ " f => Asymptotics.IsBigO Filter.atTop (g : ℕ → ℝ) (f : ℕ → ℝ)\n'
)
#: The registry's own shape: Vinogradov's notation between two sequences.
USES = registry_file(7119, " : (fun n : ℕ => (n : ℝ)) ≪ (fun n : ℕ => (n : ℝ))")
#: No notation in it: nothing is ported.
PLAIN = registry_file(7120, " : ∀ n : ℕ, n = n")


def run(tmp_path: Path) -> tuple[Path, str]:
    fc, catalog, _doc = write_registry(tmp_path)
    lib = fc / "FormalConjecturesForMathlib" / "Analysis" / "Asymptotics" / "Basic.lean"
    lib.parent.mkdir(parents=True, exist_ok=True)
    lib.write_text(ASYMPTOTICS, encoding="utf-8")
    problems = fc / "FormalConjectures" / "ErdosProblems"
    files = {7119: USES, 7120: PLAIN}
    for n, text in files.items():
        (problems / f"{n}.lean").write_text(text, encoding="utf-8")
    doc: dict[str, Any] = catalog_doc()
    base = dict(doc["rows"][0])
    for n in files:
        doc["rows"].append(
            {
                **base,
                "key": f"erdos:{n}",
                "file": f"FormalConjectures/ErdosProblems/{n}.lean",
                "decl": f"erdos_{n}",
                "statements": [f"erdos_{n}"],
                "nexus_attempted": [f"erdos_{n}"],
            }
        )
    catalog.write_text(json.dumps(doc), encoding="utf-8")
    out = tmp_path / "wave"
    argv = ["--catalog", str(catalog), "--fc", str(fc), "--out", str(out)]
    argv += ["--key", "erdos:7119", "--key", "erdos:7120"]
    assert load_tool().main(argv) == 0
    return out, (out / "REPORT.md").read_text(encoding="utf-8")


def test_an_infix_library_notation_ports_its_module(tmp_path: Path) -> None:
    out, report = run(tmp_path)
    assert "`erdos:7119` → `erdos-7119/` (port: AnalysisAsymptoticsBasic)" in report, report
    port_path = out / "erdos-7119" / "defs" / "AnalysisAsymptoticsBasic.lean"
    port = port_path.read_text(encoding="utf-8")
    assert 'notation g " ≪ " f =>' in port, port


def test_a_statement_without_the_notation_ports_nothing(tmp_path: Path) -> None:
    _out, report = run(tmp_path)
    assert "- `erdos:7120` → `erdos-7120/`\n" in report, report
