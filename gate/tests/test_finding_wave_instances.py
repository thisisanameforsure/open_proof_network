# ruff: noqa: RUF002 — the registry fixtures are Lean source, with its symbols
"""F14-T55: a problem file's own instance is the statement's, though nothing names it.

Admission run 4 (46993200975) refused banach-mazur-rotation-problem `statement-elaboration`
("failed to synthesize SMul (E ≃ₗᵢ[ℝ] E) ↑(sphere 0 1)"): its file declares
`instance … : MulAction (E ≃ₗᵢ[ℝ] E) (sphere (0 : E) 1)` and nothing else the statement uses, so
no Local.lean was ported. The port follows names, and an instance has none.

A library module's instance has the same shape (green-93's DirichletCharacter decidability, run 5;
erdos-906's `Algebra R[X] (S → S)`, run 4), but no rule over the text tells which drafts need one:
keyed on the instance's namespace and the names its type mentions, the whole catalog gained
modules in 163 drafts for the two that need them. Those two are a curator's.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from test_wave import catalog_doc, load_tool, registry_file, write_registry

#: No instance and no name of its file: nothing is ported.
PLAIN = registry_file(7133, " : ∀ n : Nat, n = n")
LOCAL_INSTANCE = "/-- An action. -/\ninstance : Inhabited (Fin 7134) where\n  default := 0\n\n"
#: The file's own instance, and no name of the file's in the statement: Local.lean is ported.
OWN = registry_file(7134, " : ∀ x : Fin 7134, x = x", before=LOCAL_INSTANCE)


def run(tmp_path: Path) -> str:
    fc, catalog, _doc = write_registry(tmp_path)
    problems = fc / "FormalConjectures" / "ErdosProblems"
    files = {7133: PLAIN, 7134: OWN}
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
    for n in files:
        argv += ["--key", f"erdos:{n}"]
    assert load_tool().main(argv) == 0
    return (out / "REPORT.md").read_text(encoding="utf-8")


def test_a_file_without_an_instance_ports_nothing(tmp_path: Path) -> None:
    assert "- `erdos:7133` → `erdos-7133/`\n" in run(tmp_path)


def test_the_files_own_instance_ports_its_definitions(tmp_path: Path) -> None:
    report = run(tmp_path)
    assert "`erdos:7134` → `erdos-7134/` (port: Local)\n" in report, report
