import json

import pytest

from structure_aware_retrieval.agent.loop import investigate
from structure_aware_retrieval.agent.tools import RESULT_BYTES, SnapshotTools, encoded
from structure_aware_retrieval.indexing import build_index, load_index
from structure_aware_retrieval.relations import extract_graph


@pytest.fixture
def snapshot(tmp_path, sample_repository):
    path = tmp_path / "index.sqlite"
    build_index(sample_repository, path)
    index = load_index(path)
    return SnapshotTools(index, extract_graph(index))


def test_model_can_follow_actual_results(snapshot):
    def decide(messages, deadline):
        observations = json.loads(messages[1]["content"])["observations"]
        if not observations:
            return {"action": "search_code", "arguments_json": '{"query":"calculate_checksum"}'}
        result = observations[-1]["result"]
        if "items" in result:
            hit = next(i for i in result["items"] if i["name"].endswith("calculate_checksum"))
            return {
                "action": "read_code",
                "arguments_json": encoded({"symbol_id": hit["symbol_id"]}),
            }
        evidence = result["evidence"]
        assert "sum(payload)" in evidence["text"]
        return {
            "action": "answered",
            "claims": [{"text": "Sums bytes.", "citations": [evidence["id"]]}],
        }

    events = []
    run = investigate(
        snapshot, "How is checksum computed?", [], decide, lambda *e: events.append(e)
    )
    assert run["status"] == "answered" and len(events) == 4
    assert [e["name"] for e in run["events"]] == ["search_code", "read_code"]


def test_contracts_and_boundaries(snapshot):
    sym = next(s for s in snapshot.symbols.values() if s.name == "calculate_checksum")
    for name, args in [
        ("read_code", {"path": "../secret"}),
        ("search_code", {"query": " "}),
        ("read_code", {"symbol_id": sym.id, "end_line": 9999}),
        ("related_symbols", {"symbol_id": "0" * 64}),
    ]:
        assert not snapshot.execute(name, args)["ok"]
    result = snapshot.execute("related_symbols", {"symbol_id": sym.id})
    assert result["items"] and len(encoded(result).encode()) <= RESULT_BYTES
    run = investigate(
        snapshot,
        "missing",
        [],
        lambda *_: {"action": "search_code", "arguments_json": '{"query":"neverpresent"}'},
        lambda *_: None,
    )
    assert run["status"] == "no_progress"
    run = investigate(
        snapshot,
        "missing",
        [],
        lambda *_: {"action": "answered", "claims": [{"text": "fiction", "citations": ["S1"]}]},
        lambda *_: None,
    )
    assert run["status"] == "invalid_answer"
    reply = {"action": "answered", "arguments_json": "{}", "message": "I read code.", "claims": []}
    run = investigate(snapshot, "hi", [], lambda *_: reply, lambda *_: None)
    assert run["status"] == "replied" and run["answer"] == {"message": "I read code."}


def test_native_provider_returns_bound_tool_output():
    from structure_aware_retrieval.agent.provider import AgentModel

    adapter = AgentModel("test")
    messages = [
        {"role": "system", "content": "test"},
        {
            "role": "user",
            "content": encoded(
                {
                    "question": "x",
                    "history": [],
                    "observations": [
                        {
                            "call_id": "call_1",
                            "name": "search_code",
                            "arguments": {"query": "x"},
                            "result": {"ok": True, "items": []},
                        }
                    ],
                }
            ),
        },
    ]
    payload = adapter.request_payload(messages)
    assert {t["name"] for t in payload["tools"]} == {"search_code", "read_code", "related_symbols"}
    assert payload["input"][-1]["type"] == "function_call_output"
    assert payload["input"][-1]["call_id"] == payload["input"][-2]["call_id"] == "call_1"
    reply = adapter.parse_response(
        {
            "status": "completed",
            "model": "test",
            "output": [
                {
                    "type": "function_call",
                    "name": "search_code",
                    "arguments": '{"query":"x"}',
                    "call_id": "call_1",
                    "status": "completed",
                }
            ],
        },
        "req_1",
    )
    assert json.loads(reply.text)["action"] == "search_code"


def test_tool_error_feedback_can_lead_to_clarification(snapshot, monkeypatch):
    def broken(query, *, top_k):
        raise RuntimeError("internal diagnostic")

    monkeypatch.setattr(snapshot.searcher, "search", broken)

    def decide(messages, deadline):
        observations = json.loads(messages[-1]["content"])["observations"]
        if not observations:
            return {"action": "read_code", "arguments_json": '{"path":".."}'}
        if len(observations) == 1:
            assert observations[0]["result"]["error"] == "invalid_arguments"
            return {"action": "search_code", "arguments_json": '{"query":"timeout"}'}
        assert observations[-1]["result"]["error"] == "tool_failed"
        return {"action": "clarify", "message": "Which module contains the timeout?"}

    result = investigate(snapshot, "timeout?", [], decide, lambda *_: None)
    assert result["status"] == "clarify" and result["calls"] == 3
    assert result["answer"]["message"].endswith("?")
    result = investigate(
        snapshot,
        "timeout?",
        [],
        lambda *_: pytest.fail("unexpected dispatch"),
        lambda *_: None,
        deadline=0,
    )
    assert result["status"] == "timed_out" and result["calls"] == 0
