"""F14-T53: a library's scoped notation is a file's vocabulary only where the file opens its scope.

The catalog dry run of F14-T50 (a ported problem file imports the library modules its definitions
use) showed green-88's port of Arxiv/1609.08688 gaining AdditiveCharacter.lean, because the file
names a variable `e` and the library declares `scoped[ExponentialSum] notation "e" => …`. A
scoped notation reaches a file that opens its namespace and no other; imported where it is not
meant, it would capture the variable.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from test_wave import HEADER, catalog_doc, load_tool, registry_file, write_registry

CHARACTER = (
    f"{HEADER}module\n\npublic import Mathlib.Order.Basic\n\n@[expose] public section\n\n"
    "/-- The character. -/\ndef additiveChar (n : Nat) : Nat := n\n\n"
    'scoped[ExponentialSum] notation "e" => additiveChar\n'
)
#: Opens the scope and writes the notation: the module is ported.
OPENS = registry_file(7127, " : ∀ n : Nat, e n = n", before="open scoped ExponentialSum\n\n")
#: Writes `e` as its own variable and opens nothing: nothing is ported.
VARIABLE = registry_file(7128, " : ∀ e : Nat, e = e")


def run(tmp_path: Path) -> tuple[Path, str]:
    fc, catalog, _doc = write_registry(tmp_path)
    lib = fc / "FormalConjecturesForMathlib" / "Analysis" / "AdditiveCharacter.lean"
    lib.parent.mkdir(parents=True, exist_ok=True)
    lib.write_text(CHARACTER, encoding="utf-8")
    problems = fc / "FormalConjectures" / "ErdosProblems"
    files = {7127: OPENS, 7128: VARIABLE}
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
    argv += ["--key", "erdos:7127", "--key", "erdos:7128"]
    assert load_tool().main(argv) == 0
    return out, (out / "REPORT.md").read_text(encoding="utf-8")


def test_a_scoped_notation_whose_scope_is_opened_ports_its_module(tmp_path: Path) -> None:
    _out, report = run(tmp_path)
    assert "`erdos:7127` → `erdos-7127/` (port: AnalysisAdditiveCharacter)\n" in report, report


def test_a_scoped_notation_whose_scope_is_not_opened_ports_nothing(tmp_path: Path) -> None:
    _out, report = run(tmp_path)
    assert "- `erdos:7128` → `erdos-7128/`\n" in report, report
