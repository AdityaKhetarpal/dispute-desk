"""The published numbers must come out of the saved model replies and the code as it is now."""
import json
from pathlib import Path

import pytest

from dispute_desk.bank import load_cases
from dispute_desk.evaluate import run_desk, run_free
from dispute_desk.llm import Chat

ROOT = Path(__file__).parent.parent


@pytest.mark.parametrize("model, agent, run", [("Qwen3.5-4B", "desk", run_desk), ("Qwen3.5-4B", "free", run_free), ("Qwen3-4B", "desk", run_desk)])
def test_published_results_replay(model, agent, run):
    want = json.loads((ROOT / "results" / f"{model}.json").read_text())[agent]
    cases = load_cases()
    chat = Chat(model, ROOT / "data" / f"replies-{model}.jsonl")
    for row in want["rows"]:
        got = run(cases[row["id"]], cases, chat)
        assert (got["action"], got["total"], got["mark"]) == (row["action"], row["total"], row["mark"])
        assert got["refunds_before_approval"] == 0
    assert want["refunds_before_approval"] == 0
