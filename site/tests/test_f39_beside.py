"""F39-T10 (R16; AC12): the questions stand beside the player, as the design has them.

The video view is three blocks in reading order: the player's column (player, bar, caption,
notice, transcript), the questions, then the parts list. A wide window sets the first and the
last in the left column and the questions in the right one, beside the player; a phone reads
them in order. Synthetic words only; the fixture is F39's.
"""

from __future__ import annotations

import test_f39_questions as f39
from test_f36_one_page import view
from test_f39_questions import Asked

# F39's fixtures, by name, for pytest
keys = f39.keys
asked = f39.asked


def test_the_questions_have_their_own_column_between_the_player_and_the_parts(
    asked: Asked,
) -> None:
    video = view(asked.page, "video")
    for block in ('class="watch-main"', 'class="watch-side"', 'class="watch-list"'):
        assert video.count(block) == 1, f"the video view has one {block}"
    main = video.index('class="watch-main"')
    side = video.index('class="watch-side"')
    parts = video.index('class="watch-list"')
    assert main < video.index('class="watch-transcript"') < side, "the transcript is the player's"
    assert side < video.index('class="q-panel"') < parts, "the questions are the side column's"
    assert parts < video.index('class="watch-parts"'), "the parts list follows the questions"
