# ruff: noqa: RUF001 — the registry fixtures are Lean source, with its double-struck letters
"""F14-T40: a problem file another file imports is ported, not left out.

The third witness pass (F14-T39) found seven drafts that do not elaborate for one reason: the
registry file imports another problem file (`FormalConjectures.OEIS.«3625»`) and the statement,
or the file's own definitions, use its names qualified (`OeisA3625.A`). The driver neither ported
that file nor refused the row. A problem file's definitions are ported as the file's own are, as
`Defs.Problem<path>`, without the conjectures it states; the statement imports the port.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from test_wave import MODULE_HEAD, catalog_doc, load_tool, registry_file, write_registry

#: A problem file whose definition another file's statement uses (OEIS/3625.lean's shape).
DEFINES_GAMMA = (
    f"{MODULE_HEAD}namespace Erdos7106\n\n/-- The identity, as a sequence. -/\n"
    "def Gamma (n : ℕ) : ℕ := n\n\n/--\nA question about 7106.\n-/\n"
    "@[category research open, AMS 11]\ntheorem erdos_7106 : ∀ n : ℕ, Gamma n ≤ n + 1 := by\n"
    "  sorry\n\nend Erdos7106\n"
)
IMPORT_LINE = "public import FormalConjectures.ErdosProblems.«7106»\n"
#: Uses `Erdos7106.Gamma` qualified, opening nothing (oeis-79727-conjecture2's shape).
USES_QUALIFIED = registry_file(7105, " : ∀ n : ℕ, Erdos7106.Gamma n = n").replace(
    "public import FormalConjecturesUtil\n", "public import FormalConjecturesUtil\n" + IMPORT_LINE
)
#: Opens the imported file's namespace and uses its name bare (green-77's shape).
USES_OPENED = registry_file(7107, " : ∀ n : ℕ, Gamma n = n", before="open Erdos7106\n\n").replace(
    "public import FormalConjecturesUtil\n", "public import FormalConjecturesUtil\n" + IMPORT_LINE
)
STEM = "ProblemErdosProblems7106"


def run(tmp_path: Path) -> tuple[Path, str]:
    fc, catalog, _doc = write_registry(tmp_path)
    problems = fc / "FormalConjectures" / "ErdosProblems"
    files = {7105: USES_QUALIFIED, 7106: DEFINES_GAMMA, 7107: USES_OPENED}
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
                "docstring": f"A question about {n}.",
                "nexus_attempted": [f"erdos_{n}"],
            }
        )
    catalog.write_text(json.dumps(doc), encoding="utf-8")
    out = tmp_path / "wave"
    argv = ["--catalog", str(catalog), "--fc", str(fc), "--out", str(out)]
    argv += ["--key", "erdos:7105", "--key", "erdos:7107"]
    assert load_tool().main(argv) == 0
    return out, (out / "REPORT.md").read_text(encoding="utf-8")


def test_a_qualified_name_from_an_imported_problem_file_is_ported(tmp_path: Path) -> None:
    out, report = run(tmp_path)
    assert f"`erdos:7105` → `erdos-7105/` (port: {STEM})" in report, report
    port = (out / "erdos-7105" / "defs" / f"{STEM}.lean").read_text(encoding="utf-8")
    assert "def Gamma (n : ℕ) : ℕ := n" in port and "namespace Erdos7106" in port
    assert "erdos_7106" not in port and "sorry" not in port
    statement = (out / "erdos-7105" / "Statement.lean").read_text(encoding="utf-8")
    assert f"import Defs.{STEM}\n" in statement


#: erdos-683's shape: the file has its own definitions, so a Local port, and imports a problem file.
USES_WITH_LOCAL = registry_file(
    7111,
    " : ∀ n : ℕ, Twice n = Erdos7106.Gamma n + n",
    before="def Twice (n : ℕ) : ℕ := 2 * n\n\n",
).replace(
    "public import FormalConjecturesUtil\n", "public import FormalConjecturesUtil\n" + IMPORT_LINE
)


def test_a_local_port_imports_the_ported_problem_file_not_the_registry(tmp_path: Path) -> None:
    """F14-T43: nine rows of the 2026-12-02 run were refused `defs-import` because Local.lean kept
    `import FormalConjectures.ErdosProblems.«961»`: the body's import pattern had no guillemets, so
    the line was read as code and copied through."""
    fc, catalog, _doc = write_registry(tmp_path)
    problems = fc / "FormalConjectures" / "ErdosProblems"
    for n, text in {7106: DEFINES_GAMMA, 7111: USES_WITH_LOCAL}.items():
        (problems / f"{n}.lean").write_text(text, encoding="utf-8")
    doc: dict[str, Any] = catalog_doc()
    base = dict(doc["rows"][0])
    doc["rows"].append(
        {
            **base,
            "key": "erdos:7111",
            "file": "FormalConjectures/ErdosProblems/7111.lean",
            "decl": "erdos_7111",
            "statements": ["erdos_7111"],
            "local_defs": ["Twice"],
            "nexus_attempted": ["erdos_7111"],
        }
    )
    catalog.write_text(json.dumps(doc), encoding="utf-8")
    out = tmp_path / "wave"
    argv = ["--catalog", str(catalog), "--fc", str(fc), "--out", str(out), "--key", "erdos:7111"]
    assert load_tool().main(argv) == 0
    local = (out / "erdos-7111" / "defs" / "Local.lean").read_text(encoding="utf-8")
    assert "FormalConjectures." not in local.split("/-! Ported mechanically")[1], local
    assert f"import Defs.{STEM}\n" in local


def test_an_opened_imported_namespace_is_ported_rather_than_refused(tmp_path: Path) -> None:
    out, report = run(tmp_path)
    assert f"`erdos:7107` → `erdos-7107/` (port: {STEM})" in report, report
    statement = (out / "erdos-7107" / "Statement.lean").read_text(encoding="utf-8")
    assert f"import Defs.{STEM}\n" in statement and "open Erdos7106" in statement
