"""Smoke tests for the examples that CI runs on every change.

Only examples that need no service, API key, or model download are run here.
Both scripts are executed as a user would run them -- in a subprocess, from
an empty working directory so their demo databases start clean -- and the
assertions pin the actual decision each query produces, not just exit 0.
See ``examples/README.md`` for which examples are not CI-run and why.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
EXAMPLES_DIR = REPO_ROOT / "examples"


def run_example(name: str, tmp_path: Path) -> str:
    """Run an example offline in an isolated directory; return its stdout."""
    env = os.environ.copy()
    # The smoke-tested examples must not need credentials or a model
    # download. Dropping keys and forcing hub offline mode makes a future
    # change that quietly adds either fail here instead of in a user's run.
    for key in list(env):
        if key.endswith("_API_KEY") or key in {"OPENAI_API_KEY", "HF_TOKEN"}:
            del env[key]
    env.update(
        {
            "HF_HUB_OFFLINE": "1",
            "TRANSFORMERS_OFFLINE": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
    )
    result = subprocess.run(
        [sys.executable, str(EXAMPLES_DIR / name)],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, (
        f"{name} exited {result.returncode}\n"
        f"--- stdout ---\n{result.stdout}\n--- stderr ---\n{result.stderr}"
    )
    return result.stdout


def test_decision_loop_example(tmp_path: Path) -> None:
    """NONE -> REPLAY for a new answer, VERIFY -> REPLAY for a stale one."""
    output = run_example("decision_loop.py", tmp_path)

    assert output.splitlines() == [
        "NONE: Settings > Security",
        "REPLAY: Settings > Security",
        "VERIFY: 200 requests per minute",
        "REPLAY: 200 requests per minute",
    ]
    # The stale stored limit must be checked, never served.
    assert "100 requests per minute" not in output


def test_basic_usage_example(tmp_path: Path) -> None:
    """Each of the four queries gets the decision the example promises."""
    output = run_example("basic_usage.py", tmp_path)

    blocks = re.split(r"\nQuery: ", output)
    # Leading empty chunk before the first "Query:" header.
    assert blocks[0].strip() == ""
    blocks = blocks[1:]
    assert len(blocks) == 4

    decisions = {}
    for block in blocks:
        query, _, _ = block.partition("\n")
        action = re.search(r"^Action: (\w+) \(confidence: [\d.]+\)$", block, re.MULTILINE)
        assert action is not None, f"no Action line for query {query!r}:\n{block}"
        decisions[query] = (action.group(1), block)

    assert {query: action for query, (action, _) in decisions.items()} == {
        "How do I reset my password?": "replay",
        "Give me a one-sentence explanation of password reset": "restore",
        "What is the API rate limit?": "verify",
        "What's the weather today?": "none",
    }

    replay = decisions["How do I reset my password?"][1]
    assert (
        "→ Replay: Go to Settings → Security → Reset Password "
        "and follow the email link." in replay
    )

    restore = decisions["Give me a one-sentence explanation of password reset"][1]
    assert "## Retrieved Memory Context" in restore
    assert "**Prior query:** How do I reset my password?" in restore

    verify = decisions["What is the API rate limit?"][1]
    assert "## Memory Pending Verification" in verify
    assert "**Stored response:** 1000 requests/minute per API key." in verify
    assert "Validate this memory with available tools before reusing" in verify
    # A flagged answer is presented for checking, not replayed as-is.
    assert "→ Replay:" not in verify

    none = decisions["What's the weather today?"][1]
    assert "→ Answer from scratch" in none


def test_examples_readme_lists_every_example() -> None:
    """A new example must be classified in the README, not silently added."""
    readme = (EXAMPLES_DIR / "README.md").read_text(encoding="utf-8")
    missing = [
        path.name
        for path in sorted(EXAMPLES_DIR.glob("*.py"))
        if path.name not in readme
    ]
    assert missing == [], f"examples missing from examples/README.md: {missing}"
