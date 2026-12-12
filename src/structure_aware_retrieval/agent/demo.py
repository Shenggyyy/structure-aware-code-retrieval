"""Deterministic offline decision fixture for UI and transport tests."""

import json
import re

from structure_aware_retrieval.agent.tools import encoded
from structure_aware_retrieval.qa.provider import ModelResponse


class DemoModel:
    def complete(self, messages):
        data = json.loads(messages[-1]["content"])
        observations = data["observations"]
        previous = [
            entry["result"]["evidence"]
            for entry in data["history"]
            if "evidence" in entry.get("result", {})
        ]
        question = data["question"]
        if (
            not observations
            and previous
            and any(
                k in question.lower() for k in ("related", "caller", "test", "关联", "测试", "调用")
            )
        ):
            action, args = "related_symbols", {"symbol_id": previous[-1]["symbol_id"]}
        elif not observations:
            symbol = re.search(r"`([A-Za-z_][A-Za-z_0-9.]*)`", question)
            action, args = "search_code", {"query": symbol[1] if symbol else question[:240]}
        else:
            result = observations[-1]["result"]
            items = result.get("items", [])
            if items:
                hit = next((i for i in items if i.get("kind") == "test"), items[0])
                action, args = "read_code", {"symbol_id": hit["symbol_id"]}
            elif "evidence" in result:
                evidence = result["evidence"]
                decision = {
                    "action": "answered",
                    "claims": [{"text": evidence["text"][:1600], "citations": [evidence["id"]]}],
                }
                return ModelResponse(encoded(decision), "offline_fixture", {})
            else:
                return ModelResponse(
                    encoded({"action": "insufficient_context", "claims": []}), "offline_fixture", {}
                )
        return ModelResponse(
            encoded({"action": action, "arguments_json": encoded(args)}), "offline_fixture", {}
        )
