<h1 align="center">🔎 SACR · Chat with your code repository</h1>

<p align="center"><strong>A code Q&amp;A agent for unfamiliar Python repositories</strong><br>Searches, reads source and follows call relations on its own · every claim carries a validated source citation · read-only, never runs repository code</p>

<p align="center">
  <a href="https://github.com/Shenggyyy/structure-aware-code-retrieval/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/Shenggyyy/structure-aware-code-retrieval/actions/workflows/ci.yml/badge.svg?branch=main"></a>
  <img alt="Python 3.12" src="https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white">
  <img alt="LangGraph" src="https://img.shields.io/badge/LangGraph-1.x-1C3C3C?logo=langchain&logoColor=white">
  <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-0.141-009688?logo=fastapi&logoColor=white">
  <img alt="Pydantic" src="https://img.shields.io/badge/Pydantic-v2-E92063?logo=pydantic&logoColor=white">
  <img alt="SQLite" src="https://img.shields.io/badge/SQLite-3-003B57?logo=sqlite&logoColor=white">
  <img alt="OpenAI · Claude" src="https://img.shields.io/badge/Models-OpenAI%20%C2%B7%20Claude-412991">
  <img alt="Docker" src="https://img.shields.io/badge/Docker-CPU-2496ED?logo=docker&logoColor=white">
</p>

<p align="center"><a href="README.md">简体中文</a> · <a href="docs/guide.md">User guide</a> · <a href="docs/agent-design.md">Agent design</a> · <a href="docs/architecture.md">Architecture</a> · <a href="RESULTS.md">Results</a></p>

<p align="center"><img src="docs/images/agent-chat-en.jpg" alt="Chat page: investigation steps, a cited answer and its source" width="860"></p>

<table>
  <tr>
    <td width="50%"><img src="docs/images/agent-steps-en.jpg" alt="Investigation steps: recovering from an out-of-range read"><p align="center"><sub>Investigation steps: after an out-of-range read fails, the model corrects the line range from the error</sub></p></td>
    <td width="50%"><img src="docs/images/agent-import-en.jpg" alt="Import a public GitHub repository or local folder"><p align="center"><sub>Import: a public GitHub URL or a local folder</sub></p></td>
  </tr>
</table>

<details>
<summary>More screenshots: chat animation, first-stage five-strategy retrieval comparison</summary>
<p align="center"><img src="docs/assets/agent-demo.gif" alt="Chat demo animation" width="760"></p>
<p align="center"><img src="docs/assets/workbench.jpg" alt="First-stage workbench: five retrieval strategies for one question" width="760"></p>
</details>

<p align="center"><sub>Screenshot data is synthetic or from public examples: the chat is a free offline replay on the bundled sample repository, and the five-strategy comparison is an archived Q&amp;A on the public Requests repository.</sub></p>

## Contents

- [Overview](#overview)
- [Highlights](#highlights)
- [Architecture](#architecture)
- [What the experiments found](#what-the-experiments-found)
- [Using real models](#using-real-models)
- [Scope and limits](#scope-and-limits)
- [Documentation](#documentation)

## Overview

SACR targets the moment you inherit an unfamiliar Python repository. Tracing calls and their tests across files is slow, and general AI chat often invents sources. After import, the agent investigates with three read-only tools (search code, read source, list related symbols). Every claim in its answer must cite source lines it actually read in this turn, and the system validates this. The decision model can be OpenAI GPT or Anthropic Claude, and each paid turn requires budget confirmation.

The first stage of the project was a retrieval study: **does repository structure help retrieve more relevant code?** Five retrieval strategies were compared with fixed settings on 8 repositories and 170 questions. Findings, including the negative ones, are under [What the experiments found](#what-the-experiments-found).

### Quick demo

You need Git and [uv](https://docs.astral.sh/uv/getting-started/installation/). These commands load a saved real conversation. **They call no paid model and need no API key:**

```powershell
git clone https://github.com/Shenggyyy/structure-aware-code-retrieval.git
cd structure-aware-code-retrieval
uv sync --locked --dev
uv run --locked python scripts/agent_demo.py --replay --output artifacts/agent-replay
uv run --locked sacr workbench serve --workspace artifacts/agent-replay/workspace
```

Open <http://127.0.0.1:8765/> and pick the saved conversation on the left. The second turn shows the whole recovery: an out-of-range read fails, the model corrects the line range from the error, then answers citing the test assertion. The third turn shows abstention when no evidence exists. Press `Ctrl+C` in the terminal to stop.

### Verification evidence

`main` [verified commit `7ee6d29`](https://github.com/Shenggyyy/structure-aware-code-retrieval/commit/7ee6d2981d8d7d43acc1d3aceb3e2aef1dc08f14) · [passing GitHub Actions run and logs](https://github.com/Shenggyyy/structure-aware-code-retrieval/actions/runs/49240182926)

| Check | Reproduce | Result on that commit |
| --- | --- | --- |
| Tests (Linux) | `uv run --locked pytest` | 1298 passed |
| Tests (Windows) | Same | 1297 passed, 1 skipped |
| Style | `uv run --locked ruff check .` and `ruff format --check .` | Passed |
| Published results check | `uv run --locked python scripts/summarize_results.py --output reports/overview --check` | Passed |
| CPU containers | `docker build --target base .` (plus a `dense` target) | Both targets built and passed smoke checks |

Full retrieval data, statistics and limits are in [RESULTS.md](RESULTS.md). The agent has completed 3 real-model acceptance turns plus offline tests, but **no large-scale effectiveness evaluation yet**, so no agent accuracy is reported here.

## Highlights

| | Capability | How |
| --- | --- | --- |
| 🔁 | **Multi-step investigation** | LangGraph decision–tool loop with native function calling; the model decides from tool results whether to keep looking or answer |
| 🧭 | **Code structure awareness** | Python AST analysis builds call / import / containment / test graphs, so the agent can follow calls across files |
| 📌 | **Validated citations** | Only source that was read yields evidence IDs; an answer citing unread code is rejected as a whole |
| 🛡️ | **Read-only and isolated** | The model reaches code only through symbol IDs, never file paths; repository code is never run; public imports pin a validated public IP |
| ⏱️ | **Bounded execution** | At most 6 decisions and 90 seconds per turn; the model is told what remains, the last step allows only an answer, and repeated actions stop the turn |
| 💰 | **No double billing** | The journal is written before sending, with zero automatic retries; 4xx is recorded as rejected and network failures as unknown, never resent |
| 🔀 | **Two providers** | Separate tool-calling adapters for the OpenAI Responses API and the Anthropic SDK, with per-model reasoning effort |
| 📊 | **Measured** | 5 retrieval strategies × 8 repositories × 170 questions, repository-cluster bootstrap intervals, negative results reported |

## Architecture

```mermaid
flowchart LR
    U(["👤 User"]) --> UI["Browser chat page<br/>English / Chinese"]
    UI -- "Loopback HTTP<br/>CSRF token" --> API["FastAPI workbench<br/>127.0.0.1 only"]
    subgraph PREP["Prepared once at import"]
        direction TB
        SRC["Python repository snapshot"] --> AST["AST parsing"]
        AST --> IDX[("SQLite index<br/>BM25")]
        AST --> VEC[("Vector index<br/>MiniLM, optional")]
        AST --> GRAPH[("Relation graph<br/>call · import · contain · test")]
    end
    API --> AGENT["LangGraph agent<br/>decide ⇄ tool"]
    AGENT --> TOOLS["Read-only tools<br/>search_code · read_code · related_symbols"]
    TOOLS --> IDX
    TOOLS --> GRAPH
    AGENT -- "function calling" --> LLM["OpenAI GPT /<br/>Anthropic Claude"]
    AGENT --> LOG[("Session and request journal<br/>local JSON")]
```

### One agent turn

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant W as Workbench
    participant G as LangGraph loop
    participant M as Model provider
    participant T as Read-only tools
    User->>W: Ask, and approve this turn's budget
    W->>G: Start a turn (bound to session and code snapshot)
    loop At most 6 decisions within 90 seconds
        G->>G: Write the request journal first
        G->>M: Question + recent history + observations + decisions left
        M-->>G: A tool call, or a final decision
        G->>T: Run the tool after validating arguments
        T-->>G: Source and evidence IDs, or an error
    end
    G->>G: Check every citation comes from source that was read
    G-->>W: Cited answer / clarification / insufficient context
    W-->>User: Show steps, answer and cited source
    Note over G,M: The last decision allows only an answer; 4xx is rejected and network failures are unknown, never retried
```

Tool bounds, request states and provider adapters are described in [Agent design](docs/agent-design.md).

## What the experiments found

Numbers come from the expanded test set in [RESULTS.md](RESULTS.md) (5 repositories, 120 questions), at K = 10:

- **Hybrid (BM25 + vectors) is best overall**: NDCG@10 0.5947, Recall@10 0.7944.
- **Structure re-ranking did not improve aggregate quality**: full Structure versus Hybrid changes NDCG@10 by **−0.0839**, with a repository-cluster 95% interval of [−0.1356, −0.0381], entirely below zero.
- **Cross-file recall rose, but ranking got worse**: on 40 cross-file questions, Recall@10 rose from **0.7083 to 0.7500** while NDCG@10 fell from 0.5268 to 0.4995.
- **Cause**: ablations show call-edge promotion mostly displaced stronger direct matches. The agent's search tool therefore keeps BM25 and exposes the graph as an on-demand tool rather than a fixed bonus. The two approaches have not been compared directly.

> Relevance labels remain provisional and are not human-reviewed. Denominators, costs and uncertainty are in [RESULTS.md](RESULTS.md).

## Using real models

From the project folder, copy `.env.example` to `.env.local` (git-ignored), add this project's keys, then start:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\start-workbench.ps1
```

A key set in `.env.local` wins; an empty one falls back to the global environment variable of the same name. The script also installs the Dense extra, downloads the embedding model once, and adds `--git-proxy` when it finds a local proxy. Each turn still asks for cost approval. Step-by-step setup, from installing the tools to importing a repository, asking and stopping, is in the [user guide quick start](docs/guide.md#quick-start).

## Scope and limits

- Python only; single user, listening on `127.0.0.1` only; no private-repository authentication.
- Static relations are heuristic. Dynamic dispatch and runtime imports can miss edges, and a missing edge does not prove there is no call.
- Retrieval relevance labels are provisional. The agent has only 3 real-model acceptance turns and no large-scale effectiveness evaluation yet.
- Costs are estimates from published prices, not bills.

## Documentation

| Purpose | Documents |
| --- | --- |
| Startup, launch flags, replay, development commands | [User guide](docs/guide.md) |
| Agent loop, tools, citation validation, request states | [Agent design](docs/agent-design.md), [Agent v1 record](docs/agent-v1.md) |
| System design and strategy definitions | [Architecture](docs/architecture.md), [Baselines](docs/baselines.md), [Structure retrieval](docs/structure.md) |
| Results and evaluation methods | [RESULTS.md](RESULTS.md), [Benchmarks](docs/benchmarks.md), [Evaluation](docs/evaluation.md), [Reproduction](docs/reproduction.md) |
| Containers and delivery history | [Docker](docs/docker.md), [Project status](docs/status.md), [Delivery](docs/delivery.md) |
