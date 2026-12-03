"""F35-T2 (F35-R1, R4 to R6, R8, R10, R11; D-37, D-38 v3.53): the contracts of imported
developments and groupings.

Each schema is held to the first two cases the feature was written for: the record of Erdős 753's
one-file import, Erdős 964's three-layer one with a grant, Alon's author-supplied source and a
grouping against it. A schema that refused either case would be found here and not at intake.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest
import samples

from opn_gate import intake, layout, paths, schemas

SHA = "a" * 64
COMMIT = "8822f7ddef30fadbd92e1c6ab4ed897af356af5e"
KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIA curator"
SIG = "-----BEGIN SSH SIGNATURE-----\nU1NIU0lH\n-----END SSH SIGNATURE-----\n"
GRANT = {
    "grantor": "B. Alexeev",
    "date": "2026-11-29",
    "licence": "Apache-2.0",
    "scope": "every file of github.com/plby/lean-proofs",
    "kept": "email to the curator, 2026-11-29",
}


def problems(doc: Any, schema: str) -> list[str]:
    return [f"{v.path}: {v.message}" for v in schemas.violations(doc, schema)]


def import_753() -> dict[str, Any]:
    return {
        "schema": "import/v1",
        "target": "erdos-753",
        "name": "alon-choice",
        "title": "Erdős 753, from plby/lean-proofs",
        "sources": [
            {
                "id": "plby",
                "url": "https://github.com/plby/lean-proofs",
                "commit": COMMIT,
                "path": "src/latest/ErdosProblems",
                "dest": ["ErdosProblems/Erdos753.lean"],
                "licence": "Apache-2.0",
                "grant": None,
            }
        ],
        "patches": [],
        "module_roots": ["ErdosProblems"],
        "options": {"relaxedAutoImplicit": False, "maxSynthPendingDepth": 3},
        "entry_theorems": ["Erdos753.erdos_753_negation"],
        "formal_authors": [
            {"name": "Aristotle", "kind": "model"},
            {"name": "Matteo Del Vecchio", "kind": "person"},
        ],
        "informal_authors": ["Noga Alon"],
        "tree_sha256": SHA,
        "curator": "thisisanameforsure",
        "date": "2026-11-29",
    }


def import_964() -> dict[str, Any]:
    doc = import_753()
    doc.update(target="erdos-964", name="eberhard-gpy")
    doc["sources"] = [
        {
            "id": "plby",
            "url": "https://github.com/plby/lean-proofs",
            "commit": COMMIT,
            "path": "src/latest/ErdosProblems",
            "dest": ["ErdosProblems/"],
            "licence": None,
            "grant": GRANT,
        },
        {
            "id": "formal-pantheon",
            "url": "https://github.com/frenzymath/FormalPantheon",
            "commit": "ffbb65c21afc8a36ace67720f1b0df1c63d26bd1",
            "path": "",
            "dest": ["BoundedGaps/", "BoundedGaps.lean"],
            "licence": "Apache-2.0",
            "grant": None,
            "notice": "Copyright (c) 2026 the FormalPantheon authors",
        },
    ]
    doc["patches"] = [
        {
            "source": "formal-pantheon",
            "origin": f"https://github.com/plby/lean-proofs/blob/{COMMIT}/formalpantheon-v4.33.0.patch",
            "sha256": SHA,
            "description": "moves BoundedGaps from Lean 4.32 to 4.33",
        }
    ]
    doc["module_roots"] = ["ErdosProblems", "BoundedGaps"]
    doc["entry_theorems"] = ["Erdos964.erdos_964", "Erdos964.R_set_contains_pos_rationals"]
    return doc


def import_attestation() -> dict[str, Any]:
    return {
        "schema": "import-attestation/v1",
        "target": "erdos-753",
        "import": "alon-choice",
        "tree_sha256": SHA,
        "lean_toolchain": "leanprover/lean4:v4.33.1",
        "mathlib_sha": "0df444a360eaa60ab8c11dca51a86af692955474",
        "image_digest": "sha256:" + "b" * 64,
        "network_commit": "c" * 40,
        "graph_commit": "d" * 40,
        "modules": [{"module": "ErdosProblems.Erdos753", "olean_sha256": SHA}],
        "entry_theorems": [
            {
                "name": "Erdos753.erdos_753_negation",
                "axioms": ["propext", "Classical.choice", "Quot.sound"],
            }
        ],
        "wall_s": 5,
        "peak_memory_mib": 3072,
        "runner": "hosted",
        "signature": {
            "kind": "gate",
            "key_id": "gate-1",
            "value": "sig",
            "timestamp": "2026-11-29T12:00:00Z",
        },
    }


def declarations() -> dict[str, Any]:
    return {
        "schema": "declarations/v1",
        "target": "erdos-753",
        "import": "alon-choice",
        "tree_sha256": SHA,
        "declarations": [
            {
                "name": "Erdos753.alon_prop_2_1",
                "module": "ErdosProblems.Erdos753",
                "kind": "theorem",
                "lines": [120, 310],
                "statement": "∀ (m r : Nat), r ≤ m → …",
                "uses": ["Erdos753.«term_≤ₗ_»", "Erdos753.choiceNumber"],
            }
        ],
    }


def source_alon() -> dict[str, Any]:
    return {
        "schema": "source/v1",
        "target": "erdos-753",
        "title": "Choice numbers of graphs; a probabilistic approach",
        "authors": ["Noga Alon"],
        "origin": "author-supplied",
        "url": "https://web.math.princeton.edu/~nalon/PDFS/choice.pdf",
        "version": None,
        "sha256": "125da80fad6b8fa6c17f5fe2920fbc062e0ac880a12bfd7f992c04641b14eab8",
        "licence": None,
        "permission": {**GRANT, "grantor": "Noga Alon", "scope": "the paper's text"},
        "main": "choice.tex",
        "curator": "thisisanameforsure",
        "date": "2026-11-29",
    }


def grouping() -> dict[str, Any]:
    return {
        "schema": "grouping/v1",
        "target": "erdos-753",
        "title": "Alon's paper against the Lean",
        "documents": [
            {
                "id": "alon",
                "title": "Choice numbers of graphs; a probabilistic approach",
                "authors": ["Noga Alon"],
                "url": "https://web.math.princeton.edu/~nalon/PDFS/choice.pdf",
                "source": source_alon()["sha256"],
            }
        ],
        "groups": [
            {
                "id": "upper-bound",
                "title": "Proposition 2.1",
                "summary": "The upper bound on the choice number of a complete multipartite graph.",
                "kind": "paper-item",
                "parent": None,
                "members": [
                    {"import": "alon-choice", "declaration": "Erdos753.alon_prop_2_1"},
                    {"node": "erdos-753"},
                ],
                "anchor": {"document": "alon", "label": "p21", "quote": "The upper bound"},
                "formalized": True,
            },
            {
                "id": "lower-bound",
                "title": "Proposition 3.1",
                "summary": "The matching lower bound, which the Lean does not prove.",
                "kind": "paper-item",
                "parent": None,
                "members": [],
                "anchor": {"document": "alon", "lines": [325, 337]},
                "formalized": False,
            },
            {
                "id": "plumbing",
                "title": "Counting lemmas",
                "summary": "Finite-sum bookkeeping with no counterpart in the paper.",
                "kind": "plumbing",
                "parent": "upper-bound",
                "members": [{"import": "alon-choice", "modules": "ErdosProblems.Erdos753"}],
                "anchor": None,
                "formalized": True,
            },
        ],
        "differences": [
            {
                "group": "upper-bound",
                "member": {"import": "alon-choice", "declaration": "Erdos753.alon_prop_2_1"},
                "document_says": "holds for all m and r with an absolute constant",
                "lean_says": "r ≤ m, constant 6",
                "relation": "weaker",
            }
        ],
        "author": "fable-1129-map",
        "drafted_with": "claude-fable-5-2",
        "date": "2026-11-29",
        "supersedes": None,
    }


def grouping_signature() -> dict[str, Any]:
    return {
        "schema": "grouping-signature/v1",
        "target": "erdos-753",
        "grouping": SHA,
        "affirmation": "I stand behind this reading of the Lean against the paper.",
        "signer": "thisisanameforsure",
        "date": "2026-11-29",
        "via": "approval-key",
        "key": KEY,
        "signature": SIG,
    }


CASES = {
    "import/v1": [import_753, import_964],
    "import-attestation/v1": [import_attestation],
    "declarations/v1": [declarations],
    "source/v1": [source_alon],
    "grouping/v1": [grouping],
    "grouping-signature/v1": [grouping_signature],
}


@pytest.mark.parametrize(
    ("schema", "build"), [(s, b) for s, builders in CASES.items() for b in builders]
)
def test_the_first_cases_validate(schema: str, build: Any) -> None:
    assert problems(build(), schema) == []


@pytest.mark.parametrize("schema", [*CASES, "meta/v8", "target/v4"])
def test_each_schema_is_published_and_pinned(schema: str) -> None:
    assert schema in schemas.known_schemas()
    name, _, version = schema.partition("/")
    assert f"{name}/{version}.json" in schemas.read_pins()
    assert schemas.verify_pins() == []


def without(doc: dict[str, Any], *path: Any) -> dict[str, Any]:
    out = copy.deepcopy(doc)
    cur: Any = out
    for key in path[:-1]:
        cur = cur[key]
    del cur[path[-1]]
    return out


def put(doc: dict[str, Any], value: Any, *path: Any) -> dict[str, Any]:
    out = copy.deepcopy(doc)
    cur: Any = out
    for key in path[:-1]:
        cur = cur[key]
    cur[path[-1]] = value
    return out


def test_import_record_refusals() -> None:
    doc = import_964()
    assert problems(without(doc, "tree_sha256"), "import/v1")
    assert problems(put(doc, "GPL-3.0", "sources", 1, "licence"), "import/v1")
    assert problems(put(doc, "main", "sources", 0, "commit"), "import/v1")  # a branch, not a commit
    assert problems(put(doc, ["../outside.lean"], "sources", 0, "dest"), "import/v1")
    assert problems(put(doc, ["/abs/File.lean"], "sources", 0, "dest"), "import/v1")
    assert problems(put(doc, [], "entry_theorems"), "import/v1")
    assert problems(without(doc, "sources", 0, "grant", "kept"), "import/v1")
    assert problems(put(doc, "GPL-3.0", "sources", 0, "grant", "licence"), "import/v1")
    assert problems(put(doc, "bot", "formal_authors", 0, "kind"), "import/v1")


def test_import_attestation_refusals() -> None:
    doc = import_attestation()
    assert problems(put(doc, [], "modules"), "import-attestation/v1")
    assert problems(put(doc, "abc", "modules", 0, "olean_sha256"), "import-attestation/v1")
    assert problems(without(doc, "peak_memory_mib"), "import-attestation/v1")
    assert problems(put(doc, "contributor", "signature", "kind"), "import-attestation/v1")


def test_declaration_index_refusals() -> None:
    doc = declarations()
    assert problems(put(doc, "lemma", "declarations", 0, "kind"), "declarations/v1")
    assert problems(put(doc, [0, 3], "declarations", 0, "lines"), "declarations/v1")
    assert problems(put(doc, [3], "declarations", 0, "lines"), "declarations/v1")


def test_source_record_refusals_and_the_arxiv_shape() -> None:
    doc = source_alon()
    assert problems(put(doc, "journal", "origin"), "source/v1")
    assert problems(put(doc, "../choice.tex", "main"), "source/v1")
    assert problems(put(doc, "2", "version"), "source/v1")
    arxiv = put(doc, "arxiv", "origin")
    arxiv.update(
        url="https://arxiv.org/abs/2505.00727", version="v2", licence="CC-BY-4.0", permission=None
    )
    arxiv["main"] = "main.tex"
    assert problems(arxiv, "source/v1") == []


def test_grouping_refusals() -> None:
    doc = grouping()
    assert problems(put(doc, "lemma", "groups", 0, "kind"), "grouping/v1")
    assert problems(put(doc, "similar", "differences", 0, "relation"), "grouping/v1")
    # a member is exactly one of the three shapes
    both = {"node": "erdos-753", "import": "alon-choice", "declaration": "X.y"}
    assert problems(put(doc, [both], "groups", 0, "members"), "grouping/v1")
    assert problems(put(doc, [{"import": "alon-choice"}], "groups", 0, "members"), "grouping/v1")
    # an anchor names a document and at least one place in it
    assert problems(put(doc, {"document": "alon"}, "groups", 0, "anchor"), "grouping/v1")
    assert problems(put(doc, {"label": "p21"}, "groups", 0, "anchor"), "grouping/v1")
    long_quote = {"document": "alon", "label": "p21", "quote": "x" * 241}
    assert problems(put(doc, long_quote, "groups", 0, "anchor"), "grouping/v1")
    by_page = {"document": "alon", "section": "2", "page": 3}
    assert problems(put(doc, by_page, "groups", 0, "anchor"), "grouping/v1") == []
    assert problems(put(doc, [], "groups"), "grouping/v1")
    assert problems(without(doc, "drafted_with"), "grouping/v1")
    # a cited document with no held source is the null the description names
    assert problems(put(doc, None, "documents", 0, "source"), "grouping/v1") == []


def test_grouping_signature_refusals() -> None:
    doc = grouping_signature()
    assert problems(put(doc, "oidc", "via"), "grouping-signature/v1")
    assert problems(put(doc, "short", "grouping"), "grouping-signature/v1")


def test_meta_v8_adds_imports_and_nothing_else() -> None:
    v7 = samples.meta(schema="meta/v7")
    assert problems(v7, "meta/v7") == []
    v8 = samples.meta(schema="meta/v8")
    assert problems(v8, "meta/v8") == []  # optional
    assert problems({**v8, "imports": ["alon-choice"]}, "meta/v8") == []
    assert problems({**v8, "imports": []}, "meta/v8")
    assert problems({**v8, "imports": ["Alon"]}, "meta/v8")
    assert problems({**v7, "imports": ["alon-choice"]}, "meta/v7")  # v7 cannot say it
    assert "meta/v8" in layout.META_SCHEMAS


def test_target_v4_adds_origin_and_nothing_else() -> None:
    v3 = samples.target_record(schema="target/v3")
    assert problems(v3, "target/v3") == []
    v4 = samples.target_record(schema="target/v4")
    assert problems(v4, "target/v4") == []  # optional
    assert problems({**v4, "origin": "imported"}, "target/v4") == []
    assert problems({**v4, "origin": "curated"}, "target/v4")
    assert problems({**v3, "origin": "imported"}, "target/v3")
    assert "target/v4" in intake.READABLE_SCHEMAS
    assert intake.SCHEMA == "target/v3"  # ordinary intake still writes v3


@pytest.mark.parametrize(
    "path",
    [
        "targets/erdos-753/imports/alon-choice/attestation.json",
        "targets/erdos-753/imports/alon-choice/declarations.json",
    ],
)
def test_no_mode_may_touch_the_new_directories_yet(path: str) -> None:
    """An import's attestation and declaration index are the import build's for good
    (F35-R4, R5): no mode gives them a role. T3 gave the record and ``src/`` their roles, T7
    the sources and groupings (both below)."""
    assert paths.locate(path) is None


@pytest.mark.parametrize(
    ("path", "role"),
    [
        ("targets/erdos-753/imports/alon-choice/import.yaml", "import-record"),
        (
            "targets/erdos-753/imports/alon-choice/src/ErdosProblems/Erdos753.lean",
            "import-source",
        ),
    ],
)
def test_the_import_mode_owns_the_record_and_the_vendored_tree(path: str, role: str) -> None:
    """F35-T3: what ``test_no_mode_may_touch_the_new_directories_yet`` held closed until now."""
    located = paths.locate(path)
    assert located is not None and located.role == role


@pytest.mark.parametrize(
    ("path", "role"),
    [
        ("targets/erdos-753/sources/" + SHA + "/source.yaml", "source-record"),
        ("targets/erdos-753/sources/" + SHA + "/choice.tex", "source-file"),
        ("targets/erdos-753/groupings/" + SHA + ".yaml", "grouping"),
        ("targets/erdos-753/groupings/signed/" + SHA + "-1.yaml", "grouping-signature"),
    ],
)
def test_sources_and_groupings_have_roles_since_t7(path: str, role: str) -> None:
    located = paths.locate(path)
    assert located is not None and located.role == role and located.target_id == "erdos-753"
