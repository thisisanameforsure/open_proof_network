# ruff: noqa: RUF001 — the registry fixtures are Lean source, with its logical symbols
"""F14-T52: a name the file declares itself is the file's, not the library's.

Admission run 4 (46993200975) refused countably-monolithic-space-card-lt,
first-countable-topology-of-countably-monolithic-space and homogeneous-space-exists-inj-tendsto
`statement-elaboration` with "Ambiguous term HomogeneousSpace": Paper/Homogenous.lean declares
`Homogeneous.HomogeneousSpace` and the helper library declares a root `HomogeneousSpace` in
Topology/Homogeneous.lean, which the registry file does not import. The statement scan excluded
the catalog's `local_defs` from the library's names but not the file's own declarations, so the
library module was ported beside Local.lean and the bare name resolved two ways.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from test_wave import HEADER, catalog_doc, load_tool, registry_file, write_registry

LIBRARY = (
    f"{HEADER}module\n\npublic import Mathlib.Order.Basic\n\n@[expose] public section\n\n"
    "/-- The library's. -/\nclass Homog (X : Type) : Prop where\n  triv : True\n"
)
OWN = "/-- The file's own. -/\nclass Homog (X : Type) : Prop where\n  triv : True\n\n"
#: The file declares the name the library also declares; the catalog does not list it.
FILE = registry_file(7125, " : ∀ X : Type, Homog X ∨ True", before=OWN)
#: The library's name, used bare by a file that declares nothing: the library is ported.
LIB_USE = registry_file(7126, " : ∀ X : Type, Homog X ∨ True")


def run(tmp_path: Path) -> tuple[Path, str]:
    fc, catalog, _doc = write_registry(tmp_path)
    lib = fc / "FormalConjecturesForMathlib" / "Topology" / "Homogeneous.lean"
    lib.parent.mkdir(parents=True, exist_ok=True)
    lib.write_text(LIBRARY, encoding="utf-8")
    problems = fc / "FormalConjectures" / "ErdosProblems"
    files = {7125: FILE, 7126: LIB_USE}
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
    argv += ["--key", "erdos:7125", "--key", "erdos:7126"]
    assert load_tool().main(argv) == 0
    return out, (out / "REPORT.md").read_text(encoding="utf-8")


def test_the_files_own_name_ports_only_the_file(tmp_path: Path) -> None:
    _out, report = run(tmp_path)
    assert "`erdos:7125` → `erdos-7125/` (port: Local)\n" in report, report


def test_the_librarys_name_still_ports_the_library(tmp_path: Path) -> None:
    _out, report = run(tmp_path)
    assert "`erdos:7126` → `erdos-7126/` (port: TopologyHomogeneous)\n" in report, report
