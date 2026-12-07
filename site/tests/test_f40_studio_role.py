"""F40-T8: the role the studio's drafting job assumes, and the service's Studio settings.

The drafting job (F40-R9) runs in the studio repository on a branch ``draft/<job id>`` the
service pushed. It needs two things from this account and nothing else: the synthetic voice, and
to put a clip, its captions and its manifest in the media store under their hashes. It must never
be able to replace or delete a file a merged record names, so the role may only *create* objects
(a write is allowed only when it carries ``If-None-Match``, which S3 refuses for an existing key)
and may not start a multipart upload, which takes no such header.

The service's four Studio settings are stack parameters, and the studio repository's default is
empty: drafting stays off until the owner sets it with a change set (F40-R1).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]
SITE = ROOT / "site" / "infra" / "site.cfn.yaml"
API = ROOT / "api" / "infra" / "api.cfn.yaml"


class CfnLoader(yaml.SafeLoader):  # type: ignore[misc]  # yaml ships no stubs
    """SafeLoader that reads ``!Ref x`` as ``{"!Ref": "x"}`` (and so on for every tag)."""


def _tagged(loader: yaml.SafeLoader, suffix: str, node: yaml.Node) -> dict[str, Any]:
    value: Any
    if isinstance(node, yaml.ScalarNode):
        value = loader.construct_scalar(node)
    elif isinstance(node, yaml.SequenceNode):
        value = loader.construct_sequence(node, deep=True)
    else:
        value = loader.construct_mapping(node, deep=True)
    return {f"!{suffix}": value}


CfnLoader.add_multi_constructor("!", _tagged)


def template(path: Path) -> dict[str, Any]:
    doc: dict[str, Any] = yaml.load(path.read_text(encoding="utf-8"), Loader=CfnLoader)  # noqa: S506
    return doc


def role() -> dict[str, Any]:
    found: dict[str, Any] = template(SITE)["Resources"]["StudioJobRole"]["Properties"]
    return found


def statements() -> list[dict[str, Any]]:
    (policy,) = role()["Policies"]
    found: list[dict[str, Any]] = policy["PolicyDocument"]["Statement"]
    return found


def actions(statement: dict[str, Any]) -> list[str]:
    value = statement["Action"]
    return [value] if isinstance(value, str) else list(value)


def test_only_a_draft_branch_of_the_studio_repository_assumes_the_role() -> None:
    (trust,) = role()["AssumeRolePolicyDocument"]["Statement"]
    assert trust["Action"] == "sts:AssumeRoleWithWebIdentity"
    condition = trust["Condition"]
    assert condition["StringEquals"] == {
        "token.actions.githubusercontent.com:aud": "sts.amazonaws.com"
    }
    (key,) = condition["StringLike"]
    assert key == "token.actions.githubusercontent.com:sub"
    pattern, names = condition["StringLike"][key]["!Sub"]
    # ids, not names: the sub claim is owner@id/repo@id, and ids survive a rename
    assert pattern == (
        "repo:${Owner}@${GitHubOwnerId}/${Repo}@${StudioRepositoryId}:ref:refs/heads/draft/*"
    )
    assert names["Owner"] == {"!Select": [0, {"!Split": ["/", {"!Ref": "StudioRepository"}]}]}
    assert names["Repo"] == {"!Select": [1, {"!Split": ["/", {"!Ref": "StudioRepository"}]}]}
    assert set(condition) == {"StringEquals", "StringLike"}


def test_the_role_can_voice_read_and_create_media_and_nothing_else() -> None:
    """F41-T2: a video job reads the head's scene code and renders back (sources, media) and
    files a new sources document, so the role reads, lists and creates; it still replaces and
    deletes nothing."""
    allowed = sorted(a for s in statements() for a in actions(s))
    assert allowed == [
        "polly:SynthesizeSpeech",
        "s3:GetObject",
        "s3:ListBucket",
        "s3:PutObject",
    ]
    assert all(s["Effect"] == "Allow" for s in statements())


def test_a_write_is_allowed_only_as_a_create_under_media_and_sources() -> None:
    (put,) = [s for s in statements() if "s3:PutObject" in actions(s)]
    assert put["Resource"] == [
        {"!Sub": "${SiteBucket.Arn}/media/*"},
        {"!Sub": "${SiteBucket.Arn}/sources/*"},
    ]
    # the header must be present; S3 then refuses the write when the key exists (412)
    assert put["Condition"] == {"Null": {"s3:if-none-match": "false"}}


def test_the_role_reads_only_media_and_sources() -> None:
    (get,) = [s for s in statements() if "s3:GetObject" in actions(s)]
    assert actions(get) == ["s3:GetObject"]
    assert get["Resource"] == [
        {"!Sub": "${SiteBucket.Arn}/media/*"},
        {"!Sub": "${SiteBucket.Arn}/sources/*"},
    ]
    assert "Condition" not in get


def test_the_role_may_list_key_names_so_a_missing_key_is_404() -> None:
    """Without ListBucket S3 answers a missing key 403, which the job cannot tell from a
    refusal; with it, 404. No prefix condition: AWS does not document that the existence check
    behind a GetObject carries an s3:prefix, and the bucket's key names are public pages."""
    (listing,) = [s for s in statements() if "s3:ListBucket" in actions(s)]
    assert actions(listing) == ["s3:ListBucket"]
    assert listing["Resource"] == {"!GetAtt": "SiteBucket.Arn"}
    assert "Condition" not in listing


def test_the_role_cannot_delete_upload_in_parts_or_widen() -> None:
    text = SITE.read_text(encoding="utf-8")
    start = text.index("  StudioJobRole:")
    block = text[start : text.index("\nOutputs:", start)]
    for forbidden in (
        "s3:DeleteObject",
        "s3:AbortMultipartUpload",
        "s3:PutObjectAcl",
        "s3:*",
        "polly:*",
        "${SiteBucket.Arn}/*",
    ):
        assert forbidden not in block, forbidden


def test_the_stack_names_the_role_for_the_studio_repository() -> None:
    outputs = template(SITE)["Outputs"]
    assert outputs["StudioJobRoleArn"]["Value"] == {"!GetAtt": "StudioJobRole.Arn"}
    params = template(SITE)["Parameters"]
    assert params["StudioRepositoryId"]["Type"] == "Number"
    assert "/" in params["StudioRepository"]["Default"]


def test_the_service_reads_its_studio_settings_from_stack_parameters() -> None:
    doc = template(API)
    env = doc["Resources"]["Function"]["Properties"]["Environment"]["Variables"]
    assert env["OPN_API_STUDIO_REPO"] == {"!Ref": "StudioRepository"}
    assert env["OPN_API_STUDIO_WORKFLOW"] == {"!Ref": "StudioWorkflow"}
    assert env["OPN_API_STUDIO_DRAFTS_PER_DAY"] == {"!Ref": "StudioDraftsPerDay"}
    assert env["OPN_API_STUDIO_MONTH_CEILING_USD"] == {"!Ref": "StudioMonthCeilingUsd"}
    params = doc["Parameters"]
    # empty until the owner turns drafting on with a change set (F40-R1)
    assert params["StudioRepository"]["Default"] == ""
    assert params["StudioDraftsPerDay"]["Default"] == 10
    assert params["StudioMonthCeilingUsd"]["Default"] == 100
