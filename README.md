<h1 align="center">🔎 SACR · 与你的代码仓库对话</h1>

<p align="center"><strong>读懂陌生 Python 仓库的代码问答 Agent</strong><br>自己搜索、读源码、顺着调用关系追查 · 每条结论都附经过校验的源码出处 · 只读、不执行仓库代码</p>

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

<p align="center"><a href="README.en.md">English</a> · <a href="docs/guide.zh-CN.md">使用指南</a> · <a href="docs/agent-design.zh-CN.md">Agent 设计</a> · <a href="docs/architecture.md">系统架构</a> · <a href="RESULTS.md">评测结果</a></p>

<p align="center"><img src="docs/images/agent-chat.jpg" alt="对话页：调查步骤、带引用的回答与来源证据" width="860"></p>

<table>
  <tr>
    <td width="50%"><img src="docs/images/agent-steps.jpg" alt="调查步骤：一次越界读取失败后自行修正"><p align="center"><sub>调查步骤：越界读取失败后，模型根据报错修正行范围</sub></p></td>
    <td width="50%"><img src="docs/images/agent-import.jpg" alt="导入公开 GitHub 仓库或本地目录"><p align="center"><sub>导入仓库：公开 GitHub 地址或本地目录</sub></p></td>
  </tr>
</table>

<details>
<summary>更多截图：对话动图、第一阶段五策略检索对比</summary>
<p align="center"><img src="docs/assets/agent-demo.gif" alt="对话演示动图" width="760"></p>
<p align="center"><img src="docs/assets/workbench.jpg" alt="第一阶段工作台：同一问题的五种检索策略对比" width="760"></p>
</details>

<p align="center"><sub>截图数据为合成或公开示例数据：对话来自仓库内置示例仓库的免费离线回放，五策略对比来自已归档的公开仓库 Requests 问答。</sub></p>

## 目录

- [概览](#概览)
- [核心亮点](#核心亮点)
- [系统架构](#系统架构)
- [实验发现](#实验发现)
- [使用真实模型](#使用真实模型)
- [适用范围与局限](#适用范围与局限)
- [文档导航](#文档导航)

## 概览

SACR 面向“接手一个陌生 Python 仓库”的场景：跨文件追踪调用链和对应测试很耗时，而通用 AI 问答常常编造出处。导入仓库后，Agent 会用三个只读工具（搜索代码、读取源码、查看相关符号）自行查证，回答中的每条结论都必须引用它本轮实际读过的源码行，由系统校验。决策模型可在 OpenAI GPT 与 Anthropic Claude 之间切换，每轮付费调用前需要确认预算。

项目的第一阶段是一个检索研究：**代码仓库的结构信息，能否帮助检索到更相关的代码？** 五种检索策略在 8 个仓库、170 个问题上做了固定配置的对比实验，结论（包括负面结论）见[实验发现](#实验发现)。

### 快速演示

需要 Git 和 [uv](https://docs.astral.sh/uv/getting-started/installation/)。以下命令加载一段已保存的真实对话，**不调用任何付费模型，也不需要 API key**：

```powershell
git clone https://github.com/Shenggyyy/structure-aware-code-retrieval.git
cd structure-aware-code-retrieval
uv sync --locked --dev
uv run --locked python scripts/agent_demo.py --replay --output artifacts/agent-replay
uv run --locked sacr workbench serve --workspace artifacts/agent-replay/workspace
```

打开 <http://127.0.0.1:8765/>，在左侧选择历史对话。第二轮展示了一次越界读取失败、模型根据报错修正行范围、再引用测试断言作答的完整过程；第三轮展示了找不到证据时如何拒答。看完后在终端按 `Ctrl+C` 停止。

### 验证证据

`main` [验证提交 `7ee6d29`](https://github.com/Shenggyyy/structure-aware-code-retrieval/commit/7ee6d2981d8d7d43acc1d3aceb3e2aef1dc08f14) · [已通过的 GitHub Actions 运行与日志](https://github.com/Shenggyyy/structure-aware-code-retrieval/actions/runs/49240182926)

| 检查 | 复现命令 | 该提交的结果 |
| --- | --- | --- |
| 测试（Linux） | `uv run --locked pytest` | 1298 项通过 |
| 测试（Windows） | 同上 | 1297 项通过，1 项跳过 |
| 代码风格 | `uv run --locked ruff check .` 和 `ruff format --check .` | 通过 |
| 已发布结果校验 | `uv run --locked python scripts/summarize_results.py --output reports/overview --check` | 通过 |
| CPU 容器 | `docker build --target base .`（另有 `dense` 目标） | 两个目标构建并通过冒烟检查 |

检索实验的完整数据、统计方法和局限见 [RESULTS.md](RESULTS.md)。Agent 目前完成了 3 轮真实模型验收和离线测试，**尚未做大规模效果评测**，因此这里不报告 Agent 的正确率。

## 核心亮点

| | 能力 | 实现方式 |
| --- | --- | --- |
| 🔁 | **自主多步查证** | LangGraph 决策—工具循环 + 原生 function calling，模型根据工具结果决定继续查还是作答 |
| 🧭 | **理解代码结构** | Python AST 静态分析，建立调用 / 导入 / 包含 / 测试四类关系图，可沿调用链跨文件追查 |
| 📌 | **引用可校验** | 只有读到的源码产生证据 ID；结论引用未读过的代码时整个回答判为无效 |
| 🛡️ | **只读与隔离** | 模型只能用符号 ID 访问代码，碰不到文件路径；不执行仓库代码；导入公开仓库时绑定已校验的公网 IP |
| ⏱️ | **有界执行** | 每轮最多 6 次决策、90 秒；告知模型剩余次数，最后一步只开放作答；重复动作立即停止 |
| 💰 | **不重复计费** | 请求前先写日志、零自动重试；4xx 记为已拒绝，网络中断记为结果未知，不会自动重发 |
| 🔀 | **双模型适配** | OpenAI Responses API 与 Anthropic SDK 各一套工具调用适配，可按模型选择思考强度 |
| 📊 | **有评测数据** | 5 种检索策略 × 8 个仓库 × 170 个问题，按仓库聚类的 bootstrap 置信区间，如实报告负面结果 |

## 系统架构

```mermaid
flowchart LR
    U(["👤 用户"]) --> UI["浏览器对话页<br/>中英双语"]
    UI -- "本机 HTTP<br/>CSRF 令牌" --> API["FastAPI 工作台<br/>仅监听 127.0.0.1"]
    subgraph PREP["导入时一次完成"]
        direction TB
        SRC["Python 仓库快照"] --> AST["AST 解析"]
        AST --> IDX[("SQLite 索引<br/>BM25")]
        AST --> VEC[("向量索引<br/>MiniLM，可选")]
        AST --> GRAPH[("关系图<br/>调用·导入·包含·测试")]
    end
    API --> AGENT["LangGraph Agent<br/>决策 ⇄ 工具"]
    AGENT --> TOOLS["只读工具<br/>search_code · read_code · related_symbols"]
    TOOLS --> IDX
    TOOLS --> GRAPH
    AGENT -- "function calling" --> LLM["OpenAI GPT /<br/>Anthropic Claude"]
    AGENT --> LOG[("会话与请求日志<br/>本地 JSON")]
```

### Agent 一轮的执行流程

```mermaid
sequenceDiagram
    autonumber
    actor 用户
    participant W as 工作台
    participant G as LangGraph 循环
    participant M as 模型服务商
    participant T as 只读工具
    用户->>W: 提问，并确认本轮预算
    W->>G: 新建一轮（绑定会话与代码快照）
    loop 最多 6 次决策，90 秒内
        G->>G: 先写请求日志
        G->>M: 问题 + 近期历史 + 已有观察 + 剩余次数
        M-->>G: 调用工具，或给出最终决定
        G->>T: 校验参数后执行工具
        T-->>G: 源码与证据 ID，或错误信息
    end
    G->>G: 校验每条引用都来自已读源码
    G-->>W: 带引用的回答 / 追问 / 证据不足
    W-->>用户: 展示调查步骤、回答与来源源码
    Note over G,M: 最后一次决策只开放作答；4xx 记为已拒绝，网络中断记为结果未知，均不重试
```

工具限制、请求状态和两家模型的适配细节见 [Agent 设计](docs/agent-design.zh-CN.md)。

## 实验发现

数字来自 [RESULTS.md](RESULTS.md) 中扩展测试集（5 个仓库、120 个问题）的结果，K = 10：

- **Hybrid（BM25 + 向量）综合最好**：NDCG@10 为 0.5947，Recall@10 为 0.7944。
- **结构重排没有带来整体提升**：完整 Structure 策略相比 Hybrid，NDCG@10 变化 **−0.0839**，按仓库聚类的 95% 区间为 [−0.1356, −0.0381]，完全小于 0。
- **跨文件问题召回有提升，但排序变差**：在 40 个跨文件问题上，Recall@10 从 **0.7083 升到 0.7500**，NDCG@10 从 0.5268 降到 0.4995。
- **原因定位**：消融实验显示，主要是调用关系加分挤掉了原本更准确的直接匹配。因此 Agent 的搜索工具保留 BM25，把关系图做成按需查看的工具，而不是固定加分。两种方式尚未做直接对比实验。

> 相关性标签仍为暂定标签，未经人工审核。完整的统计分母、费用和不确定性见 [RESULTS.md](RESULTS.md)。

## 使用真实模型

在项目目录中，把 `.env.example` 复制为 `.env.local`（已被 git 忽略），填入本项目专用的 key，然后一键启动：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\start-workbench.ps1
```

`.env.local` 里填了的 key 优先，没填的沿用系统里同名的环境变量。脚本还会安装向量依赖、首次下载向量模型，并在检测到本机代理时加上 `--git-proxy`。选好模型后每轮仍需确认费用。从安装工具到导入仓库、提问、停止的完整步骤，见[使用指南 · 快速开始](docs/guide.zh-CN.md#快速开始)。

## 适用范围与局限

- 只支持 Python；服务面向单用户，只监听 `127.0.0.1`；不支持私有仓库认证。
- 静态关系是启发式分析，动态分派和运行时导入可能缺边；缺边不代表没有调用关系。
- 检索评测的相关性标签为暂定标签；Agent 只做过 3 轮真实模型验收，尚无大规模效果评测。
- 费用是按公布价格的估算值，不是实际账单。

## 文档导航

| 阅读目的 | 文档 |
| --- | --- |
| 启动、启动开关、历史回放、开发命令 | [使用指南](docs/guide.zh-CN.md) |
| Agent 循环、工具、引用校验、请求状态 | [Agent 设计](docs/agent-design.zh-CN.md)、[Agent v1 开发记录（英文）](docs/agent-v1.md) |
| 系统设计与检索策略定义（英文） | [架构](docs/architecture.md)、[基线](docs/baselines.md)、[结构检索](docs/structure.md) |
| 实验结果与评估方法 | [RESULTS.md](RESULTS.md)、[Benchmark](docs/benchmarks.md)、[评估](docs/evaluation.md)、[复现](docs/reproduction.md) |
| 容器与历史交付记录（英文） | [Docker](docs/docker.md)、[项目状态](docs/status.md)、[交付记录](docs/delivery.md) |
