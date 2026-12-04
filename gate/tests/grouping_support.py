"""F35-T7: what the grouping, source and groupings-product tests build on.

A copy of the propositional fixture with a hand-written declaration index under
``targets/<id>/imports/<name>/`` (the job that writes one is F35-T4's), a small paper held as a
source, and builders for a grouping and its signature as a pull request would add them.
"""

from __future__ import annotations

import copy
import json
import subprocess
from pathlib import Path
from typing import Any

import yaml
from harness import TARGET, copy_graph
from test_modes import CURATOR, write_curators

from opn_gate import schemas, steward
from opn_gate.paths import Change
from opn_gate.signer import SshKeygenSigner

IMPORT = "alon-choice"
NODE = "and-reassoc"
OTHER_NODE = "tutorial-and-swap"
STEWARD = "alice-steward"
STRANGER = "mallory"
SIGNER = SshKeygenSigner()
DATE = "2026-11-29"

#: A paper small enough to read whole: three labels, known lines.
PAPER = r"""\documentclass{amsart}
\title{Choice numbers of graphs}
\begin{document}
\maketitle
\section{The upper bound}\label{sec:upper}
\begin{proposition}\label{p21}
The upper bound holds: the choice number of a complete
$r$-partite graph is at most $c r \log m$.
\end{proposition}
\section{The lower bound}\label{sec:lower}
\begin{proposition}\label{p31}
The matching lower bound holds for all large $m$.
\end{proposition}
\end{document}
"""
PAPER_NAME = "choice.tex"
PAPER_SHA = schemas.content_hash(PAPER.encode("utf-8"))

GRANT = {
    "grantor": "Noga Alon",
    "date": DATE,
    "licence": "CC-BY-4.0",
    "scope": "the paper's text",
    "kept": "email to the curator, 2026-11-29",
}

DECLARATIONS = [
    ("Erdos753.alon_prop_2_1", "ErdosProblems.Erdos753", "theorem"),
    ("Erdos753.choiceNumber", "ErdosProblems.Erdos753", "definition"),
    ("Erdos753.Counting.sum_le", "ErdosProblems.Erdos753.Counting", "theorem"),
    ("Erdos753.Counting.card_pos", "ErdosProblems.Erdos753.Counting", "theorem"),
    ("Erdos753.unused_helper", "ErdosProblems.Util", "theorem"),
]


def make_keys(directory: Path) -> dict[str, Path]:
    out: dict[str, Path] = {}
    for who in (CURATOR, STEWARD, STRANGER):
        key = directory / who
        subprocess.run(
            ["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key), "-C", who],
            check=True,
        )
        out[who] = key
    return out


def target_dir(root: Path) -> Path:
    return root / "targets" / TARGET


def rel(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix()


def write_declarations(root: Path, name: str = IMPORT) -> Path:
    doc = {
        "schema": "declarations/v1",
        "target": TARGET,
        "import": name,
        "tree_sha256": "a" * 64,
        "declarations": [
            {
                "name": decl,
                "module": module,
                "kind": kind,
                "lines": [1, 2],
                "statement": "True",
                "uses": [],
            }
            for decl, module, kind in DECLARATIONS
        ],
    }
    assert schemas.violations(doc, "declarations/v1") == []
    path = target_dir(root) / "imports" / name / "declarations.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    return path


def source_record(**overrides: Any) -> dict[str, Any]:
    doc: dict[str, Any] = {
        "schema": "source/v1",
        "target": TARGET,
        "title": "Choice numbers of graphs; a probabilistic approach",
        "authors": ["Noga Alon"],
        "origin": "author-supplied",
        "url": "https://web.math.princeton.edu/~nalon/PDFS/choice.pdf",
        "version": None,
        "sha256": PAPER_SHA,
        "licence": None,
        "permission": dict(GRANT),
        "main": PAPER_NAME,
        "curator": CURATOR,
        "date": DATE,
    }
    doc.update(overrides)
    return doc


def write_source(
    root: Path,
    record: dict[str, Any] | None = None,
    *,
    files: dict[str, bytes] | None = None,
    directory: str | None = None,
) -> list[Change]:
    """A source directory as a pull request adds it: the record and the files beside it."""
    record = source_record() if record is None else record
    files = {PAPER_NAME: PAPER.encode("utf-8")} if files is None else files
    where = target_dir(root) / "sources" / (directory or str(record["sha256"]))
    where.mkdir(parents=True, exist_ok=True)
    out = [where / "source.yaml"]
    out[0].write_text(yaml.safe_dump(record, sort_keys=False, allow_unicode=True), encoding="utf-8")
    for name, data in files.items():
        path = where / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        out.append(path)
    return [Change("A", rel(root, p)) for p in out]


def leads_comparison(group: str) -> dict[str, Any]:
    """The comparison every record owes: the statement that leads the page, against the paper."""
    return {
        "group": group,
        "member": {"node": NODE},
        "document_says": "the statement",
        "lean_says": "the same statement",
        "relation": "equal",
        "material": False,
        "cost": None,
    }


def grouping_doc(**overrides: Any) -> dict[str, Any]:
    """A well-formed grouping over two nodes and the fixture import, anchored to the paper."""
    doc: dict[str, Any] = {
        "schema": "grouping/v2",
        "target": TARGET,
        "title": "Alon's paper against the Lean",
        "summary": "The upper bound is proved for r ≤ m; the lower bound is not proved.",
        "leads": NODE,
        "documents": [
            {
                "id": "alon",
                "title": "Choice numbers of graphs; a probabilistic approach",
                "authors": ["Noga Alon"],
                "url": "https://web.math.princeton.edu/~nalon/PDFS/choice.pdf",
                "source": PAPER_SHA,
            }
        ],
        "groups": [
            {
                "id": "upper-bound",
                "title": "Proposition 2.1",
                "summary": "The upper bound on the choice number.",
                "kind": "statement",
                "parent": None,
                "members": [
                    {"import": IMPORT, "declaration": "Erdos753.alon_prop_2_1"},
                    {"node": NODE},
                ],
                "anchor": {
                    "document": "alon",
                    "label": "p21",
                    "quote": "the choice number of a complete $r$-partite graph",
                },
                "coverage": "full",
                "covered_by": None,
                "why": None,
                "route": None,
                "basis": "read",
                "short": None,
            },
            {
                "id": "lower-bound",
                "title": "Proposition 3.1",
                "summary": "The matching lower bound, which the Lean does not prove.",
                "kind": "statement",
                "parent": None,
                "members": [],
                "anchor": {"document": "alon", "lines": [11, 13], "quote": "matching lower bound"},
                "coverage": "none",
                "covered_by": None,
                "why": "The Lean does not prove it.",
                "route": None,
                "basis": "read",
                "short": None,
            },
            {
                "id": "counting",
                "title": "Counting lemmas",
                "summary": "Finite-sum bookkeeping with no counterpart in the paper.",
                "kind": "plumbing",
                "parent": "upper-bound",
                "members": [{"import": IMPORT, "modules": ["ErdosProblems.Erdos753.Counting"]}],
                "anchor": None,
                "coverage": "full",
                "covered_by": None,
                "why": None,
                "route": None,
                "basis": "read",
                "short": None,
            },
        ],
        "comparisons": [
            {
                "group": "upper-bound",
                "member": {"import": IMPORT, "declaration": "Erdos753.alon_prop_2_1"},
                "document_says": "holds for all m and r with an absolute constant",
                "lean_says": "r ≤ m, constant 6",
                "relation": "weaker",
                "material": True,
                "cost": "the case r > m is not covered",
            },
            leads_comparison("upper-bound"),
        ],
        "author": "fable-1129-map",
        "drafted_with": "claude-fable-5-2",
        "date": DATE,
        "supersedes": None,
    }
    doc.update(overrides)
    return doc


def edited(doc: dict[str, Any], value: Any, *path: Any) -> dict[str, Any]:
    out = copy.deepcopy(doc)
    cur: Any = out
    for key in path[:-1]:
        cur = cur[key]
    cur[path[-1]] = value
    return out


def write_grouping(
    root: Path, doc: dict[str, Any] | None = None, *, name: str | None = None
) -> tuple[str, Change]:
    """The grouping file, named for its own bytes unless ``name`` says otherwise."""
    doc = grouping_doc() if doc is None else doc
    data = yaml.safe_dump(doc, sort_keys=False, allow_unicode=True).encode("utf-8")
    digest = schemas.content_hash(data)
    path = target_dir(root) / "groupings" / f"{name or digest}.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return digest, Change("A", rel(root, path))


def prepared(tmp_path: Path, keys: dict[str, Path]) -> Path:
    """The propositional fixture with its products' schemas published, a curator listed, a
    steward committed, the declaration index of one import and the paper held as a source."""
    root = copy_graph(tmp_path, publish=True)
    write_curators(root, CURATOR)
    steward.write(
        target_dir(root),
        action=steward.COMMIT,
        login=STEWARD,
        name="Alice",
        link="https://orcid.org/0000-0002-1825-0097",
        date=DATE,
        key_path=keys[STEWARD],
        signer=SIGNER,
    )
    write_declarations(root)
    write_source(root)
    return root
