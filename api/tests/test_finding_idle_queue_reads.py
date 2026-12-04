"""F07-T92 (live, 2026-12-04): ``GET /submissions.json`` answered 500 for everyone, and so did
every MCP ``get_node``, which reads it.

The story. Nineteen pull requests the service had opened on the graph on 2026-12-01 (#2313 to
#2348) were still open three days later, none of them red. F07-T80 drops a red pull request the
host says has been idle past ``OPN_API_QUEUE_IDLE_RED_DAYS`` from every queue count, and to know
whether an idle one is red it reads that pull request's state: the pull, its reviews, the runs on
its head, a run's jobs. Between 15:35Z and 19:40Z on 2026-12-04 the nineteen crossed the three-day
line one by one. From then on each answer read them one after another, about 2.3 s each, and the
function was stopped at its 29 s limit having read twelve (request ``2a13fd8b``; the deploy of
67b79b04 went red on its own smoke, run 47402334360). A stopped function starts again with empty
caches, so no later answer was any quicker.

Three things were wrong, and only the first was visible:

* the reads were made in turn, where the records the listing lacks have been read on a pool since
  F07-T39;
* nothing bounded how many one answer made, so the answer's time grew with the queue (the
  2026-09-24 finding again, through a door F07-T47 had closed for listed records);
* only a *red* head was remembered. One that is waiting, green or running was asked about again
  every window by every process: nineteen pull requests at four calls each, every three minutes,
  out of the App's hourly budget.

The rule. An answer asks the host about at most ``IDLE_READS_PER_ANSWER`` idle pull requests it
has no word on, together, on the pool F07-T39 sized. One it did not ask about stays in the count,
which is then an upper bound and never a guess (C7), and a later answer asks. A pull request read
as not red is remembered as the listing gave it (its head and its ``updated_at``) for
``IDLE_NOT_RED_S``; a push, a review or a comment moves ``updated_at`` and it is idle no longer.
One the host could not describe is remembered as nothing and asked about again.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from typing import Any

import pytest
from api_fakes import Harness
from test_finding_submissions_cold_latency import fill, harness_with, timed_snapshot
from test_pending_submissions import age

from opn_api import pending

RED = {"name": "gate", "status": "completed", "conclusion": "failure", "url": "u"}
GREEN = {"name": "gate", "status": "completed", "conclusion": "success", "url": "u"}
# the fake clock reads 2026-09-09T12:00:00Z
FOUR_DAYS_AGO = "2026-09-05T12:00:00Z"


@pytest.fixture
def queue() -> Iterator[Harness]:
    yield from harness_with()


def idle(h: Harness, count: int, *, red: frozenset[int] = frozenset()) -> None:
    """``count`` open pull requests of the service's, none touched for four days; ``red`` are the
    ones whose gate failed."""
    fill(h, count)
    for number in range(1, count + 1):
        h.githost.set_pull_request_state(
            number,
            mergeable_state="behind",
            runs=[RED if number in red else GREEN],
            updated_at=FOUR_DAYS_AGO,
            head_ref=f"append/{number:026d}",  # a branch of the service's: in the actor's queue
        )


def counted(doc: dict[str, Any], number: int) -> int:
    """How many pull requests the listing counts in ``number``'s lane."""
    (entry,) = [s for s in doc["open"] if s["pr_number"] == number]
    found: int = entry["queue"]["of"]
    return found


def test_idle_pull_requests_are_asked_about_together_not_in_turn(queue: Harness) -> None:
    idle(queue, 8)
    queue.githost.pull_latency_s = 0.05
    timed_snapshot(queue)
    assert sorted(queue.githost.pull_lookups) == list(range(1, 9))
    width = queue.settings.reconcile_concurrency
    assert 1 < queue.githost.pulls_max_in_flight <= width, queue.githost.pulls_max_in_flight


def test_one_answer_asks_about_a_bounded_number_and_later_answers_about_the_rest(
    queue: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(pending, "IDLE_READS_PER_ANSWER", 4)
    idle(queue, 10, red=frozenset({10}))
    _, first = timed_snapshot(queue)
    assert len(queue.githost.pull_lookups) == 4, queue.githost.pull_lookups
    # one nobody has asked about yet is still counted: an upper bound, not a guess (C7)
    assert counted(first, 1) == 10
    timed_snapshot(queue)
    _, third = timed_snapshot(queue)
    assert sorted(queue.githost.pull_lookups) == list(range(1, 11)), "each is asked about once"
    assert counted(third, 1) == 9, "the red one was reached and is out of the count"
    # every one has a word now: the next window costs the host nothing for them
    queue.githost.pull_lookups.clear()
    age(queue)
    _, later = timed_snapshot(queue)
    assert queue.githost.pull_lookups == []
    assert counted(later, 1) == 9


def test_a_pull_request_that_is_not_red_is_not_asked_about_every_window(queue: Harness) -> None:
    idle(queue, 3)
    timed_snapshot(queue)
    queue.githost.pull_lookups.clear()
    age(queue)
    timed_snapshot(queue)
    assert queue.githost.pull_lookups == [], "a green idle pull request was read again a window on"
    # the word is not kept for ever: a gate can be run again without the pull request moving
    remembered = queue.context.idle_not_red
    assert len(remembered) == 3
    for key in remembered:
        remembered[key] = time.monotonic() - (pending.IDLE_NOT_RED_S + 1)
    age(queue)
    timed_snapshot(queue)
    assert sorted(queue.githost.pull_lookups) == [1, 2, 3]


def test_a_pull_request_that_moved_is_judged_as_it_is_now(queue: Harness) -> None:
    """The word is on the pull request as the listing gave it: with another ``updated_at`` (a
    comment, a review) it is not idle, and when it goes idle again it is asked about again."""
    idle(queue, 2)
    timed_snapshot(queue)
    queue.githost.set_pull_request_state(
        1,
        mergeable_state="behind",
        runs=[RED],
        updated_at="2026-09-05T18:00:00Z",
        head_ref=f"append/{1:026d}",
    )
    queue.githost.pull_lookups.clear()
    age(queue)
    _, doc = timed_snapshot(queue)
    assert queue.githost.pull_lookups == [1]
    assert counted(doc, 2) == 1


def test_one_the_host_cannot_describe_is_asked_about_again(queue: Harness) -> None:
    idle(queue, 2)
    queue.githost.pull_failures.add(1)
    _, doc = timed_snapshot(queue)
    assert counted(doc, 2) == 2
    queue.githost.pull_lookups.clear()
    age(queue)
    timed_snapshot(queue)
    assert queue.githost.pull_lookups == [1]


def test_the_bounds_are_what_the_function_can_afford() -> None:
    """A state read is about 2.3 s live and the function is stopped at 29 s: one round on the
    pool, with room for everything else the answer does."""
    assert 1 <= pending.IDLE_READS_PER_ANSWER <= 8
    assert pending.IDLE_NOT_RED_S >= 20 * 60
