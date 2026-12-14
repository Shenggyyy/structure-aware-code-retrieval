[简体中文](README.md) | [English](README.en.md)

<div align="center">

# SACR · 与你的代码仓库对话

**一个能读懂 Python 仓库的 AI 代码助手：自己搜索、读代码、顺着调用关系追查，每句回答都附上源码出处。**

![对话演示](docs/assets/agent-demo.gif)

</div>

## ✨ 亮点

- **像 ChatGPT 一样对话**：选中仓库就能直接提问，支持多轮追问；对话自动保存，可建分区归类、删除，仓库可自定义名称。
- **GPT 与 Claude 可选**：决策模型可在 OpenAI GPT 与 Anthropic Claude（Opus、Sonnet、Haiku 等）之间切换；配置 key 后还能刷新列出该 key 实际可用的模型。
- **看得见的调查过程**：Agent 每一步做了什么（搜索、读取哪个文件第几行、查看哪些相关函数）都实时展示，可以展开查看细节。
- **回答有据可查**：每条结论都带引用角标，点击即可看到对应源码。引用只能来自 Agent 本轮真正读过的代码，由系统校验，减少幻觉。
- **能理解代码结构**：基于 AST 静态分析建立调用、导入、包含和测试关系图，Agent 可以顺着调用链跨文件追查。
- **安全、可控**：只读不执行仓库代码；模型只能通过符号 ID 访问代码，不能接触文件路径；每轮最多 6 步、90 秒，付费调用前需要逐轮确认费用。API key 默认只从环境变量读取，导入默认直连并绑定已校验的公网 IP，放宽任一项都需要启动时显式开启。
- **有实验支撑**：五种检索策略在 8 个仓库、170 个问题上做过固定配置的对比实验，详见下文。

## 🚀 一分钟体验（无需 API key）

需要 [uv](https://docs.astral.sh/uv/getting-started/installation/) 和 Git。以下命令会加载一段已保存的真实对话，不调用任何付费模型：

```powershell
uv sync --locked --dev
uv run --locked python scripts/agent_demo.py --replay --output artifacts/agent-replay
uv run --locked sacr workbench serve --workspace artifacts/agent-replay/workspace
```

打开 <http://127.0.0.1:8765/>，在左侧选择历史对话即可查看这段已保存的真实对话。
想分析自己的仓库，点击左侧“＋ 导入仓库”，粘贴公开的 GitHub 地址或本地目录；导入完成后选好模型就能直接提问。五种检索策略的对比实验页保留在 `/lab`。

### 使用真实模型

每个项目使用自己的 API key：把 `.env.example` 复制为 `.env.local`（已被 git 忽略，不会提交），填入本项目专用的 key，然后一键启动：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\start-workbench.ps1
```

脚本只把 `.env.local` 里的 key 加载到本次服务进程，`.env.local` 里填了的 key 优先，没填的沿用系统里同名的全局环境变量，因此不同项目可以各用一组 key。它还会安装向量依赖、首次下载向量模型，并在检测到本机代理（环境变量或 Windows 系统代理）时自动加上 `--git-proxy`。选好模型后，每轮仍需确认费用。

可选的启动开关（默认都关闭）：

| 开关 | 作用 |
| --- | --- |
| `--allow-browser-keys` | 允许在对话页的“API 密钥”窗口填写 key；key 只保存在服务进程内存中，不写盘、不回显，服务停止即失效 |
| `--git-proxy http://127.0.0.1:10808` | 让公开仓库导入走本机代理（仅接受本机地址）；此时由代理解析域名，本地 IP 绑定检查不生效 |

> Windows 上导入目录层级很深的仓库时，若提示路径超过 260 字符，请开启系统长路径支持，或使用更短的 `--workspace`。

![对话界面](docs/assets/agent-chat.png)

## 🧠 工作原理

```text
                ┌──────────── 离线准备（导入仓库时一次完成） ────────────┐
Python 仓库 ──→ AST 解析 ──→ 代码块 ──→ SQLite 索引（BM25）
                                    ├─→ 向量索引（all-MiniLM-L6-v2）
                                    └─→ 关系图（调用 / 导入 / 包含 / 测试）

用户提问 ──→ LangGraph Agent 循环（最多 6 步）
              ├─ search_code      关键词搜索代码位置
              ├─ read_code        读取指定函数的源码行，生成证据 ID
              └─ related_symbols  沿关系图查看相关函数
          ──→ 带引用的回答（每个引用都经过校验）
```

| 层 | 技术 |
| --- | --- |
| Agent 编排 | LangGraph 状态图、OpenAI 原生 function calling、Anthropic 官方 SDK tool use、Pydantic 参数校验 |
| 检索 | BM25、Sentence-Transformers 向量、RRF 混合检索、基于关系图的结构重排 |
| 代码理解 | Python `ast` 静态分析、调用与导入解析 |
| 服务 | FastAPI + Uvicorn，本机运行；会话持久化、幂等提交、可取消 |
| 工程 | uv、pytest、Ruff、Windows / Linux CI、Docker |

## 📊 实验发现

项目先做了一个研究问题：**代码仓库的结构信息，能否帮助检索到更相关的代码？**

- 在 8 个仓库、170 个问题上对比了 BM25、Dense、Hybrid、Symbol-aware、Structure-aware 五种策略，共 45 组固定配置实验。
- **Hybrid（BM25 + 向量）综合表现最好**；结构重排在跨文件问题上把 Recall@10 从 0.71 提高到 0.75，但整体排序质量 NDCG@10 下降约 0.08（按仓库聚类 bootstrap 的 95% 区间完全小于 0）。
- 消融实验定位到主要原因是**调用关系加分挤掉了原本更准确的直接匹配**。Agent 采用了另一种使用关系图的方式：不按固定规则给关系邻居加分，而是把关系图做成工具，由 Agent 按需查看。两种方式尚未做直接对比实验。

> 说明：Agent 目前完成了 3 轮真实模型验收和多轮离线测试，尚未做大规模效果评测；相关性标签为暂定标签。完整数据、统计方法和局限见下方及 [RESULTS.md](RESULTS.md)。

---

## 研究与实验详情：Structure-Aware Code Retrieval and Evaluation

## 面向 Python 仓库的代码理解与问题定位 Agent

选择仓库后，可以提问函数行为、跨文件实现和异常路径，并围绕同一快照继续追问。
FastAPI 工作台中的 LangGraph Agent 可以根据工具返回结果选择搜索、读取源码或查询静态关系。
每轮保存实际工具事件、引用行、模型请求状态、token 用量和费用估算。

```powershell
uv run --locked sacr workbench serve
```

打开 [Agent 页面](http://127.0.0.1:8765/)，在左侧“＋ 导入仓库”。
Agent 只需要索引和关系图，每轮付费调用前都需确认费用。离线规则决策（`offline_fixture`）仍保留在 API 与测试中，用于免费回放和 CI，不再出现在网页上。
[开发与演示指南](docs/agent-v1.md)包含三题真实验收的免费回放，其中保留了一次决策格式失败，
以及一次模型根据越界错误纠正读取范围的完整过程。

## 原检索与单轮 QA 阶段交付记录

**代码仓库的结构信息，能否帮助 LLM 为用户问题找到更相关的代码？**
本项目面向 CS / AI Systems，以 Python 仓库为研究对象，对比 BM25、Dense、Hybrid、
Symbol-aware 和 Structure-aware 五种检索策略，并使用检索证据生成带引用的仓库问答。
项目同时提供本地浏览器工作台、可复现的评估实验和可重新查看的历史结果。

当前约定范围已正式交付：核心系统、实验流程、M9 浏览器工作流、中英文首页和双语界面。
最终审查及本地验证已完成，研究局限仍明确保留。后续功能或实验属于需要另行提出的可选扩展。
具体验证与剩余限制见[项目状态](docs/status.md)和[交付记录](docs/delivery.md)。

## 可以做什么

- 导入公开 HTTPS Git 仓库或本地 Python 目录，记录源码版本，准备可复用的索引、向量和静态关系图。
- 对同一个问题，在统一设置下比较五种检索策略，查看代码排名、文件路径、行号、分数和结构关系来源。
- 无需模型 API 即可预览检索上下文；也可以明确批准统一的回答模型和预算，分别根据五种上下文生成回答。
- 比较引用、耗时、模型返回的 token 用量和费用估算；重新打开历史记录无需重复检索或生成。
- 使用版本固定的 benchmark、配置和离线校验，复现实验中的 Recall@K、Precision@K、MRR、NDCG、耗时与结构消融结果。

## 界面展示

![本地工作台中保存的 Requests 问答及五策略对比](docs/assets/workbench.jpg)

这是[已归档 Requests 问答](reports/m9c-live/README.md)的实际浏览器画面，展示的是已保存结果，
不代表本轮新生成，也不是正确率评分。问题和模型回答保留原文。点击证据可以查看保存的源码与行号；
较窄的屏幕可以横向滚动查看五列结果。这张第一阶段截图保留了当时的中文界面；
当前页面可通过 **Interface language / 界面语言** 在 English 和简体中文之间切换。

## 启动工作台

安装 Git 和 [uv](https://docs.astral.sh/uv/getting-started/installation/)，然后使用 PowerShell
执行以下命令。项目通过 `.python-version` 指定 Python 3.12，uv 可以自动安装对应版本。

```powershell
git clone https://github.com/Shenggyyy/structure-aware-code-retrieval.git
cd structure-aware-code-retrieval
uv sync --locked --dev --extra dense
uv run --locked --extra dense sacr prepare-model --cache artifacts/models
uv run --locked --extra dense sacr workbench serve --workspace artifacts/workbench --model-cache artifacts/models --port 8765
```

首次安装依赖、下载模型以及导入公开仓库需要联网。上下文预览使用本地 CPU 模型权重，无需 API key 或 GPU。
保持终端运行，并打开[本地工作台](http://127.0.0.1:8765/)。按 Ctrl+C 停止服务；端口被占用时可修改 `--port`。

Python HTTP 层使用 FastAPI 定义路由、Uvicorn 运行服务，现有 HTML/CSS/JS 界面和
`sacr workbench serve` 参数保持不变。更新代码后，执行 `uv sync --locked --dev --extra dense`，
再使用原工作区重启即可。[HTTP 迁移说明](docs/http-migration.md)提供代码阅读入口和验证记录（英文）。

通过 **Interface language / 界面语言** 切换同一套界面。优先使用已保存的选择；没有有效保存值时，浏览器首选语言
以 `zh` 开头则使用中文，否则使用英文。浏览器允许本地存储时会记住选择。切换仅改变界面文案，
问题、源码、回答和原始记录保留原文，切换动作不会发起网络请求或付费操作。

1. 输入公开 HTTPS Git URL 或本地目录。远程仓库可在 ref 字段填写完整 commit，以固定可复现的版本；
   填写 `HEAD` 则解析当前版本。本地路径对应运行服务的电脑上的目录。
2. 点击 **Import and prepare / 导入并准备**，查看源码版本以及解析、向量和关系图的准备状态。项目只静态读取被导入仓库，
   不执行其依赖安装、安装脚本或测试。
3. 输入问题，点击 **Preview all five strategies / 运行五策略预览**，比较检索到的代码证据。某个策略失败或缺失时会如实显示，不补造结果。
4. 如需模型回答，先生成费用计划，核对模型、请求上限和合计估算，再明确确认付费生成与预算。
   启动服务前，仅在服务端本机环境变量中配置 `OPENAI_API_KEY`；修改环境变量后需重启服务。
   不要在这个页面中输入密钥。（`/agent` 对话页默认同样只读环境变量；用 `--allow-browser-keys` 启动后才会出现 **API 密钥** 设置，在那里填写的密钥只保存在服务进程内存中，不会写入磁盘。）
5. 点击回答中的引用查看源码，通过 **History / 历史记录** 重新打开保存的对比。重新打开或刷新页面不会重复付费请求。

启动服务、导入仓库、预览上下文、生成费用计划和查看历史都不会调用回答模型。
经批准的真实生成会将问题和选中的代码上下文发送给模型提供方。默认流程不调用 LLM 评审。
请求结果未知时会保留该状态，不自动重试；费用为估算值，并非实际账单。
更多说明见[完整启动与恢复指南](docs/workbench.md)。

## 不安装模型，直接查看历史回答

以下是另一种独立启动方式：在项目根目录使用已发布归档。完成依赖安装后，无需 API key 或 embedding 权重。

```powershell
uv sync --locked --dev
$replay = Join-Path "artifacts" ("workbench-demo-" + [guid]::NewGuid().ToString("N"))
Expand-Archive -LiteralPath reports/m9c-live/run.zip -DestinationPath $replay
uv run --locked --offline sacr workbench serve --workspace "$replay" --port 8765
```

打开本地工作台，在 **History / 历史记录** 中选择 **How are request URLs prepared?**。
页面显示的 API 调用次数属于历史运行，查看归档不会产生新请求。
[归档指南](reports/m9c-live/README.md#portable-offline-replay)提供完整性校验步骤。
如需不依赖模型的索引、搜索与评估示例，可使用[离线演示](docs/demo.md)。

## 实验说明了什么

| 实验依据 | 结果与解释 |
| --- | --- |
| [检索结果](RESULTS.md) | 在八个仓库快照、170 个问题上完成 45 次运行。在扩展候选集的测试中，完整 Structure 策略的整体质量没有优于 Hybrid；跨文件召回有所提高，但排序质量下降。 |
| [模型辅助评审](reports/m7e-live/README.md) | 累计 v2 协议在 60 个计划评审项中接受 58 项、拒绝一项，并保留一项历史未知结果。协议接受数量不代表真实正确率。 |
| [浏览器验收](reports/m9c-live/README.md) | 对一个已批准的问题，五种策略均返回真实回答，并检查了引用、用量、历史重开与服务重启。这验证的是工作流程，不是策略排名。 |

详细指标、统计分母、费用、负面结果和不确定性统一保留在上述报告中，避免在首页重复维护。
[自动生成的结果总览](reports/overview/report.md)汇总了已校验的历史运行。

## 适用范围与局限

目前只支持 Python，每个问题对应一个仓库，输入为公开 HTTPS 或本地源码，服务面向单用户并绑定
`127.0.0.1`。项目不包含私有仓库认证、Coding Agent、模型训练或分布式服务。
静态关系采用启发式分析；精确向量搜索和 BM25 仍需对整个语料库计算分数。

相关性标签仍标记为 **provisional（暂定）**。标签稀疏、规模较小且已公开的评估集，以及不完整的语义评分覆盖，
都限制了结论的推广范围。不能根据已公开的测试结果调参后，再将其称为未见过的测试集。
引用 ID、路径和行号的自动检查与模型语义评分是两类不同检查，均不能视为经真人审核的标准答案。
没有相关性标签的交互问题不展示 Recall、NDCG 或正确率。不同策略生成相同回答是有效结果。
人工审核保留为可选扩展。

## 架构与目录

现有流程为：**源码快照 → Python AST → SQLite 索引 / 本地向量 / 静态关系图 → 检索 →
受长度限制的上下文 → 带引用的问答**。评估使用同一套检索接口与冻结的 benchmark。
详细设计见[架构文档](docs/architecture.md)。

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

## 文档导航

中英文首页覆盖相同的功能范围和启动步骤。下列深入技术指南和历史报告目前以英文为主；
项目简介另含中文简历表述。这里不提供尚不存在的技术文档译本链接。

| 阅读目的 | 主要文档 |
| --- | --- |
| 浏览器导入、预览、付费确认与历史查看 | [工作台](docs/workbench.md) |
| CLI 复现与实验命令 | [复现指南](docs/reproduction.md)、[冻结实验](docs/experiments.md) |
| 结果、适用范围与评估局限 | [实验结果](RESULTS.md)、[Benchmark](docs/benchmarks.md)、[评估](docs/evaluation.md) |
| 系统设计与检索策略定义 | [架构](docs/architecture.md)、[基线](docs/baselines.md)、[结构检索](docs/structure.md) |
| 问答、语义评分与可选人工审核 | [QA](docs/qa.md)、[LLM 评估](docs/llm-evaluation.md)、[审核工具](docs/review.md) |
| 展示项目或查看保存的证据 | [项目简介](docs/project-brief.md)、[离线演示](docs/demo.md) |
| CPU 容器与工作区持久化 | [Docker](docs/docker.md) |
| 约定范围、历史阶段与最终交付 | [项目状态](docs/status.md)、[路线图](docs/roadmap.md)、[交付记录](docs/delivery.md) |

## 开发与贡献

```powershell
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked pytest --cov --cov-report=term-missing
uv run --locked python scripts/summarize_results.py --output reports/overview --check
uv build
```

使用四空格缩进和类型注解；函数及模块采用 `snake_case`，类采用 `PascalCase`，测试文件采用 `test_*.py`。
Ruff 的行长度上限为 100 个字符，执行 `uv run --locked ruff format .` 统一格式。
若要保留可选 Dense 依赖，在 uv 命令中添加 `--extra dense`。安装依赖后测试默认离线运行；
项目报告覆盖率，但未设置百分比门槛。CI 还构建两个 CPU 容器目标，并在禁用网络的容器中执行已安装运行环境的冒烟检查。

浏览器本地化测试使用 `PATH` 中的 Node.js，无需 npm 依赖。通过
`uv run --locked pytest tests/workbench/test_i18n.py` 运行这些契约检查；本地缺少 Node 时，pytest 会跳过。
CI 在测试前明确检查 Node 是否可用。启动工作台服务本身不需要 Node。

代码、测试和文档应同步更新；依赖变化时一并提交 `uv.lock`。保留历史实验结果、许可证和来源信息，
将用户运行数据放在被 Git 忽略的 `artifacts/` 中，不向 Git 提交凭据。
提交应聚焦具体改动，使用祈使句描述；PR 需说明行为变化、验证结果及对实验可比性的影响。
每个阶段由仓库所有者审核、提交和推送。最终交付后，本次约定范围即告完成；
后续功能或实验需另行提出，不自动增加开发阶段。
