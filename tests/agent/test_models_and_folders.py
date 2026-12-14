import json
from types import SimpleNamespace
from uuid import uuid4

import pytest

from structure_aware_retrieval.agent import catalog, sessions
from structure_aware_retrieval.agent.provider import FINAL_TOOL, ClaudeAgentModel
from structure_aware_retrieval.qa.provider import ModelProviderError
from structure_aware_retrieval.workbench.importing import import_repository
from structure_aware_retrieval.workbench.preparation import prepare_repository
from structure_aware_retrieval.workbench.storage import read_json, safe_path


@pytest.fixture(autouse=True)
def clean_keys(monkeypatch):
    for name in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(catalog, "_keys", {})
    monkeypatch.setattr(catalog, "_live", {})
    monkeypatch.setattr(catalog, "browser_keys_enabled", True)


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


def test_runtime_key_is_masked_and_never_listed():
    secret = "sk-ant-test-0123456789abcd"
    status = catalog.set_key("anthropic", secret)
    assert status["anthropic"] == {
        "label": "Anthropic",
        "configured": True,
        "source": "browser",
        "hint": "…abcd",
    }
    assert secret not in json.dumps([catalog.key_status(), catalog.models()])
    assert catalog.api_key("anthropic") == secret
    assert catalog.set_key("anthropic", "")["anthropic"]["configured"] is False
    with pytest.raises(ValueError):
        catalog.set_key("anthropic", "short")
    with pytest.raises(ValueError):
        catalog.set_key("gemini", secret)


def test_refresh_adds_live_models_without_prices(monkeypatch):
    catalog.set_key("anthropic", "sk-ant-test-0123456789abcd")
    monkeypatch.setattr(
        catalog, "_list_claude", lambda key, timeout: [{"id": "claude-new-1", "label": "New"}]
    )
    result = catalog.refresh()
    entry = catalog.find("claude-new-1")
    assert result["errors"] == {} and entry["pricing"] is None and entry["live"] is True
    plan = sessions.plan(2, "claude-new-1")
    assert plan["provider"] == "anthropic" and plan["estimated_usd"] is None
    with pytest.raises(ValueError, match="model list"):
        catalog.find("claude-unknown-9")


def test_claude_turn_requires_key_and_confirmation(prepared):
    ws, p = prepared
    paid = p | {"mode": "live", "model": "claude-opus-5-5", "confirm": True}
    estimate = sessions.plan(sessions.MAX_CALLS, "claude-opus-5-5")["estimated_usd"]
    approved = paid | {"confirmed_model": "claude-opus-5-5", "budget_usd": estimate}
    with pytest.raises(ValueError, match="anthropic API key"):
        sessions.claim(ws, approved)
    catalog.set_key("anthropic", "sk-ant-test-0123456789abcd")
    with pytest.raises(ValueError, match="exact model"):
        sessions.claim(ws, approved | {"confirmed_model": sessions.GENERATION_MODEL})
    turn = sessions.claim(ws, approved)
    saved = read_json(ws, sessions.turn_path(p["session_id"], p["turn_id"]))
    assert turn["mode"] == "live" and saved["plan"]["model"] == "claude-opus-5-5"
    assert "sk-ant" not in json.dumps(saved)


def test_claude_adapter_maps_tool_calls_and_final_answer():
    adapter = ClaudeAgentModel("claude-opus-5-5", "unused")
    messages = [{"role": "system", "content": "s"}, {"role": "user", "content": "{}"}]
    payload = adapter.request_payload(messages)
    assert [t["name"] for t in payload["tools"]][-1] == FINAL_TOOL
    assert payload["tool_choice"]["type"] == "auto" and payload["fallbacks"] == "default"
    usage = SimpleNamespace(input_tokens=10, output_tokens=5, cache_read_input_tokens=0)

    def response(block):
        return SimpleNamespace(
            stop_reason="tool_use", content=[block], usage=usage, model="claude-opus-5-5", id="m1"
        )

    search = SimpleNamespace(type="tool_use", name="search_code", input={"query": "x"}, id="tu_1")
    decision = json.loads(adapter.parse_response(response(search)).text)
    assert decision == {
        "action": "search_code",
        "arguments_json": '{"query":"x"}',
        "call_id": "tu_1",
    }
    final = SimpleNamespace(
        type="tool_use",
        name=FINAL_TOOL,
        input={"action": "clarify", "message": "Which file?", "claims": []},
        id="tu_2",
    )
    parsed = adapter.parse_response(response(final))
    assert json.loads(parsed.text)["action"] == "clarify"
    assert parsed.usage["total_tokens"] == 15
    text = SimpleNamespace(type="text", text="hello")
    with pytest.raises(ModelProviderError, match="exactly one tool"):
        adapter.parse_response(response(text))


def test_folders_assign_and_delete_session(prepared):
    ws, p = prepared
    sid = p["session_id"]
    data = sessions.update_folders(ws, {"op": "create", "name": "  Interview  "})
    fid = data["folders"][0]["id"]
    assert data["folders"][0]["name"] == "Interview"
    data = sessions.update_folders(ws, {"op": "assign", "session_id": sid, "folder_id": fid})
    assert data["assignments"] == {sid: fid}
    data = sessions.update_folders(ws, {"op": "rename", "folder_id": fid, "name": "Prep"})
    assert data["folders"][0]["name"] == "Prep"
    with pytest.raises(ValueError):
        sessions.update_folders(ws, {"op": "create", "name": " "})
    with pytest.raises(FileExistsError):
        sessions.delete_session(ws, sid, active=(sid, uuid4().hex))
    sessions.delete_session(ws, sid)
    assert not safe_path(ws, sessions.session_path(sid)).exists()
    assert sessions.read_folders(ws)["assignments"] == {}
    assert all(s["session_id"] != sid for s in sessions.list_sessions(ws))
    with pytest.raises(FileNotFoundError):
        sessions.delete_session(ws, sid)
    other = sessions.create_session(ws, p["repository_id"])["session_id"]
    sessions.update_folders(ws, {"op": "assign", "session_id": other, "folder_id": fid})
    data = sessions.update_folders(ws, {"op": "delete", "folder_id": fid})
    assert data == {"folders": [], "assignments": {}}


def test_browser_keys_are_off_by_default(monkeypatch):
    catalog.allow_browser_keys(False)
    with pytest.raises(PermissionError, match="allow-browser-keys"):
        catalog.set_key("anthropic", "sk-ant-test-0123456789abcd")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-env-0123456789wxyz")
    assert catalog.key_status()["anthropic"]["source"] == "environment"
    catalog.allow_browser_keys(True)
    catalog.set_key("anthropic", "sk-ant-test-0123456789abcd")
    catalog.allow_browser_keys(False)
    assert catalog.api_key("anthropic") == "sk-ant-env-0123456789wxyz"


def test_repository_display_name_round_trip(prepared):
    from structure_aware_retrieval.workbench.jobs import rename_repository, repositories

    ws, p = prepared
    repo = p["repository_id"]
    assert rename_repository(ws, repo, "  支付服务  ")["display_name"] == "支付服务"
    assert repositories(ws)[0]["display_name"] == "支付服务"
    assert rename_repository(ws, repo, "")["display_name"] is None
    with pytest.raises(FileNotFoundError):
        rename_repository(ws, "0" * 64, "x")
    with pytest.raises(ValueError):
        rename_repository(ws, repo, "x" * 61)


def test_delete_repository_removes_snapshot_resources_and_conversations(prepared, tmp_path):
    from structure_aware_retrieval.workbench.jobs import Jobs, rename_repository, repositories

    ws, p = prepared
    repo = p["repository_id"]
    rename_repository(ws, repo, "demo")
    manager = Jobs(ws, tmp_path / "models")
    manager.agent_turn = (p["session_id"], p["turn_id"])
    with pytest.raises(FileExistsError):
        manager.delete_repository(repo)
    manager.agent_turn = None
    assert manager.delete_repository(repo) == {"deleted": repo, "conversations": 1}
    assert repositories(ws) == []
    assert sessions.list_sessions(ws) == []
    assert not (ws / "resources" / repo).exists()
    with pytest.raises(FileNotFoundError):
        manager.delete_repository(repo)
    with pytest.raises(ValueError):
        manager.delete_repository("../x")


def test_models_are_listed_once_per_key(monkeypatch):
    calls = []
    monkeypatch.setattr(catalog, "_auto", set())
    monkeypatch.setattr(catalog, "refresh", lambda timeout=15: calls.append(1) or {"errors": {}})
    assert catalog.refresh_once() == {}
    assert calls == []  # No key, no network request.
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-0123456789abcd")
    catalog.refresh_once()
    catalog.refresh_once()
    assert calls == [1]
    assert not any("0123456789abcd" in tag for tag in catalog._auto)


def test_openai_list_drops_models_without_tool_calls():
    kept = [
        name
        for name in (
            "gpt-live-1",
            "gpt-live-1.1",
            "gpt-realtime",
            "gpt-6.1-sol-healthcare",
            "gpt-6.1-sol",
            "gpt-5.5-pro",
        )
        if catalog._OPENAI_CHAT.match(name) and not catalog._OPENAI_SKIP.search(name)
    ]
    assert kept == ["gpt-6.1-sol", "gpt-5.5-pro"]


def test_rejected_request_is_reported_not_unknown(prepared):
    from structure_aware_retrieval.qa.provider import ModelProviderError

    ws, p = prepared
    catalog.set_key("anthropic", "sk-ant-test-0123456789abcd")
    estimate = sessions.plan(sessions.MAX_CALLS, "claude-opus-5-5")["estimated_usd"]
    sessions.claim(
        ws,
        p
        | {
            "mode": "live",
            "model": "claude-opus-5-5",
            "confirm": True,
            "confirmed_model": "claude-opus-5-5",
            "budget_usd": estimate,
        },
    )

    class Rejecting:
        def request_payload(self, messages):
            return {"messages": messages}

        def complete(self, messages):
            raise ModelProviderError(
                "OpenAI request failed (HTTP 400). Provider message: unsupported parameter",
                response_metadata={"usage": None, "raw_response": None, "http_status": 400},
            )

    turn = sessions.execute(ws, p["session_id"], p["turn_id"], lambda: False, model=Rejecting())
    assert turn["status"] == "provider_error"
    assert turn["requests"][0]["state"] == "rejected"
    assert "unsupported parameter" in turn["error"]
    assert turn["api_calls"] == 1


def test_reasoning_effort_matches_each_model_family():
    assert sessions.reasoning_effort(sessions.GENERATION_MODEL) == "none"
    assert sessions.reasoning_effort("gpt-6.3-astra") == "low"
    assert sessions.reasoning_effort("gpt-5.5") == "low"
    assert sessions.reasoning_effort("gpt-4o-mini") is None
    assert sessions.reasoning_effort("gpt-4.1") is None


def test_effort_options_and_claim_validation(prepared):
    assert catalog.effort_options("openai", "gpt-6.3-astra")[0] == "low"
    assert "none" in catalog.effort_options("openai", "gpt-5.5")
    assert catalog.effort_options("openai", "gpt-4o") == []
    assert catalog.effort_options("anthropic", "claude-haiku-4-5") == []
    assert ClaudeAgentModel("claude-opus-5-5", "k", effort="high").request_payload(
        [{"role": "user", "content": "{}"}]
    )["output_config"] == {"effort": "high"}
    ws, p = prepared
    catalog.set_key("anthropic", "sk-ant-test-0123456789abcd")
    estimate = sessions.plan(sessions.MAX_CALLS, "claude-opus-5-5")["estimated_usd"]
    paid = p | {
        "mode": "live",
        "model": "claude-opus-5-5",
        "confirm": True,
        "confirmed_model": "claude-opus-5-5",
        "budget_usd": estimate,
    }
    with pytest.raises(ValueError, match="reasoning effort"):
        sessions.claim(ws, paid | {"effort": "none"})
    assert sessions.claim(ws, paid | {"effort": "max"})["plan"]["effort"] == "max"


def test_openai_prices_cover_dated_snapshots_only_when_listed():
    assert catalog.openai_price("gpt-6.3-astra")["output_per_million"] == 40.00
    assert catalog.openai_price("gpt-5.5-2026-04-23")["input_per_million"] == 5.00
    assert catalog.openai_price("gpt-9-unknown") is None


def test_claude_tool_schemas_have_no_unsupported_constraints():
    payload = ClaudeAgentModel("claude-haiku-4-5", "k").request_payload(
        [{"role": "user", "content": "{}"}]
    )
    text = json.dumps(payload["tools"])
    for keyword in ("minimum", "maximum", "minLength", "maxLength", "pattern"):
        assert f'"{keyword}"' not in text


def test_last_decision_offers_only_the_final_answer():
    from structure_aware_retrieval.agent.provider import AgentModel

    def messages(remaining):
        data = {
            "question": "q",
            "history": [],
            "observations": [],
            "remaining_decisions": remaining,
        }
        return [{"role": "system", "content": "s"}, {"role": "user", "content": json.dumps(data)}]

    claude = ClaudeAgentModel("claude-haiku-4-5", "k")
    assert len(claude.request_payload(messages(2))["tools"]) == 4
    assert [t["name"] for t in claude.request_payload(messages(1))["tools"]] == [FINAL_TOOL]
    gpt = AgentModel(model="gpt-5.5", output_schema={"type": "object"}, schema_name="d")
    assert gpt.request_payload(messages(2))["tools"]
    assert "tools" not in gpt.request_payload(messages(1))
