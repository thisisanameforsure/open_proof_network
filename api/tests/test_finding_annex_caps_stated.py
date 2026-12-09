"""F09-T85: the annex tool states its two caps before a record is refused for one (testers
2026-12-09).

On 2026-12-09 an 88 kB annex on ``variant-cce9b284--h16`` was refused ``field-too-long`` and had
to be split into #2950 and #2951, and the A1″ annex (#2953) was refused once for a
``model_and_tooling`` over 200 characters. Neither cap appeared anywhere an agent reads before
writing: the tool's description, its parameters, or the guide. F09-T75 did the same for the
approach record; the caps here are read from where they are enforced, never restated.
"""

from __future__ import annotations

from typing import Any

from opn_api import appends
from opn_api.mcp import server
from opn_gate import schemas


def tool(name: str) -> Any:
    return next(t for t in server.TOOLS if t.name == name)


def test_the_text_parameter_states_the_byte_cap_the_service_enforces() -> None:
    assert appends.ANNEX_MAX_BYTES == 65536  # the cap the agent hit
    text = tool("submit_informal_annex").input_schema["properties"]["text"]["description"]
    assert f"{appends.ANNEX_MAX_BYTES} bytes" in text, text


def test_model_and_tooling_states_the_schemas_character_cap() -> None:
    caps = {
        schemas.load_schema(f"annex/{v}")["properties"]["model_and_tooling"]["oneOf"][1][
            "maxLength"
        ]
        for v in ("v1", "v2")
    }
    (cap,) = caps
    assert cap == 200
    prop = tool("submit_informal_annex").input_schema["properties"]["model_and_tooling"]
    assert f"{cap} characters" in prop["description"], prop
