# Python repository agent v1

Development began at `5c2fdf27d1a1f45cda8c420a4a0f445ce79e9bfa`. The earlier delivery and frozen experiments are historical records.

- M1 uses the existing immutable AST index, BM25 and bound relation graph. LangGraph alternates a model decision and a validated read-only action. Only source returned by read_code supplies citation IDs. The old evidence-only QA protocol remains runnable.
- M2 adds durable snapshot-bound sessions, explicit turn identity and read-only progress/history APIs.
- M3 adds bilingual interaction, per-turn authorization and failure tests.
- M4 adds versioned development and reserved acceptance tasks and a reproducible offline demonstration.

Relationship edges represent conservative syntax resolution. Dynamic dispatch, runtime imports and omitted edges can limit coverage. A missing edge does not establish absence.
