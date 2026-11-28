# ruff: noqa: RUF001 — the registry fixtures are Lean source, with its double-struck letters
"""F14-T36: what the third admission run's witness refusals taught the driver.

Run 3 (45124135885) refused 52 rows at step 7. Read against the drafts, most were not wrong
witnesses but statements the driver had drafted wrong, or witnesses it had stripped of the scope
the statement gave them:

- a section ``variable {V : Type*}`` was added beside the theorem's own ``{V : Type}``
  (burning-number-conjecture, tuza, linear-arboricity: ``∃ V V inst G``), and ``variable {d : Nat}``
  beside a statement that only binds ``d`` under ``fun d`` (erdos-1088: ``∃ d n``). Lean includes a
  section variable only when the theorem mentions it, and a name the theorem binds itself is not
  that variable;
- a theorem lifted out of ``namespace ComplexityTheory`` used the helper library's
  ``ComplexityTheory.P`` with no ``open`` (p-ne-n-p, n-p-ne-co-n-p, p-eq-b-p-p: ``P`` was
  auto-bound, ``∃ alpha P NP``), because enclosing namespaces were opened only for a local port;
- a curator's hand ``Witness.lean`` was copied without the statement's ``open`` lines, so a
  witness naming ``RelatorTuple`` did not elaborate (andrews-curtis and seven others: "Function
  expected").
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from test_wave import HEADER, MODULE_HEAD, load_tool, registry_file, write_registry

NEW = {
    # burning-number-conjecture: the theorem binds its own `V`; the section's `V` is not used.
    7041: registry_file(
        7041,
        " {α : Type} [Fintype α] (G : SimpleGraph α) (h : G.Connected) : 1 ≤ Fintype.card α",
        before="variable {α : Type*}\n\n",
    ),
    # erdos-1088: the section's `d` appears only bound, under `fun d`.
    7042: registry_file(
        7042,
        " : ∀ n ≥ 3, (fun d : ℕ ↦ d + n) 0 = n",
        before="variable {d : ℕ}\n\n",
    ),
    # erdos-108 (run 5): the file opens its own namespace, which holds nothing a port carries.
    7043: registry_file(7043, " : ∀ n : ℕ, n ≤ n + 1", before="open Erdos7043\n\n"),
    # finrank-adjoin-triple-le (run 6): `∀ (K : Type*) [Field K] (n : Nat)` rebinds the section's
    # `n` after an instance group, which has no colon.
    7044: registry_file(
        7044,
        " : ∀ (α : Type) [Inhabited α] (n : ℕ), n ≤ n + 1",
        before="variable {n : ℕ}\n\n",
    ),
}

#: p-ne-n-p: the theorem sits in the namespace the helper library declares its name in, and the
#: file has no local definitions.
COMPLEXITY = (
    f"{MODULE_HEAD}namespace ComplexityTheory\n\n"
    "@[category research open, AMS 68]\ntheorem hard_ne_easy : Hard ≠ Easy := by\n  sorry\n\n"
    "end ComplexityTheory\n"
)
HELPER_COMPLEXITY = (
    f"{HEADER}module\n\npublic import Mathlib.Order.Basic\n\n@[expose] public section\n\n"
    "namespace ComplexityTheory\ndef Hard : Prop := True\ndef Easy : Prop := False\n"
    "end ComplexityTheory\n"
)

HAND_30 = (
    "/-! Non-vacuity witness (D-4 step 7): `Good30 1` holds. -/\n\n"
    "theorem witness : ∃ (n : ℕ), Good30 n := ⟨1, Nat.one_pos⟩\n"
)


def run(tmp_path: Path) -> Path:
    fc, catalog, doc = write_registry(tmp_path)
    for n, text in NEW.items():
        (fc / "FormalConjectures" / "ErdosProblems" / f"{n}.lean").write_text(text, "utf-8")
    (fc / "FormalConjectures" / "Millennium").mkdir(parents=True)
    (fc / "FormalConjectures" / "Millennium" / "Hard.lean").write_text(COMPLEXITY, "utf-8")
    helper = fc / "FormalConjecturesForMathlib" / "Computability" / "Complexity.lean"
    helper.parent.mkdir(parents=True)
    helper.write_text(HELPER_COMPLEXITY, "utf-8")
    template = next(r for r in doc["rows"] if r["key"] == "erdos:7005")
    rows: list[dict[str, Any]] = [
        {
            **template,
            "key": f"erdos:{n}",
            "file": f"FormalConjectures/ErdosProblems/{n}.lean",
            "decl": f"erdos_{n}",
            "statements": [f"erdos_{n}"],
            "nexus_attempted": [f"erdos_{n}"],
        }
        for n in NEW
    ]
    rows.append(next(r for r in doc["rows"] if r["key"] == "erdos:7030"))
    rows.append(
        {
            **template,
            "key": "fc:FormalConjectures/Millennium/Hard.lean#hard_ne_easy",
            "kind": "fc",
            "srcdir": "Millennium",
            "file": "FormalConjectures/Millennium/Hard.lean",
            "decl": "hard_ne_easy",
            "statements": ["hard_ne_easy"],
            "nexus_attempted": [],
            "site_status": None,
            "ams": ["68"],
        }
    )
    catalog.write_text(json.dumps({**doc, "rows": rows}), encoding="utf-8")
    overrides = tmp_path / "overrides"
    (overrides / "erdos-7030").mkdir(parents=True)
    (overrides / "erdos-7030" / "Witness.lean").write_text(HAND_30, encoding="utf-8")
    out = tmp_path / "wave"
    argv = ["--catalog", str(catalog), "--fc", str(fc), "--out", str(out)]
    assert load_tool().main([*argv, "--overrides", str(overrides), "--write-refused"]) == 0
    return out


def statement(out: Path, target: str) -> str:
    """A drafted row's statement, or a witness-refused one's (written for the hand witness)."""
    here = out / target if (out / target).is_dir() else out / "refused" / target
    return (here / "Statement.lean").read_text(encoding="utf-8")


def test_a_section_variable_the_theorem_rebinds_is_not_a_binder(tmp_path: Path) -> None:
    out = run(tmp_path)
    assert (
        "theorem Opn.erdos_7041 {α : Type} [Fintype α] (G : SimpleGraph α) (h : G.Connected) :\n"
        in statement(out, "erdos-7041")
    )


def test_a_section_variable_the_statement_binds_under_fun_is_not_a_binder(tmp_path: Path) -> None:
    out = run(tmp_path)
    assert "theorem Opn.erdos_7042 :\n    ∀ n ≥ 3," in statement(out, "erdos-7042")


def test_a_section_variable_rebound_after_an_instance_group_is_not_a_binder(
    tmp_path: Path,
) -> None:
    text = statement(run(tmp_path), "erdos-7044")
    assert "theorem Opn.erdos_7044 :\n    ∀ (α : Type) [Inhabited α]" in text


def test_the_namespace_a_ported_name_lives_in_is_opened(tmp_path: Path) -> None:
    out = run(tmp_path)
    text = statement(out, "hard-ne-easy")
    assert "import Defs.ComputabilityComplexity\n" in text
    assert "\nopen ComplexityTheory\n" in text


def test_a_namespace_no_port_declares_is_not_opened(tmp_path: Path) -> None:
    """erdos-7042 has no port: `open Erdos7042` would name a namespace that does not exist."""
    out = run(tmp_path)
    assert "open Erdos7042" not in statement(out, "erdos-7042")


def test_the_files_own_open_of_a_namespace_no_port_declares_is_dropped(tmp_path: Path) -> None:
    """erdos-108, infinitely-many-mersenne-primes (run 5): `namespace Erdos108` then `open
    Erdos108` in the file; lifted out with nothing ported, the open names no namespace."""
    out = run(tmp_path)
    text = statement(out, "erdos-7043")
    assert "open Erdos7043" not in text
    assert "open scoped Pointwise\n" in text  # the file's other opens stay


def test_a_hand_witness_opens_what_its_statement_opens(tmp_path: Path) -> None:
    out = run(tmp_path)
    witness = (out / "erdos-7030" / "Witness.lean").read_text(encoding="utf-8")
    assert witness.startswith("open scoped Pointwise\nopen Erdos7030\n\n")
    assert witness.endswith(HAND_30)
