# ruff: noqa: RUF001 — the registry fixtures are Lean source, with its logical symbols
"""F14-T47: a proved lemma the file's own definitions cite is ported with them.

Admission run 3 (46971683886) refused ten rows `defs-elaboration` with "Unknown identifier": the
file's own definitions cite a proved lemma of the same file — `fractScalarInv_memLp2` (three
Riemann-hypothesis equivalents), `primeCandidates_nonempty` (oeis-67836), `not_reachable_zero_fst`
(complexity-two-pow), `exists_one_lt_prime_add` (fortune-conjecture),
`erdos_961.variants.well_defined` (erdos-961, erdos-683) — and the port drops every theorem that
carries a `category` attribute, proved or not. A proved theorem the kept code cites stays; one
nothing cites still goes; a cited one resting on `sorry` refuses the row by name (erdos-1055's
`exists_p`), since no mechanical port can supply it.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from test_wave import catalog_doc, load_tool, registry_file, write_registry

LEMMA = (
    "/-- A successor is positive. -/\n@[category API, AMS 11]\n"
    "theorem succ_pos' (n : Nat) : 0 < n + 1 := Nat.succ_pos n\n\n"
)
UNCITED = "@[category test, AMS 11]\ntheorem unused_fact : 1 = 1 := rfl\n\n"
UNPROVED = "@[category textbook, AMS 11]\ntheorem hard_pos (n : Nat) : 0 < n + 1 := by\n  sorry\n\n"
PICK = "def Pick (n : Nat) : Fin (n + 1) := ⟨0, {lemma} n⟩\n\n"

FILES = {
    7115: registry_file(
        7115,
        " : ∀ n : Nat, (Pick n).val = 0 ∨ True",
        before=LEMMA + UNCITED + PICK.format(lemma="succ_pos'"),
    ),
    7116: registry_file(
        7116,
        " : ∀ n : Nat, (Pick n).val = 0 ∨ True",
        before=UNPROVED + PICK.format(lemma="hard_pos"),
    ),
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
                "local_defs": ["Pick"],
                "nexus_attempted": [f"erdos_{n}"],
            }
        )
    catalog.write_text(json.dumps(doc), encoding="utf-8")
    out = tmp_path / "wave"
    argv = ["--catalog", str(catalog), "--fc", str(fc), "--out", str(out)]
    argv += ["--key", "erdos:7115", "--key", "erdos:7116"]
    assert load_tool().main(argv) == 0
    return out, (out / "REPORT.md").read_text(encoding="utf-8")


def test_a_cited_proved_lemma_is_ported_with_the_definitions(tmp_path: Path) -> None:
    out, report = run(tmp_path)
    assert "`erdos:7115` → `erdos-7115/`" in report, report
    local = (out / "erdos-7115" / "defs" / "Local.lean").read_text(encoding="utf-8")
    assert "theorem succ_pos' (n : Nat) : 0 < n + 1 := Nat.succ_pos n" in local, local
    assert local.index("theorem succ_pos'") < local.index("def Pick"), local


def test_an_uncited_lemma_and_the_conjecture_still_go(tmp_path: Path) -> None:
    out, _report = run(tmp_path)
    local = (out / "erdos-7115" / "defs" / "Local.lean").read_text(encoding="utf-8")
    assert "unused_fact" not in local and "erdos_7115" not in local, local


def test_a_cited_lemma_resting_on_sorry_refuses_the_row_by_name(tmp_path: Path) -> None:
    _out, report = run(tmp_path)
    assert "`erdos:7116`" in report and "hard_pos" in report, report
    assert "`erdos:7116` → `erdos-7116/`" not in report, report
