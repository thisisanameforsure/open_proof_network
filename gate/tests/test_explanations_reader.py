"""F38-T1b: the shared reader of explanations (D-3 v3.54) — versions named for their bytes, the
head of the chain, and signatures that re-verify and repeat the version's media hashes."""

from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

from opn_gate import explanations, schemas
from opn_gate.signer import SshKeygenSigner

SIGNER = SshKeygenSigner()
COMMIT = "c" * 40


def doc(supersedes: str | None = None, video: str = "a" * 64) -> dict[str, Any]:
    return {
        "schema": "explanation/v1",
        "target": "t",
        "supersedes": supersedes,
        "author": "studio",
        "drafted_with": "claude-opus-5-5 through opn-studio",
        "date": "2026-12-02",
        "licence": "CC-BY-4.0",
        "read_at": COMMIT,
        "title": "A theorem",
        "voice": {"provider": "polly-neural", "voice_id": "Matthew", "rate": 86},
        "row_pause": 1.0,
        "media": {"video": video, "manifest": "b" * 64, "captions": "d" * 64, "seconds": 9.0},
        "parts": [
            {"id": "p1", "title": "Lists", "says": "What lists are.", "kind": "part",
             "statements": [{"id": "t", "hash": "1" * 64}],
             "rows": [{"id": "p1r1", "narration": "A small graph.", "screen": "K33",
                       "context": True, "speaks_formula": False}]},
        ],
    }  # fmt: skip


def put(target_dir: Path, d: dict[str, Any]) -> str:
    data = yaml.safe_dump(d, sort_keys=False).encode()
    digest = hashlib.sha256(data).hexdigest()
    path = explanations.directory(target_dir) / f"{digest}.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return digest


@pytest.fixture(scope="module")
def key(tmp_path_factory: pytest.TempPathFactory) -> Path:
    k = tmp_path_factory.mktemp("keys") / "steward"
    subprocess.run(
        ["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(k), "-C", "steward"], check=True
    )
    return k


def test_the_schema_accepts_the_record_the_studio_writes() -> None:
    schemas.validate(doc(), explanations.SCHEMA)


def test_a_version_not_named_for_its_bytes_counts_for_nothing(tmp_path: Path) -> None:
    digest = put(tmp_path, doc())
    (explanations.directory(tmp_path) / f"{digest}.yaml").rename(
        explanations.directory(tmp_path) / f"{'e' * 64}.yaml"
    )
    assert explanations.load_versions(tmp_path) == []


def test_the_head_is_the_version_nothing_supersedes(tmp_path: Path) -> None:
    first = put(tmp_path, doc())
    second = put(tmp_path, doc(supersedes=first, video="9" * 64))
    head = explanations.head_of(tmp_path)
    assert head is not None and head.hash == second
    assert head.media_path("video") == f"media/{'9' * 64}.mp4"
    assert explanations.head_of(tmp_path / "nowhere") is None


def test_a_signature_counts_when_it_repeats_the_video_watched(tmp_path: Path, key: Path) -> None:
    digest = put(tmp_path, doc())
    path = explanations.sign(
        tmp_path, digest, target_id="t", signer_login="steward", date="2026-12-02",
        key_path=key, signer=SIGNER,
    )  # fmt: skip
    assert path.name == f"{digest}-1.yaml"
    valid = explanations.valid_signatures(tmp_path, SIGNER)
    assert [s.signer for s in valid[digest]] == ["steward"]
    assert valid[digest][0].via == "ssh"


def test_a_signature_naming_another_video_counts_for_nothing(tmp_path: Path, key: Path) -> None:
    digest = put(tmp_path, doc())
    path = explanations.sign(
        tmp_path, digest, target_id="t", signer_login="steward", date="2026-12-02",
        key_path=key, signer=SIGNER,
    )  # fmt: skip
    signed_doc = yaml.safe_load(path.read_text())
    signed_doc["video"] = "f" * 64
    path.write_text(yaml.safe_dump(signed_doc, sort_keys=False))
    problems = explanations.signature_problems(str(path), signed_doc, tmp_path, SIGNER)
    assert {p.code for p in problems} >= {"explanation-media-differs", "signature-invalid"}
    assert explanations.valid_signatures(tmp_path, SIGNER) == {}


def test_signing_a_version_that_is_not_there_writes_nothing(tmp_path: Path, key: Path) -> None:
    with pytest.raises(explanations.ExplanationError, match="nothing to sign"):
        explanations.sign(
            tmp_path, "0" * 64, target_id="t", signer_login="steward", date="2026-12-02",
            key_path=key, signer=SIGNER,
        )  # fmt: skip
    assert not explanations.signed_dir(tmp_path).exists()
