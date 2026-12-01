"""F07-T91: a lone proof is gated against its cone, not its whole target (Q96).

F07-T56 made the up-to-date rule per target, and F07-T81 took a target's words and reports out of
it. Within a target, every other change still made every building pull request there stale. On the
record that is nearly all the re-gating a proof pays: of the 65 times a merged proof or proposal was
updated and gated again in the 400 merges to 2026-11-30, 63 were for a merge on a node that was not
its own and not one it rests on. On erdos-849 the holes ``--h4`` to ``--h20`` of one parent were
each gated two or three times because a sibling hole had merged.

What a proof of N reads outside N's directory (the read map in Q96): the nodes N rests on, through
``deps``, ``lemmas``, use lines and closure inputs, revisions included; step 9's target-level
records; and, for step 9 and shelving, the whole target, where a change elsewhere can only loosen a
green verdict (a root proved, a node un-shelved), never fail it. A green proof of an unproved N can
also never gain an ancestor through another proof, because a proof may not rest on an unproved node
(``dep-unproved``, ``use-unproved``): only structure (a META, a revision, a new hole) can add an
edge into N. So a lone ``Proof.lean`` of N is spared a commit whose every path lies in a node that
is neither N, nor what N rests on, nor what rests on N, in the last rendered ``graph.json``, or in a
new hole whose parent is spared. A shelving record anywhere, a new node that is not a hole, a
target-level file and a shared input still count; partials, proposals, witnesses and alternates
read every node's statement and keep the target-wide rule; an unreadable graph keeps it too (C7).

The decision program is the heredoc ``merge.yml`` writes to ``pick.py``, run as it stands. Seen red
against the seam at today's behaviour (``engineering/evidence/F07/task-91.txt``).
"""

from __future__ import annotations

from typing import Any

import pytest
from test_finding_merge_actor_workflow import load_doc, load_pick

T = "t1"


@pytest.fixture(scope="module")
def pick() -> dict[str, Any]:
    return load_pick(load_doc())


def node(node_id: str, **fields: Any) -> dict[str, Any]:
    return {"node_id": node_id, "deps": [], "lemmas": [], "uses": [], "proofs": [], "closure": None,
            "decompositions": [], **fields}  # fmt: skip


#: A target shaped like erdos-849: a root resting on two branches, one decomposed into holes; a
#: variant decomposed into three sibling holes; a lemma edge, a proof's use, a closure.
GRAPH: dict[str, Any] = {
    "schema": "graph/v16",
    "target_id": T,
    "nodes": [
        node("r", deps=["a", "b"]),
        node("a", deps=["a--h1", "a--h2"]),
        node("a--h1"),
        node("a--h2"),
        node("b", deps=["c"], lemmas=[{"hole": "h_x", "node": "s"}]),
        node("c"),
        node("s"),
        node("v", deps=["v--h1", "v--h2", "v--h3"]),
        node("v--h1"),
        node("v--h2"),
        node("v--h3"),
        node("u"),
        node("w", proofs=[{"kind": "proof", "path": "Proof.lean", "used": ["u"]}]),
        node("x"),
        node("y", uses=["x"]),
        node("z"),
        node("q", closure={"id": "q@1", "inputs": ["z"]}),
        node("e"),
        node("f", decompositions=[{"holes": [{"name": "h1", "node": "e"}]}]),
    ],
}


def p(node_id: str, rest: str = "Proof.lean") -> str:
    return f"targets/{T}/nodes/{node_id}/{rest}"


def behind(pick: dict[str, Any], files: list[str], walk: list[list[str]] | None,
           graph: dict[str, Any] | None = GRAPH) -> int:  # fmt: skip
    spare = pick["spare_for"](files, lambda target: graph if target == T else None)
    count: int = pick["stale_count"](walk, T, spare)
    return count


# --- the finding ---------------------------------------------------------------------------------


def test_a_sibling_holes_proof_does_not_put_a_proof_behind(pick: dict[str, Any]) -> None:
    """#2175 on 2026-11-29: a proof of one hole updated and gated again for each sibling merged."""
    walk = [
        [p("v--h1")],  # a sibling's proof merged
        ["attestations/000001.json", f"targets/{T}/graph.json", "ledger/a.json"],  # its bot commit
        [p("v--h3")],
    ]
    assert behind(pick, [p("v--h2")], walk) == 0


def test_a_partial_on_another_branch_and_the_holes_it_makes_do_not(pick: dict[str, Any]) -> None:
    bot = [  # what the post-merge job writes for it: holes, its META, a carried proof, a closure
        p("a--h1", "META.yaml"),
        p("a--h1--h1", "Statement.lean"),
        p("a--h1--h1", "META.yaml"),
        p("a--h1--h1", "Context.lean"),
        p("a--h1--h2--h1", "Witness.lean"),
        p("a--h1", "attempts/agent.1.proof"),
        p("a", "closure.json"),
    ]
    walk = [[p("a--h1", "attempts/agent.lean")], bot]  # a partial on another branch merged
    assert behind(pick, [p("v--h2")], walk) == 0


def test_a_root_proof_is_spared_what_lies_beside_it(pick: dict[str, Any]) -> None:
    assert behind(pick, [p("r")], [[p("v--h1")], [p("u")], [p("q", "META.yaml")]]) == 0


# --- what still counts: the cone ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("proves", "changed"),
    [
        ("v--h2", p("v--h2")),  # another proof of the same node
        ("v--h2", p("v--h2", "Context.lean")),  # its own directory, any file
        ("v--h2", p("v--h2", "status/2026-11-30-curator.yaml")),
        ("v--h2", p("v")),  # what rests on it: the parent
        ("v--h2", p("v", "closure.json")),
        ("v--h2", p("v", "META.yaml")),
        ("b", p("c")),  # what it rests on: a dependency
        ("b", p("c", "status/2026-11-30-curator.yaml")),  # a dependency's revision chain
        ("b", p("s")),  # a lemma edge
        ("b", p("r")),  # the root resting on it
        ("r", p("c")),  # a dependency's dependency
        ("u", p("w", "META.yaml")),  # a merged proof that used it
        ("x", p("y", "META.yaml")),  # a node whose use lines name it
        ("z", p("q", "closure.json")),  # a closure with it as an input
        ("e", p("f", "META.yaml")),  # a decomposition's hole
        ("v--h2", p("v--h4", "Statement.lean")),  # a new hole of what rests on it
        ("v--h2", p("v--h2--h1", "Statement.lean")),  # a new hole under it
    ],
)
def test_a_change_in_the_cone_still_counts(pick: dict[str, Any], proves: str, changed: str) -> None:
    assert behind(pick, [p(proves)], [[changed]]) == 1


@pytest.mark.parametrize(
    "changed",
    [
        p("a--h1", "shelving/2026-11-30T00-00-00Z-steward.yaml"),  # a shelving anywhere (F31)
        p("variant-new", "Statement.lean"),  # a new node that is not a hole: a proposal
        p("a-v2", "META.yaml"),  # a revision, which can re-route an effective dependency (D-8)
        p("a-v2--h1", "Statement.lean"),  # a hole of a node the graph has not seen
        f"targets/{T}/target.yaml",  # step 9 reads the target's own records
        f"targets/{T}/review/2026-11-30-steward.yaml",
        f"targets/{T}/defs/Foo.lean",  # every build compiles defs/
        f"targets/{T}/gate-spec.json",  # its pin
        f"targets/{T}/status/root.yaml",
        "curators.json",  # a shared input reaches every lane, as before
        "policy.json",
    ],
)
def test_what_reaches_every_proof_still_counts(pick: dict[str, Any], changed: str) -> None:
    assert behind(pick, [p("v--h2")], [[changed]]) == 1


def test_a_commit_counts_once_whatever_it_spares(pick: dict[str, Any]) -> None:
    walk = [[p("v--h1"), p("v")], [p("a--h1")], [p("c"), p("v--h2")]]
    assert behind(pick, [p("v--h2")], walk) == 2


# --- who is spared at all -------------------------------------------------------------------------


@pytest.mark.parametrize(
    "files",
    [
        [p("v--h2", "attempts/agent.lean")],  # a partial reads every node's statement
        [p("v--h2", "Witness.lean")],  # a witness
        [p("v--h2", "attempts/agent-alt.lean")],  # an alternate
        [p("v--h2"), p("v--h2", "attempts/agent.yaml")],  # more than one file
        [p("new-node", "Statement.lean"), p("new-node", "META.yaml")],  # a proposal
        [f"targets/{T}/Proof.lean"],  # not a node's
        [p("v--h2", "sub/Proof.lean")],
        [],
    ],
)
def test_only_a_lone_proof_is_spared(pick: dict[str, Any], files: list[str]) -> None:
    assert behind(pick, files, [[p("a--h1")]]) == 1


def test_a_proof_of_a_node_the_graph_has_not_seen_is_spared_nothing(pick: dict[str, Any]) -> None:
    assert behind(pick, [p("fresh")], [[p("a--h1")]]) == 1


@pytest.mark.parametrize(
    "graph",
    [None, {}, {"nodes": "x"}, {"nodes": [{"deps": []}]}, {"nodes": [node("v--h2", deps=7)]}],
)
def test_an_unreadable_graph_spares_nothing(pick: dict[str, Any], graph: Any) -> None:
    assert behind(pick, [p("v--h2")], [[p("a--h1")]], graph) == 1


def test_an_unreadable_history_is_still_unreadable(pick: dict[str, Any]) -> None:
    assert behind(pick, [p("v--h2")], None) == pick["UNREADABLE"]


def test_the_graph_is_read_only_for_a_lone_proof(pick: dict[str, Any]) -> None:
    """One read of one product per lane per decision, and none for anything else."""
    asked: list[str] = []

    def graph_of(target: str) -> dict[str, Any]:
        asked.append(target)
        return GRAPH

    pick["spare_for"]([p("v--h2", "attempts/agent.lean")], graph_of)
    assert asked == []
    pick["spare_for"]([p("v--h2")], graph_of)("x")
    assert asked == [T]


# --- the pure parts -------------------------------------------------------------------------------


def test_proof_node_names_the_one_node_a_lone_proof_proves(pick: dict[str, Any]) -> None:
    proof_node = pick["proof_node"]
    assert proof_node([p("v--h2")]) == (T, "v--h2")
    assert proof_node([p("Bad_Id")]) is None
    assert proof_node(["targets/BAD/nodes/n/Proof.lean"]) is None
    assert proof_node([p("v--h2"), p("v--h1")]) is None


def test_the_cone_is_both_ways_and_closed(pick: dict[str, Any]) -> None:
    cone = pick["cone_of"](GRAPH, "c")
    assert cone == {"c", "b", "r"}
    assert pick["cone_of"](GRAPH, "v--h2") == {"v--h2", "v"}
    assert pick["cone_of"](GRAPH, "absent") is None
