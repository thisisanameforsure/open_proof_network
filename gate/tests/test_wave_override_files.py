"""F14-T37: every curator hazard file under the bulk overrides is one admission will read.

Run 5 (46145387519) refused nine rows on the hand files themselves, not on the statements: six
`hazards.yaml` wrote `"\\↑d"` inside a double-quoted YAML string (an escape YAML does not have,
so the driver's load raised), a seventh did the same with `\\√`, and three justifications ran past
`meta/v2`'s 500-character limit. Neither needs Lean to see, so the fast tier holds both.
"""

from __future__ import annotations

from pathlib import Path

import jsonschema
import pytest
import yaml

from opn_gate import schemas

ROOT = Path(__file__).resolve().parents[2]
OVERRIDES = ROOT / "engineering" / "onramp" / "open" / "bulk" / "overrides"
FILES = sorted(OVERRIDES.glob("*/hazards.yaml"))


def item_schema() -> dict[str, object]:
    meta = schemas.load_schema("meta/v2")
    return meta["properties"]["acknowledged_hazards"]  # type: ignore[no-any-return]


def test_there_are_hazard_files_to_check() -> None:
    assert len(FILES) >= 186


@pytest.mark.parametrize("path", FILES, ids=[p.parent.name for p in FILES])
def test_a_hazard_override_parses_and_satisfies_meta_v2(path: Path) -> None:
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    jsonschema.validate(doc, item_schema())
