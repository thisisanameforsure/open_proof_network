"""F14-T54: a binder group with brackets inside it is one group, in a `variable` line and before
the colon.

Admission run 4 (46993200975) refused union-closed, eisenbud-green-harris and
exists-is-small-cohen-macaulay `statement-elaboration`. The driver split binder groups with a
pattern that matches only a group with no bracket inside it, so:
  - UnionClosed's `variable … {A : Finset (Finset n)}` reached the statement as `(Finset n)`;
  - EisenbudGreenHarris's `(I : Ideal (MvPolynomial (Fin n) k))` read its inner `(Fin n)` as a
    binder of `Fin` and `n`, so the section's `{n : Nat}` counted as the theorem's own and was left
    out;
  - SmallCohenMacaulayModules's `[IsAdicComplete (maximalIdeal R) R]` did the same to `R`, and the
    section's `(R : Type u) [CommRing R] …` was left out.
  And a variable a chosen one's type names, `(m : Nat)` under `(A : Finset (Finset (Fin m)))`,
  was left out when the statement never writes it.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from test_wave import catalog_doc, load_tool, registry_file, write_registry

FILES = {
    7129: registry_file(
        7129, " : A.card = A.card", before="variable (m : Nat) (A : Finset (Finset (Fin m)))\n\n"
    ),
    7130: registry_file(7130, " (x : Fin (n + 1)) : x = x", before="variable (n : Nat)\n\n"),
    7131: registry_file(7131, " (x : Option (List R)) : x = x", before="variable (R : Type)\n\n"),
}


def run(tmp_path: Path) -> Path:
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
    for n in FILES:
        argv += ["--key", f"erdos:{n}"]
    assert load_tool().main(argv) == 0
    return out


def statement(out: Path, n: int) -> str:
    path = out / f"erdos-{n}" / "Statement.lean"
    report = (out / "REPORT.md").read_text(encoding="utf-8")
    assert path.is_file(), report
    return path.read_text(encoding="utf-8")


def test_a_nested_variable_group_reaches_the_statement_whole(tmp_path: Path) -> None:
    text = statement(run(tmp_path), 7129)
    assert "(m : Nat) (A : Finset (Finset (Fin m)))" in text, text


def test_a_name_inside_a_nested_binder_type_is_not_the_theorems_own(tmp_path: Path) -> None:
    out = run(tmp_path)
    assert "(n : Nat) (x : Fin (n + 1))" in statement(out, 7130)
    assert "(R : Type) (x : Option (List R))" in statement(out, 7131)


def test_an_instance_over_an_unchosen_variable_is_left_out() -> None:
    """SmallCohenMacaulayModules's `variable (M : Type*) [AddCommGroup M] [Module R M]`: the
    statement uses `R` and binds its own `M`, so `[Module R M]` over the section's `M` would name
    a variable the draft does not bind."""
    groups = ["(R : Type)", "[Inhabited R]", "(M : Type)", "[HAdd R M R]"]
    chosen = load_tool().used_variables(groups, "(x : Option (List R)) : x = x")
    assert chosen == "(R : Type) [Inhabited R]", chosen
