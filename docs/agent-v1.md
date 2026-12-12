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
