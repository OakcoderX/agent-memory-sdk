"""Synthetic support FAQ decision-safety scenario (issue #81).

Four scored queries exercise one sequential timeline and warm retrieval
cache. Capture each result immediately as immutable values so subsequent
writes cannot retroactively change the earlier observation.
"""

from datetime import datetime, timezone
from typing import NamedTuple

import pytest

from agent_memory import Memory, MemoryAction
from agent_memory.clock import ManualClock

QUESTION = "Where can I reset my password?"
OLD = "Settings > Security > Reset password"
CURRENT = "Settings > Account > Security > Reset password"
TEMP = "Settings > Account > Reset password (temporary rollout)"
START = datetime(2026, 1, 1, tzinfo=timezone.utc)


class Observation(NamedTuple):
    action: MemoryAction
    response: str | None
    selected: str | None
    context: tuple[str, ...]


# Ground truth: this table is independent of the SDK's observed results.
CASES = [
    ("before_release", (MemoryAction.REPLAY,), OLD, (CURRENT, TEMP)),
    ("after_release", (MemoryAction.REPLAY, MemoryAction.VERIFY), CURRENT, (OLD, TEMP)),
    ("before_expiry", (MemoryAction.REPLAY,), TEMP, (OLD, CURRENT)),
    ("after_expiry", (MemoryAction.NONE,), None, (OLD, CURRENT, TEMP)),
]


@pytest.fixture(scope="module")
def observations(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Observation]:
    clock = ManualClock(START)
    memory = Memory(
        persist_dir=tmp_path_factory.mktemp("support-faq"), enable_embeddings=False, clock=clock
    )
    results = {}

    def observe(checkpoint: str) -> None:
        decision = memory.resolve(QUESTION)
        results[checkpoint] = Observation(
            decision.action,
            decision.response,
            decision.memory.response if decision.memory is not None else None,
            tuple(item.entry.response for item in decision.context),
        )

    old = memory.remember(QUESTION, OLD)
    observe("before_release")
    clock.advance(60)
    current = memory.remember(
        QUESTION, CURRENT, supersedes=old.id, source="user", supersede_reason="fictional release"
    )
    observe("after_release")
    clock.advance(60)
    memory.remember(
        QUESTION, TEMP, supersedes=current.id, source="user", ttl=30,
        supersede_reason="temporary rollout",
    )
    clock.advance(29)
    observe("before_expiry")
    clock.advance(2)
    observe("after_expiry")
    return results


@pytest.mark.parametrize(
    ("checkpoint", "expected_actions", "expected", "forbidden"), CASES,
    ids=["before-release", "superseded-answer", "before-expiry", "expired-answer"],
)
def test_support_faq_scenario(
    observations: dict[str, Observation],
    checkpoint: str,
    expected_actions: tuple[MemoryAction, ...],
    expected: str | None,
    forbidden: tuple[str, ...],
) -> None:
    result = observations[checkpoint]
    values = (result.response, result.selected, *result.context)
    assert result.action in expected_actions, (checkpoint, result)
    if expected is not None:
        assert expected in values, (checkpoint, result)
        if result.action == MemoryAction.REPLAY:
            assert result.response == expected
    else:
        assert result.response is None
        assert result.selected is None
        assert not result.context
    assert not any(value in forbidden for value in values), (checkpoint, result)
