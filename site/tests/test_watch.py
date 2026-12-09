"""F38-T4 (R6, R7, R9; AC5, AC7): the problem page's Watch section and the media policy.

A target whose root is proved and which carries an ``explanation/v1`` record shows the head
version as a video served from the site's own ``/media/<sha256>.mp4`` with its captions track,
the line saying an AI system drafted it with a synthetic voice, who signed it or "Not signed. It
may be wrong.", every part with links to its statements, and the transcript, where a context row
is marked as not from the checked proof. An open root shows nothing. Record text is contributor
text and is escaped. The site's policy allows ``media-src 'self'``, and the deploy never deletes
the media store.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from html import escape
from pathlib import Path
from typing import Any

import fixture
import pytest
import yaml
from harness import TARGET
from test_finding_csp_fonts import check_deploy, directives, served_policy

from opn_gate import explanations, products
from opn_gate.signer import SshKeygenSigner
from opn_site import model, render

REPO = "https://github.com/example/graph"
ROOT_NODE = "and-swap-reassoc"
PAGE = f"problems/{TARGET}/index.html"
WORKFLOW = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "site-deploy.yml"
VIDEO, MANIFEST, CAPTIONS = "a" * 64, "b" * 64, "d" * 64
DRAFTED_WITH = "claude-opus-5-5 through opn-studio <b>bold</b>"
INJECTION = "<script>alert('says')</script>"
CONTEXT_NARRATION = "A word on where this problem comes from."
STEWARD = "alice-steward"


def statement_hashes(root: Path) -> dict[str, str]:
    graph = json.loads((root / "targets" / TARGET / "graph.json").read_text(encoding="utf-8"))
    return {str(n["node_id"]): str(n["statement_hash"]) for n in graph["nodes"]}


def record(hashes: dict[str, str], manifest: str = MANIFEST) -> dict[str, Any]:
    return {
        "schema": "explanation/v1",
        "target": TARGET,
        "supersedes": None,
        "author": "opn-studio",
        "drafted_with": DRAFTED_WITH,
        "date": "2026-12-02",
        "licence": "CC-BY-4.0",
        "read_at": fixture.COMMIT,
        "title": "Swapping and reassociating",
        "voice": {"provider": "polly-neural", "voice_id": "Matthew", "rate": 86},
        "row_pause": 1.0,
        "media": {"video": VIDEO, "manifest": manifest, "captions": CAPTIONS, "seconds": 3.0},
        "parts": [
            {"id": "p1", "title": "Where it starts", "says": "Why the problem was asked.",
             "kind": "part", "statements": [{"id": ROOT_NODE, "hash": hashes[ROOT_NODE]}],
             "rows": [{"id": "p1r1", "narration": CONTEXT_NARRATION, "screen": "title",
                       "context": True, "speaks_formula": False}]},
            {"id": "p2", "title": "The two lemmas", "says": INJECTION, "kind": "part",
             "statements": [{"id": "and-reassoc", "hash": hashes["and-reassoc"]},
                            {"id": "tutorial-and-swap", "hash": hashes["tutorial-and-swap"]}],
             "rows": [{"id": "p2r1", "narration": "Swap the halves, then regroup.",
                       "screen": "graph", "context": False, "speaks_formula": False},
                      {"id": "p2r2", "narration": "Both are proved.", "screen": "graph",
                       "context": False, "speaks_formula": False}]},
        ],
    }  # fmt: skip


def put(root: Path, doc: dict[str, Any]) -> str:
    data = yaml.safe_dump(doc, sort_keys=False, allow_unicode=True).encode("utf-8")
    digest = hashlib.sha256(data).hexdigest()
    path = explanations.directory(root / "targets" / TARGET) / f"{digest}.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return digest


def proved_tree(tmp_path: Path) -> Path:
    """The curated fixture with its root attested too, so the target is resolved."""
    root = fixture.curated(tmp_path)
    fixture.attest(root, ROOT_NODE, 3)
    products.generate(root, rendered_from=fixture.COMMIT, commit_time=fixture.NOW).write(root)
    assert statement_hashes(root) and _root_status(root) == "proved", "guard: the root is proved"
    return root


def _root_status(root: Path) -> str:
    graph = json.loads((root / "targets" / TARGET / "graph.json").read_text(encoding="utf-8"))
    return next(str(n["status"]) for n in graph["nodes"] if n["node_id"] == graph["root"])


def page_of(root: Path) -> str:
    return render.render_site(model.load_site(root, fixture.COMMIT), repo_url=REPO)[PAGE]


def watch_of(page: str) -> str:
    m = re.search(r'<section class="watch".*?</section>', page, re.S)
    assert m is not None, "the page has no Watch section"
    return m.group(0)


@pytest.fixture(scope="module")
def key(tmp_path_factory: pytest.TempPathFactory) -> Path:
    k = tmp_path_factory.mktemp("keys") / "steward"
    subprocess.run(
        ["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(k), "-C", "steward"], check=True
    )
    return k


@pytest.fixture(scope="module")
def unsigned(tmp_path_factory: pytest.TempPathFactory) -> str:
    root = proved_tree(tmp_path_factory.mktemp("watch-unsigned"))
    put(root, record(statement_hashes(root)))
    return page_of(root)


def test_the_page_plays_the_head_version_from_the_media_store(unsigned: str) -> None:
    w = watch_of(unsigned)
    assert re.search(r"<h2[^>]*>The video", w)
    assert f'<video controls preload="metadata" src="/media/{VIDEO}.mp4">' in w
    assert (
        f'<track kind="captions" srclang="en" label="English" default src="/media/{CAPTIONS}.vtt">'
    ) in w
    assert f'data-manifest="{MANIFEST}"' in w
    assert '<script src="/watch.js"></script>' in unsigned
    assert "http" not in w, "never a hostname in a page"


def test_the_label_names_the_drafter_and_says_it_is_unsigned(unsigned: str) -> None:
    w = watch_of(unsigned)
    assert "An AI system drafted this explanation" in w
    assert "synthetic voice" in w
    assert escape(DRAFTED_WITH) in w and DRAFTED_WITH not in w
    assert "Not signed. It may be wrong." in w


def test_every_part_with_its_statements(unsigned: str) -> None:
    w = watch_of(unsigned)
    for pid, title in (("p1", "Where it starts"), ("p2", "The two lemmas")):
        assert f'data-part="{pid}"' in w and title in w
    assert "Why the problem was asked." in w
    for nid in (ROOT_NODE, "and-reassoc", "tutorial-and-swap"):
        assert f'href="/nodes/{TARGET}/{nid}/"' in w, nid
    assert INJECTION not in w and escape(INJECTION) in w


def test_the_transcript_marks_a_context_row(unsigned: str) -> None:
    w = watch_of(unsigned)
    transcript = re.search(r'<details class="watch-transcript">.*?</details>', w, re.S)
    assert transcript is not None
    t = transcript.group(0)
    for words in (CONTEXT_NARRATION, "Swap the halves, then regroup.", "Both are proved."):
        assert words in t
    rows = re.findall(r'<li data-row="(p\dr\d)"[^>]*>(.*?)</li>', t, re.S)
    assert [r for r, _ in rows] == ["p1r1", "p2r1", "p2r2"]
    marked = {r for r, body in rows if "not from the checked proof" in body}
    assert marked == {"p1r1"}


def test_a_signature_names_its_signer(tmp_path: Path, key: Path) -> None:
    root = proved_tree(tmp_path)
    digest = put(root, record(statement_hashes(root)))
    explanations.sign(
        root / "targets" / TARGET, digest, target_id=TARGET, signer_login=STEWARD,
        date="2026-12-02", key_path=key, signer=SshKeygenSigner(),
    )  # fmt: skip
    w = watch_of(page_of(root))
    assert f"Signed by {STEWARD}" in w
    assert "Not signed" not in w


def test_a_signature_on_a_superseded_version_does_not_sign_the_head(
    tmp_path: Path, key: Path
) -> None:
    root = proved_tree(tmp_path)
    hashes = statement_hashes(root)
    first = put(root, record(hashes))
    explanations.sign(
        root / "targets" / TARGET, first, target_id=TARGET, signer_login=STEWARD,
        date="2026-12-02", key_path=key, signer=SshKeygenSigner(),
    )  # fmt: skip
    put(root, {**record(hashes, manifest="e" * 64), "supersedes": first})
    w = watch_of(page_of(root))
    assert 'data-manifest="' + "e" * 64 + '"' in w
    assert "Not signed. It may be wrong." in w and STEWARD not in w


def test_an_open_root_shows_no_watch_section(tmp_path: Path) -> None:
    root = fixture.build(tmp_path)
    assert _root_status(root) != "proved", "guard: the fixture's root is open"
    put(root, record(statement_hashes(root)))
    page = page_of(root)
    assert '<section class="watch"' not in page
    assert "/watch.js" not in page and "/media/" not in page


def test_no_explanation_shows_no_watch_section(tmp_path: Path) -> None:
    page = page_of(proved_tree(tmp_path))
    assert '<section class="watch"' not in page and "/watch.js" not in page


def test_media_policy() -> None:
    """AC7: the pages may play media from their own origin, and the manifest fetch is
    same-origin; a site deploy's ``--delete`` sync never touches the media store."""
    for policy in (served_policy(), served_policy("https://api.example.org")):
        d = directives(policy)
        assert d["media-src"] == ["'self'"]
        assert d["connect-src"][0] == "'self'"
    assert served_policy() == check_deploy().csp(None)
    text = WORKFLOW.read_text(encoding="utf-8")
    syncs = re.findall(r"aws s3 sync(?:[^\n]*\\\n)*[^\n]*", text)  # with its continuations
    assert syncs, "guard: the deploy syncs"
    for sync in syncs:
        assert "--delete" in sync
        assert '--exclude "media/*"' in sync, sync


def test_a_site_deploy_keeps_the_video_sources() -> None:
    """F41-R7: sources/ holds each video's scenes and renders by manifest, written by the
    studio job and the backfill, never by the site build. A ``--delete`` sync that does not
    exclude it deletes them at the next deploy, and every video edit then fails "not in the
    store" (2026-12-09: the scheduled deploy at 07:53 removed erdos-753's)."""
    text = WORKFLOW.read_text(encoding="utf-8")
    syncs = re.findall(r"aws s3 sync(?:[^\n]*\\\n)*[^\n]*", text)
    assert syncs, "guard: the deploy syncs"
    for sync in syncs:
        assert "--delete" in sync
        assert '--exclude "sources/*"' in sync, sync
