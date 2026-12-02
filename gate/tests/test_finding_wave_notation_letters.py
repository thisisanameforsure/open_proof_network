# ruff: noqa: RUF001 — the registry fixtures are Lean source, with its double-struck letters
"""F14-T41: a notation spelled as a letter is used only where that letter is a token.

The third witness pass (F14-T39) found most drafts carrying library modules they never use:
`FormalConjecturesForMathlib/Analysis/SpecialFunctions/AdditiveCharacter.lean` declares
`scoped[ExponentialSum] notation "e" => additiveChar`, and `notations_used` asked whether the
literal occurs anywhere in the text, so every statement with an `e` in it (`Prime`, `le`) ported
it. A literal that is an identifier is used only where it stands as a token of its own.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from test_wave import HEADER, catalog_doc, load_tool, registry_file, write_registry

ADDITIVE_CHAR = (
    f"{HEADER}module\n\npublic import Mathlib.Order.Basic\n\n@[expose] public section\n\n"
    "noncomputable def additiveChar (x : ℝ) : ℝ := x\n\n"
    'scoped[ExponentialSum] notation "e" => additiveChar\n'
)
#: Letters `e` in `Prime` and `le`, never the notation.
NO_E = registry_file(7108, " : ∀ n : ℕ, Nat.Prime (n + 2) ∨ n.le n")
#: The notation itself, as a token.
USES_E = registry_file(7109, " : ∀ x : ℝ, e x = x", before="open ExponentialSum\n\n")


def run(tmp_path: Path) -> str:
    fc, catalog, _doc = write_registry(tmp_path)
    lib = fc / "FormalConjecturesForMathlib" / "Analysis" / "AdditiveCharacter.lean"
    lib.parent.mkdir(parents=True, exist_ok=True)
    lib.write_text(ADDITIVE_CHAR, encoding="utf-8")
    problems = fc / "FormalConjectures" / "ErdosProblems"
    files = {7108: NO_E, 7109: USES_E}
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
    argv += ["--key", "erdos:7108", "--key", "erdos:7109"]
    assert load_tool().main(argv) == 0
    return (out / "REPORT.md").read_text(encoding="utf-8")


def test_a_letter_inside_a_word_is_not_the_notation(tmp_path: Path) -> None:
    report = run(tmp_path)
    assert "- `erdos:7108` → `erdos-7108/`\n" in report, report


def test_the_letter_as_a_token_is_the_notation(tmp_path: Path) -> None:
    report = run(tmp_path)
    assert "`erdos:7109` → `erdos-7109/` (port: AnalysisAdditiveCharacter)" in report, report


#: RationalClasses' shape: a docstring line that begins like a declaration (`class of `g` …`).
RATIONAL_CLASSES = (
    f"{HEADER}module\n\npublic import Mathlib.Order.Basic\n\n@[expose] public section\n\n"
    "/-- The number of rational classes: the map sending the conjugacy\n"
    "class of `g` to the class of `g ^ k`. -/\nnoncomputable def numRationalClasses : ℕ := 0\n"
)
#: Erdős 102's shape: a local definition whose docstring says "of", the statement using it.
PROSE_OF = registry_file(
    7110,
    " : ∀ n : ℕ, Pts n = n",
    before="/-- The number of points of `P`. -/\ndef Pts (n : ℕ) : ℕ := n\n\n",
)


def test_prose_in_a_docstring_is_neither_a_declaration_nor_a_use(tmp_path: Path) -> None:
    """erdos-102 ported WeylAlgebra, MilnorKTheory and RationalClasses (331 drafts did): the
    library scan read RationalClasses' docstring line `class of `g`…` as a declaration of `of`,
    and the local-body scan read "the number of points of `P`" as a use of it."""
    fc, catalog, _doc = write_registry(tmp_path)
    lib = fc / "FormalConjecturesForMathlib" / "GroupTheory" / "RationalClasses.lean"
    lib.parent.mkdir(parents=True, exist_ok=True)
    lib.write_text(RATIONAL_CLASSES, encoding="utf-8")
    problem = fc / "FormalConjectures" / "ErdosProblems" / "7110.lean"
    problem.write_text(PROSE_OF, encoding="utf-8")
    doc: dict[str, Any] = catalog_doc()
    base = dict(doc["rows"][0])
    doc["rows"].append(
        {
            **base,
            "key": "erdos:7110",
            "file": "FormalConjectures/ErdosProblems/7110.lean",
            "decl": "erdos_7110",
            "statements": ["erdos_7110"],
            "local_defs": ["Pts"],
            "nexus_attempted": ["erdos_7110"],
        }
    )
    catalog.write_text(json.dumps(doc), encoding="utf-8")
    out = tmp_path / "wave"
    argv = ["--catalog", str(catalog), "--fc", str(fc), "--out", str(out), "--key", "erdos:7110"]
    assert load_tool().main(argv) == 0
    report = (out / "REPORT.md").read_text(encoding="utf-8")
    assert "`erdos:7110` → `erdos-7110/` (port: Local)\n" in report, report
