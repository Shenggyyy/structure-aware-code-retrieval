"""Run three fixed demo turns. Default offline; a paid run requires an explicit budget."""

import argparse
import io
import json
import subprocess
import tarfile
from pathlib import Path
from uuid import uuid4

from structure_aware_retrieval.agent import sessions
from structure_aware_retrieval.workbench.importing import import_repository
from structure_aware_retrieval.workbench.preparation import prepare_repository
from structure_aware_retrieval.workbench.storage import safe_path, write_json

ROOT = Path(__file__).resolve().parents[1]
REV = "5c2fdf27d1a1f45cda8c420a4a0f445ce79e9bfa"
PREFIX = {"fixture": "tests/fixtures/sample_repo", "project": "src/structure_aware_retrieval"}
QUESTIONS = [
    "How does `calculate_checksum` compute its result?",
    "Which test covers that function, and what does it assert?",
    "Where is the `KafkaConsumer` configured in this repository?",
]


def prepare(output, corpus):
    source = output / "sources" / corpus
    source.mkdir(parents=True, exist_ok=False)
    # Read only Python blobs from this project's pinned Git object, never run a target module.
    raw = subprocess.check_output(
        ["git", "-c", "core.autocrlf=false", "archive", "--format=tar", f"{REV}:{PREFIX[corpus]}"],
        cwd=ROOT,
    )
    with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
        for entry in archive:
            if entry.isfile() and entry.name.endswith(".py"):
                path = safe_path(source, entry.name)
                path.parent.mkdir(parents=True, exist_ok=True)
                data = archive.extractfile(entry).read().replace(b"\r\n", b"\n")
                # Match the byte snapshot used for the three approved fixture turns on Windows.
                path.write_bytes(data.replace(b"\n", b"\r\n") if corpus == "fixture" else data)
    workspace = output / "workspace"
    repo = import_repository(str(source.resolve()), workspace)
    prep = prepare_repository(
        workspace, repo["repository_id"], model_cache=output / "unused-model-cache"
    )
    return workspace, prep


def run(output: Path, live_budget: float | None):
    plan = sessions.plan()
    if live_budget is not None:
        sessions.check_model_budget(
            plan["model"],
            plan["model"],
            live_budget,
            round(len(QUESTIONS) * plan["estimated_usd"], 8),
        )
    output.mkdir(parents=True, exist_ok=False)
    ws, prep = prepare(output, "fixture")
    session = sessions.create_session(ws, prep["repository_id"])
    rows = []
    summary = {
        "version": "agent-demo-v1",
        "source_commit": REV,
        "source_subtree": PREFIX["fixture"],
        "snapshot_id": session["snapshot_id"],
        "session_id": session["session_id"],
        "mode": "openai" if live_budget is not None else "offline_fixture",
        "approval_usd": live_budget,
        "max_requests": 18 if live_budget is not None else 0,
        "retries": 0,
        "judge_calls": 0,
        "turns": rows,
    }
    for question in QUESTIONS:
        payload = session | {"turn_id": uuid4().hex, "question": question, "mode": summary["mode"]}
        if live_budget is not None:
            payload.update(
                confirm=True, confirmed_model=plan["model"], budget_usd=plan["estimated_usd"]
            )
        sessions.claim(ws, payload)
        turn = sessions.execute(ws, session["session_id"], payload["turn_id"], lambda: False)
        rows.append(
            {
                k: turn.get(k)
                for k in (
                    "turn_id",
                    "question",
                    "status",
                    "answer",
                    "events",
                    "requests",
                    "usage",
                    "api_calls",
                    "elapsed_ms",
                )
            }
        )
        write_json(output, "demo.json", summary)
        print(turn["status"], [e["name"] for e in turn["events"]], turn["api_calls"], flush=True)
        if turn["status"] in {"provider_error", "outcome_unknown", "timed_out", "invalid_decision"}:
            break
    return summary


def replay(output: Path):
    output.mkdir(parents=True, exist_ok=False)
    ws, prep = prepare(output, "fixture")
    archive = ROOT / "reports/agent-v1/live"
    session = json.loads((archive / "session.json").read_text(encoding="utf-8"))
    if prep["snapshot_id"] != session["snapshot_id"]:
        raise ValueError("Published trace requires a different snapshot")
    sid = session["session_id"]
    binding = {
        "repository_id": prep["repository_id"],
        "archived_repository_id": session["repository_id"],
    }
    write_json(ws, sessions.session_path(sid) + "/session.json", session | binding)
    for path in sorted(archive.glob("*.agent.json")):
        turn = json.loads(path.read_text(encoding="utf-8"))
        if any(turn[k] != session[k] for k in ("session_id", "repository_id", "snapshot_id")) or (
            turn["status"] in {"running", "queued"}
        ):
            raise ValueError("Invalid archive binding or unfinished turn")
        write_json(ws, sessions.turn_path(sid, turn["turn_id"]), turn | binding)
    print(f"Archived session: /agent#{sid}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="Must be a new directory")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--replay", action="store_true", help="Open the three saved paid turns offline"
    )
    mode.add_argument("--approve-live-usd", type=float, help="Authorize these three turns only")
    args = parser.parse_args()
    if args.replay:
        replay(args.output)
    else:
        print(json.dumps({"turns": len(run(args.output, args.approve_live_usd)["turns"])}))
