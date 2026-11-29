"""F31-T18 (Q20): each choice in "Retire this route…" says what it does to the route.

The owner retired two splits on erdos-257 (graph #2078, #2166) to take away the route through the
fifteen special cases, and the route stayed both times: each split sat under the primes case, and
retiring a split with no other live split on its statement leaves that statement as one open
statement the route then ends at. The chooser's lead said "Retiring a split takes away every route
through it", which is true only where the statement has another split or is the problem itself.

So every choice carries its effect in words, computed from the page's own rows:

- the split of the problem itself, or of a statement with another live split: the route goes;
- the only live split of any other statement: the route stays and ends at that statement.
"""

from __future__ import annotations

import re
from pathlib import Path

from opn_gate import routes
from opn_site import one_view, routes_view
from opn_site.routes_view import RouteRow

ROOT = "erdos-257"
NAMES = {ROOT: "Erdős problem 257", "primes": "the primes case", "tt": "the §5 set-up"}


def row(rid: str, *, cut: bool = False, shelving: str | None = None) -> RouteRow:
    node = rid.split("@", maxsplit=1)[0]
    return RouteRow(
        id=rid,
        node=node,
        partial=f"attempts/{rid.replace('@', '-')}-partial.lean",
        approach=f"approach of {rid}",
        shelving=shelving or ("retired by someone" if cut else None),
        cut=cut,
        holes=(),
    )


def a_set(*rids: str) -> routes.SufficientSet:
    return routes.SufficientSet(
        id="s-1", statements=(), proved=(), open=(), assemblies=(), routes=rids, variant=None,
        shared=0,
    )  # fmt: skip


def choices(s: routes.SufficientSet, rows: dict[str, RouteRow]) -> dict[str, str]:
    html = routes_view.retire_controls(s, rows, "erdos-257", lambda n: NAMES.get(n, n), ROOT)
    out = {}
    for part in re.findall(r'<span class="set-route".*?</span></span>', html, re.S):
        node = re.search(r'data-node="([^"]+)"', part)
        effect = re.search(r'<span class="retire-effect[^"]*">(.*?)</span>', part, re.S)
        assert node, part
        out[node.group(1)] = effect.group(1) if effect else ""
    return out


def test_the_problems_own_split_removes_the_route() -> None:
    rows = {r.id: r for r in (row(f"{ROOT}@1"), row(f"{ROOT}@2"), row("primes@1"))}
    said = choices(a_set(f"{ROOT}@2", "primes@1"), rows)
    assert said[ROOT].startswith("Removes this route")


def test_the_only_split_of_a_lower_statement_leaves_the_route() -> None:
    """The live case: retiring the primes case's only split left route 2 standing."""
    rows = {r.id: r for r in (row(f"{ROOT}@2"), row("primes@1"))}
    said = choices(a_set(f"{ROOT}@2", "primes@1"), rows)["primes"]
    assert said.startswith("Does not remove this route")
    assert "the primes case" in said and "open statement" in said


def test_a_lower_statement_with_another_live_split_loses_this_route() -> None:
    rows = {r.id: r for r in (row(f"{ROOT}@2"), row("primes@1"), row("primes@2"))}
    said = choices(a_set(f"{ROOT}@2", "primes@1"), rows)["primes"]
    assert said.startswith("Removes this route")
    assert "the primes case" in said and "other split" in said


def test_a_split_already_cut_is_no_other_live_split() -> None:
    rows = {r.id: r for r in (row(f"{ROOT}@2"), row("primes@1"), row("primes@2", cut=True))}
    said = choices(a_set(f"{ROOT}@2", "primes@1"), rows)["primes"]
    assert said.startswith("Does not remove this route")


def test_a_retired_split_with_a_proved_hole_left_is_no_other_live_split() -> None:
    """Live, 2026-11-29: #2203 retired the problem's case split, and one of its holes (proved, and
    used by a proof, so never shelved) stayed, so the row is not ``cut``; the page then said the
    problem "keeps its other split" of the one split left. A split shelving has touched is dead."""
    dead = row(f"{ROOT}@2", shelving="closes nothing (a hole is shelved and unproved)")
    rows = {r.id: r for r in (row(f"{ROOT}@1"), dead)}
    said = choices(a_set(f"{ROOT}@1"), rows)[ROOT]
    assert said == "Removes this route."


def test_the_lead_no_longer_says_every_split_removes_the_route() -> None:
    src = Path(one_view.__file__).read_text(encoding="utf-8")
    assert "takes away every route through it" not in src
    assert "says what it does to this route" in " ".join(src.split()).replace('" "', "")
