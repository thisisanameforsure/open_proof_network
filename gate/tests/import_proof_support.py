"""The fixture of F35-T5's tests: the propositional graph holding T4's three-module development
as an import, and a node whose ``META.yaml`` lists it. Shared by the fast, lean and docker
tiers, so the fake seam and the real toolchain gate the same tree."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from fakes import FakeToolchain
from harness import TARGET, copy_graph
from import_build_support import FILES, NAME, write_record

from opn_gate import config, import_build, layout, scaffold, schemas
from opn_gate.objectstore import MemoryStore
from opn_gate.paths import Change, Claim
from opn_gate.steps.base import RunContext

NODE = "fix-root"
CACHE_URL = "https://cache.example.org/oleans"
#: The network's own statement of the fixture's theorem, apart from the authors' namespace.
BODY = "theorem OpnFix.le_twice : ∀ n : Nat, n ≤ 2 * n := by\n  sorry\n"
WITNESS = "theorem witness : ∃ n : Nat, True := ⟨0, trivial⟩\n"
OWN = f"import {layout.node_module(NODE, 'Context')}\n"
STATEMENT = OWN + "\n" + BODY
#: The one-line proof: the import's entry module, and the entry theorem in place of the sorry.
PROOF_BODY = " Fix.main_theorem\n"


def add_import(
    root: Path, name: str = NAME, files: dict[str, str] | None = None, **changes: Any
) -> Path:
    """Vendor a development under the propositional target; answers its directory."""
    directory = import_build.import_dir(root, TARGET, name)
    for rel, text in (files or FILES).items():
        path = directory / "src" / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    write_record(directory, name=name, **changes)
    return directory


def add_node(
    root: Path, node_id: str = NODE, *, imports: list[str] | None, statement: str | None = None
) -> Path:
    """A node of the target, as merged history; ``imports`` is its ``META.yaml`` list
    (``None``: an ordinary node, written as the scaffold writes it)."""
    nodes = layout.graph_nodes_dir(root, TARGET)
    text = statement if statement is not None else STATEMENT.replace(NODE, node_id)
    node_dir = scaffold.write(
        nodes,
        scaffold.Proposal(
            node_id=node_id,
            target_id=TARGET,
            statement=text,
            witness=WITNESS,
            author="curator",
            date="2026-11-29T00:00:00Z",
        ),
    )
    if imports is not None:
        meta_path = node_dir / "META.yaml"
        meta = yaml.safe_load(meta_path.read_text(encoding="utf-8"))
        meta["schema"] = "meta/v8"
        meta["imports"] = imports
        meta_path.write_text(yaml.safe_dump(meta, sort_keys=False), encoding="utf-8")
        schemas.load_yaml(meta_path, "meta/v8")
    return node_dir


def proof_text(
    node_dir: Path, *, lines: tuple[str, ...] = ("import Fix.Main",), body: str = PROOF_BODY
) -> str:
    """The node's statement with ``lines`` after its own-Context import and ``body`` in place
    of the ``sorry``."""
    st = layout.parse_statement((node_dir / "Statement.lean").read_text(encoding="utf-8"))
    assert isinstance(st, layout.Statement)
    own = f"import {layout.node_module(node_dir.name, 'Context')}\n"
    assert st.prefix.count(own) == 1
    return st.prefix.replace(own, own + "".join(f"{line}\n" for line in lines)) + body


def context(
    tmp_path: Path,
    root: Path,
    *,
    node_id: str = NODE,
    toolchain: Any | None = None,
    spec_changes: dict[str, Any] | None = None,
    changes: list[Change] | None = None,
    work: str = "work",
) -> RunContext:
    """A run of ``node_id`` over ``root`` whose submission adds its ``Proof.lean``."""
    spec_path = layout.gate_spec_path(root, TARGET)
    spec = schemas.load_json(spec_path, "gate-spec/v1")
    return RunContext(
        graph_root=root,
        claim=Claim(TARGET, node_id),
        spec={**spec, **(spec_changes or {})},
        gate_spec_hash=schemas.content_hash(spec_path.read_bytes()),
        changes=(
            [Change("A", f"targets/{TARGET}/nodes/{node_id}/Proof.lean")]
            if changes is None
            else changes
        ),
        workdir=tmp_path / work,
        toolchain=toolchain if toolchain is not None else FakeToolchain(),
        settings=config.load({}),
    )


def set_spec(root: Path, **changes: Any) -> dict[str, Any]:
    """Rewrite the target's gate-spec with ``changes`` (the cache URL, a Mathlib pin)."""
    spec_path = layout.gate_spec_path(root, TARGET)
    spec = {**schemas.load_json(spec_path, "gate-spec/v1"), **changes}
    spec_path.write_bytes(schemas.canonical_json(schemas.validate(spec, "gate-spec/v1")))
    return spec


def graph(tmp_path: Path) -> Path:
    """The propositional fixture, its spec naming an olean cache."""
    root = copy_graph(tmp_path)
    set_spec(root, olean_cache_url=CACHE_URL)
    return root


def publish(root: Path, outcome: import_build.Outcome, store: MemoryStore) -> None:
    """What a passing import build leaves: the two records in the tree, the oleans in the cache."""
    import_build.write(root, outcome)
    import_build.upload(store, outcome.cache_prefix, outcome.manifest, outcome.archives)
