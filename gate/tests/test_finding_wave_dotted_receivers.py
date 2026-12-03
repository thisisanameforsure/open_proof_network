# ruff: noqa: RUF001 — the registry fixtures are Lean source, with its double-struck letters
"""F14-T44: a library name used dotted on a set-builder or a constructor is a use.

Admission run 2 refused mod-216-of-a and unique-primitive-108 `defs-elaboration`, "The environment
does not contain `Function.IsPrimitive`": their own definitions write `{n | A n}.IsPrimitive n`,
the library declares `Set.IsPrimitive` (NumberTheory/Primitive.lean), and the body scan counted a
dotted use only after an identifier, `)` or `]`, never after `}`.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from test_wave import HEADER, catalog_doc, load_tool, registry_file, write_registry

PRIMITIVE = (
    f"{HEADER}module\n\npublic import Mathlib.Order.Basic\n\n@[expose] public section\n\n"
    "namespace Set\n\n/-- `n` is primitive in `S`. -/\n"
    "def IsPrimitive (S : Set ℕ) (n : ℕ) : Prop := n ∈ S\n\nend Set\n"
)
#: OEIS/63880's shape: a local definition applying the library's name to a set-builder.
SET_BUILDER = registry_file(
    7112,
    " : ∀ n : ℕ, Prim n ∨ n = n",
    before="def Prim (n : ℕ) : Prop := {m | m = 1}.IsPrimitive n\n\n",
)


def test_a_dotted_use_after_a_set_builder_ports_the_library_module(tmp_path: Path) -> None:
    fc, catalog, _doc = write_registry(tmp_path)
    lib = fc / "FormalConjecturesForMathlib" / "NumberTheory" / "Primitive.lean"
    lib.parent.mkdir(parents=True, exist_ok=True)
    lib.write_text(PRIMITIVE, encoding="utf-8")
    (fc / "FormalConjectures" / "ErdosProblems" / "7112.lean").write_text(
        SET_BUILDER, encoding="utf-8"
    )
    doc: dict[str, Any] = catalog_doc()
    base = dict(doc["rows"][0])
    doc["rows"].append(
        {
            **base,
            "key": "erdos:7112",
            "file": "FormalConjectures/ErdosProblems/7112.lean",
            "decl": "erdos_7112",
            "statements": ["erdos_7112"],
            "local_defs": ["Prim"],
            "nexus_attempted": ["erdos_7112"],
        }
    )
    catalog.write_text(json.dumps(doc), encoding="utf-8")
    out = tmp_path / "wave"
    argv = ["--catalog", str(catalog), "--fc", str(fc), "--out", str(out), "--key", "erdos:7112"]
    assert load_tool().main(argv) == 0
    report = (out / "REPORT.md").read_text(encoding="utf-8")
    assert "(port: Local NumberTheoryPrimitive)" in report, report
    local = (out / "erdos-7112" / "defs" / "Local.lean").read_text(encoding="utf-8")
    assert "import Defs.NumberTheoryPrimitive\n" in local
