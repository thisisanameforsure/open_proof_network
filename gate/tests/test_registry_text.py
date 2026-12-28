"""F12-T11: two readings of one registry statement, compared as text (R11, R12).

Each pair is a shape Formal Conjectures' own history holds; the names are the files'."""

from __future__ import annotations

import pytest

from opn_gate import registry_text as rt


def module(theorem: str, before: str = "") -> rt.Module:
    return rt.read(f"namespace E\n{before}\n{theorem}\nend E\n".encode())


def compared(old: str, new: str, *, before: str = "", after: str | None = None) -> str:
    pinned = module(old, before)
    head = module(new, before if after is None else after)
    declaration = next(d for d in pinned.declarations.values() if d.theorem)
    return rt.compare(pinned, head, declaration)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        (  # erdos-412: the extended binder spelled out
            "theorem t : ∀ᵉ (m ≥ 2) (n ≥ 2), ∃ i j, s i m = s j n := by\n  sorry",
            "theorem t : ∀ m ≥ 2, ∀ n ≥ 2,\n    ∃ i j, s i m = s j n := by sorry",
        ),
        (  # erdos-536: an extended ∃ inside, and a typed bound
            "theorem t : ∀ᵉ (e > (0: Real)), ∃ᵉ (a ∈ A) (b ∈ A), a < b := by\n  sorry",
            "theorem t : ∀ e > (0: Real), ∃ a ∈ A, ∃ b ∈ A, a < b := by\n  sorry",
        ),
        (  # erdos-212: the answer form dropped, attributes and a comment added
            "@[category research open]\ntheorem t : answer(sorry) ↔\n  P x := by sorry",
            '/-- See [A]. -/\n@[category research open, question, foo "x]y"]\n'
            "theorem t :\n  P x := by  -- note\n  sorry",
        ),
        (  # erdos-701: proved in the file itself
            "theorem t (n : Nat) : P n := by\n  sorry",
            "public theorem t (n : Nat) : P n := by\n  exact foo n",
        ),
        ("theorem t : P := by\n  sorry", "theorem t.parts.ii : P := by\n  sorry"),  # erdos-1110
    ],
)
def test_the_same_statement(old: str, new: str) -> None:
    assert compared(old, new) == rt.SAME


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("theorem t : ∀ r ≥ 4, P r := by\n  sorry", "theorem t : ¬ ∀ r ≥ 4, P r := by\n  sorry"),
        ("theorem t : ∃ c > 0, P c := by\n  sorry", "theorem t : ¬ (∃ c > 0, P c) := by\n  sorry"),
        (  # oeis-212496-conjecture-1: the binders move behind the colon to be denied
            "theorem t (n : Nat) (hn : 4 < n) : 0 < a n := by\n  sorry",
            "theorem t : ¬ ∀ n : Nat, 4 < n → 0 < a n := by\n  sorry",
        ),
        (
            "theorem t : answer(sorry) ↔ P := by\n  sorry",
            "theorem t : answer(False) ↔ P := by\n  x",
        ),
    ],
)
def test_a_denied_statement(old: str, new: str) -> None:
    assert compared(old, new) == rt.NEGATED


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("theorem t : ∀ n ≥ 2, P n := by\n  sorry", "theorem t : ∀ n ≥ 3, P n := by\n  sorry"),
        ("theorem t : ∀ n, P n := by\n  sorry", "theorem t : ∃ n, P n := by\n  sorry"),
        # A denial of something else is an edit, not an answer.
        ("theorem t : ∀ n ≥ 2, P n := by\n  sorry", "theorem t : ¬ ∀ n ≥ 3, P n := by\n  sorry"),
        ("theorem t (n : Nat) : P n := by\n  sorry", "theorem t (n : Int) : P n := by\n  sorry"),
    ],
)
def test_a_changed_statement(old: str, new: str) -> None:
    assert compared(old, new) == rt.CHANGED


def test_a_definition_the_statement_reaches_is_part_of_it() -> None:
    """erdos-472: the text of the theorem can stand while the index range under it moves."""
    old = "def step (i t : Nat) : Prop := i < t\ndef orbit (t : Nat) : Prop := ∃ i, step i t\n"
    new = old.replace("i < t", "i + 1 < t")
    unused = old + "def spare : Nat := 1\n"
    theorem = "theorem t : ∃ n, orbit n := by\n  sorry"
    assert compared(theorem, theorem, before=old, after=new) == rt.CHANGED
    assert compared(theorem, theorem, before=old, after=unused) == rt.SAME
    assert compared(theorem, theorem, before=old, after=old.replace("def", "noncomputable def"))
    moved = compared(theorem, theorem, before=old, after="variable (k : Nat)\n" + old)
    assert moved == rt.CHANGED, "a variable line can add a binder"


def test_a_statement_that_is_gone() -> None:
    assert compared("theorem t : P := by\n  sorry", "theorem u : Q := by\n  sorry") == rt.REMOVED


def test_a_name_stated_twice_in_one_file_is_two_statements() -> None:
    """RiemannZetaZeros.lean states ``distinct_prop_lt`` for zeta and again for a character: read by
    its short name, the solved one took the open one's mark."""
    text = (
        "namespace A\n/-- first -/\n@[category research solved]\ntheorem t : P := by\n  sorry\n"
        "end A\nnoncomputable section\nnamespace B\n/-- second -/\n@[category research open]\n"
        "theorem t : Q := by\n  sorry\nend B\nend\n"
    )
    found = rt.read(text.encode()).declarations
    assert [(n, d.solved, d.doc) for n, d in found.items()] == [
        ("A.t", True, "first"),
        ("B.t", False, "second"),
    ]


def test_the_statement_is_found_by_what_it_says_then_by_its_name() -> None:
    head = module(
        "theorem e_1.parts.i : P := by\n  sorry\ntheorem e_1.parts.ii : Q := by\n  sorry\n"
        "theorem g.lower : R g.lower.answer := by\n  sorry"
    )
    said = rt.locate(head, b"theorem Opn.e_1 : Q := by\n  sorry\n")
    assert said is not None and said.name == "E.e_1.parts.ii"
    named = rt.locate(head, b"theorem Opn.lower : \xe2\x88\x83 L, R L := by\n  sorry\n")
    assert named is not None and named.name == "E.g.lower"
    assert rt.locate(head, b"theorem Opn.elsewhere : S := by\n  sorry\n") is None
