"""Groupings: one reading of a target's Lean against a paper (F35-R8 to R10; D-37 v3.53).

A grouping is a record at ``targets/<id>/groupings/<sha256>.yaml`` (``grouping/v2``), named for
its own bytes: an ordered list of groups, nestable by ``parent``, each holding nodes of the
target, declarations of one of its imports or whole module prefixes of one, and optionally
anchored to a place in a document. It is commentary on structure — never evidence, unverified
until a steward of the target or a curator signs it — so the gate checks its *form* and nothing
else (``check_record``): every member resolves, nothing sits in two groups neither of which is
the other's ancestor, every anchor and quoted phrase is in the held source it names. Any number
of groupings of one target coexist; a correction is a new record that supersedes.

A signature is ``groupings/signed/<hash>-<n>.yaml`` (``grouping-signature/v1``), made through
``opn_gate.signed`` exactly as an explainer's is; who may sign is the gate's rule at merge
(``modes.check_grouping_signature``).

``product_doc`` is ``targets/<id>/groupings.json``: every grouping, whether it is superseded,
who signed it, which one is shown, and the shown one's coverage of the target's imports.
"""

from __future__ import annotations

import logging
import re
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

import yaml

from opn_gate import config, schemas, signed, sources
from opn_gate.diagnostic import Diagnostic
from opn_gate.signer import Signer

log = logging.getLogger(__name__)

SCHEMA = "grouping/v2"
SIGNATURE_SCHEMA = "grouping-signature/v1"
PRODUCT_SCHEMA = "groupings/v1"
PRODUCT_FILE = "groupings.json"
GROUPINGS_DIR = "groupings"
SIGNED_DIR = "signed"
IMPORTS_DIR = "imports"
DECLARATIONS_FILE = "declarations.json"
DECLARATIONS_SCHEMA = "declarations/v1"
NODES_DIR = "nodes"
AFFIRMATION = "I stand behind this reading of the Lean against the paper."
MAX_BYTES = 256 * 1024  # F35 §6
_HASH_RE = re.compile(r"^[0-9a-f]{64}$")
_SIGNATURE_RE = re.compile(r"^(?P<hash>[0-9a-f]{64})-(?P<n>[1-9][0-9]*)\.ya?ml$")
_YAML_SUFFIXES = (".yaml", ".yml")

#: A node, or a declaration of an import: what a group holds once module prefixes are opened.
Atom = tuple[str, str, str]


class GroupingError(ValueError):
    """The signature cannot be written as asked. Nothing is written."""


def groupings_dir(target_dir: Path) -> Path:
    return target_dir / GROUPINGS_DIR


def signed_dir(target_dir: Path) -> Path:
    return groupings_dir(target_dir) / SIGNED_DIR


def _files(target_dir: Path) -> list[Path]:
    directory = groupings_dir(target_dir)
    if not directory.is_dir():
        return []
    return sorted(
        p
        for p in directory.iterdir()
        if p.is_file() and p.suffix in _YAML_SUFFIXES and _HASH_RE.match(p.stem)
    )


def grouping_hashes(target_dir: Path) -> frozenset[str]:
    """The hashes of the groupings on the target: the stems of ``groupings/*.yaml``."""
    return frozenset(p.stem for p in _files(target_dir))


# --- what a member resolves against ---------------------------------------------------------------


@dataclass(frozen=True)
class Index:
    """An import's ``declarations.json`` as members are resolved against it."""

    names: frozenset[str]
    by_module: dict[str, tuple[str, ...]]

    def under(self, prefix: str) -> list[str]:
        """Every declaration of the module ``prefix`` and of the modules beneath it."""
        return [
            name
            for module, names in self.by_module.items()
            if module == prefix or module.startswith(prefix + ".")
            for name in names
        ]


def import_names(target_dir: Path) -> list[str]:
    directory = target_dir / IMPORTS_DIR
    if not directory.is_dir():
        return []
    return sorted(p.name for p in directory.iterdir() if p.is_dir())


def load_index(target_dir: Path, name: str) -> Index | None:
    """The declaration index of the import ``name``, or ``None`` when the import is not on the
    target, has not been built, or its index does not validate (logged; C7)."""
    path = target_dir / IMPORTS_DIR / name / DECLARATIONS_FILE
    if not path.is_file():
        return None
    try:
        doc = schemas.load_json(path, DECLARATIONS_SCHEMA)
    except (schemas.SchemaError, ValueError) as exc:
        log.warning("%s is not a declaration index and resolves nothing: %s", path, exc)
        return None
    by_module: dict[str, list[str]] = {}
    for decl in doc["declarations"]:
        by_module.setdefault(str(decl["module"]), []).append(str(decl["name"]))
    return Index(
        frozenset(n for names in by_module.values() for n in names),
        {m: tuple(names) for m, names in by_module.items()},
    )


def _member_text(member: dict[str, Any]) -> str:
    if "external" in member:
        return f"external {member['external']}"
    if "node" in member:
        return f"node {member['node']}"
    if "declaration" in member:
        return f"{member['import']}: {member['declaration']}"
    return f"{member['import']}: modules {', '.join(member['modules'])}"


class _Resolver:
    """Members against the tree, each import's index read once."""

    def __init__(self, target_dir: Path) -> None:
        self.target_dir = target_dir
        self._indexes: dict[str, Index | None] = {}

    def index(self, name: str) -> Index | None:
        if name not in self._indexes:
            self._indexes[name] = load_index(self.target_dir, name)
        return self._indexes[name]

    def atoms(self, member: dict[str, Any]) -> list[Atom] | str:  # noqa: PLR0911 — per kind
        """What the member holds, or why it does not resolve. A theorem outside the target
        (Mathlib's, say) is named only: it holds nothing of the target's."""
        if "external" in member:
            return []
        if "node" in member:
            node = str(member["node"])
            if not (self.target_dir / NODES_DIR / node).is_dir():
                return f"the target has no node {node}"
            return [("node", "", node)]
        name = str(member["import"])
        index = self.index(name)
        if index is None:
            return (
                f"the target has no import {name} with a declaration index "
                f"({IMPORTS_DIR}/{name}/{DECLARATIONS_FILE})"
            )
        if "declaration" in member:
            decl = str(member["declaration"])
            if decl not in index.names:
                return f"import {name} declares no {decl}"
            return [("declaration", name, decl)]
        found: dict[str, None] = {}
        for prefix in member["modules"]:
            under = index.under(str(prefix))
            if not under:
                return f"import {name} has no module {prefix} or beneath it"
            found.update(dict.fromkeys(under))
        return [("declaration", name, decl) for decl in found]


# --- the gate's check (R9) ------------------------------------------------------------------------


def refuse(code: str, path: str, why: str, **details: Any) -> Diagnostic:
    return Diagnostic(code, f"{path}: {why} (F35-R9)", {"path": path, **details})


def parse(path: str, data: bytes, target_id: str) -> dict[str, Any] | Diagnostic:
    """The grouping record in ``data``, held to its schema, its target and the uniqueness of its
    ids (which JSON Schema cannot say of a list of objects); or ``grouping-invalid``."""
    try:
        doc = yaml.safe_load(data.decode("utf-8"))
    except (UnicodeDecodeError, yaml.YAMLError) as exc:
        return refuse(
            "grouping-invalid", path, f"not a readable YAML record ({type(exc).__name__})"
        )
    if not isinstance(doc, dict) or doc.get("schema") != SCHEMA:
        return refuse("grouping-invalid", path, f"a grouping declares {SCHEMA}")
    violations = schemas.violations(doc, SCHEMA)
    if violations:
        v = violations[0]
        return refuse("grouping-invalid", path, f"{v.path}: {v.message}", field=v.path)
    if doc["target"] != target_id:
        why = f"the record is of target {doc['target']} and sits under {target_id}"
        return refuse("grouping-invalid", path, why)
    for what in ("groups", "documents"):
        ids = [str(item["id"]) for item in doc[what]]
        repeated = sorted({i for i in ids if ids.count(i) > 1})
        if repeated:
            why = f"two {what} have the id {', '.join(repeated)}"
            return refuse("grouping-invalid", path, why, duplicates=repeated)
    return dict(doc)


def check_record(
    graph_root: Path,
    path: str,
    target_id: str,
    data: bytes,
    *,
    present: Callable[[Path], bool] | None = None,
) -> list[Diagnostic]:
    """R9: everything asked of an added grouping; reads files, builds nothing.

    ``present`` says which sibling groupings stood on the pull request's base or arrive with
    it; what a record superseded is a fact about the base (F22-T11), and ``None`` reads the
    checkout as the base."""
    if len(data) > MAX_BYTES:
        why = f"{len(data)} bytes; a grouping is capped at {MAX_BYTES} bytes"
        return [refuse("grouping-too-large", path, why, bytes=len(data), cap=MAX_BYTES)]
    digest = schemas.content_hash(data)
    if PurePosixPath(path).stem != digest:
        return [
            Diagnostic(
                "content-hash-name",
                f"{path}: a grouping is named for the SHA-256 of its content",
                {"path": path, "expected": f"{digest}.yaml", "role": "grouping"},
            )
        ]
    doc = parse(path, data, target_id)
    if isinstance(doc, Diagnostic):
        return [doc]
    target_dir = graph_root / "targets" / target_id
    found = _structure_problems(path, doc)
    unsound = any(d.code in ("grouping-parent-unknown", "grouping-parent-cycle") for d in found)
    found.extend(_member_problems(path, doc, target_dir, sound_parents=not unsound))
    found.extend(_anchor_problems(path, doc, target_dir))
    found.extend(_supersede_problems(path, doc, target_dir, digest, present))
    return found


def _ancestors(doc: dict[str, Any]) -> dict[str, frozenset[str]]:
    """Each group's ancestors by ``parent``; a walk that meets itself stops (a cycle is refused
    by ``_structure_problems``)."""
    parent = {str(g["id"]): g["parent"] for g in doc["groups"]}
    out: dict[str, frozenset[str]] = {}
    for group in parent:
        seen: list[str] = []
        cur = parent.get(group)
        while cur is not None and cur not in seen and cur != group and cur in parent:
            seen.append(cur)
            cur = parent.get(cur)
        out[group] = frozenset(seen)
    return out


def _structure_problems(path: str, doc: dict[str, Any]) -> list[Diagnostic]:
    """Parents, empty groups, and what anchors and differences name."""
    found: list[Diagnostic] = []
    parent = {str(g["id"]): g["parent"] for g in doc["groups"]}
    documents = {str(d["id"]) for d in doc["documents"]}
    headings = {g["parent"] for g in doc["groups"]}
    for group in doc["groups"]:
        gid, up = str(group["id"]), group["parent"]
        if up is not None and up not in parent:
            why = f"group {gid} names the parent {up}, which is not a group of the record"
            found.append(refuse("grouping-parent-unknown", path, why, group=gid, parent=up))
        carrier = group["covered_by"]
        if carrier is not None and (carrier == gid or carrier not in parent):
            why = f"group {gid} is covered by {carrier}, which is not another group of the record"
            found.append(refuse("grouping-reference-unknown", path, why, group=gid))
        bare = not group["members"] and group["coverage"] != "none"
        if bare and carrier is None and gid not in headings:
            found.append(
                refuse(
                    "grouping-group-empty",
                    path,
                    f"group {gid} has no members; a group holds some Lean, is a heading over other "
                    "groups, names the group that carries it (covered_by), or says the Lean does "
                    "not prove this (coverage: none)",
                    group=gid,
                )
            )
        anchor = group["anchor"]
        if anchor is not None and anchor["document"] not in documents:
            named = anchor["document"]
            why = f"group {gid} anchors to document {named}, which the record does not list"
            found.append(refuse("grouping-reference-unknown", path, why, group=gid))
    for gid in sorted(parent):
        seen, cur = [gid], parent[gid]
        while cur is not None and cur in parent and cur not in seen:
            seen.append(cur)
            cur = parent[cur]
        if cur == gid:
            why = f"the parents of group {gid} lead back to it ({' -> '.join([*seen, gid])})"
            found.append(refuse("grouping-parent-cycle", path, why, group=gid))
            break  # one cycle named is enough: every group on it would say the same
    leads = {"node": doc["leads"]}
    if all(c["member"] != leads for c in doc["comparisons"]):
        found.append(
            refuse(
                "grouping-leads-uncompared",
                path,
                f"no comparison has the member node {doc['leads']}, the statement that leads the "
                "page; the first statement a reader meets is compared with the document",
                leads=doc["leads"],
            )
        )
    for n, difference in enumerate(doc["comparisons"]):
        if difference["group"] not in parent:
            named = difference["group"]
            why = f"comparison {n + 1} names group {named}, which the record does not list"
            found.append(refuse("grouping-reference-unknown", path, why, group=named))
    return found


def _member_problems(  # noqa: PLR0912 — one branch per way a member fails
    path: str, doc: dict[str, Any], target_dir: Path, *, sound_parents: bool
) -> list[Diagnostic]:
    """Every member resolves, and none sits in two groups neither of which is the other's
    ancestor. The second question is asked only of a record whose parents are sound."""
    resolver = _Resolver(target_dir)
    found: list[Diagnostic] = []
    held: dict[Atom, list[str]] = {}
    unknown: list[str] = []
    for group in doc["groups"]:
        for member in group["members"]:
            atoms = resolver.atoms(member)
            if isinstance(atoms, str):
                unknown.append(f"{_member_text(member)} in group {group['id']} ({atoms})")
                continue
            for atom in atoms:
                groups = held.setdefault(atom, [])
                if group["id"] not in groups:
                    groups.append(str(group["id"]))
    lead = resolver.atoms({"node": doc["leads"]})
    if isinstance(lead, str):
        unknown.append(f"node {doc['leads']} as the leading statement ({lead})")
    for n, difference in enumerate(doc["comparisons"]):
        member = difference["member"]
        if member is not None:
            atoms = resolver.atoms(member)
            if isinstance(atoms, str):
                unknown.append(f"{_member_text(member)} in comparison {n + 1} ({atoms})")
    if unknown:
        why = "a member does not resolve: " + "; ".join(unknown[:5])
        found.append(refuse("grouping-member-unknown", path, why, members=unknown))
    if not sound_parents:
        return found
    ancestors = _ancestors(doc)
    twice: list[str] = []
    for (kind, name, item), groups in sorted(held.items()):
        clash = next(
            (
                (a, b)
                for i, a in enumerate(groups)
                for b in groups[i + 1 :]
                if a not in ancestors[b] and b not in ancestors[a]
            ),
            None,
        )
        if clash is not None:
            what = f"node {item}" if kind == "node" else f"{name}: {item}"
            twice.append(f"{what} in {clash[0]} and {clash[1]}")
    if twice:
        why = (
            "a node or declaration is in two groups neither of which is the other's ancestor "
            "(a module prefix counts as every declaration under it): " + "; ".join(twice[:5])
        )
        found.append(refuse("grouping-member-twice", path, why, members=twice))
    return found


def _normalised(text: str) -> str:
    return " ".join(text.split())


def _anchor_problems(path: str, doc: dict[str, Any], target_dir: Path) -> list[Diagnostic]:
    """Each anchor against the document it names: a held source resolves labels, line ranges
    and quoted phrases of its ``main`` file; a document cited only takes a section and a page."""
    found: list[Diagnostic] = []
    texts: dict[str, list[str] | None] = {}  # document id -> main's lines, None when cited only
    for document in doc["documents"]:
        did, sha = str(document["id"]), document["source"]
        if sha is None:
            texts[did] = None
            continue
        record = sources.load(target_dir, str(sha))
        text = sources.main_text(target_dir, str(sha), record) if record is not None else None
        if record is None or text is None:
            why = (
                f"document {did} names the source {str(sha)[:12]}…, which is not held on the "
                f"target ({sources.SOURCES_DIR}/<sha256>/{sources.RECORD_FILE}); a curator adds "
                "it first, or the document is cited only (source: null)"
            )
            found.append(refuse("grouping-source-unknown", path, why, document=did, source=sha))
            continue
        # R11, in depth: a source that reached the tree with neither licence nor permission is
        # read as a document cited only, so nothing of it is quoted.
        texts[did] = text.splitlines() if sources.holdable(record) else None
    for group in doc["groups"]:
        anchor = group["anchor"]
        if anchor is None or anchor["document"] not in texts:
            continue  # no anchor, an unlisted document or an unheld source: said above
        gid, did = str(group["id"]), str(anchor["document"])
        lines = texts[did]
        if lines is None:
            if any(k in anchor for k in ("label", "lines", "proof_lines")):
                why = (
                    f"group {gid} anchors by label or lines to document {did}, whose text is not "
                    "held; a document cited only is anchored by section and page"
                )
                found.append(
                    refuse("grouping-anchor-unresolved", path, why, group=gid, document=did)
                )
            if "quote" in anchor:
                why = (
                    f"group {gid} quotes document {did}, whose text may not be quoted: it is held "
                    "under no listed licence and no recorded permission (F35-R11)"
                )
                found.append(refuse("grouping-quote-forbidden", path, why, group=gid, document=did))
            continue
        found.extend(_held_anchor_problems(path, gid, did, anchor, lines))
    return found


def _held_anchor_problems(
    path: str, gid: str, did: str, anchor: dict[str, Any], lines: list[str]
) -> list[Diagnostic]:
    found: list[Diagnostic] = []
    whole = "\n".join(lines)
    region = whole
    if "label" in anchor:
        label = str(anchor["label"])
        if re.search(r"\\label\s*\{\s*" + re.escape(label) + r"\s*\}", whole) is None:
            why = f"group {gid}: the main file of document {did} has no \\label{{{label}}}"
            found.append(refuse("grouping-anchor-unresolved", path, why, group=gid, label=label))
    if "proof_lines" in anchor:
        first, last = anchor["proof_lines"]
        if not 1 <= first <= last <= len(lines):
            why = (
                f"group {gid}: proof lines {first}-{last} are not a range of the main file of "
                f"document {did}, which has {len(lines)} lines"
            )
            found.append(
                refuse("grouping-anchor-unresolved", path, why, group=gid, lines=[first, last])
            )
    if "lines" in anchor:
        first, last = anchor["lines"]
        if not 1 <= first <= last <= len(lines):
            why = (
                f"group {gid}: lines {first}-{last} are not a range of the main file of document "
                f"{did}, which has {len(lines)} lines"
            )
            found.append(
                refuse("grouping-anchor-unresolved", path, why, group=gid, lines=[first, last])
            )
            return found
        region = "\n".join(lines[first - 1 : last])
    if "quote" in anchor and _normalised(str(anchor["quote"])) not in _normalised(region):
        where = "at those lines" if "lines" in anchor else "in its main file"
        why = (
            f"group {gid}: the quoted phrase is not in document {did} {where} (compared with "
            "runs of white space read as one space)"
        )
        found.append(
            refuse("grouping-quote-unresolved", path, why, group=gid, quote=anchor["quote"])
        )
    return found


def _supersedes_of(path: Path) -> str | None:
    """What the grouping at ``path`` supersedes; ``None`` for one that names nothing or cannot
    be read (its own check refused it)."""
    try:
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError):
        return None
    named = doc.get("supersedes") if isinstance(doc, dict) else None
    return named if isinstance(named, str) else None


def _supersede_problems(
    path: str,
    doc: dict[str, Any],
    target_dir: Path,
    digest: str,
    present: Callable[[Path], bool] | None,
) -> list[Diagnostic]:
    named = doc["supersedes"]
    if named is None:
        return []
    siblings = [
        p for p in _files(target_dir) if p.stem != digest and (present is None or present(p))
    ]
    if named == digest or named not in {p.stem for p in siblings}:
        why = f"it supersedes {named[:12]}…, which is not a grouping on the record of this target"
        return [refuse("grouping-supersedes-unknown", path, why, supersedes=named)]
    rivals = sorted(p.stem for p in siblings if _supersedes_of(p) == named)
    if rivals:
        why = (
            f"it supersedes {named[:12]}…, which {rivals[0][:12]}… already supersedes; supersede "
            "that one, or file a grouping of its own (supersedes: null), since any number coexist"
        )
        return [refuse("grouping-superseded", path, why, supersedes=named, by=rivals)]
    return []


# --- signatures (R10) -----------------------------------------------------------------------------


@dataclass(frozen=True)
class Signature:
    grouping: str
    signer: str
    date: str
    path: Path
    doc: dict[str, Any]

    def as_dict(self) -> dict[str, Any]:
        return {"signer": self.signer, "date": self.date}


def signature_problems(
    path: str, doc: dict[str, Any], target_dir: Path, signer: Signer
) -> list[Diagnostic]:
    """Why a grouping signature is not valid, by name; empty when it is — the grouping is on
    the target, the sentence is the fixed one, the signature verifies under the record's own key
    and the file is named for the grouping it signs. Who signed is the caller's question."""
    found: list[Diagnostic] = []
    details = {"path": path, "signer": doc.get("signer")}
    grouping = str(doc.get("grouping"))
    if grouping not in grouping_hashes(target_dir):
        why = f"{path} signs grouping {grouping[:12]}…, which is not under {GROUPINGS_DIR}/"
        found.append(Diagnostic("grouping-absent", f"{why} of its target (F35-R10)", details))
    if doc.get("affirmation") != AFFIRMATION:
        why = f"{path}: the sentence is not the fixed one (F35-R10)"
        found.append(Diagnostic("affirmation-differs", why, details))
    if not signed.verifies(doc, signer):
        why = f"{path}: the signature does not verify under the record's key"
        found.append(Diagnostic("signature-invalid", why, details))
    m = _SIGNATURE_RE.match(PurePosixPath(path).name)
    if m is None or m.group("hash") != grouping:
        why = (
            f"{path}: a grouping signature is {GROUPINGS_DIR}/{SIGNED_DIR}/<hash>-<n>.yaml, "
            "named for the grouping it signs (F35-R10)"
        )
        found.append(Diagnostic("signature-name", why, details))
    return found


def load_signatures(target_dir: Path) -> list[Signature]:
    """Every grouping signature that validates, by file name; one that does not is logged and
    passed over (it counts for nothing)."""
    directory = signed_dir(target_dir)
    if not directory.is_dir():
        return []
    out: list[Signature] = []
    for path in sorted(p for p in directory.iterdir() if p.is_file()):
        try:
            doc = schemas.load_yaml(path, SIGNATURE_SCHEMA)
        except schemas.SchemaError as exc:
            log.warning("%s counts for nothing: %s", path, exc)
            continue
        out.append(Signature(str(doc["grouping"]), str(doc["signer"]), str(doc["date"]), path, doc))
    return out


def valid_signatures(target_dir: Path, signer: Signer) -> dict[str, list[Signature]]:
    """The signatures that count, by the grouping they sign. Who signed was checked at merge."""
    out: dict[str, list[Signature]] = {}
    for sig in load_signatures(target_dir):
        problems = signature_problems(str(sig.path), sig.doc, target_dir, signer)
        if problems:
            log.warning("%s counts for nothing: %s", sig.path, problems[0].message)
            continue
        out.setdefault(sig.grouping, []).append(sig)
    return out


def next_signature_path(target_dir: Path, grouping_hash: str) -> Path:
    directory = signed_dir(target_dir)
    taken = {
        int(m.group("n"))
        for p in (directory.iterdir() if directory.is_dir() else ())
        if (m := _SIGNATURE_RE.match(p.name)) is not None and m.group("hash") == grouping_hash
    }
    return directory / f"{grouping_hash}-{max(taken, default=0) + 1}.yaml"


def signature_document(
    *,
    target_id: str,
    grouping_hash: str,
    signer_login: str,
    date: str,
    via: str = signed.VIA_APPROVAL_KEY,
) -> dict[str, Any]:
    """The unsigned ``grouping-signature/v1`` record; ``signed.sign`` adds the key and the
    signature. The service signs one with the approval key for a signed-in login (D-3 v3.33)."""
    return {
        "schema": SIGNATURE_SCHEMA,
        "target": target_id,
        "grouping": grouping_hash,
        "affirmation": AFFIRMATION,
        "signer": signer_login,
        "date": date[:10],
        signed.VIA_FIELD: via,
    }


def sign(  # noqa: PLR0913 — one argument per fact the record carries
    target_dir: Path,
    grouping_hash: str,
    *,
    target_id: str,
    signer_login: str,
    date: str,
    key_path: Path,
    signer: Signer,
) -> Path:
    """Write one signature with the signer's own key (``via: ssh``), refusing by name with
    nothing written when the grouping is not on the target (C7)."""
    if grouping_hash not in grouping_hashes(target_dir):
        msg = f"no grouping {grouping_hash[:12]}… is on {target_dir.name}; nothing to sign"
        raise GroupingError(msg)
    doc = signature_document(
        target_id=target_id,
        grouping_hash=grouping_hash,
        signer_login=signer_login,
        date=date,
        via=signed.VIA_SSH,
    )
    doc = schemas.validate(signed.sign(doc, key_path, signer), SIGNATURE_SCHEMA)
    path = next_signature_path(target_dir, grouping_hash)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(doc, sort_keys=False, allow_unicode=True), encoding="utf-8")
    log.info("grouping: %s signed %s on %s", signer_login, grouping_hash[:12], target_dir.name)
    return path


# --- the product (R10) ----------------------------------------------------------------------------


@dataclass(frozen=True)
class Grouping:
    hash: str
    path: Path
    doc: dict[str, Any]


def load(target_dir: Path) -> list[Grouping]:
    """Every grouping on the target that validates and is named for its content, by file name.
    One that does not is logged and passed over: the gate refused it at merge, and one bad file
    never decides what the products say (2026-09-17)."""
    out: list[Grouping] = []
    for path in _files(target_dir):
        data = path.read_bytes()
        doc = parse(path.name, data, target_dir.name)
        if isinstance(doc, Diagnostic) or schemas.content_hash(data) != path.stem:
            why = doc.message if isinstance(doc, Diagnostic) else "not named for its content"
            log.warning("%s is not a grouping and is passed over: %s", path, why)
            continue
        out.append(Grouping(path.stem, path, doc))
    return out


def merge_order(graph_root: Path, target_id: str) -> dict[str, int]:
    """Each committed grouping's place in the order the history added them, oldest first.

    "Newest" is the order of merge, never the typed date: a record's date is whatever its author
    wrote (the rule of ``graph.stale_lifted``). One ``git log`` over the directory lists the
    commits that added a file, newest first. A file the history does not know (uncommitted, or a
    tree with no history, as a ``git archive`` copy is) has no place here, and ``product_doc``
    orders those after every committed one, by date and then hash."""
    rel = f"targets/{target_id}/{GROUPINGS_DIR}"
    proc = subprocess.run(
        [
            "git",
            "-C",
            str(graph_root),
            "log",
            "--topo-order",
            "--diff-filter=A",
            "--name-only",
            "--format=%x00",
            "--",
            rel,
        ],
        capture_output=True,
        text=True,
        check=False,
        env=config.child_environment(drop=config.GIT_REPO_VARIABLES),
    )
    if proc.returncode != 0:
        return {}
    commits = [
        sorted(PurePosixPath(line).stem for line in chunk.splitlines() if line.strip())
        for chunk in proc.stdout.split("\x00")
    ]
    order: dict[str, int] = {}
    for place, names in enumerate(reversed(commits)):  # oldest first; one commit, one place
        for name in names:
            if _HASH_RE.match(name):
                order.setdefault(name, place)
    return order


def _in_tree(graph_root: Path) -> bool:
    """Whether ``graph_root`` is itself the top of a git work tree — never a directory that
    merely sits inside some other repository, whose history says nothing of these files."""
    return (graph_root / ".git").exists()


def coverage(target_dir: Path, shown: Grouping) -> dict[str, Any] | None:
    """What the shown grouping leaves out of the target's imports: per import, the declarations
    in no group; and the groups the document states and the Lean does not prove. ``None`` for a
    target with no import (R10: published for an imported target)."""
    names = import_names(target_dir)
    if not names:
        return None
    resolver = _Resolver(target_dir)
    assigned: set[Atom] = set()
    for group in shown.doc["groups"]:
        for member in group["members"]:
            atoms = resolver.atoms(member)
            if not isinstance(atoms, str):
                assigned.update(atoms)
    imports: list[dict[str, Any]] = []
    for name in names:
        index = resolver.index(name)
        imports.append(
            {
                "import": name,
                "declarations": None if index is None else len(index.names),
                "unassigned": None
                if index is None
                else sorted(d for d in index.names if ("declaration", name, d) not in assigned),
            }
        )
    return {
        "grouping": shown.hash,
        "imports": imports,
        "not_formalized": [
            {"id": g["id"], "title": g["title"]}
            for g in shown.doc["groups"]
            if g["coverage"] == "none"
        ],
    }


def product_doc(
    graph_root: Path, target_id: str, rendered_from: str | None, *, signer: Signer
) -> dict[str, Any] | None:
    """``targets/<id>/groupings.json``, or ``None`` for a target with no grouping (so a target
    that has none gains no file).

    Every grouping in merge order with whether another supersedes it and its valid signatures;
    ``shown`` is the newest signed and unsuperseded one, else the newest unsuperseded; and the
    shown one's ``coverage``."""
    target_dir = graph_root / "targets" / target_id
    found = load(target_dir)
    if not found:
        return None
    placed = merge_order(graph_root, target_id) if _in_tree(graph_root) else {}
    last = max(placed.values(), default=-1) + 1  # after every committed one
    found.sort(key=lambda g: (placed.get(g.hash, last), str(g.doc["date"]), g.hash))
    superseded = {g.doc["supersedes"] for g in found if g.doc["supersedes"] is not None}
    sigs = valid_signatures(target_dir, signer)
    live = [g for g in found if g.hash not in superseded]
    candidates = [g for g in live if sigs.get(g.hash)] or live
    shown = candidates[-1] if candidates else None
    return {
        "schema": PRODUCT_SCHEMA,
        "target": target_id,
        "rendered_from": rendered_from,
        "shown": shown.hash if shown is not None else None,
        "groupings": [
            {
                "hash": g.hash,
                "path": g.path.relative_to(target_dir).as_posix(),
                "title": g.doc["title"],
                "author": g.doc["author"],
                "drafted_with": g.doc["drafted_with"],
                "date": g.doc["date"],
                "supersedes": g.doc["supersedes"],
                "superseded": g.hash in superseded,
                "signers": [s.as_dict() for s in sigs.get(g.hash, [])],
            }
            for g in found
        ],
        "coverage": coverage(target_dir, shown) if shown is not None else None,
    }


def product_files(
    graph_root: Path, target_id: str, rendered_from: str | None, *, signer: Signer
) -> dict[Path, bytes]:
    """The product as ``products.generate`` adds it: one validated file keyed by its path
    relative to the graph root, or nothing for a target with no grouping."""
    doc = product_doc(graph_root, target_id, rendered_from, signer=signer)
    if doc is None:
        return {}
    data = schemas.canonical_json(schemas.validate(doc, PRODUCT_SCHEMA))
    return {Path("targets") / target_id / PRODUCT_FILE: data}
