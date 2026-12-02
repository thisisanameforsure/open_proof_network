"""F38-T6: CloudFront refuses a response-headers policy whose Comment passes 128 characters, with
nothing but "Invalid request provided" (the live stack update of 2026-12-02 rolled back on a
138-character comment). Hold every Comment in the site template to the limit."""

import re
from pathlib import Path

TEMPLATE = Path(__file__).parents[1] / "infra" / "site.cfn.yaml"
CLOUDFRONT_COMMENT_MAX = 128


def test_every_comment_fits_cloudfront() -> None:
    comments = re.findall(r"^\s*Comment:\s*(.+?)\s*$", TEMPLATE.read_text(), re.MULTILINE)
    assert comments
    long = [(len(c), c) for c in comments if len(c) > CLOUDFRONT_COMMENT_MAX]
    assert long == []
