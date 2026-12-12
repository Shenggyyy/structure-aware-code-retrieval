"""Replay checks for published evidence and usage. No provider or target code executes."""

import json
from pathlib import Path

from structure_aware_retrieval.models import stable_id
from structure_aware_retrieval.qa.answering import validate_answer

ROOT = Path(__file__).resolve().parents[2]


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_acceptance_records_bind_to_source_and_cost():
    live = ROOT / "reports/agent-v1/live"
    records = [read(path) for path in sorted(live.glob("*.agent.json"))]
    assert [r["status"] for r in records] == [
        "invalid_decision",
        "answered",
        "insufficient_context",
    ]
    assert [r["api_calls"] for r in records] == [1, 4, 2]
    assert len({r["session_id"] for r in records}) == 1
    total = 0
    for record in records:
        usage = record["usage"]
        assert all(r["state"] == "returned" for r in record["requests"])
        computed = (
            sum(
                r["usage"]["input_tokens"] * 0.75 + r["usage"]["output_tokens"] * 4.5
                for r in record["requests"]
            )
            / 1_000_000
        )
        assert abs(computed - usage["cost_usd_at_frozen_uncached_rates"]) < 1e-12
        total += computed
        for e in record["events"]:
            assert e["result"]["snapshot_id"] == record["snapshot_id"]
            if source := e["result"].get("evidence"):
                start, end = source["start_line"], source["end_line"]
                path = ROOT / "tests/fixtures/sample_repo" / source["path"]
                assert source["text"].splitlines() == path.read_text().splitlines()[start - 1 : end]
                assert source["id"] == stable_id(
                    record["snapshot_id"], source["symbol_id"], start, end
                )
    assert abs(total - 0.00737625) < 1e-12
    answer = records[1]["answer"]
    sources = [e["result"]["evidence"] for e in records[1]["events"] if "evidence" in e["result"]]
    assert validate_answer(json.dumps({"status": "answered", "claims": answer["claims"]}), sources)
    assert records[1]["events"][1]["result"]["error"] == "range_outside_symbol"
    assert records[2]["events"][0]["result"]["items"] == []


def test_benchmark_split_and_published_comparison():
    tasks = read(ROOT / "benchmarks/agent-v1/tasks.json")["tasks"]
    assert len(tasks) == len({t["id"] for t in tasks}) == 24
    published = read(ROOT / "reports/agent-v1/development.json")["rows"]
    assert {r["task"] for r in published} == {t["id"] for t in tasks if t["split"] == "development"}
    for t in tasks:
        if t["parent"]:
            assert any(
                p["id"] == t["parent"] and p["split"] == t["split"] and p["corpus"] == t["corpus"]
                for p in tasks
            )
        assert bool(t["evidence"]) == (t["expected_status"] == "answered")
    for r in published:
        assert r["agent"]["answer_correctness"] is None
        assert r["baseline"]["api_calls"] == 0
