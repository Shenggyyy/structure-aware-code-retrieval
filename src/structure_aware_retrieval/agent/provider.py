"""Native Responses function calls over the baseline's bounded no-retry HTTP transport."""

import json
import re

from structure_aware_retrieval.agent.tools import CONTRACTS, encoded
from structure_aware_retrieval.qa.provider import (
    MalformedModelResponseError,
    ModelProviderError,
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
        data = json.loads(messages[-1]["content"])
        if data.get("remaining_decisions") != 1:  # Last decision: structured answer only.
            payload.update(tools=tools, parallel_tool_calls=False)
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


FINAL_TOOL = "final_decision"
# Models whose refusals can be rerouted server-side to another Claude model.
FALLBACK_MODELS = {
    "claude-fable-5-2",
    "claude-fable-5-1",
    "claude-opus-5-5",
    "claude-opus-5",
    "claude-sonnet-5-5",
}
CLAUDE_INSTRUCTIONS = (
    "\nCall exactly one tool per response. Use final_decision for answered, clarify or "
    "insufficient_context; never answer in plain text."
)


# Anthropic strict tool schemas reject numeric and string constraints. They are dropped from
# what Claude sees only; every argument is still validated locally against the full contract.
_UNSUPPORTED = {
    "minimum",
    "maximum",
    "exclusiveMinimum",
    "exclusiveMaximum",
    "multipleOf",
    "minLength",
    "maxLength",
    "pattern",
}


def _claude_compatible(node):
    if isinstance(node, dict):
        return {k: _claude_compatible(v) for k, v in node.items() if k not in _UNSUPPORTED}
    if isinstance(node, list):
        return [_claude_compatible(v) for v in node]
    return node


def _last_decision(messages):
    try:
        return json.loads(messages[-1]["content"]).get("remaining_decisions") == 1
    except (ValueError, TypeError, AttributeError, KeyError, IndexError):
        return False


def _strict(schema):
    schema = _claude_compatible(json.loads(encoded(schema)))
    schema["additionalProperties"] = False
    schema["required"] = list(schema["properties"])
    for prop in schema["properties"].values():
        prop.pop("default", None)
    return schema


class ClaudeAgentModel:
    """One bounded Messages API request per decision through the official Anthropic SDK.

    Each request is self-contained: tool results already gathered are inside the user
    message, so no earlier assistant turns or thinking blocks are replayed. The SDK makes
    no automatic retries, matching the journal's at-most-once contract.
    """

    def __init__(self, model, api_key, *, max_tokens=8000, timeout_seconds=60, effort=None):
        self.model = model
        self.api_key = api_key
        self.effort = effort  # None keeps the model's own default.
        self.max_tokens = max_tokens
        self.timeout_seconds = timeout_seconds

    def request_payload(self, messages):
        system = "\n".join(m["content"] for m in messages if m["role"] == "system")
        tools = [
            {
                "name": name,
                "description": DESCRIPTIONS[name],
                "input_schema": _strict(contract.model_json_schema()),
                "strict": True,
            }
            for name, contract in CONTRACTS.items()
        ]
        if _last_decision(messages):
            tools = []  # Last decision: only final_decision is offered.
        final = _claude_compatible(json.loads(encoded(SCHEMA_FINAL)))
        tools.append(
            {
                "name": FINAL_TOOL,
                "description": "Finish the turn with an answer, a clarifying question, "
                "or insufficient_context.",
                "input_schema": final,
                "strict": True,
            }
        )
        payload = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "system": system + CLAUDE_INSTRUCTIONS,
            "tools": tools,
            "tool_choice": {"type": "auto", "disable_parallel_tool_use": True},
            "messages": [
                {"role": "user", "content": m["content"]} for m in messages if m["role"] == "user"
            ],
        }
        if self.effort:
            payload["output_config"] = {"effort": self.effort}
        if self.model in FALLBACK_MODELS:
            payload.update(betas=["server-side-fallback-2026-07-01"], fallbacks="default")
        return payload

    def complete(self, messages):
        import anthropic

        payload = self.request_payload(messages)
        client = anthropic.Anthropic(
            api_key=self.api_key, timeout=self.timeout_seconds, max_retries=0
        )
        try:
            if "betas" in payload:
                response = client.beta.messages.create(**payload)
            else:
                response = client.messages.create(**payload)
        except anthropic.APIStatusError as error:
            if isinstance(error, anthropic.AuthenticationError):
                message = "Anthropic rejected the API key."
            elif isinstance(error, anthropic.NotFoundError):
                message = "This key cannot use the selected model."
            elif isinstance(error, anthropic.RateLimitError):
                message = "Anthropic rate limit reached. No retry was made."
            else:
                message = f"Anthropic request failed (HTTP {error.status_code}). No retry was made."
            detail = getattr(error, "message", "")
            if isinstance(detail, str) and detail and error.status_code == 400:
                message += " Provider message: " + " ".join(detail.split())[:300]
            raise ModelProviderError(
                message,
                response_metadata={
                    "usage": None,
                    "raw_response": None,
                    "request_id": getattr(error, "request_id", None),
                    "http_status": error.status_code,
                },
            ) from None
        except anthropic.APIConnectionError:
            raise ModelProviderError(
                "Anthropic request failed or timed out. No retry was made. "
                "The request may have been processed."
            ) from None
        return self.parse_response(response)

    def parse_response(self, response):
        usage = getattr(response, "usage", None)
        tokens = {
            "input_tokens": getattr(usage, "input_tokens", None),
            "output_tokens": getattr(usage, "output_tokens", None),
            "cached_tokens": getattr(usage, "cache_read_input_tokens", None),
            "reasoning_tokens": None,
        }
        if tokens["input_tokens"] is not None and tokens["output_tokens"] is not None:
            tokens["total_tokens"] = tokens["input_tokens"] + tokens["output_tokens"]
        else:
            tokens["total_tokens"] = None
        meta = {"request_id": getattr(response, "_request_id", None)}

        def fail(message):
            raise MalformedModelResponseError(
                message, response_metadata=meta | {"usage": tokens, "raw_response": {}}
            )

        if response.stop_reason == "refusal":
            fail("Claude declined this request.")
        if response.stop_reason == "max_tokens":
            fail("Claude ran out of output tokens before deciding.")
        calls = [b for b in response.content if b.type == "tool_use"]
        if len(calls) != 1:
            fail("Claude did not choose exactly one tool.")
        call = calls[0]
        if not isinstance(call.input, dict):
            fail("Claude returned invalid tool input.")
        if call.name == FINAL_TOOL:
            decision = {
                "action": call.input.get("action"),
                "arguments_json": "{}",
                "message": call.input.get("message", ""),
                "claims": call.input.get("claims", []),
            }
        elif call.name in CONTRACTS:
            arguments = encoded(call.input)
            valid_id = re.fullmatch(r"[A-Za-z0-9_.-]{1,200}", call.id)
            if len(arguments.encode()) > 4000 or not valid_id:
                fail("Claude returned an oversized or invalid tool call.")
            decision = {"action": call.name, "arguments_json": arguments, "call_id": call.id}
        else:
            fail("Claude called an unknown tool.")
        return ModelResponse(
            encoded(decision),
            response.model,
            tokens,
            request_id=meta["request_id"],
            response_id=response.id,
        )


SCHEMA_FINAL = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "action": {"type": "string", "enum": ["answered", "insufficient_context", "clarify"]},
        "message": {"type": "string"},
        "claims": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "text": {"type": "string"},
                    "citations": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["text", "citations"],
            },
        },
    },
    "required": ["action", "message", "claims"],
}
