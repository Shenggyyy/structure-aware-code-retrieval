"""Native Responses function calls over the baseline's bounded no-retry HTTP transport."""

import json
import re

from structure_aware_retrieval.agent.tools import CONTRACTS, encoded
from structure_aware_retrieval.qa.provider import (
    MalformedModelResponseError,
    ModelResponse,
    OpenAIModel,
    _response_metadata,
)

DESCRIPTIONS = {
    "search_code": "Find matching indexed Python symbols by lexical query.",
    "read_code": "Read source lines inside a symbol. Null bounds use the symbol range.",
    "related_symbols": "Find incoming and outgoing heuristic static relations.",
}


class AgentModel(OpenAIModel):
    def request_payload(self, messages):
        payload = super().request_payload(messages)
        tools = []
        for name, contract in CONTRACTS.items():
            schema = contract.model_json_schema()
            schema["required"] = list(schema["properties"])
            for prop in schema["properties"].values():
                prop.pop("default", None)
            tools.append(
                {
                    "type": "function",
                    "name": name,
                    "description": DESCRIPTIONS[name],
                    "parameters": schema,
                    "strict": True,
                }
            )
        payload.update(tools=tools, parallel_tool_calls=False)
        data = json.loads(messages[-1]["content"])
        observations = data.pop("observations")
        data["observations"] = [e for e in observations if not e.get("call_id")]
        payload["input"][-1]["content"] = encoded(data)
        for e in observations:
            if e.get("call_id"):
                payload["input"].extend(
                    [
                        {
                            "type": "function_call",
                            "call_id": e["call_id"],
                            "name": e["name"],
                            "arguments": encoded(e["arguments"]),
                        },
                        {
                            "type": "function_call_output",
                            "call_id": e["call_id"],
                            "output": encoded(e["result"]),
                        },
                    ]
                )
        return payload

    def parse_response(self, envelope, request_id):
        output = envelope.get("output") if isinstance(envelope, dict) else None
        if isinstance(output, list):
            items = [i for i in output if isinstance(i, dict) and i.get("type") != "reasoning"]
            if (
                all(isinstance(i, dict) for i in output)
                and len(items) == 1
                and items[0].get("type") == "function_call"
                and envelope.get("status") == "completed"
                and not envelope.get("error")
                and not envelope.get("incomplete_details")
            ):
                item = items[0]
                meta = _response_metadata(envelope, request_id)
                if (
                    not isinstance(item.get("name"), str)
                    or item["name"] not in CONTRACTS
                    or item.get("status") != "completed"
                    or not isinstance(item.get("arguments"), str)
                    or len(item["arguments"].encode()) > 4000
                    or not re.fullmatch(r"[A-Za-z0-9_.-]{1,200}", str(item.get("call_id", "")))
                    or not isinstance(item.get("call_id"), str)
                    or not meta["model"]
                ):
                    raise MalformedModelResponseError(
                        "Invalid function call", response_metadata=meta
                    )
                return ModelResponse(
                    encoded(
                        {
                            "action": item["name"],
                            "arguments_json": item["arguments"],
                            "call_id": item["call_id"],
                        }
                    ),
                    meta["model"],
                    meta["usage"],
                    request_id=meta["request_id"],
                    response_id=meta["response_id"],
                )
        return super().parse_response(envelope, request_id)
