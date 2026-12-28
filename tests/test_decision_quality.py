"""Regression tests for decision quality: partially-matching queries must not replay.

These pin the fix for the score-inflation bug where the top BM25 hit was
always normalized to 1.0, causing REPLAY of unrelated answers.
"""

from datetime import datetime, timezone
from pathlib import Path

import pytest

from agent_memory import Memory, MemoryAction


@pytest.fixture
def memory(tmp_path: Path) -> Memory:
    return Memory(persist_dir=tmp_path / "mem")


def test_single_shared_word_does_not_replay(memory: Memory) -> None:
    memory.remember(
        "How do I reset my password?",
        "Go to Settings → Security → Reset Password.",
        confidence=0.95,
    )
    memory.remember(
        "What payment methods do you support?",
        "We accept Visa, Mastercard, and PayPal.",
    )

    # Shares only "support" with the payment memory.
    decision = memory.resolve("Does your platform support two-factor authentication?")
    assert decision.action != MemoryAction.REPLAY
    assert decision.response != "We accept Visa, Mastercard, and PayPal."

    # Shares only "password" with the reset memory.
    decision = memory.resolve("Why is my password rejected as too weak when signing up?")
    assert decision.action != MemoryAction.REPLAY


def test_low_confidence_memory_is_not_replayed(memory: Memory) -> None:
    memory.remember("What is the refund window?", "14 days.", confidence=0.1)
    decision = memory.resolve("What is the refund window?")
    assert decision.action != MemoryAction.REPLAY


def test_exact_match_still_replays(memory: Memory) -> None:
    memory.remember("What is the refund window?", "14 days.")
    decision = memory.resolve("What is the refund window?")
    assert decision.action == MemoryAction.REPLAY
    assert decision.response == "14 days."


def test_replay_does_not_refresh_recency(memory: Memory) -> None:
    entry = memory.remember("What is the refund window?", "14 days.")
    original_updated_at = entry.updated_at

    decision = memory.resolve("What is the refund window?")
    assert decision.action == MemoryAction.REPLAY

    fetched = memory.get(entry.id)
    assert fetched is not None
    assert fetched.access_count >= 1
    assert fetched.updated_at == original_updated_at


def test_paraphrase_restores_as_context(memory: Memory) -> None:
    memory.remember(
        "How do I reset my password?",
        "Go to Settings → Security → Reset Password.",
    )
    decision = memory.resolve("I forgot my password, what should I do?")
    assert decision.action in (MemoryAction.RESTORE, MemoryAction.VERIFY)


@pytest.mark.parametrize("mode", ["auto", "replay", "restore", "verify"])
async def test_no_candidates_reason_distinguishes_empty_store(
    tmp_path: Path, mode: str,
) -> None:
    mem = Memory(persist_dir=tmp_path / "lexical", enable_embeddings=False)
    query = "configure database replication"

    async def decisions():
        yield mem.resolve(query, mode=mode)
        yield await mem.aresolve(query, mode=mode)
        yield list(mem.stream_resolve(query, mode=mode))[-1].decision
        yield [event async for event in mem.astream_resolve(query, mode=mode)][-1].decision

    async for decision in decisions():
        assert decision.action == MemoryAction.NONE
        assert decision.reason == "No memories stored yet."
        assert decision.reasons == ["no memories stored"]

    mem.remember(
        "How do I return a damaged parcel?",
        "Print a prepaid label and drop the parcel off within 30 days.",
    )

    async for decision in decisions():
        assert decision.action == MemoryAction.NONE
        assert decision.reason == "No eligible memories matched the query."
        assert decision.reasons == ["no matching memories"]
        assert decision.confidence == 0.0
        assert decision.response is None
        assert decision.context == []


def test_no_candidates_reason_does_not_reveal_filtered_memories(tmp_path: Path) -> None:
    mem = Memory(persist_dir=tmp_path / "lexical", enable_embeddings=False)
    query = "How do I return a damaged parcel?"
    filters = [
        {"scope": ["project"]},
        {"where": lambda entry: entry.metadata.get("tenant") == "tenant-b"},
        {"as_of": datetime(2020, 1, 1, tzinfo=timezone.utc)},
    ]

    def assert_no_visible_match() -> None:
        for kwargs in filters:
            decision = mem.resolve(query, **kwargs)
            assert decision.action == MemoryAction.NONE
            assert decision.reason == "No eligible memories matched the query."
            assert decision.reasons == ["no matching memories"]
            assert decision.context == []

    assert_no_visible_match()
    mem.remember(
        query, "Print a prepaid label.", scope="team", metadata={"tenant": "tenant-a"}
    )
    assert_no_visible_match()


def test_no_candidates_reason_when_count_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    mem = Memory(persist_dir=tmp_path / "lexical", enable_embeddings=False)
    mem.remember("How do I return a damaged parcel?", "Print a prepaid label.")

    def unavailable_count(store):
        raise RuntimeError("count unavailable")

    monkeypatch.setattr(type(mem.store), "count", property(unavailable_count))
    decision = mem.resolve("configure database replication")
    assert decision.action == MemoryAction.NONE
    assert decision.reason == "No eligible memories matched the query."
    assert decision.context == []


def test_no_match_with_candidate_preserves_diagnostics(tmp_path: Path) -> None:
    mem = Memory(persist_dir=tmp_path / "lexical", enable_embeddings=False)
    entry = mem.remember(
        "How do I return a damaged parcel?",
        "Print a prepaid label.",
        confidence=0.1,
    )
    decision = mem.resolve(entry.query, mode="replay")
    assert decision.action == MemoryAction.NONE
    assert decision.reason == "Replay mode — no match above replay threshold."
    assert decision.context == []
    assert decision.diagnostic_context[0].entry.id == entry.id
    assert decision.response is None
