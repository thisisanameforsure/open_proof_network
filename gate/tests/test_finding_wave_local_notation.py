# ruff: noqa: RUF001, RUF002, RUF003 — the registry fixtures are Lean source, with its double-struck letters
"""F14-T48: a library module's `local notation` reaches no other file, and its port keeps it local.

Admission run 3 (46971683886) refused dickson-, schinzel-, bunyakovsky-, bateman-horn-conjecture and
lehmer-mahler-measure-problem: "The argument X has type ?m.1[X] but is expected to have type
Type … in the application MvPolynomial.homogeneousSubmodule". Their statements write Mathlib's
polynomial ring `ℤ[X]`; the library's AlgebraicGeometry/ProjectiveSpace.lean declares
`local notation "ℤ[" n "]" => homogeneousSubmodule n ℤ`. The driver indexed the local notation as
the module's vocabulary, so the literal `ℤ[` ported the module, and the port made the notation
plain, so it captured `ℤ[X]` in the statement.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from test_wave import HEADER, catalog_doc, load_tool, registry_file, write_registry

PROJECTIVE = (
    f"{HEADER}module\n\npublic import Mathlib.Order.Basic\n\n@[expose] public section\n\n"
    'local notation "ℤ[" n "]" => Fin n\n\n'
    "/-- A space. -/\ndef ProjSpace (n : ℕ) : Type := ℤ[n]\n"
)
#: Mathlib's `ℤ[X]`, with the library's literal in it.
POLY = registry_file(7117, " : ∃ p : ℤ[X], p = p", before="open Polynomial\n\n")
#: The module's definition, used: the module is ported, its notation stays local.
USES_SPACE = registry_file(7118, " : ∀ x : ProjSpace 2, x = x ∨ True")


def run(tmp_path: Path) -> tuple[Path, str]:
    fc, catalog, _doc = write_registry(tmp_path)
    lib = fc / "FormalConjecturesForMathlib" / "AlgebraicGeometry" / "ProjectiveSpace.lean"
    lib.parent.mkdir(parents=True, exist_ok=True)
    lib.write_text(PROJECTIVE, encoding="utf-8")
    problems = fc / "FormalConjectures" / "ErdosProblems"
    files = {7117: POLY, 7118: USES_SPACE}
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
    argv += ["--key", "erdos:7117", "--key", "erdos:7118"]
    assert load_tool().main(argv) == 0
    return out, (out / "REPORT.md").read_text(encoding="utf-8")


def test_a_local_library_notation_ports_nothing(tmp_path: Path) -> None:
    _out, report = run(tmp_path)
    assert "- `erdos:7117` → `erdos-7117/`\n" in report, report


def test_a_ported_library_module_keeps_its_notation_local(tmp_path: Path) -> None:
    out, report = run(tmp_path)
    assert "`erdos:7118` → `erdos-7118/` (port: AlgebraicGeometryProjectiveSpace)" in report, report
    port = (out / "erdos-7118" / "defs" / "AlgebraicGeometryProjectiveSpace.lean").read_text(
        encoding="utf-8"
    )
    assert 'local notation "ℤ[" n "]" => Fin n' in port, port
