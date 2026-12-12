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
