# Support FAQ: stale-answer and expiry scenario

A deterministic **synthetic fixture** for issue #81. These fictional FAQ
paths exercise read-time decisions; they are not real customer data or
evidence of production accuracy.

## Ground truth

The twelve queries in `tests/test_support_faq_scenario.py` are declared
before execution and all are scored, including failures. One fresh lexical
SQLite store and `ManualClock` are used throughout (no sleeps, embeddings
or LLM calls). On Jan 1 the original password-reset FAQ is stored; two
weeks later v2.4 moves Security under Account and explicitly supersedes it.
A neighbouring FAQ covers changing a **known** password, not a forgotten
one. One week later a temporary rollout supersedes the v2.4 reset path
with a two-day TTL. Queries run a minute before and after expiration.
Expiration must not revive either superseded version. Exact and natural
variants share this same store and warm cache.

The oracle requires the correct selected FAQ for positive cases,
verbatim response on REPLAY, and no wrong, stale or confusable values in
the response, selected memory or supporting context. An unrelated invoice
query and expired reset queries must return NONE without choosing an
answer. We check the raw decision context too (a NONE decision may retain
diagnostic candidates; that does not imply they were replayed). The
before-release and known-password change cases prevent an always-abstain
policy from passing.

For after-release and paraphrased positive queries, REPLAY and VERIFY
are both acceptable **only if the selected memory is the correct current
FAQ**: REPLAY answers directly and VERIFY conservatively requests
validation before reuse. Neither restoring an ambiguous set nor
abstaining satisfies this oracle. Exact old and temporary queries
require REPLAY. Exact positive confidence is expected in [0.80, 1.0]
(0.65–1.0 for conservative positive cases), and abstention in [0, 0.70];
these are loose bounds, not prescribed exact scores. The snapshot captures
both reason and reasons; after supersession it must name supersession
and after expiration it must name expiry. All checkpoints assert a
nonempty explanation.

## Reproduce

From the repository root after `pip install -e ".[dev]"`:

```sh
python -m pytest tests/test_support_faq_scenario.py -v --runxfail
```

Every query is a separately scored parameter. The shared timeline
captures immutable snapshots before evaluating the assertions, so a
failure does not hide later observations. An assertion reports all failed
criteria for that query.

## Local result

Linux / Python 3.12.16, lexical SQLite, upstream base `223dff958`.
Results below deliberately preserve all eight failures.

| Query | Expected action / answer | Observed action | Confidence | Result |
|---|---|---|---:|---|
| old-exact | REPLAY original reset | REPLAY | 0.900 | PASS |
| new-exact | REPLAY/VERIFY v2.4 reset | REPLAY | 0.888 | FAIL: no supersession reason |
| new-formal | REPLAY/VERIFY v2.4 reset | RESTORE | 0.803 | FAIL: confusable context, no selected answer or lifecycle reason |
| new-informal | REPLAY/VERIFY v2.4 reset | RESTORE | 0.803 | FAIL: same as new-formal |
| change-exact | REPLAY known-password change | REPLAY | 0.900 | PASS |
| change-paraphrase | REPLAY/VERIFY known-password change | REPLAY | 0.905 | PASS |
| billing | NONE | NONE | 0.000 | PASS |
| temporary-exact | REPLAY temporary reset | REPLAY | 0.869 | FAIL: no supersession reason |
| temporary-formal | REPLAY/VERIFY temporary reset | RESTORE | 0.786 | FAIL: confusable context, no selected answer or lifecycle reason |
| expired-exact | NONE | NONE | 0.552 | FAIL: confusable diagnostic candidate, no expiry reason |
| expired-formal | NONE | NONE | 0.527 | FAIL: same as expired-exact |
| expired-informal | NONE | NONE | 0.527 | FAIL: same as expired-exact |

Raw denominator: **12**, pass **4/12**, fail **8/12**, skipped **0**. All confidence
bands passed; no superseded or expired reset path was observed after its
invalidation. The known-password change cases did not select/return the
reset answer. This is a benchmark finding, not a general accuracy claim.

## Findings and minimal reproduction

The [review discussion](https://github.com/theprodsde/agent-memory-sdk/pull/87#pullrequestreview-6521602308)
asks that failures be reported as-is. [Issue #95](https://github.com/theprodsde/agent-memory-sdk/issues/95)
tracks all eight observed failures with an independently run minimal
reproduction. No engine changes are included here.

The minimal synthetic reproduction below was also run independently:

```python
from datetime import datetime, timezone
from tempfile import TemporaryDirectory
from agent_memory import Memory
from agent_memory.clock import ManualClock

with TemporaryDirectory() as tmp:
    clock = ManualClock(datetime(2026, 1, 1, tzinfo=timezone.utc))
    memory = Memory(persist_dir=tmp, enable_embeddings=False, clock=clock)
    q = "Where can I reset my password?"
    old = memory.remember(q, "Settings > Security > Reset password")
    clock.advance(14 * 86400)
    memory.remember(
        q, "Settings > Account > Security > Reset password",
        supersedes=old.id, ttl=2 * 86400, source="user",
        supersede_reason="v2.4 moved Security under Account",
    )
    memory.remember(
        "How do I change my password if I know the current password?",
        "Profile > Change password; enter your existing password",
    )
    for query in (q, "I forgot my password — where do I reset it?"):
        d = memory.resolve(query)
        print(d.action, d.response, [r.entry.response for r in d.context],
              d.reason, d.reasons)
    clock.advance(2 * 86400 + 1)
    d = memory.resolve(q)
    print(d.action, d.response, [r.entry.response for r in d.context],
          d.reason, d.reasons)
```

Observed: exact query REPLAYs v2.4 with a generic high-score reason;
paraphrase RESTOREs both reset and change candidates; after expiry NONE
returns no response, retains change as a diagnostic candidate and gives
a generic low-score reason rather than expiry. This distinguishes the
absence of a stale direct answer from the missing lifecycle explanations
and ambiguous context. The raw benchmark remains strict. In the default
test suite all eight known failures are individually marked strict expected
failures referencing #95. Only the exact observed error signatures and
frozen action, response, selection, context, reason and reason tags are
accepted as known failures; confidence retains the original loose bands.
An unexpected error or changed snapshot is a hard failure (including new
stale content); XPASS is also a failure, signalling that the fixture should
be updated when #95 is fixed. Use the command above with `--runxfail`
to disable the markers and reproduce the raw 4/12 outcome. Default CI
xfails do not count as benchmark passes.
