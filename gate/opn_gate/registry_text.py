"""What a registry's Lean file says of one statement, read as text (F12-T11; R11, R12).

The watcher compares an imported statement with the registry's file at its head. The file
moves far more often than the statement: a new attribute, a reference in a doc comment, a
theorem added beside it, a binder respelled. Counted by hand on 2026-12-28, 418 of 938 pinned
files had moved and 24 statements read differently for any reason but the answer being no. So
the comparison is of the statement and of what it names, not of the bytes.

Nothing here elaborates anything. Two texts that come out equal state the same thing, up to the
respellings named in ``tokens``; two that differ are a person's to read, and that is the side to
err on: a missed respelling costs a reader a minute, a missed correction costs the record.
Everything read is untrusted text and is only ever compared or quoted (F12 §7).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass

SAME = "same"
NEGATED = "negated"
CHANGED = "changed"
REMOVED = "removed"

_MODIFIERS = r"(?:(?:public|meta|private|protected|noncomputable|nonrec|partial|scoped|local)\s+)*"
_THEOREM = r"(?:theorem|lemma)"
_DEFINITION = r"(?:def|abbrev|structure|class|inductive|instance|opaque|axiom|irreducible_def)"
_CONTEXT = (
    r"(?:variable|universe|open|local\s+notation|notation|macro|syntax|infixl?|infixr|prefix)"
)
#: Where one command ends and the next begins: a line that opens with a command's own word.
_COMMAND_RE = re.compile(
    rf"(?m)^(?=(?:{_MODIFIERS})(?:{_THEOREM}|{_DEFINITION}|{_CONTEXT}|namespace|end|section|"
    r"import|module|set_option|example|attribute|deriving|alias|export)\b|#|@\[)"
)
_NAMED_RE = re.compile(
    rf"^{_MODIFIERS}(?P<kind>{_THEOREM}|{_DEFINITION})\s+(?:\(priority[^)]*\)\s*)?"
    r"(?P<name>[^\s:({\[⦃]+)"
)
_SCOPE_RE = re.compile(rf"^{_MODIFIERS}(?P<word>namespace|section|end)\b[ \t]*(?P<name>[^\s]*)")
_CONTEXT_RE = re.compile(rf"^{_MODIFIERS}(?:variable|universe|local\s+notation|notation)\b")
_TOKEN_RE = re.compile(r"[\w.'!?₀-₉⁻⁰-⁹«»]+|\S")
_SORRY_RE = re.compile(r":=\s*(?:by\s+)?sorry\s*$")
_PROOF_RE = re.compile(r":=\s*by\b")
_ANSWER_RE = re.compile(r"answer\(\s*(?P<value>\w+)\s*\)\s*↔")
_CATEGORY_RE = re.compile(r"\bcategory\s+(?P<category>[a-z]+(?:\s+[a-z]+)*)")
_FORMAL_PROOF_RE = re.compile(r'formal_proof\s+using\s+\w+\s+at\s+"(?P<url>https://[^"\s]+)"')
_BINDER_RE = re.compile(r"(?P<quantifier>[∀∃])ᵉ\s*(?=\()")


@dataclass(frozen=True)
class Declaration:
    """One named command of a file, comments and attributes aside. ``name`` carries the
    namespaces it stands in: one registry file states a theorem for zeta and again, under the same
    short name, for a character."""

    name: str
    theorem: bool
    text: str  # from its keyword to the next command, attributes removed
    attributes: str = ""
    doc: str = ""

    @property
    def category(self) -> str | None:
        """The registry's own word for the statement: ``research open``, ``research solved``."""
        m = _CATEGORY_RE.search(self.attributes)
        return " ".join(m.group("category").split()) if m else None

    @property
    def solved(self) -> bool:
        return (self.category or "").endswith(" solved")

    @property
    def formal_proofs(self) -> tuple[str, ...]:
        return tuple(m.group("url") for m in _FORMAL_PROOF_RE.finditer(self.attributes))


@dataclass(frozen=True)
class Module:
    declarations: Mapping[str, Declaration]
    context: tuple[str, ...]  # variable, universe and notation lines: what a statement leans on


def _without_comments(text: str) -> str:
    """The text with its comments gone and its strings kept: an attribute's link is a string,
    which ``layout.strip_comments`` blanks."""
    out: list[str] = []
    i, depth = 0, 0
    while i < len(text):
        pair = text[i : i + 2]
        if pair == "/-":
            depth, i = depth + 1, i + 2
        elif depth and pair == "-/":
            depth, i = depth - 1, i + 2
        elif depth:
            out.append("\n" if text[i] == "\n" else "")
            i += 1
        elif pair == "--":
            end = text.find("\n", i)
            i = len(text) if end < 0 else end
        elif text[i] == '"':
            end = text.find('"', i + 1)
            end = len(text) if end < 0 else end + 1
            out.append(text[i:end])
            i = end
        else:
            out.append(text[i])
            i += 1
    return "".join(out)


def _attribute_end(text: str, start: int) -> int:
    """The index past the ``]`` that closes the ``@[`` at ``start``; strings hold no brackets."""
    depth, i = 0, start + 1
    while i < len(text):
        c = text[i]
        if c == '"':
            close = text.find('"', i + 1)
            i = len(text) if close < 0 else close
        elif c == "[":
            depth += 1
        elif c == "]":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return len(text)


def _docs(text: str) -> dict[str, list[str]]:
    """The doc comments of the declarations of each written name, in the file's order."""
    found: dict[str, list[str]] = {}
    for m in re.finditer(r"/--", text):
        close = text.find("-/", m.end())
        if close < 0:
            break
        rest = _without_comments(text[close + 2 : close + 4000]).lstrip()
        while rest.startswith("@["):
            rest = rest[_attribute_end(rest, 0) :].lstrip()
        named = _NAMED_RE.match(rest)
        if named:
            found.setdefault(named.group("name"), []).append(
                " ".join(text[m.end() : close].split())
            )
    return found


def read(raw: bytes) -> Module:
    """The file's named declarations and the lines a statement is read under."""
    text = raw.decode("utf-8", errors="replace")
    docs = _docs(text)
    body = _without_comments(text)
    declarations: dict[str, Declaration] = {}
    context: list[str] = []
    scopes: list[str] = []  # the open namespaces; a section stands as ""
    attributes = ""
    for piece in _COMMAND_RE.split(body):
        rest = piece.strip()
        while rest.startswith("@["):
            end = _attribute_end(rest, 0)
            attributes, rest = attributes + rest[:end], rest[end:].strip()
        if not rest:
            continue
        named = _NAMED_RE.match(rest)
        scope = _SCOPE_RE.match(rest)
        if scope:
            if scope.group("word") == "end":
                del scopes[-1:]
            else:
                scopes.append(scope.group("name") if scope.group("word") == "namespace" else "")
        elif named:
            written = named.group("name")
            name = ".".join([*filter(None, scopes), written])
            doc = docs.get(written) or [""]
            declarations[name] = Declaration(
                name,
                named.group("kind") in ("theorem", "lemma"),
                rest,
                attributes,
                doc.pop(0) if len(doc) > 1 else doc[0],
            )
        elif _CONTEXT_RE.match(rest):
            context.append(" ".join(rest.split()))
        attributes = ""
    return Module(declarations, tuple(context))


# --- comparing ------------------------------------------------------------------------------------


def _close(text: str, start: int) -> int:
    """The index of the bracket that closes the one at ``start``, or ``-1``."""
    depth = 0
    for i in range(start, len(text)):
        if text[i] in "([{":
            depth += 1
        elif text[i] in ")]}":
            depth -= 1
            if depth == 0:
                return i
    return -1


def _plain_binders(text: str) -> str:
    """``∀ᵉ (a ∈ A) (b > 0), P`` as ``∀ a ∈ A, ∀ b > 0, P``: Mathlib's extended binder is the
    nested one by definition, and the registry respelled every one it had in 2026-12."""
    while (m := _BINDER_RE.search(text)) is not None:
        binders: list[str] = []
        at = m.end()
        while at < len(text) and text[at] == "(":
            end = _close(text, at)
            if end < 0:
                return text
            binders.append(text[at + 1 : end].strip())
            at = end + 1
            while at < len(text) and text[at].isspace():
                at += 1
        quantifier = m.group("quantifier")
        spelled = ", ".join(f"{quantifier} {b}" for b in binders)
        text = text[: m.start()] + spelled + text[at:]
    return text


def claim(declaration: Declaration) -> str:
    """What a theorem states, from after its name: its binders and its type, proof aside."""
    text = _SORRY_RE.sub("", declaration.text)
    if text == declaration.text and declaration.theorem:
        proof = _PROOF_RE.search(text)
        text = text[: proof.start()] if proof else text
    named = _NAMED_RE.match(text)
    return text[named.end() :] if named else text


def _split_binders(text: str) -> tuple[list[str], str]:
    """A signature's bracketed binders and what follows its colon."""
    binders: list[str] = []
    at = 0
    while at < len(text):
        c = text[at]
        if c.isspace():
            at += 1
        elif c in "([{":
            end = _close(text, at)
            if end < 0:
                break
            binders.append(text[at : end + 1])
            at = end + 1
        else:
            break
    rest = text[at:].lstrip()
    return binders, rest[1:].strip() if rest.startswith(":") else text


def tokens(text: str) -> tuple[str, ...]:
    """The text's words, with layout and the respellings that change nothing taken out: modifiers,
    ``answer(sorry) ↔``, extended binders, and the comma that may end a binder list."""
    text = _ANSWER_RE.sub(lambda m: "¬" if m.group("value") == "False" else "", text)
    return tuple(_TOKEN_RE.findall(_plain_binders(text)))


def _bare(words: tuple[str, ...]) -> tuple[str, ...]:
    """The words without grouping brackets, so ``¬ (P)`` and ``¬ P`` compare equal. Used only to
    tell a negation of a statement from some other edit, never to call two statements the same."""
    return tuple(w for w in words if w not in "()")


def negates(old: Declaration, new: Declaration) -> bool:
    """Whether ``new`` states the negation of ``old``: ``¬`` before the same claim. A claim whose
    binders stood before its colon is moved behind it to be negated, ``(n : Nat) (hn : 0 < n) : P``
    becoming ``¬ ∀ n : Nat, 0 < n → P``, so only the conclusion is compared there."""
    was, now = tokens(claim(old)), tokens(claim(new))
    old_binders, old_type = _split_binders(claim(old))
    new_binders, new_type = _split_binders(claim(new))
    old_words, new_words = tokens(old_type), tokens(new_type)
    if was == now or not new_words or new_words[0] != "¬" or old_words[:1] == ("¬",):
        return False
    if old_binders == new_binders:
        return _bare(old_words) == _bare(new_words[1:])
    tail = _bare(old_words)
    return bool(tail) and _bare(new_words)[-len(tail) :] == tail


def _reached(module: Module, start: Declaration) -> dict[str, tuple[str, ...]]:
    """The file's own definitions the statement names, and the ones those name, by short name:
    a definition moved between namespaces of one file is still the same words."""
    short: dict[str, Declaration] = {}
    for declaration in module.declarations.values():
        if not declaration.theorem:
            short.setdefault(declaration.name.rsplit(".", 1)[-1], declaration)
    found: dict[str, tuple[str, ...]] = {}
    queue = [tokens(claim(start))]
    while queue:
        for word in queue.pop():
            name = word.rsplit(".", 1)[-1]
            if name in short and name not in found:
                found[name] = tokens(re.sub(rf"^{_MODIFIERS}", "", short[name].text))
                queue.append(found[name])
    return found


def _stating(module: Module, words: tuple[str, ...]) -> list[Declaration]:
    return [d for d in module.declarations.values() if d.theorem and tokens(claim(d)) == words]


def locate(module: Module, statement: bytes) -> Declaration | None:
    """The declaration in the registry's file that a root's ``Statement.lean`` was taken from: the
    theorem that states the same thing, or failing that the only one its name can come from."""
    ours = [d for d in read(statement).declarations.values() if d.theorem]
    if not ours:
        return None
    root = ours[-1]
    name = root.name.removeprefix("Opn.")
    same = _stating(module, tokens(claim(root)))
    if same:
        return next((d for d in same if d.name.endswith(name)), same[0])
    named = [
        d
        for d in module.declarations.values()
        if d.theorem and (d.name.endswith(f".{name}") or d.name.replace(".", "_").endswith(name))
    ]
    return named[0] if len(named) == 1 else None


def find(pinned: Declaration, head: Module) -> Declaration | None:
    """The same declaration in the registry's file at its head: by name, or, where it was
    renamed, the theorem that states the same thing."""
    now = head.declarations.get(pinned.name)
    if now is not None and now.theorem:
        return now
    same = _stating(head, tokens(claim(pinned)))
    return same[0] if same else None


def compare(pinned: Module, head: Module, declaration: Declaration) -> str:
    """Whether the registry still states ``declaration`` as it did at the pin: ``SAME``,
    ``NEGATED`` (the same claim, now denied), ``CHANGED``, or ``REMOVED``. A definition the
    statement reaches, or a ``variable`` or notation line of the file, counts as the statement."""
    now = find(declaration, head)
    if now is None:
        return REMOVED
    if negates(declaration, now):
        return NEGATED
    same = (
        tokens(claim(declaration)) == tokens(claim(now))
        and _reached(pinned, declaration) == _reached(head, now)
        and set(pinned.context) == set(head.context)
    )
    return SAME if same else CHANGED
