"""Turn archives and at-most-once dispatch under the workbench's exclusive workspace lock."""

import json
import os
import re
import time
from collections.abc import Callable
from concurrent.futures import Future
from pathlib import Path
from threading import Thread
from uuid import uuid4

from structure_aware_retrieval.agent.demo import DemoModel
from structure_aware_retrieval.agent.loop import (
    MAX_CALLS,
    SCHEMA,
    TURN_SECONDS,
    VERSION,
    investigate,
)
from structure_aware_retrieval.agent.provider import AgentModel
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


def plan(limit=MAX_CALLS):
    if type(limit) is not int or not 1 <= limit <= MAX_CALLS:
        raise ValueError("Invalid request limit")
    reserve = (
        INPUT_LIMIT * PRICING["input_per_million"]
        + SETTINGS["max_output_tokens"] * PRICING["output_per_million"]
    ) / 1e6
    return {
        "version": VERSION,
        "model": GENERATION_MODEL,
        "max_calls": limit,
        "retries": 0,
        "input_limit": INPUT_LIMIT,
        "output_limit": SETTINGS["max_output_tokens"],
        "pricing": PRICING,
        "estimated_usd": round(reserve * limit, 8),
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


def save(workspace, turn):
    paid = turn["mode"] == "openai"
    rows = [
        {"result": {"model_called": True, "provider": {"usage": r.get("usage")}}}
        for r in turn["requests"]
        if paid and r["state"] == "returned"
    ]
    unknown = sum(paid and r["state"] in {"started", "outcome_unknown"} for r in turn["requests"])
    turn["usage"] = _usage(rows, unknown, PRICING)
    turn["api_calls"] = len(rows) + unknown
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
    settings = plan(payload.get("max_calls", MAX_CALLS))
    mode = payload.get("mode", "offline_fixture")
    if mode == "openai":
        if payload.get("confirm") is not True:
            raise ValueError("Confirm this paid turn explicitly")
        check_model_budget(
            payload.get("confirmed_model"),
            settings["model"],
            payload.get("budget_usd"),
            settings["estimated_usd"],
        )
        if not re.fullmatch(r"[!-~]+", os.environ.get("OPENAI_API_KEY", "")):
            raise ValueError("Set a valid OPENAI_API_KEY before starting a paid turn")
    elif mode != "offline_fixture":
        raise ValueError("Invalid decision mode")
    turn = session | {
        "turn_id": tid,
        "question": question,
        "mode": mode,
        "plan": settings,
        "budget_usd": payload.get("budget_usd") if mode == "openai" else 0,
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
        adapter = AgentModel(
            **(SETTINGS | {"timeout_seconds": min(20, remaining)}),
            output_schema=SCHEMA,
            schema_name="repository_agent_decision",
        )
        payload = adapter.request_payload(messages)
        estimate = estimate_input_tokens(
            payload | {"input": [{"content": encoded(item)} for item in payload["input"]]}
        )
        if estimate > INPUT_LIMIT or len(turn["requests"]) >= turn["plan"]["max_calls"]:
            raise TurnStopped("budget_exhausted")
        request = {
            "id": stable_id(VERSION, sid, tid, len(turn["requests"]), payload),
            "estimated_input_tokens": estimate,
            "model": turn["plan"]["model"] if turn["mode"] == "openai" else "offline_fixture",
        }
        turn["requests"].append(request)
        active = model or (adapter if turn["mode"] == "openai" else DemoModel())
        mark_request_started(request, lambda: save(workspace, turn))
        begin = time.monotonic()
        try:
            response = bounded_response(active, messages, deadline, stopped)
        except TurnStopped:
            request["state"] = "outcome_unknown"
            raise
        except Exception as exc:
            meta = exc.response_metadata if isinstance(exc, ModelProviderError) else None
            known = bool(meta and meta.get("raw_response") is not None)
            request.update(
                state="returned" if known else "outcome_unknown",
                usage=(meta or {}).get("usage"),
                provider_id=(meta or {}).get("request_id"),
            )
            raise TurnStopped("provider_error" if known else "outcome_unknown") from exc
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
