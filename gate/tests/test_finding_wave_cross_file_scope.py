# ruff: noqa: RUF001 — the registry fixtures are Lean source, with its double-struck letters
"""F14-T38: a namespace is another file's only when that file is imported.

The 2026-12-02 dry run over the 982 open rows not yet on the graph refused 233 as cross-file
statements, and 223 of them import no other problem file: they open Mathlib's own namespaces
(`Nat` 89 times, `Set` 67, `SimpleGraph` 52, `Matrix` 25), which some problem file somewhere also
extends. A file can see another problem file's declarations only through an import, so the rule
counts the namespaces of the problem files a file imports, and nothing else.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from test_wave import MODULE_HEAD, catalog_doc, load_tool, registry_file, write_registry

#: A problem file that extends Mathlib's `Nat` namespace with a definition of its own.
EXTENDS_NAT = (
    f"{MODULE_HEAD}namespace Nat\n\ndef Seven (n : ℕ) : Prop := n = 7\n\nend Nat\n\n"
    "namespace Erdos7101\n\n/--\nA question about 7101.\n-/\n@[category research open, AMS 11]\n"
    "theorem erdos_7101 : ∀ n : ℕ, n = n := by\n  sorry\n\nend Erdos7101\n"
)
#: Opens `Nat`, imports no problem file: Mathlib's namespace, not 7101's.
OPENS_NAT = registry_file(7102, " : ∀ n : ℕ, n.succ ≠ 0", before="open Nat\n\n")
#: Imports 7001 and opens its namespace: a cross-file statement (green-77's shape).
IMPORTS_7001 = registry_file(7103, " : ∀ n : ℕ, n = n", before="open Erdos7001\n\n").replace(
    "public import FormalConjecturesUtil\n",
    "public import FormalConjecturesUtil\npublic import FormalConjectures.ErdosProblems.«7001»\n",
)


#: A file whose statement uses a class the catalog's `local_defs` does not list
#: (WeaklyFirstCountable.lean: the catalog lists `IsCellularFamily` and `souslinNumber`, the
#: statement uses `WeaklyFirstCountableTopology`, declared on the file's line 51).
UNLISTED_CLASS = registry_file(
    7104,
    " : ∀ n : ℕ, Small n",
    before="/-- Small numbers. -/\nclass Small (n : ℕ) : Prop where\n  le : n ≤ 9\n\n",
)


def run(tmp_path: Path) -> str:
    fc, catalog, _doc = write_registry(tmp_path)
    problems = fc / "FormalConjectures" / "ErdosProblems"
    files = {7101: EXTENDS_NAT, 7102: OPENS_NAT, 7103: IMPORTS_7001, 7104: UNLISTED_CLASS}
    for n, text in files.items():
        (problems / f"{n}.lean").write_text(text, encoding="utf-8")
    doc: dict[str, Any] = catalog_doc()
    base = dict(doc["rows"][0])
    for n in (7101, 7102, 7103, 7104):
        doc["rows"].append(
            {
                **base,
                "key": f"erdos:{n}",
                "file": f"FormalConjectures/ErdosProblems/{n}.lean",
                "decl": f"erdos_{n}",
                "statements": [f"erdos_{n}"],
                "docstring": f"A question about {n}.",
                "nexus_attempted": [f"erdos_{n}"],
            }
        )
    catalog.write_text(json.dumps(doc), encoding="utf-8")
    out = tmp_path / "wave"
    argv = ["--catalog", str(catalog), "--fc", str(fc), "--out", str(out)]
    argv += ["--key", "erdos:7102", "--key", "erdos:7103", "--key", "erdos:7104"]
    assert load_tool().main(argv) == 0
    return (out / "REPORT.md").read_text(encoding="utf-8")


def test_opening_a_mathlib_namespace_another_file_extends_is_not_cross_file(
    tmp_path: Path,
) -> None:
    report = run(tmp_path)
    assert "`erdos:7102` → `erdos-7102/`" in report, report


def test_opening_an_imported_problem_files_namespace_ports_that_file(tmp_path: Path) -> None:
    """Restated by F14-T40: the imported file is ported (it was refused as cross-file)."""
    report = run(tmp_path)
    assert "`erdos:7103` → `erdos-7103/` (port: ProblemErdosProblems7001)" in report, report


def test_a_file_declaration_the_catalog_did_not_list_is_still_ported(tmp_path: Path) -> None:
    """The scan of the file's own declarations matched the file's first line only (no re.M), so
    a definition the catalog's `local_defs` missed was never ported and auto-bound."""
    report = run(tmp_path)
    assert "`erdos:7104` → `erdos-7104/` (port: Local)" in report, report
