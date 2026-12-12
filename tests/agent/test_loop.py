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
