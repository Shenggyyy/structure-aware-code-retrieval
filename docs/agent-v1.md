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
