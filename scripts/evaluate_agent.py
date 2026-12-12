"""Pair agent turns with the frozen single-turn BM25 QA path, without any network calls."""

import argparse
import json
from pathlib import Path
from uuid import uuid4

from agent_demo import PREFIX, REV, ROOT, prepare

from structure_aware_retrieval.agent import sessions
from structure_aware_retrieval.agent.tools import SnapshotTools, encoded
from structure_aware_retrieval.qa.answering import (
    complete_question,
    prepare_question,
    validate_answer,
)
from structure_aware_retrieval.workbench.storage import write_json


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def coverage(expected, evidence):
    if not expected:
        return None
    return sum(
        any(
            s["path"] == a["path"] and s["start_line"] <= a["line"] <= s["end_line"]
            for s in evidence
        )
        for a in expected
    ) / len(expected)


def measure(task, status, answer, seen, cited):
    return {
        "status": status,
        "answer": answer,
        "retrieved_key_evidence_coverage": coverage(task["evidence"], seen),
        "cited_key_evidence_coverage": coverage(task["evidence"], cited),
        "abstained_on_unanswerable": (status == "insufficient_context")
        if task["expected_status"] == "insufficient_context" and status != "preview"
        else None,
        "semantic_support": None,
        "answer_correctness": None,
        "review_status": "pending",
    }


def check_source(tools, items):
    for item in items:
        lines = tools.lines[item["path"]]
        start, end = item["start_line"], item["end_line"]
        if not 1 <= start <= end <= len(lines) or "".join(lines[start - 1 : end]).rstrip(
            "\n"
        ) != item["text"].rstrip("\n"):
            raise ValueError("Evidence bytes or range differ from pinned source")


def references(answer, evidence):
    if not answer or answer.get("status") != "answered":
        return []
    checked = validate_answer(encoded({"status": "answered", "claims": answer["claims"]}), evidence)
    cited = {s for claim in checked["claims"] for s in claim["citations"]}
    return [s for s in evidence if s["id"] in cited]


def agent_metrics(task, turn, tools):
    if turn["question"] != task["question"] or turn["snapshot_id"] != tools.snapshot:
        raise ValueError("Agent record differs from benchmark question or snapshot")
    answer = turn["answer"]
    read = [e["result"]["evidence"] for e in turn["events"] if "evidence" in e.get("result", {})]
    sources = list((answer or {}).get("sources", {}).values())
    check_source(tools, read + sources)
    cited = references(answer, sources or read)
    return measure(task, turn["status"], answer, read + cited, cited) | {
        "mode": turn["mode"],
        "turn_id": turn["turn_id"],
        "tools": len(turn["events"]),
        "api_calls": turn["api_calls"],
        "elapsed_ms": turn["elapsed_ms"],
        "usage": turn["usage"],
    }


def baseline_metrics(task, qa, tools, usage=None, cost=None):
    if qa["question"] != task["question"] or qa["context"]["snapshot_id"] != tools.snapshot:
        raise ValueError("Baseline record differs from benchmark question or snapshot")
    seen = qa["context"]["evidence"]
    check_source(tools, seen)
    cited = references(qa["answer"], seen)
    return measure(task, qa["status"], qa["answer"], seen, cited) | {
        "mode": "saved_qa" if qa["model_called"] else "offline_preview",
        "api_calls": int(qa["model_called"]),
        "tools": 0,
        "elapsed_ms": qa["timing_ms"]["total_excluding_load"],
        "tokens": usage if qa["model_called"] else {"input": 0, "output": 0, "total": 0},
        "estimated_usd": cost if qa["model_called"] else 0,
    }


def run(output, split, records=None):
    manifest = load(ROOT / "benchmarks/agent-v1/tasks.json")
    if manifest["commit"] != REV or manifest["subtrees"] != PREFIX:
        raise ValueError("Unexpected corpus version")
    output.mkdir(parents=True, exist_ok=False)
    rows = []
    for corpus in PREFIX:
        ws, prep = prepare(output, corpus)
        tools = SnapshotTools.open(ws, prep["repository_id"], prep["snapshot_id"])
        by_task = {}
        from_archive = {}
        for task in manifest["tasks"]:
            if task["corpus"] != corpus or task["split"] != split:
                continue
            for a in task["evidence"]:
                if a["anchor"] not in tools.lines[a["path"]][a["line"] - 1]:
                    raise ValueError(f"Stale evidence anchor for {task['id']}")
            ident = task["id"]
            agent_file = records / f"{ident}.agent.json" if records else None
            qa_file = records / f"{ident}.baseline.json" if records else None
            from_archive[ident] = bool(agent_file and agent_file.is_file())
            if task["parent"] and from_archive[ident] != from_archive[task["parent"]]:
                raise ValueError("Supply saved records for the entire follow-up chain")
            if from_archive[ident]:
                turn = load(agent_file)
                if task["parent"] and by_task[task["parent"]] != turn["session_id"]:
                    raise ValueError("Follow-up belongs to a different session")
            else:
                sid = (
                    by_task[task["parent"]]
                    if task["parent"]
                    else sessions.create_session(ws, prep["repository_id"])["session_id"]
                )
                tid = uuid4().hex
                sessions.claim(
                    ws,
                    {
                        "session_id": sid,
                        "turn_id": tid,
                        "repository_id": prep["repository_id"],
                        "question": task["question"],
                    },
                )
                turn = sessions.execute(ws, sid, tid, lambda: False)
            by_task[ident] = turn["session_id"]
            if qa_file and qa_file.is_file():
                comparison = load(qa_file)
                entry = next(r for r in comparison["results"] if r["strategy"] == "bm25")
                if entry.get("execution", {}).get("state") in {"started", "outcome_unknown"}:
                    baseline = {
                        "status": "outcome_unknown",
                        "tokens": None,
                        "estimated_usd": None,
                        "api_calls": 1,
                        "semantic_support": None,
                        "answer_correctness": None,
                    }
                    if (
                        comparison["question"] != task["question"]
                        or comparison["resources"]["snapshot_id"] != tools.snapshot
                    ):
                        raise ValueError("Mismatched unknown baseline")
                else:
                    baseline = baseline_metrics(
                        task, entry["qa"], tools, entry["tokens"], entry["cost"]["estimated_usd"]
                    )
            else:
                qa = complete_question(prepare_question(tools.searcher, task["question"]))
                baseline = baseline_metrics(task, qa, tools)
            rows.append(
                {
                    "task": ident,
                    "snapshot_id": tools.snapshot,
                    "agent": agent_metrics(task, turn, tools),
                    "baseline": baseline,
                }
            )
            write_json(
                output,
                "comparison.json",
                {
                    "version": "agent-comparison-v1",
                    "commit": REV,
                    "split": split,
                    "rows": rows,
                    "judge_calls": 0,
                },
            )
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--split", choices=["development", "reserved"], default="development")
    parser.add_argument(
        "--records", type=Path, help="Optional saved <task>.agent.json / .baseline.json"
    )
    args = parser.parse_args()
    print(f"{len(run(args.output, args.split, args.records))} paired tasks")
