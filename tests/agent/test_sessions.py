from uuid import uuid4

import pytest

from structure_aware_retrieval.agent import sessions
from structure_aware_retrieval.workbench.importing import import_repository
from structure_aware_retrieval.workbench.preparation import prepare_repository
from structure_aware_retrieval.workbench.storage import read_json


@pytest.fixture
def prepared(tmp_path, sample_repository):
    ws = tmp_path / "w"
    repo = import_repository(str(sample_repository), ws)["repository_id"]
    prepare_repository(ws, repo, model_cache=tmp_path / "no_weights")
    session = sessions.create_session(ws, repo)
    return ws, {
        "repository_id": repo,
        "session_id": session["session_id"],
        "turn_id": uuid4().hex,
        "question": "calculate_checksum",
    }


def test_history_bound_to_session_and_no_repeat(prepared):
    ws, p = prepared
    sessions.claim(ws, p)
    tid = p["turn_id"]
    sid = p["session_id"]
    t = sessions.execute(ws, sid, tid, lambda: False)
    assert t["status"] == "answered" and t["api_calls"] == 0
    with pytest.raises(FileExistsError):
        sessions.claim(ws, p)
    with pytest.raises(FileExistsError):
        sessions.execute(ws, sid, tid, lambda: False)
    q = p | {"turn_id": uuid4().hex, "question": "Which test is related?"}
    sessions.claim(ws, q)
    follow = sessions.execute(ws, sid, q["turn_id"], lambda: False)
    assert follow["events"][0]["name"] == "related_symbols" and follow["status"] == "answered"
    assert len(sessions.session_detail(ws, sid)["turns"]) == 2
    other = sessions.create_session(ws, p["repository_id"])
    assert sessions.history(ws, other["session_id"]) == []
    with pytest.raises(ValueError, match="switching"):
        sessions.claim(ws, q | {"repository_id": "0" * 64})


def test_unknown_survives_restart(prepared, monkeypatch):
    ws, p = prepared
    monkeypatch.setenv("OPENAI_API_KEY", "test-placeholder")
    paid = p | {"mode": "openai", "budget_usd": 1, "confirmed_model": sessions.GENERATION_MODEL}
    with pytest.raises(ValueError, match="Confirm"):
        sessions.claim(ws, paid)
    t = sessions.claim(ws, paid | {"confirm": True})
    t.update(status="running", requests=[{"state": "started", "id": "example"}])
    sessions.save(ws, t)
    sessions.recover(ws)
    saved = read_json(ws, sessions.turn_path(t["session_id"], t["turn_id"]))
    assert saved["status"] == saved["requests"][0]["state"] == "outcome_unknown"
    assert saved["api_calls"] == 1 and saved["usage"]["cost_usd_at_frozen_uncached_rates"] is None


def test_timeout_while_request_in_flight_preserves_unknown(prepared, monkeypatch):
    import threading

    from structure_aware_retrieval.agent.demo import DemoModel

    ws, p = prepared
    gate = threading.Event()
    entered = threading.Event()

    class SlowModel:
        def complete(self, messages):
            entered.set()
            gate.wait(5)
            return DemoModel().complete(messages)

    monkeypatch.setenv("OPENAI_API_KEY", "test-placeholder")
    sessions.claim(
        ws,
        p
        | {
            "mode": "openai",
            "budget_usd": 1,
            "confirmed_model": sessions.GENERATION_MODEL,
            "confirm": True,
        },
    )
    try:
        t = sessions.execute(ws, p["session_id"], p["turn_id"], entered.is_set, model=SlowModel())
    finally:
        gate.set()
    assert t["status"] == "cancelled" and len(t["requests"]) == 1
    assert t["requests"][0]["state"] == "outcome_unknown"
    assert t["usage"]["cost_usd_at_frozen_uncached_rates"] is None


def test_budget_limits_and_model_failure(prepared, monkeypatch):
    ws, p = prepared
    monkeypatch.setenv("OPENAI_API_KEY", "test-placeholder")
    paid = p | {"mode": "openai", "confirmed_model": sessions.GENERATION_MODEL, "confirm": True}
    with pytest.raises(ValueError, match="Budget"):
        sessions.claim(ws, paid | {"budget_usd": 0.001})
    sessions.claim(ws, p | {"max_calls": 1})
    t = sessions.execute(ws, p["session_id"], p["turn_id"], lambda: False)
    assert t["status"] == "step_limit" and len(t["requests"]) == 1
    q = paid | {"turn_id": uuid4().hex, "budget_usd": 1}
    sessions.claim(ws, q)

    class Broken:
        def complete(self, messages):
            raise TimeoutError

    t = sessions.execute(ws, q["session_id"], q["turn_id"], lambda: False, model=Broken())
    assert t["status"] == "outcome_unknown" and t["api_calls"] == 1
    assert t["usage"]["tokens"]["input_tokens"] is None


def test_oversize_payload_never_starts_model_request(prepared, monkeypatch):
    ws, p = prepared
    sessions.claim(ws, p)
    monkeypatch.setattr(sessions, "estimate_input_tokens", lambda _: sessions.INPUT_LIMIT + 1)
    t = sessions.execute(ws, p["session_id"], p["turn_id"], lambda: False)
    assert t["status"] == "budget_exhausted" and t["requests"] == []
