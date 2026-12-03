"""F35-T7: ``opn-gate source fetch-arxiv <id>v<n>`` (R14; D-37 v3.53).

The command downloads one version's e-print source, reads the archive as untrusted data, and
stages the directory and record of R11. Nothing here touches the network: the one function that
does (``source_fetch.http_get``) is replaced, and one test holds what it sends to a generic client
name and nothing else.
"""

from __future__ import annotations

import gzip
import io
import json
import tarfile
import urllib.request
from pathlib import Path
from typing import Any

import pytest
from grouping_support import GRANT, PAPER, target_dir
from harness import TARGET, copy_graph
from test_modes import CURATOR, write_curators

from opn_gate import cli, modes, schemas, source_fetch, sources
from opn_gate.paths import Change

ARXIV = "2505.00727v2"
ABS = (
    "<html><head>"
    '<meta name="citation_title" content="Ratios of consecutive values of the divisor function" />'
    '<meta name="citation_author" content="Eberhard, Sean" />'
    '<meta name="citation_author" content="Second, A. N." />'
    "</head><body>"
    '<a href="http://creativecommons.org/licenses/by/4.0/" title="Rights to this article" '
    'class="has_license">license</a>'
    "</body></html>"
)
ABS_NONEXCLUSIVE = ABS.replace(
    "http://creativecommons.org/licenses/by/4.0/",
    "http://arxiv.org/licenses/nonexclusive-distrib/1.0/",
)
BBL = b"\\begin{thebibliography}{9}\\end{thebibliography}\n"


def tar_gz(members: dict[str, bytes], *, extra: list[tarfile.TarInfo] | None = None) -> bytes:
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w") as tar:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
        for info in extra or []:
            tar.addfile(info)
    return gzip.compress(raw.getvalue())


def link(name: str, to: str, kind: bytes = tarfile.SYMTYPE) -> tarfile.TarInfo:
    info = tarfile.TarInfo(name)
    info.type = kind
    info.linkname = to
    return info


EPRINT = tar_gz(
    {"00README.json": b"{}", "main.tex": PAPER.encode("utf-8"), "main.bbl": BBL},
)


class Web:
    """The one seam, replaced: every URL asked for, and what each answers."""

    def __init__(self, eprint: bytes = EPRINT, listing: str = ABS) -> None:
        self.eprint, self.listing = eprint, listing
        self.asked: list[str] = []

    def __call__(self, url: str) -> bytes:
        self.asked.append(url)
        if "/e-print/" in url:
            return self.eprint
        if "/abs/" in url:
            return self.listing.encode("utf-8")
        raise AssertionError(url)


@pytest.fixture
def root(tmp_path: Path) -> Path:
    graph = copy_graph(tmp_path)
    write_curators(graph, CURATOR)
    return graph


def fetch(root: Path, web: Web, identifier: str = ARXIV, **kwargs: Any) -> source_fetch.Fetched:
    return source_fetch.fetch_arxiv(
        target_dir(root),
        identifier,
        target_id=TARGET,
        curator=CURATOR,
        date="2026-11-29",
        get=web,
        **kwargs,
    )


def refusal(root: Path, web: Web, identifier: str = ARXIV, **kwargs: Any) -> str:
    with pytest.raises(source_fetch.SourceError) as caught:
        fetch(root, web, identifier, **kwargs)
    assert not (target_dir(root) / "sources").exists(), "a refusal writes nothing"
    return caught.value.code


def test_an_eprint_is_staged_as_the_directory_and_record_of_r11(root: Path) -> None:
    web = Web()
    got = fetch(root, web)
    digest = schemas.content_hash(EPRINT)
    assert web.asked == [
        "https://arxiv.org/e-print/2505.00727v2",
        "https://arxiv.org/abs/2505.00727v2",
    ]
    where = target_dir(root) / "sources" / digest
    assert got.directory == where
    assert sorted(p.name for p in where.iterdir()) == ["main.bbl", "main.tex", "source.yaml"]
    assert (where / "main.tex").read_text(encoding="utf-8") == PAPER
    assert got.skipped == ["00README.json"]  # not a text kind: left out, and said
    record = schemas.load_yaml(where / "source.yaml", "source/v1")
    assert record == {
        "schema": "source/v1",
        "target": TARGET,
        "title": "Ratios of consecutive values of the divisor function",
        "authors": ["Sean Eberhard", "A. N. Second"],
        "origin": "arxiv",
        "url": "https://arxiv.org/abs/2505.00727v2",
        "version": "v2",
        "sha256": digest,
        "licence": "CC-BY-4.0",
        "permission": None,
        "main": "main.tex",
        "curator": CURATOR,
        "date": "2026-11-29",
    }
    # and what it staged is what the gate's source mode accepts
    changes = [
        Change("A", p.relative_to(root).as_posix()) for p in sorted(where.iterdir()) if p.is_file()
    ]
    classification = modes.classify(
        changes, author=CURATOR, curators=modes.load_curators(root), graph_root=root
    )
    assert classification.mode == "source"
    assert modes.check(root, classification) == []


@pytest.mark.parametrize("identifier", ["2505.00727", "math/0309136", "2505.00727v0", "nonsense"])
def test_an_identifier_without_a_version_is_refused_before_any_request(
    root: Path, identifier: str
) -> None:
    web = Web()
    assert refusal(root, web, identifier) == "source-version-missing"
    assert web.asked == []


def test_an_old_style_identifier_with_a_version_is_fetched(root: Path) -> None:
    web = Web()
    got = fetch(root, web, "math/0309136v3")
    assert web.asked[0] == "https://arxiv.org/e-print/math/0309136v3"
    assert got.record["version"] == "v3"
    assert got.record["url"] == "https://arxiv.org/abs/math/0309136v3"


def test_a_single_gzipped_tex_file_is_a_source(root: Path) -> None:
    got = fetch(root, Web(gzip.compress(PAPER.encode("utf-8"))))
    assert got.record["main"] == "main.tex"
    assert (got.directory / "main.tex").read_text(encoding="utf-8") == PAPER


@pytest.mark.parametrize(
    "eprint",
    [
        b"%PDF-1.5\n%stream",
        gzip.compress(b"%PDF-1.5\n%stream"),
        tar_gz({"paper.pdf": b"%PDF-1.5", "00README.json": b"{}"}),
        gzip.compress(b"plain words, no TeX at all\n"),
    ],
)
def test_a_pdf_only_eprint_is_refused(root: Path, eprint: bytes) -> None:
    assert refusal(root, Web(eprint)) == "source-no-latex"


@pytest.mark.parametrize(
    "eprint",
    [
        tar_gz({"../outside.tex": PAPER.encode()}),
        tar_gz({"/etc/passwd.tex": PAPER.encode()}),
        tar_gz({"a/../../outside.tex": PAPER.encode()}),
        tar_gz({"main.tex": PAPER.encode()}, extra=[link("refs.bib", "/etc/passwd")]),
        tar_gz({"main.tex": PAPER.encode()}, extra=[link("refs.bib", "main.tex", tarfile.LNKTYPE)]),
        tar_gz({"main.tex": PAPER.encode()}, extra=[link("null.tex", "", tarfile.CHRTYPE)]),
        tar_gz({"main.tex": PAPER.encode()}, extra=[link("pipe.tex", "", tarfile.FIFOTYPE)]),
        b"neither gzip nor a PDF",
        gzip.compress(b"x")[:-4],
    ],
)
def test_an_archive_is_read_as_untrusted_data(root: Path, eprint: bytes) -> None:
    """No member path outside the directory, no links, no devices, and nothing half-read."""
    assert refusal(root, Web(eprint)) == "source-archive-unsafe"
    assert not (root.parent / "outside.tex").exists()


def test_an_archive_over_the_size_limit_is_refused(root: Path) -> None:
    big = tar_gz({"main.tex": PAPER.encode(), "appendix.tex": b"x" * (sources.MAX_BYTES + 1)})
    assert refusal(root, Web(big)) == "source-too-large"
    bomb = gzip.compress(b"\0" * (source_fetch.MAX_ARCHIVE_BYTES + 1))
    assert refusal(root, Web(bomb)) == "source-too-large"


def test_the_main_file_is_the_one_with_a_documentclass(root: Path) -> None:
    section = b"\\section{Intro}\nwords\n"
    nested = tar_gz({"paper/main.tex": PAPER.encode(), "paper/sections/intro.tex": section})
    got = fetch(root, Web(nested))
    assert got.record["main"] == "paper/main.tex"
    assert (got.directory / "paper" / "sections" / "intro.tex").read_bytes() == section


def test_an_ambiguous_main_file_is_refused_unless_named(root: Path) -> None:
    two = tar_gz({"a.tex": PAPER.encode(), "b.tex": PAPER.encode()})
    assert refusal(root, Web(two)) == "source-main-ambiguous"
    none = tar_gz({"a.tex": b"\\section{x}\n", "b.tex": b"\\section{y}\n"})
    assert refusal(root, Web(none)) == "source-main-ambiguous"
    assert refusal(root, Web(two), main="c.tex") == "source-main-ambiguous"
    assert fetch(root, Web(two), main="b.tex").record["main"] == "b.tex"


def test_the_licence_is_the_listings_unless_the_curator_states_one(root: Path) -> None:
    """R14 reads the licence from the listing; a listing under arXiv's own non-exclusive licence
    is not on the allowlist, so the source is held only with a recorded permission (R11)."""
    assert refusal(root, Web(listing=ABS_NONEXCLUSIVE)) == "source-unlicensed"
    with_grant = fetch(root, Web(listing=ABS_NONEXCLUSIVE), permission=dict(GRANT))
    assert with_grant.record["licence"] is None
    assert with_grant.record["permission"] == GRANT


def test_a_stated_licence_and_title_win_over_the_listing(root: Path) -> None:
    got = fetch(
        root,
        Web(listing="<html>the listing could not be read</html>"),
        licence="MIT",
        title="A title the curator typed",
        authors=["Sean Eberhard"],
    )
    assert got.record["licence"] == "MIT" and got.record["title"] == "A title the curator typed"
    assert got.record["authors"] == ["Sean Eberhard"]


def test_a_listing_with_no_title_or_authors_is_refused_naming_the_flags(root: Path) -> None:
    web = Web(listing="<html>nothing here</html>")
    with pytest.raises(source_fetch.SourceError, match="--title") as caught:
        fetch(root, web, licence="MIT")
    assert caught.value.code == "source-listing-unread"


def test_a_licence_off_the_allowlist_is_refused(root: Path) -> None:
    assert refusal(root, Web(), licence="GPL-3.0") == "source-unlicensed"


def test_a_source_already_held_is_not_fetched_over(root: Path) -> None:
    fetch(root, Web())
    with pytest.raises(source_fetch.SourceError) as caught:
        fetch(root, Web())
    assert caught.value.code == "source-exists"


def test_a_failed_download_is_a_refusal_not_a_traceback(root: Path) -> None:
    def down(url: str) -> bytes:
        raise OSError("connection reset")

    with pytest.raises(source_fetch.SourceError) as caught:
        source_fetch.fetch_arxiv(
            target_dir(root), ARXIV, target_id=TARGET, curator=CURATOR, date="2026-11-29", get=down
        )
    assert caught.value.code == "source-fetch-failed"


def test_the_request_carries_a_generic_client_name_and_nothing_personal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[Any] = []

    class Reply:
        def __enter__(self) -> Reply:
            return self

        def __exit__(self, *exc: object) -> None:
            return None

        def read(self, n: int = -1) -> bytes:
            return b"ok"

    def urlopen(request: Any, timeout: float = 0) -> Reply:
        seen.append(request)
        return Reply()

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    assert source_fetch.http_get("https://arxiv.org/abs/2505.00727v2") == b"ok"
    [request] = seen
    assert request.full_url == "https://arxiv.org/abs/2505.00727v2"
    assert dict(request.header_items()) == {"User-agent": "opn-gate"}
    with pytest.raises(source_fetch.SourceError):
        source_fetch.http_get("http://arxiv.org/abs/2505.00727v2")  # https only
    with pytest.raises(source_fetch.SourceError):
        source_fetch.http_get("file:///etc/passwd")


def test_the_listing_parser_reads_title_authors_and_licence() -> None:
    listing = source_fetch.read_listing(ABS.encode("utf-8"))
    assert listing.title == "Ratios of consecutive values of the divisor function"
    assert listing.authors == ["Sean Eberhard", "A. N. Second"]
    assert listing.licence == "CC-BY-4.0"
    assert source_fetch.read_listing(ABS_NONEXCLUSIVE.encode("utf-8")).licence is None
    assert source_fetch.read_listing(b"\xff\xfe not html").title is None


# --- the command --------------------------------------------------------------------------------


def run(root: Path, *argv: str) -> list[str]:
    return [
        "source", "fetch-arxiv", *argv, "--graph", str(root), "--target", TARGET,
        "--curator", CURATOR, "--date", "2026-11-29T12:00:00Z",
    ]  # fmt: skip


def test_the_command_stages_the_source_and_says_what_it_wrote(
    root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(source_fetch, "http_get", Web())
    assert cli.main(run(root, ARXIV)) == 0
    out = json.loads(capsys.readouterr().out)
    digest = schemas.content_hash(EPRINT)
    assert out["ok"] is True and out["sha256"] == digest and out["licence"] == "CC-BY-4.0"
    assert out["main"] == "main.tex" and out["skipped"] == ["00README.json"]
    assert out["written"] == [
        f"targets/{TARGET}/sources/{digest}/main.bbl",
        f"targets/{TARGET}/sources/{digest}/main.tex",
        f"targets/{TARGET}/sources/{digest}/source.yaml",
    ]


def test_the_command_refuses_by_code_and_writes_nothing(
    root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(source_fetch, "http_get", Web(b"%PDF-1.5"))
    assert cli.main(run(root, ARXIV)) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is False and out["code"] == "source-no-latex"
    assert not (target_dir(root) / "sources").exists()
    assert cli.main(run(root, "2505.00727")) == 1
    assert json.loads(capsys.readouterr().out)["code"] == "source-version-missing"


def test_the_command_refuses_a_target_the_graph_does_not_have(
    root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    web = Web()
    monkeypatch.setattr(source_fetch, "http_get", web)
    argv = [
        "source", "fetch-arxiv", ARXIV, "--graph", str(root), "--target", "no-such-target",
        "--curator", CURATOR,
    ]  # fmt: skip
    assert cli.main(argv) != 0
    assert web.asked == []
    capsys.readouterr()
