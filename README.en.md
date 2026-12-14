[简体中文](README.md) | [English](README.en.md)

<div align="center">

# SACR · Chat with your code repository

**An AI code assistant for Python repositories. It searches, reads source and follows call relationships on its own, and cites the exact lines behind every answer.**

![Chat demo](docs/assets/agent-demo.gif)

</div>

## ✨ Highlights

- **Chat like ChatGPT**: pick a repository and ask; follow-up questions keep context. Conversations are saved and can be filed into folders or deleted, and repositories can be renamed.
- **GPT or Claude**: switch the deciding model between OpenAI GPT and Anthropic Claude (Opus, Sonnet, Haiku and more); with a key configured, refresh to list the models that key can use.
- **Visible investigation**: every agent step (searches, which file and lines it read, which related symbols it checked) appears live and can be expanded.
- **Grounded answers**: each claim carries citation markers that open the exact source. Citations may only refer to code the agent actually read in this turn, and the system validates them.
- **Structure-aware**: AST-based call, import, containment and test relations let the agent follow call chains across files.
- **Safe and bounded**: repository code is read, never executed; the model addresses code by symbol IDs, never file paths; at most 6 steps and 90 seconds per turn, with per-turn cost approval for paid calls. API keys come only from environment variables by default, and imports connect directly to a validated public IP; relaxing either needs an explicit startup flag.
- **Backed by experiments**: five retrieval strategies were compared under frozen settings on 8 repositories and 170 questions (see below).

## 🚀 Try it in one minute (no API key)

Requires [uv](https://docs.astral.sh/uv/getting-started/installation/) and Git. These commands load a saved real conversation without calling any paid model:

```powershell
uv sync --locked --dev
uv run --locked python scripts/agent_demo.py --replay --output artifacts/agent-replay
uv run --locked sacr workbench serve --workspace artifacts/agent-replay/workspace
```

Open <http://127.0.0.1:8765/> and pick the saved real conversation.
To analyze your own repository, click **＋ Import repository** and paste a public GitHub URL or a local directory; once it is ready, pick a model and ask. The five-strategy evaluation page remains at `/lab`.

### Using real models

Each project uses its own API keys: copy `.env.example` to `.env.local` (git-ignored, never committed), add this project's keys, then start:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\start-workbench.ps1
```

The script loads the keys from `.env.local` into this server process only; a key left empty there falls back to the global variable of the same name, so different projects can use different keys. It also installs the Dense extra, downloads the embedding model once, and adds `--git-proxy` when it finds a proxy on this machine (environment or Windows system proxy). Each turn still asks for cost approval.

Optional startup flags (both off by default):

| Flag | Effect |
| --- | --- |
| `--allow-browser-keys` | Lets the chat page's **API keys** dialog accept keys, kept only in server memory: never written to disk or shown again, and forgotten on shutdown |
| `--git-proxy http://127.0.0.1:10808` | Sends public Git imports through a proxy on this machine (local addresses only); the proxy resolves hostnames, so local IP pinning is skipped |

> On Windows, if importing a deeply nested repository reports a path over 260 characters, enable long paths or use a shorter `--workspace`.

![Chat interface](docs/assets/agent-chat.png)

## 🧠 How it works

```text
                ┌──────────── Offline preparation (once per import) ────────────┐
Python repo ──→ AST parsing ──→ chunks ──→ SQLite index (BM25)
                                      ├─→ vector index (all-MiniLM-L6-v2)
                                      └─→ relation graph (call / import / containment / test)

Question ──→ LangGraph agent loop (up to 6 steps)
              ├─ search_code      lexical search for code locations
              ├─ read_code        read lines of a symbol and mint an evidence ID
              └─ related_symbols  inspect neighbors in the relation graph
         ──→ cited answer (every citation validated)
```

| Layer | Technology |
| --- | --- |
| Agent orchestration | LangGraph state graph, native OpenAI function calling, Anthropic SDK tool use, Pydantic argument validation |
| Retrieval | BM25, Sentence-Transformers vectors, RRF hybrid fusion, graph-based structure reranking |
| Code understanding | Python `ast` static analysis, call and import resolution |
| Service | FastAPI + Uvicorn on loopback; persistent sessions, idempotent turns, cancellation |
| Engineering | uv, pytest, Ruff, Windows / Linux CI, Docker |

## 📊 What the experiments found

The project started from a research question: **does repository structure help retrieve more relevant code?**

- Five strategies (BM25, Dense, Hybrid, Symbol-aware, Structure-aware) were compared in 45 frozen runs over 8 repositories and 170 questions.
- **Hybrid (BM25 + vectors) is the best overall.** Structure reranking raised Recall@10 on cross-file questions from 0.71 to 0.75, but lowered aggregate NDCG@10 by about 0.08 (repository-cluster bootstrap 95% interval entirely below zero).
- Ablations traced the loss mainly to **call-relation boosts displacing stronger direct matches**. The agent uses the graph differently: instead of boosting neighbors by a fixed rule, it exposes the graph as a tool consulted when needed. The two approaches have not yet been compared directly.

> Note: the agent has three live acceptance turns plus offline tests; no large-scale effectiveness evaluation yet, and relevance labels are provisional. Full metrics, statistics and limitations follow below and in [RESULTS.md](RESULTS.md).

---

## Research details: Structure-Aware Code Retrieval and Evaluation

## Python repository investigation agent

Ask how a function works, trace an implementation across files, or locate an error path.
The FastAPI workbench now includes a LangGraph agent that chooses among code search,
source reads and static relationships. Follow-up questions share a pinned snapshot.
Each turn saves the tool events, cited lines, request state, token usage and estimated cost.

```powershell
uv run --locked sacr workbench serve
```

Open [the agent](http://127.0.0.1:8765/) and use **＋ Import repository**. The agent
needs the index and graph only, and every paid turn asks for approval. The deterministic
offline decision fixture (`offline_fixture`) remains in the API and tests for free replays
and CI; it is no longer shown in the page.
The [agent guide](docs/agent-v1.md) includes a zero-cost replay of three real acceptance
turns, including a failed decision and a successful recovery from a tool error.

## Original retrieval and QA delivery

**Does repository structure help retrieve the right code for LLM questions?**
This Python CS / AI Systems project compares BM25, Dense, Hybrid, Symbol-aware and
Structure-aware retrieval, then uses the retrieved evidence for cited repository QA.
It combines a local browser workbench with reproducible experiments and saved results.

The agreed scope is delivered: the core system, experiment pipeline, M9 browser
workflow, bilingual homepages and bilingual interface. Final review and local
verification are complete; research limitations remain explicit. Further features
or experiments are optional, separately requested work. See [status](docs/status.md)
and the [delivery record](docs/delivery.md) for checks and remaining limitations.

## What you can do

- Import a public HTTPS Git repository or local Python directory, record its source
  version, and prepare reusable indexes, vectors and a static relationship graph.
- Ask one question and compare five retrieval strategies under shared settings.
  Inspect ranked code, file paths, line numbers, scores and relationship provenance.
- Preview contexts without a model API, or explicitly approve one shared answering
  model and budget to generate separate answers from those contexts.
- Compare citations, latency, reported tokens and cost estimates; reopen saved
  history without repeating retrieval or generation.
- Reproduce Recall@K, Precision@K, MRR, NDCG, latency and structure ablations using
  versioned benchmarks, configurations and offline verification.

## Interface

![Five-strategy comparison showing saved Requests answers in the local workbench](docs/assets/workbench.jpg)

Actual browser view of the [archived Requests run](reports/m9c-live/README.md).
This is a saved result, not a new generation or a correctness score. The original
question and model answers remain unchanged. Evidence controls open the saved code
and line numbers; narrower screens can scroll the five columns horizontally. This
Stage 1 screenshot retains the Chinese interface from that checkpoint. The current
page offers **Interface language / 界面语言** selection between English and 简体中文.

## Workbench quickstart

Install Git and [uv](https://docs.astral.sh/uv/getting-started/installation/).
Use PowerShell; Python 3.12 is selected by `.python-version` and uv can install it.

```powershell
git clone https://github.com/Shenggyyy/structure-aware-code-retrieval.git
cd structure-aware-code-retrieval
uv sync --locked --dev --extra dense
uv run --locked --extra dense sacr prepare-model --cache artifacts/models
uv run --locked --extra dense sacr workbench serve --workspace artifacts/workbench --model-cache artifacts/models --port 8765
```

Initial dependency/model installation and public repository import need network
access. Previews use local CPU model weights and require no API key or GPU. Keep
this terminal running and open [the local workbench](http://127.0.0.1:8765/).
Stop it with Ctrl+C; choose another `--port` if needed.

The Python HTTP layer uses FastAPI routes and Uvicorn; the packaged HTML/CSS/JS
interface and `sacr workbench serve` options remain unchanged. After updating,
run `uv sync --locked --dev --extra dense` and restart with the same workspace.
See the [HTTP migration notes](docs/http-migration.md) for code navigation and checks.

Use **Interface language / 界面语言** to switch the shared interface. A saved choice takes priority;
otherwise the first browser language selects Chinese when it starts with `zh`, and
English in other cases. The choice persists when browser storage is available.
Switching changes interface wording only: questions, code, answers and raw records
keep their original text, with no network request or paid action from the switch.

1. Enter a public HTTPS Git URL or local directory. For a remote source, an exact
   commit in the ref field makes the version reproducible; `HEAD` resolves the
   current version. Local paths refer to the server's filesystem.
2. Select **Import and prepare / 导入并准备**, then inspect source identity and
   parsing, vector and graph status. Imported repository code is read statically;
   its dependencies, install scripts and tests are not executed.
3. Enter a question and select **Preview all five strategies / 运行五策略预览**. Compare code
   evidence; missing or failed strategies remain visible rather than being invented.
4. For optional answers, prepare a plan and review its model, request limit and total
   estimate. Explicitly confirm paid generation and budget. Configure
   `OPENAI_API_KEY` only in the server's local environment before starting it;
   restart the server after environment changes. Never enter the key in this page.
   (The agent chat page at `/agent` also reads keys from the environment by default.
   Start with `--allow-browser-keys` to enable its **API keys** dialog; keys entered
   there stay in server memory only and are never saved.)
5. Open answer citations to inspect source. Use **History / 历史记录** to reopen
   the saved comparison. Reopening or refreshing does not repeat paid requests.

Starting the server, importing, previewing, planning and viewing history do not
call an answering model. Approved generation sends the question and selected code
context to the provider. The default workflow requests no LLM judge. Unknown
request outcomes are preserved without automatic retries; costs are estimates,
not invoices. See the [full startup and recovery guide](docs/workbench.md).

## View saved answers without model installation

From this project root, the following separate quickstart uses the published
archive. It requires neither an API key nor embedding weights after installation:

```powershell
uv sync --locked --dev
$replay = Join-Path "artifacts" ("workbench-demo-" + [guid]::NewGuid().ToString("N"))
Expand-Archive -LiteralPath reports/m9c-live/run.zip -DestinationPath $replay
uv run --locked --offline sacr workbench serve --workspace "$replay" --port 8765
```

Open the local workbench, choose **History / 历史记录**, and open **How are request URLs
prepared?** The displayed API call count belongs to the historical run; viewing it
makes no new request. The [archive guide](reports/m9c-live/README.md#portable-offline-replay)
includes integrity verification. For a model-free indexing/search/evaluation example,
use the [offline demonstration](docs/demo.md).

## What the experiments show

| Evidence | Finding and interpretation |
| --- | --- |
| [Retrieval results](RESULTS.md) | 45 runs on eight snapshots and 170 questions. Full Structure did not improve aggregate quality over Hybrid on expanded test candidates. Cross-file recall improved while ranking quality declined. |
| [Model-assisted assessment](reports/m7e-live/README.md) | The cumulative v2 protocol accepts 58 judgments, rejects one and retains one historical unknown out of 60 planned rows. Protocol acceptance is not true correctness. |
| [Browser acceptance](reports/m9c-live/README.md) | Five strategies returned five real answers to one approved question; citations, usage, history and restart were checked. This validates a workflow, not a strategy ranking. |

Detailed metrics, denominators, costs, negative results and uncertainty live in
those linked reports, rather than being repeated here. The
[generated overview](reports/overview/report.md) summarizes validated saved runs.

## Limits

Python only, one repository per question, public HTTPS or local sources, and a
single-user server bound to `127.0.0.1`. There is no private-repository authentication,
coding agent, model training or distributed service. Static relationships are
heuristics; exact vector search and BM25 still score the full corpus.

Relevance labels remain **provisional**. Sparse labels, small exposed evaluation
sets and incomplete semantic-score coverage limit generalization. Do not tune on
exposed test results and call them held out. Automatic citation ID/path/line checks
are separate from model semantic assessments; neither is human-reviewed ground
truth. Unlabeled interactive questions display no Recall, NDCG or correctness rate.
Identical answers across strategies are valid. Human review is optional.

## Architecture and repository layout

The existing pipeline is **snapshot → Python AST → SQLite index / local vectors /
static graph → retrieval → bounded context → cited QA**. Evaluation uses the same
retrieval contracts with frozen benchmarks. See [architecture](docs/architecture.md).

```text
src/structure_aware_retrieval/  Parser, indexes, retrieval, evaluation, QA, workbench
tests/                        Offline tests and synthetic fixtures
benchmarks/ + configs/         Versioned inputs, provenance and fixed settings
scripts/                      Experiment runners, verification and smoke checks
reports/                      Historical evidence and generated results overview
docs/                         Technical guides, protocols and delivery records
artifacts/                    Ignored local snapshots, caches and saved user runs
Dockerfile + .github/          CPU containers and Windows/Linux CI
```

## Documentation

Both homepages cover the same scope and quickstarts. Deeper guides and historical
reports below are currently in English; the project brief also includes Chinese
CV wording. No separate translated technical guide is implied.

| Purpose | Main document |
| --- | --- |
| Browser import, preview, paid confirmation and history | [Workbench](docs/workbench.md) |
| CLI reproduction and experiment commands | [Reproduction](docs/reproduction.md), [frozen experiments](docs/experiments.md) |
| Findings, scope and evaluation limits | [Results](RESULTS.md), [benchmarks](docs/benchmarks.md), [evaluation](docs/evaluation.md) |
| System and strategy definitions | [Architecture](docs/architecture.md), [baselines](docs/baselines.md), [structure](docs/structure.md) |
| QA, semantic assessment and optional human review | [QA](docs/qa.md), [LLM evaluation](docs/llm-evaluation.md), [review tools](docs/review.md) |
| Present the project or inspect saved evidence | [Project brief](docs/project-brief.md), [offline demo](docs/demo.md) |
| CPU containers and persistent workspaces | [Docker](docs/docker.md) |
| Accepted scope, historical stages and final handover | [Status](docs/status.md), [roadmap](docs/roadmap.md), [delivery](docs/delivery.md) |

## Development and contribution

```powershell
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked pytest --cov --cov-report=term-missing
uv run --locked python scripts/summarize_results.py --output reports/overview --check
uv build
```

Use four spaces, type annotations, `snake_case` functions/modules, `PascalCase`
classes and `test_*.py` tests. Ruff uses a 100-character limit; format with
`uv run --locked ruff format .`. Add `--extra dense` to uv commands when retaining
optional Dense dependencies. Tests are offline after installation; coverage is
reported without a percentage gate. CI also builds both CPU container targets and
runs their installed-runtime smoke checks without networking.

Browser localization tests use Node.js on `PATH`, without npm dependencies. Run
`uv run --locked pytest tests/workbench/test_i18n.py` for those contracts; pytest
skips them locally if Node is unavailable. CI explicitly checks Node availability
before testing. Serving the workbench does not require Node.

Keep code, tests and documentation aligned; commit `uv.lock` with dependency changes.
Preserve historical results, licenses and provenance. Keep user data in ignored
`artifacts/` and credentials out of Git. Use focused imperative commits and describe
behavior, validation and experimental comparability in PRs. The owner reviews,
commits and pushes each stage. Final delivery closes the agreed scope; future
features or experiments require a separate request.
