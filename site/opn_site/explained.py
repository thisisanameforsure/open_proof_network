"""F36-T8 (D-37, D-3 v3.54): which part of the video explains which passage of the paper.

One mapping, read off two records by the Lean both name: a part of the explanation lists the
statements it explains, a group of the grouping lists its members. Both lists on the page (the
times beside the paper's labels, the paper's names in the video's parts) are drawn from it, so
they cannot disagree. Nothing is guessed from words or from order on the page.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Explained:
    """``groups_of``: part -> the passages whose Lean it explains, in the record's order.
    ``part_of``: passage -> the first such part, or the part of the passage it is carried by or
    sits inside (``via`` names that passage). A passage in neither has no part.
    ``summary``: the parts that only go over passages already explained by an earlier part."""

    groups_of: dict[str, list[str]] = field(default_factory=dict)
    part_of: dict[str, str] = field(default_factory=dict)
    via: dict[str, str] = field(default_factory=dict)
    summary: frozenset[str] = frozenset()


def read(grouping: dict[str, Any], explanation: dict[str, Any]) -> Explained:
    groups = {str(g["id"]): g for g in grouping["groups"]}
    holds = {
        gid: {str(m["node"]) for m in g["members"] if "node" in m} for gid, g in groups.items()
    }
    groups_of: dict[str, list[str]] = {}
    part_of: dict[str, str] = {}
    summary: set[str] = set()
    for part in explanation.get("parts") or []:
        pid = str(part["id"])
        told = {str(s["id"]) for s in part.get("statements") or []}
        found = [gid for gid in groups if holds[gid] & told]
        groups_of[pid] = found
        if len(found) > 1 and all(gid in part_of for gid in found):
            summary.add(pid)
        for gid in found:
            part_of.setdefault(gid, pid)
    direct = dict(part_of)
    via: dict[str, str] = {}
    for gid in groups:
        if gid in direct:
            continue
        carrier = _carrier(groups, direct, gid, {gid})
        if carrier is not None:
            via[gid], part_of[gid] = carrier, direct[carrier]
    return Explained(groups_of, part_of, via, frozenset(summary))


def _carrier(
    groups: dict[str, dict[str, Any]], direct: dict[str, str], gid: str, seen: set[str]
) -> str | None:
    """The nearest passage with a part of its own: what carries ``gid``, then what it is part of."""
    for key in ("covered_by", "parent"):
        up = groups[gid][key]
        if up is None or str(up) in seen or str(up) not in groups:
            continue
        seen.add(str(up))
        found = str(up) if str(up) in direct else _carrier(groups, direct, str(up), seen)
        if found is not None:
            return found
    return None
