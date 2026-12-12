# Python repository agent v1

Development began at `5c2fdf27d1a1f45cda8c420a4a0f445ce79e9bfa`. The earlier delivery and frozen experiments are historical records.

- M1 uses the existing immutable AST index, BM25 and bound relation graph. LangGraph alternates a model decision and a validated read-only action. Only source returned by read_code supplies citation IDs. The old evidence-only QA protocol remains runnable.
- M2 adds durable snapshot-bound sessions, explicit turn identity and read-only progress/history APIs.
- M3 adds bilingual interaction, per-turn authorization and failure tests.
- M4 adds versioned development and reserved acceptance tasks and a reproducible offline demonstration.

Relationship edges represent conservative syntax resolution. Dynamic dispatch, runtime imports and omitted edges can limit coverage. A missing edge does not establish absence.


## Session and execution semantics

M1 and M2 are implemented. The existing loopback FastAPI boundary and single workspace worker own the agent routes. A new session pins repository and index snapshot. Each client-generated turn ID can be consumed once. Session/turn GET routes read local JSON. Full tool observations live under `agent-v1/<session>/turns`; model context uses at most the last three completed turns and 16,000 UTF-8 bytes of question, history and observations. Requests use the existing OpenAI Responses transport with a separate structured decision schema.

The shared pre-send journal persists the request fingerprint before transmission. Each turn has at most six decisions, a 90-second deadline and zero retries. Deadline and cancellation are checked between operations. Archival restart classifies unfinished requests as outcome_unknown and other abandoned work as interrupted. A user can start a new turn after inspecting the archive. The service does not resume an abandoned turn. Offline fixture runs exercise actual tools and have zero external calls.


## Browser workflow

Open `/agent` from the workbench after importing a Python repository. Ready index and graph stages suffice, including when the optional dense stage is unavailable. Choose a repository and a new or existing conversation. Offline demo decisions run locally. OpenAI mode requires separate confirmation for every turn and sends the displayed model the question, recent history and bounded tool observations.

Expand a claim's source to inspect the exact cited lines, including sources from earlier turns. Expand tool events for validated results and elapsed time. Refresh uses the URL fragment to reopen the same saved turn. A pending transport at cancellation or deadline has unknown cost. The response worker cannot write late results or trigger another request. Local Git and the target repository's runtime are outside the tool interface.


## Reproduce the demonstration

From a full clone with Python 3.12 and uv, run the commands below. Use a new output directory each time. The first command exports Python files from the pinned Git tree, prepares a local snapshot and opens the published turn archives on that snapshot. It sends zero model requests.

```powershell
uv run --locked python scripts/agent_demo.py --replay --output artifacts/agent-replay
uv run --locked sacr workbench serve --workspace artifacts/agent-replay/workspace
```

Open [the archived conversation](http://127.0.0.1:8765/agent#3ec984655eb14aab80ed7f29b88e9c48). Select the second turn. Expand the failed read, the corrected read and the answer citation. Select the third turn to inspect the empty search and abstention. Reloading the page only reads saved data.

For a fresh local demonstration run `uv run --locked python scripts/agent_demo.py --output artifacts/agent-demo` and serve `artifacts/agent-demo/workspace`. The deterministic fixture chooses follow-up actions from the actual returned symbols and evidence. The three-turn offline record includes search, source read, a related test and an empty search. [Offline execution record](../reports/agent-v1/offline-demo.json)

## Interface and bounds

| Operation | Input | Result |
| --- | --- | --- |
| search_code | Lexical query, at most 240 characters | Up to eight symbol locations and matched lines |
| read_code | Snapshot symbol ID and optional inclusive absolute line range | Up to 40 complete lines with content-bound snapshot/symbol/range identity |
| related_symbols | Snapshot symbol ID | Up to eight neighboring symbols with edge direction, kind, confidence and source site |

All tool results are capped at 6,000 UTF-8 JSON bytes. Error results are observations the model can use to choose another action. Unknown IDs, foreign paths, invalid parameters and out-of-symbol reads cannot open files. Tools address the loaded index and graph. The model sees repository text as untrusted data. Document-only features and runtime dispatch can be outside the Python index.

FastAPI accepts POST `/api/agent/session`, `/api/agent/turn` and `/api/agent/cancel` with the existing loopback origin and CSRF guard. GET `/api/agent/plan`, `/api/agent/sessions`, `/api/agent/sessions/{session_id}` and `/api/agent/sessions/{session_id}/{turn_id}` are read-only. The UI polls the saved turn. A turn submission binds the client-generated turn ID, session, repository, question and mode. Paid turns additionally confirm the exact model, request limit and total estimate.

The Responses adapter advertises the three native functions, disables parallel calls, validates arguments locally and pairs observations with provider call IDs. The graph can also accept a structured tool decision. It validates final claims against sources visible in that request. Cancellation cannot retract a request already sent. The local loop stops waiting on an in-flight model after cancellation or deadline and retains unknown billing when no response is available. Index loading and local tools check the deadline at operation boundaries. [LangGraph graph control](https://docs.langchain.com/oss/python/langgraph/graph-api) · [Responses function calls](https://developers.openai.com/api/docs/guides/function-calling)

## Paired evaluation

The manifest contains 24 provisional, developer-authored tasks with source anchors, expected behavior, split, corpus version and follow-up links. Sixteen development tasks use two pinned Python trees. Eight visible reserved tasks are set aside for future acceptance. Each context uses the same corpus snapshot on both paths. The old QA baseline uses its original single-turn prompt with BM25. Follow-up questions are passed verbatim to that single-turn baseline. [Task manifest](../benchmarks/agent-v1/tasks.json)

```powershell
uv run --locked python scripts/evaluate_agent.py --records reports/agent-v1/live --output artifacts/agent-evaluation
```

This reproduces the comparison using three archived paid Agent turns, thirteen offline fixture turns and sixteen real BM25 context previews. Omitting `--records` exercises only offline decisions and previews. With separately authorized saved answers, place the full BM25 five-strategy run JSON at `<task>.baseline.json` and the full Agent turn at `<task>.agent.json` in the records directory. Supply the entire conversation for a follow-up chain. The evaluator binds the question and snapshot and checks evidence line content. `--split reserved` explicitly selects the reserved material. Generating fresh baseline answers uses the existing workbench plan and approval workflow.

The output records answer text, retrieved and cited source-line coverage, handling of unanswerable tasks, tool counts, latency, usage and costs. Semantic support and answer correctness remain pending review. Coverage counts matching reference lines. Baseline timing excludes loading and Agent timing covers the full turn. Compare the respective timing scopes when interpreting the results. [Recorded paired results](../reports/agent-v1/development.json)

## Milestone outcome and next validation

M1 established the tool loop. M2 added durable sessions and FastAPI. M3 added the bilingual browser and bounded cancellation. M4 added the native Responses adapter, a fixed-version offline demo, actual acceptance archives and the paired evaluation. The first paid response exposed a decision format problem with the initial structured-only adapter. Subsequent tasks used native calls. First-turn failures remain in the denominator. [Acceptance and costs](../reports/agent-v1/README.md)

The fixture was exported from the documented subtree at `5c2fdf2`. The export explicitly reproduces the fixture's CRLF bytes and uses LF for the project corpus. The local import can also record the enclosing checkout HEAD. The pinned export commit and the indexed content snapshot identify the evaluation material.

Further acceptance requires separate authorization for a fresh paid run. Priorities are first-turn explanation on the final adapter, larger cross-file tasks, the eight reserved tasks and independent semantic review. The three approved tasks are exhausted.
