[简体中文](agent-design.zh-CN.md) | [English](agent-design.md)

# Agent design

Agent internals moved here from the README. The fuller original record (session semantics, HTTP interface, paired evaluation) is the [Agent v1 development and demo guide](agent-v1.md).

## How one turn runs

A LangGraph state graph alternates between a model-decision node and a tool node. Each decision sees the question, the last three completed turns with their evidence, and this turn's tool results, within 16,000 UTF-8 bytes. The model either calls one tool or returns a final decision: a cited answer, a clarifying question, or insufficient context.

| Bound | Value |
| --- | --- |
| Model decisions per turn | At most 6. Each decision is told how many remain, and the last one offers only the final answer |
| Turn deadline | 90 seconds, checked between operations along with cancellation |
| Automatic retries | 0. The request journal is written before each request is sent |
| Repeated actions | The same tool with the same arguments ends the turn as no progress |

## Three read-only tools

| Tool | Input | Result |
| --- | --- | --- |
| `search_code` | Lexical query, at most 240 characters | Up to 8 symbol locations and matched lines |
| `read_code` | Snapshot symbol ID and an optional absolute line range | Up to 40 complete lines with an evidence ID bound to snapshot, symbol and range |
| `related_symbols` | Snapshot symbol ID | Up to 8 neighboring symbols with edge direction, kind, confidence and source site |

Each tool result is capped at 6,000 UTF-8 bytes. Unknown IDs, paths outside the repository, invalid arguments and out-of-symbol reads never open files. They are returned to the model as observations. Arguments are validated against the full Pydantic contracts before execution. Repository content is untrusted data and is never executed.

## Citation validation

Only source returned by `read_code` yields evidence IDs. Every claim in a final answer must cite evidence actually read in this turn or the recent history. A missing or invisible citation makes the whole answer invalid, so it is never shown as sourced. Plain replies with no repository facts, such as greetings, are labelled as uncited replies.

## Request states and cost

| State | Meaning |
| --- | --- |
| `returned` | The provider responded; token usage and estimated cost are recorded |
| `rejected` | The provider returned a 4xx, so the request definitely did not run; its error message is saved |
| `outcome_unknown` | A network failure or timeout means execution cannot be determined; nothing is resent and billing stays unknown |

Costs are estimated from published provider prices, not taken from bills. Before each paid turn, the page shows the model, request limit and estimated budget, and asks for confirmation.

## Provider adapters

- **OpenAI**: native function calling over the Responses API. Parallel calls are disabled, and tool results are paired by `call_id`. The final decision comes back as structured output. Reasoning effort is chosen per model family, because some newer models reject disabling reasoning.
- **Anthropic Claude**: strict tool use through the official SDK, with the final decision returned through a separate `final_decision` tool. Claude's strict mode rejects numeric and length constraints. They are removed only from the definitions sent to Claude, and arguments are still validated locally against the full contracts.

## Related documents

- [Agent v1 development and demo guide](agent-v1.md)
- [User guide](guide.md)
- [Architecture](architecture.md)
