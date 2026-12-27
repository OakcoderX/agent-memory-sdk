# Support FAQ: stale-answer and expiry scenario

A small, deterministic **synthetic fixture** for issue #81. The fictional
password-reset paths exercise the read-time decision layer; these are not
real customer data, product instructions, or evidence of production accuracy.

## Ground truth

The four checkpoints are declared in `tests/test_support_faq_scenario.py`
before execution. The module-scoped fixture runs one timeline in a fresh
lexical SQLite store with `ManualClock` (no sleeps, embeddings, or LLM calls).
The second answer explicitly supersedes the first. A temporary rollout then
supersedes the second, with a 30-second TTL. Its expiration does not revive
superseded history. Exactly four repeated queries are executed and scored;
the earlier queries prime the cache before supersession and expiry. The
result of each query is snapshotted immediately.

| Checkpoint | Expected decision and value | Forbidden values |
|---|---|---|
| Before release | REPLAY original reset path | Later paths |
| After release | REPLAY current path, or VERIFY with current path | Original and temporary paths |
| Temporary rollout, before expiry | REPLAY temporary path | Both superseded paths |
| Temporary rollout, after expiry | NONE, no answer or context | All three paths |

The first and third cases are positive controls: an always-abstain policy
cannot pass. The suite rejects stale values in the response, selected
memory, and supporting context, not just a wrong action. Every checkpoint is a separate pytest parameter, so one assertion failure
does not prevent scoring other snapshots under the documented command.

## Reproduce

From the repository root after `pip install -e ".[dev]"`:

```sh
python -m pytest tests/test_support_faq_scenario.py -v
```

## Local result

Python 3.12.16, Linux, lexical SQLite, upstream base `223dff958`: four of
four checkpoints passed, with no failures or skips.

| Checkpoint | Result |
|---|---|
| Before release | PASS |
| After release (superseded-answer trap) | PASS |
| Before expiry | PASS |
| After expiry (expired-answer trap) | PASS |

Denominator: all four planned queries. This only validates the specified
synthetic scenario and the two controls. It does not establish a general
support-agent performance or correctness claim.
