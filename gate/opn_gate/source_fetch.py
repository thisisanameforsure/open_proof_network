"""``opn-gate source fetch-arxiv <id>v<n>`` (F35-R14; D-37 v3.53).

Downloads one named version's e-print source from arXiv and stages the directory and record of
R11 (``opn_gate.sources``) for a curator's pull request. The archive's hash, as downloaded, is
the directory's name: running the command again at the same version is how anyone reproduces it.

An archive is untrusted data. It is read member by member in memory and never extracted: no
member path outside the directory, no links, devices or pipes, a size limit before and after
decompression, and only text kinds kept. The network never runs TeX. One function touches the
network (``http_get``), with a generic client name and nothing else; tests replace it.
"""

from __future__ import annotations

import io
import logging
import re
import tarfile
import urllib.request
import zlib
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

import yaml

from opn_gate import paths, schemas
from opn_gate.diagnostic import Diagnostic
from opn_gate.sources import (
    ARXIV_HOST,
    LICENCE_ALLOWLIST,
    MAIN_SUFFIX,
    MAX_BYTES,
    MAX_FILES,
    ORIGIN_ARXIV,
    RECORD_FILE,
    SCHEMA,
    TEXT_SUFFIXES,
    source_dir,
)

log = logging.getLogger(__name__)

#: An e-print as downloaded and as decompressed: figures ride in it and are dropped, so the
#: archive may be larger than what is kept.
MAX_ARCHIVE_BYTES = 16 * 1024 * 1024
USER_AGENT = "opn-gate"  # a generic client name: no person, project or address
#: ``<id>v<n>``: the new scheme (2505.00727v2) or the old (math/0309136v3, math.AG/0309136v3).
_ARXIV_RE = re.compile(
    r"^(?P<id>[0-9]{4}\.[0-9]{4,5}|[a-z][a-z-]*(?:\.[A-Z]{2})?/[0-9]{7})(?P<version>v[1-9][0-9]*)$"
)
_TEX_MARKERS: tuple[bytes, ...] = (b"\\documentclass", b"\\documentstyle", b"\\begin{document}")
_MAIN_MARKERS: tuple[bytes, ...] = (b"\\documentclass", b"\\documentstyle")


class SourceError(ValueError):
    """The source cannot be staged as asked; nothing was written. Carries the refusal's code."""

    def __init__(self, diagnostic: Diagnostic) -> None:
        super().__init__(diagnostic.message)
        self.diagnostic = diagnostic

    @property
    def code(self) -> str:
        return self.diagnostic.code


@dataclass(frozen=True)
class Listing:
    """What an arXiv listing page says of a paper; each field ``None`` or empty when unread."""

    title: str | None = None
    authors: list[str] = field(default_factory=list)
    licence: str | None = None


@dataclass(frozen=True)
class Fetched:
    directory: Path
    record: dict[str, Any]
    skipped: list[str]  # archive members left out: not a text kind


#: The licence links a listing may carry, to the allowlist's names. arXiv's own non-exclusive
#: licence, CC BY-SA, CC BY-NC and CC0 are not on the allowlist (F11-Q24), so they read as none.
_LICENCE_LINKS: dict[str, str] = {"creativecommons.org/licenses/by/4.0": "CC-BY-4.0"}
_META_RE = re.compile(r'<meta\s+name="citation_(title|author)"\s+content="([^"]*)"', re.I)
_LICENCE_RE = re.compile(r'<a\s[^>]*href="https?://([^"]+?)/?"[^>]*class="[^"]*has_license', re.I)


def read_listing(html: bytes) -> Listing:
    """The title, authors and licence of an arXiv ``/abs/`` page, from its ``citation_*`` meta
    tags and its "Rights to this article" link (shape read from the live page, 2026-11-29).
    Anything not found is left unset: the command then asks the curator for it by flag."""
    import html as htmllib  # noqa: PLC0415 — shadowed by the parameter's natural name

    text = html.decode("utf-8", errors="replace")
    title: str | None = None
    authors: list[str] = []
    for name, content in _META_RE.findall(text):
        value = " ".join(htmllib.unescape(content).split())
        if not value:
            continue
        if name.lower() == "title":
            title = title or value
        else:
            last, _, first = value.partition(",")
            authors.append(f"{first.strip()} {last.strip()}".strip() if first.strip() else value)
    link = _LICENCE_RE.search(text)
    licence = _LICENCE_LINKS.get(link.group(1).lower()) if link else None
    return Listing(title, authors, licence)


def http_get(url: str) -> bytes:
    """The one function that touches the network (tests replace it): an HTTPS GET with a
    generic client name and nothing else, read up to the archive limit."""
    if not url.startswith("https://"):
        raise SourceError(Diagnostic("source-fetch-failed", f"{url} is not an https URL"))
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})  # noqa: S310
    with urllib.request.urlopen(request, timeout=60) as reply:  # noqa: S310 — https, checked
        return bytes(reply.read(MAX_ARCHIVE_BYTES + 1))


def refuse(code: str, message: str, **details: Any) -> SourceError:
    """A refusal by its code, as an error to raise; nothing has been written."""
    return SourceError(Diagnostic(code, message, details))


def _unsafe(why: str) -> SourceError:
    return SourceError(
        Diagnostic(
            "source-archive-unsafe",
            f"the e-print is not an archive this command will unpack: {why} (F35-R14)",
        )
    )


def _too_large(why: str) -> SourceError:
    return SourceError(Diagnostic("source-too-large", f"the e-print is too large: {why}"))


def _no_latex(why: str) -> SourceError:
    return SourceError(
        Diagnostic(
            "source-no-latex",
            f"the e-print carries no LaTeX source: {why}. Cite the document by URL in the "
            "grouping (source: null) and anchor by section and page (F35-R11, R14)",
        )
    )


def _gunzip(data: bytes) -> bytes:
    """``data`` decompressed, refusing more than ``MAX_ARCHIVE_BYTES`` before producing it."""
    if len(data) > MAX_ARCHIVE_BYTES:
        raise _too_large(f"more than {MAX_ARCHIVE_BYTES} bytes as downloaded")
    if data.startswith(b"%PDF"):
        raise _no_latex("it is a PDF")
    if not data.startswith(b"\x1f\x8b"):
        raise _unsafe("it is neither gzip data nor a PDF")
    unzip = zlib.decompressobj(wbits=31)
    try:
        out = unzip.decompress(data, MAX_ARCHIVE_BYTES + 1)
    except zlib.error as exc:
        raise _unsafe(f"its gzip stream is damaged ({exc})") from exc
    if len(out) > MAX_ARCHIVE_BYTES:
        raise _too_large(f"more than {MAX_ARCHIVE_BYTES} bytes decompressed")
    if not unzip.eof:
        raise _unsafe("its gzip stream is cut short")
    return out


def unpack(archive: bytes) -> tuple[dict[str, bytes], list[str]]:
    """The text files of an e-print by their path in it, and the members left out.

    An e-print is a gzip'd tar, or one gzip'd TeX file. Read in memory and never extracted: a
    member whose path is absolute or climbs, a link of either kind, a device or a pipe refuses
    the whole archive; a regular file that is not a text kind (a figure, arXiv's own
    ``00README.json``) or whose name is not a plain path is left out and reported."""
    plain = _gunzip(archive)
    if plain.startswith(b"%PDF"):
        raise _no_latex("it is a PDF")
    try:
        tar = tarfile.open(fileobj=io.BytesIO(plain), mode="r:")  # noqa: SIM115 — closed below
    except tarfile.TarError:
        if not any(marker in plain for marker in _TEX_MARKERS):
            raise _no_latex("its one file is not TeX") from None
        if len(plain) > MAX_BYTES:
            raise _too_large(f"its one file is over {MAX_BYTES} bytes") from None
        return {"main.tex": plain}, []
    with tar:
        kept, skipped = _members(tar)
    if not any(PurePosixPath(n).suffix == MAIN_SUFFIX for n in kept):
        held = f" ({', '.join(skipped[:5])})" if skipped else ""
        raise _no_latex(f"it holds no .tex file{held}")
    return kept, sorted(skipped)


def _members(tar: tarfile.TarFile) -> tuple[dict[str, bytes], list[str]]:
    """The regular text files of an open tar, read and never extracted, and the names left out."""
    kept: dict[str, bytes] = {}
    skipped: list[str] = []
    total = 0
    try:
        members = tar.getmembers()
    except tarfile.TarError as exc:
        raise _unsafe(f"its tar stream is damaged ({exc})") from exc
    for member in members:
        name = member.name
        if name.startswith("/") or ".." in PurePosixPath(name).parts:
            raise _unsafe(f"member {name!r} names a path outside the directory")
        if member.isdir():
            continue
        if not member.isfile():
            raise _unsafe(f"member {name!r} is a link, a device or a pipe")
        clean = PurePosixPath(name).as_posix()
        if PurePosixPath(clean).suffix not in TEXT_SUFFIXES or not paths.is_source_path(clean):
            skipped.append(clean)
            continue
        total += member.size
        if total > MAX_BYTES or len(kept) >= MAX_FILES:
            raise _too_large(
                f"its text files pass {MAX_BYTES} bytes or {MAX_FILES} files (at {clean})"
            )
        handle = tar.extractfile(member)
        if handle is None:
            raise _unsafe(f"member {name!r} cannot be read")
        kept[clean] = handle.read(member.size)
    return kept, skipped


def pick_main(files: dict[str, bytes], named: str | None) -> str:
    """The top-level TeX file: the one ``.tex`` carrying a ``\\documentclass``, or the one the
    curator named. Refused when the choice is not forced."""
    tex = sorted(n for n in files if PurePosixPath(n).suffix == MAIN_SUFFIX)
    if named is not None:
        if named in tex:
            return named
        raise refuse(
            "source-main-ambiguous",
            f"--main {named} is not a .tex file of the e-print; its .tex files are: "
            + ", ".join(tex),
            candidates=tex,
        )
    candidates = [n for n in tex if any(marker in files[n] for marker in _MAIN_MARKERS)]
    if len(candidates) == 1:
        return candidates[0]
    raise refuse(
        "source-main-ambiguous",
        f"{len(candidates)} .tex files carry a \\documentclass ({', '.join(candidates) or 'none'});"
        f" name the top-level file with --main (one of: {', '.join(tex)})",
        candidates=candidates or tex,
    )


def fetch_arxiv(  # noqa: PLR0913 — one argument per fact the record carries
    target_dir: Path,
    identifier: str,
    *,
    target_id: str,
    curator: str,
    date: str,
    licence: str | None = None,
    permission: dict[str, Any] | None = None,
    main: str | None = None,
    title: str | None = None,
    authors: list[str] | None = None,
    get: Callable[[str], bytes] | None = None,
) -> Fetched:
    """R14: download one version's e-print source and stage ``sources/<sha256>/`` with its
    record. Every refusal is a ``SourceError`` naming its code, with nothing written.

    ``licence`` is the curator's statement and wins; without it the listing's licence link is
    read, and a licence off the allowlist needs ``permission`` (R11). ``title`` and ``authors``
    are read from the listing unless given."""
    m = _ARXIV_RE.match(identifier)
    if m is None:
        raise refuse(
            "source-version-missing",
            f"{identifier!r} is not an arXiv identifier with its version (2505.00727v2): a "
            "source is the text of one named version, never whatever is latest (F35-R14)",
        )
    fetch = get if get is not None else http_get
    name, version = f"{m.group('id')}{m.group('version')}", m.group("version")
    listing_url = f"{ARXIV_HOST}/abs/{name}"
    try:
        archive = fetch(f"{ARXIV_HOST}/e-print/{name}")
        files, skipped = unpack(archive)
        chosen = pick_main(files, main)
        listing = read_listing(fetch(listing_url))
    except OSError as exc:
        raise refuse("source-fetch-failed", f"could not download {name}: {exc}") from exc
    stated = licence if licence is not None else listing.licence
    if (stated is not None and stated not in LICENCE_ALLOWLIST) or (
        stated is None and permission is None
    ):
        raise refuse(
            "source-unlicensed",
            f"{name} states "
            + (f"licence {stated!r}" if stated else "no licence on the allowlist")
            + f" ({', '.join(sorted(LICENCE_ALLOWLIST))}); its text is held only under one of "
            "those or with the rights holder's recorded permission (--permission). Otherwise "
            "cite it by URL in the grouping and anchor by section and page (F35-R11)",
            licence=stated,
        )
    title = title or listing.title
    authors = authors or listing.authors
    if not title or not authors:
        raise refuse(
            "source-listing-unread",
            f"the listing at {listing_url} gave no "
            + " or ".join(w for w, v in (("title", title), ("authors", authors)) if not v)
            + "; state them with --title and --author",
        )
    digest = schemas.content_hash(archive)
    record: dict[str, Any] = {
        "schema": SCHEMA,
        "target": target_id,
        "title": title,
        "authors": list(authors),
        "origin": ORIGIN_ARXIV,
        "url": listing_url,
        "version": version,
        "sha256": digest,
        "licence": stated,
        "permission": permission,
        "main": chosen,
        "curator": curator,
        "date": date[:10],
    }
    violations = schemas.violations(record, SCHEMA)
    if violations:
        v = violations[0]
        raise refuse("source-invalid", f"the record would not validate: {v.path}: {v.message}")
    directory = source_dir(target_dir, digest)
    if directory.exists():
        raise refuse(
            "source-exists",
            f"{directory} already holds this e-print; a source is immutable (F35-R11)",
        )
    for rel, data in files.items():
        path = directory / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    (directory / RECORD_FILE).write_text(
        yaml.safe_dump(record, sort_keys=False, allow_unicode=True), encoding="utf-8"
    )
    log.info("source: %s staged at %s (%d files)", name, directory, len(files))
    return Fetched(directory, record, skipped)
