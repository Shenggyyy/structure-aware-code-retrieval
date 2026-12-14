"""Turn archives and at-most-once dispatch under the workbench's exclusive workspace lock."""

import json
import re
import shutil
import time
from collections.abc import Callable
from concurrent.futures import Future
from pathlib import Path
from threading import Thread
from uuid import uuid4

from structure_aware_retrieval.agent import catalog
from structure_aware_retrieval.agent.demo import DemoModel
from structure_aware_retrieval.agent.loop import (
    MAX_CALLS,
    SCHEMA,
    TURN_SECONDS,
    VERSION,
    investigate,
)
from structure_aware_retrieval.agent.provider import AgentModel, ClaudeAgentModel
from structure_aware_retrieval.agent.tools import SnapshotTools, encoded
from structure_aware_retrieval.models import stable_id
from structure_aware_retrieval.qa.assessment_plan import estimate_input_tokens
from structure_aware_retrieval.qa.execution import _usage
from structure_aware_retrieval.qa.provider import ModelProviderError
from structure_aware_retrieval.workbench.comparison import _now
from structure_aware_retrieval.workbench.generation import (
    GENERATION_MODEL,
    PRICING,
    SETTINGS,
    check_model_budget,
    mark_request_started,
)
from structure_aware_retrieval.workbench.preparation import load_preparation
from structure_aware_retrieval.workbench.storage import read_json, safe_path, write_json

ROOT = "agent-v1"
INPUT_LIMIT = 26000


CLAUDE_OUTPUT_LIMIT = 8000
LIVE_MODES = {"live", "openai"}


def plan(limit=MAX_CALLS, model=GENERATION_MODEL):
    if type(limit) is not int or not 1 <= limit <= MAX_CALLS:
        raise ValueError("Invalid request limit")
    entry = catalog.find(model or GENERATION_MODEL)
    output = SETTINGS["max_output_tokens"] if entry["provider"] == "openai" else CLAUDE_OUTPUT_LIMIT
    pricing = entry["pricing"]
    estimate = None
    if pricing:
        reserve = (
            INPUT_LIMIT * pricing["input_per_million"] + output * pricing["output_per_million"]
        ) / 1e6
        estimate = round(reserve * limit, 8)
    return {
        "version": VERSION,
        "model": entry["id"],
        "provider": entry["provider"],
        "max_calls": limit,
        "retries": 0,
        "input_limit": INPUT_LIMIT,
        "output_limit": output,
        "pricing": pricing,
        "estimated_usd": estimate,
    }


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{32}", value):
        raise ValueError("Invalid session or turn ID")
    return value


def session_path(sid):
    return f"{ROOT}/{identifier(sid)}"


def create_session(workspace: Path, repository_id: str):
    prep = load_preparation(workspace, repository_id)
    if not prep.get("graph") or not prep.get("index"):
        raise ValueError("Prepare the index and graph before starting a session")
    sid = uuid4().hex
    session = {
        "version": VERSION,
        "session_id": sid,
        "repository_id": repository_id,
        "snapshot_id": prep["snapshot_id"],
        "created_at": _now(),
    }
    write_json(workspace, session_path(sid) + "/session.json", session)
    return session


def read_session(workspace, sid):
    session = read_json(workspace, session_path(sid) + "/session.json")
    if session.get("version") != VERSION or session.get("session_id") != sid:
        raise ValueError("Invalid session binding")
    return session


def list_sessions(workspace):
    directory = safe_path(workspace, ROOT)
    if not directory.exists():
        return []
    rows = []
    for folder in directory.iterdir():
        if re.fullmatch("[0-9a-f]{32}", folder.name):
            try:
                rows.append(read_session(workspace, folder.name))
            except (OSError, ValueError):
                rows.append({"session_id": folder.name, "status": "unreadable"})
    return sorted(rows, key=lambda s: s.get("created_at", ""), reverse=True)


ZERO = {"input_per_million": 0, "output_per_million": 0}
FOLDERS = f"{ROOT}/folders.json"


def delete_session(workspace, sid, active=None):
    identifier(sid)
    if active and active[0] == sid:
        raise FileExistsError("Stop the running turn before deleting this conversation")
    directory = safe_path(workspace, session_path(sid))
    if not directory.exists():
        raise FileNotFoundError("Conversation not found")
    shutil.rmtree(directory)
    data = read_folders(workspace)
    data["assignments"].pop(sid, None)
    write_json(workspace, FOLDERS, data)
    return {"deleted": sid}


def read_folders(workspace):
    if not safe_path(workspace, FOLDERS).exists():
        return {"folders": [], "assignments": {}}
    data = read_json(workspace, FOLDERS)
    folders = [
        f
        for f in data.get("folders", [])
        if isinstance(f, dict)
        and re.fullmatch("[0-9a-f]{32}", str(f.get("id")))
        and isinstance(f.get("name"), str)
    ]
    ids = {f["id"] for f in folders}
    assignments = {
        k: v
        for k, v in (data.get("assignments") or {}).items()
        if re.fullmatch("[0-9a-f]{32}", k) and v in ids
    }
    return {"folders": folders, "assignments": assignments}


def _folder_name(name):
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 60:
        raise ValueError("Folder names must contain 1 to 60 characters")
    return name.strip()


def update_folders(workspace, payload):
    """Apply one folder operation: create, rename, delete, or assign a conversation."""
    data = read_folders(workspace)
    op = payload.get("op")
    if op == "create":
        if len(data["folders"]) >= 50:
            raise ValueError("Too many folders")
        data["folders"].append({"id": uuid4().hex, "name": _folder_name(payload.get("name"))})
    elif op in {"rename", "delete"}:
        fid = identifier(payload.get("folder_id"))
        folder = next((f for f in data["folders"] if f["id"] == fid), None)
        if folder is None:
            raise FileNotFoundError("Folder not found")
        if op == "rename":
            folder["name"] = _folder_name(payload.get("name"))
        else:
            # Conversations in a deleted folder move back to the unfiled list.
            data["folders"].remove(folder)
            data["assignments"] = {k: v for k, v in data["assignments"].items() if v != fid}
    elif op == "assign":
        sid = identifier(payload.get("session_id"))
        read_session(workspace, sid)
        fid = payload.get("folder_id")
        if fid is None:
            data["assignments"].pop(sid, None)
        else:
            if identifier(fid) not in {f["id"] for f in data["folders"]}:
                raise FileNotFoundError("Folder not found")
            data["assignments"][sid] = fid
    else:
        raise ValueError("Unknown folder operation")
    write_json(workspace, FOLDERS, data)
    return data


def turn_path(sid, tid):
    return f"{session_path(sid)}/turns/{identifier(tid)}.json"


def read_turn(workspace, sid, tid):
    session = read_session(workspace, sid)
    turn = read_json(workspace, turn_path(sid, tid))
    if turn.get("turn_id") != tid or any(
        turn.get(k) != session.get(k)
        for k in ("version", "session_id", "snapshot_id", "repository_id")
    ):
        raise ValueError("Invalid turn binding")
    return turn


def turns(workspace, sid):
    directory = safe_path(workspace, session_path(sid) + "/turns")
    if not directory.exists():
        return []
    records = [read_turn(workspace, sid, p.stem) for p in directory.glob("*.json")]
    return sorted(records, key=lambda r: r["created_at"])


def session_detail(workspace, sid):
    session = read_session(workspace, sid)
    return session | {
        "turns": [
            {k: r[k] for k in ("turn_id", "question", "status", "created_at")}
            for r in turns(workspace, sid)
        ]
    }


def reasoning_effort(model):
    """The cheapest reasoning setting each OpenAI family accepts.

    The pinned model keeps its frozen "none". Newer models (e.g. gpt-6.x) reject "none"
    and accept "low" upward; GPT-4o and GPT-4.1 take no reasoning parameter at all.
    """
    if model == GENERATION_MODEL:
        return SETTINGS["reasoning_effort"]
    if re.match(r"gpt-4(o|\.1)(-|$)", model):
        return None
    return "low"


def save(workspace, turn):
    paid = turn["mode"] != "offline_fixture"
    rows = [
        {"result": {"model_called": True, "provider": {"usage": r.get("usage")}}}
        for r in turn["requests"]
        if paid and r["state"] == "returned"
    ]
    unknown = sum(paid and r["state"] in {"started", "outcome_unknown"} for r in turn["requests"])
    pricing = turn["plan"].get("pricing", PRICING)
    turn["usage"] = _usage(rows, unknown, pricing) if pricing else _usage(rows, unknown, ZERO)
    if not pricing:
        turn["usage"]["cost_usd_at_frozen_uncached_rates"] = None
        turn["usage"]["cost_note"] = "No list price is recorded for this model."
    rejected = sum(paid and r["state"] == "rejected" for r in turn["requests"])
    turn["api_calls"] = len(rows) + unknown + rejected
    write_json(workspace, turn_path(turn["session_id"], turn["turn_id"]), turn)


def claim(workspace, payload):
    sid, tid = identifier(payload.get("session_id")), identifier(payload.get("turn_id"))
    session = read_session(workspace, sid)
    if session["repository_id"] != payload.get("repository_id"):
        raise ValueError("Select a new session when switching repositories")
    if safe_path(workspace, turn_path(sid, tid)).exists():
        raise FileExistsError("Turn already claimed")
    question = payload.get("question")
    if not isinstance(question, str) or not question.strip() or len(question.encode()) > 4000:
        raise ValueError("Question must contain 1 to 4000 UTF-8 bytes")
    mode = payload.get("mode", "offline_fixture")
    model = payload.get("model") or GENERATION_MODEL
    settings = plan(payload.get("max_calls", MAX_CALLS), model)
    effort = payload.get("effort") or None
    if effort is not None:
        provider = settings.get("provider") or "openai"
        if effort not in catalog.effort_options(provider, model):
            raise ValueError("This model does not accept that reasoning effort")
    settings["effort"] = effort
    if mode in LIVE_MODES:
        mode = "live"
        if payload.get("confirm") is not True:
            raise ValueError("Confirm this paid turn explicitly")
        check_model_budget(
            payload.get("confirmed_model"),
            settings["model"],
            payload.get("budget_usd"),
            settings["estimated_usd"] if settings["estimated_usd"] is not None else 0,
        )
        if not catalog.api_key(settings["provider"]):
            raise ValueError(f"Add a {settings['provider']} API key before starting a paid turn")
    elif mode != "offline_fixture":
        raise ValueError("Invalid decision mode")
    turn = session | {
        "turn_id": tid,
        "question": question,
        "mode": mode,
        "plan": settings,
        "budget_usd": payload.get("budget_usd") if mode == "live" else 0,
        "created_at": _now(),
        "status": "queued",
        "events": [],
        "requests": [],
        "answer": None,
    }
    save(workspace, turn)
    return turn


def interrupt(workspace, turn):
    for request in turn["requests"]:
        if request["state"] == "started":
            request["state"] = "outcome_unknown"
    if turn["events"] and turn["events"][-1]["status"] == "started":
        turn["events"][-1]["status"] = "interrupted"
    turn.update(
        status="outcome_unknown"
        if any(r["state"] == "outcome_unknown" for r in turn["requests"])
        else "interrupted",
        finished_at=_now(),
    )
    save(workspace, turn)


def recover(workspace):
    for session in list_sessions(workspace):
        sid = session["session_id"]
        if session.get("status") == "unreadable":
            continue
        directory = safe_path(workspace, session_path(sid) + "/turns")
        for path in directory.glob("*.json"):
            try:
                turn = read_turn(workspace, sid, path.stem)
                if turn["status"] in {"running", "queued"}:
                    interrupt(workspace, turn)
            except (KeyError, ValueError, OSError, TypeError):
                # Preserve damaged bytes and continue recovering independent turns.
                continue


def history(workspace, sid):
    records = turns(workspace, sid)
    entries = []
    for r in [r for r in records if r["status"] not in {"queued", "running"}][-3:]:
        answer = {k: v for k, v in (r["answer"] or {}).items() if k != "sources"}
        entries.append({"question": r["question"], "status": r["status"], "answer": answer})
        entries.extend(
            {"turn_id": r["turn_id"], "result": event["result"]}
            for event in r["events"]
            if "evidence" in event.get("result", {})
        )
    return entries


class TurnStopped(Exception):
    pass


def bounded_response(model, messages, deadline, stopped):
    # A transport blocked in a socket read cannot be safely retried or killed.
    # The daemon owns only the response future, never the archive or next graph step.
    future = Future()

    def send():
        try:
            future.set_result(model.complete(messages))
        except Exception as exc:
            future.set_exception(exc)

    Thread(target=send, daemon=True).start()
    while not future.done():
        if stopped() or time.monotonic() >= deadline:
            raise TurnStopped("cancelled" if stopped() else "timed_out")
        try:
            return future.result(timeout=min(0.1, max(0, deadline - time.monotonic())))
        except TimeoutError:
            if future.done():
                return future.result()
    return future.result()


def execute(workspace, sid, tid, stopped: Callable, *, model=None):
    turn = read_turn(workspace, sid, tid)
    if turn["status"] != "queued":
        raise FileExistsError("Turn was already started")
    started = time.monotonic()
    deadline = started + TURN_SECONDS
    turn["status"] = "running"
    save(workspace, turn)

    def emit(phase, event):
        if phase == "tool_started":
            turn["events"].append(
                event | {"event_id": uuid4().hex, "status": "started", "started_at": _now()}
            )
        else:
            turn["events"][-1].update(
                event, status="completed" if event["result"]["ok"] else "error"
            )
        save(workspace, turn)

    def decide(messages, deadline):
        remaining = deadline - time.monotonic()
        if remaining <= 0 or stopped():
            raise TurnStopped("timed_out" if remaining <= 0 else "cancelled")
        provider = turn["plan"].get("provider", "openai")
        if provider == "anthropic":
            adapter = ClaudeAgentModel(
                turn["plan"]["model"],
                catalog.api_key("anthropic") if turn["mode"] != "offline_fixture" else None,
                max_tokens=turn["plan"]["output_limit"],
                effort=turn["plan"].get("effort"),
                timeout_seconds=min(60, remaining),
            )
        else:
            adapter = AgentModel(
                **(
                    SETTINGS
                    | {
                        "model": turn["plan"]["model"],
                        "timeout_seconds": min(20, remaining),
                        "reasoning_effort": turn["plan"].get("effort")
                        or reasoning_effort(turn["plan"]["model"]),
                    }
                ),
                output_schema=SCHEMA,
                schema_name="repository_agent_decision",
                api_key=catalog.api_key("openai") if turn["mode"] != "offline_fixture" else None,
            )
        payload = adapter.request_payload(messages)
        items = payload["input"] if "input" in payload else payload["messages"]
        estimate = estimate_input_tokens(
            {k: v for k, v in payload.items() if k not in {"input", "messages"}}
            | {"input": [{"content": encoded(item)} for item in items]}
        )
        if estimate > INPUT_LIMIT or len(turn["requests"]) >= turn["plan"]["max_calls"]:
            raise TurnStopped("budget_exhausted")
        request = {
            "id": stable_id(VERSION, sid, tid, len(turn["requests"]), payload),
            "estimated_input_tokens": estimate,
            "model": "offline_fixture"
            if turn["mode"] == "offline_fixture"
            else turn["plan"]["model"],
        }
        turn["requests"].append(request)
        active = model or (adapter if turn["mode"] != "offline_fixture" else DemoModel())
        mark_request_started(request, lambda: save(workspace, turn))
        begin = time.monotonic()
        try:
            response = bounded_response(active, messages, deadline, stopped)
        except TurnStopped:
            request["state"] = "outcome_unknown"
            raise
        except Exception as exc:
            meta = exc.response_metadata if isinstance(exc, ModelProviderError) else None
            status_code = (meta or {}).get("http_status")
            # 4xx: rejected before generation, so nothing was produced or billed.
            rejected = isinstance(status_code, int) and 400 <= status_code < 500
            known = bool(meta and meta.get("raw_response") is not None)
            request.update(
                state="rejected" if rejected else "returned" if known else "outcome_unknown",
                usage=(meta or {}).get("usage"),
                provider_id=(meta or {}).get("request_id"),
            )
            if isinstance(exc, ModelProviderError):
                turn["error"] = str(exc)[:600]
            raise TurnStopped("provider_error" if known or rejected else "outcome_unknown") from exc
        finally:
            request["elapsed_ms"] = round((time.monotonic() - begin) * 1000, 3)
        request.update(
            state="returned",
            usage=response.usage,
            provider_id=response.request_id,
            response_id=response.response_id,
            returned_model=response.model,
            decision_text=response.text,
        )
        save(workspace, turn)
        try:
            action = json.loads(response.text)
            json.dumps(action, ensure_ascii=False, allow_nan=False).encode("utf-8")
            if not isinstance(action, dict) or not isinstance(action.get("action"), str):
                raise ValueError
            return action
        except (ValueError, RecursionError, UnicodeError) as exc:
            raise TurnStopped("invalid_decision") from exc

    try:
        tools = SnapshotTools.open(workspace, turn["repository_id"], turn["snapshot_id"])
        result = investigate(
            tools,
            turn["question"],
            history(workspace, sid),
            decide,
            emit,
            stopped,
            max_calls=turn["plan"]["max_calls"],
            deadline=deadline,
        )
        turn.update(status=result["status"], answer=result.get("answer"))
    except TurnStopped as exc:
        turn["status"] = str(exc)
    except Exception:
        interrupt(workspace, turn)
        if turn["status"] != "outcome_unknown":
            turn["status"] = "failed"
    finally:
        turn.update(finished_at=_now(), elapsed_ms=round((time.monotonic() - started) * 1000, 3))
        save(workspace, turn)
    return turn
