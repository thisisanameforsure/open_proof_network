# ruff: noqa: RUF001 — the registry fixtures are Lean source, with its double-struck letters
"""F14-T51: a problem file's local macro, or local infix notation, is ported with its file.

Admission run 4 (46993200975) refused green-55 `statement-elaboration` with "unexpected token
'ⁿ'": 55.lean declares `local macro "𝔽ₚⁿ" : term => …` and the statement writes `𝔽ₚⁿ`. The port
moves the file's own definitions into `Local.lean` and makes a `local notation` plain there
(F14-T48), but a `local macro` stayed local, reaching nothing. And the scan that decides whether
the statement uses a file-local notation read `notation` lines alone, opening with their literal.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from test_wave import catalog_doc, load_tool, registry_file, write_registry

MACRO = 'local macro "𝔽ₚⁿ" : term => `(Fin 3)\n\n'
INFIX = 'local notation f " ≺≺ " g => f < g\n\n'
FILES = {
    7123: registry_file(7123, " : ∀ x : 𝔽ₚⁿ, x = x", before=MACRO),
    7124: registry_file(7124, " : ∀ n : ℕ, n ≺≺ n + 1", before=INFIX),
}


def run(tmp_path: Path) -> tuple[Path, str]:
    fc, catalog, _doc = write_registry(tmp_path)
    problems = fc / "FormalConjectures" / "ErdosProblems"
    for n, text in FILES.items():
        (problems / f"{n}.lean").write_text(text, encoding="utf-8")
    doc: dict[str, Any] = catalog_doc()
    base = dict(doc["rows"][0])
    for n in FILES:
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
    argv += ["--key", "erdos:7123", "--key", "erdos:7124"]
    assert load_tool().main(argv) == 0
    return out, (out / "REPORT.md").read_text(encoding="utf-8")


def test_a_local_macro_the_statement_writes_is_ported_plain(tmp_path: Path) -> None:
    out, report = run(tmp_path)
    assert "`erdos:7123` → `erdos-7123/` (port: Local)" in report, report
    local = (out / "erdos-7123" / "defs" / "Local.lean").read_text(encoding="utf-8")
    assert '\nmacro "𝔽ₚⁿ" : term =>' in local, local


def test_a_local_infix_notation_the_statement_writes_is_ported_plain(tmp_path: Path) -> None:
    out, report = run(tmp_path)
    assert "`erdos:7124` → `erdos-7124/` (port: Local)" in report, report
    local = (out / "erdos-7124" / "defs" / "Local.lean").read_text(encoding="utf-8")
    assert '\nnotation f " ≺≺ " g => f < g' in local, local
