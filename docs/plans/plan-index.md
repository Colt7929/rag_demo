# 多文档证据核查智能体 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 构建纯本地、可溯源、可消融验证的多文档证据核查智能体系统（含 PG-1 后端、React 审阅工作台与双轨 80 条评测脚本）。

**Architecture:** FastAPI 单进程对外提供 REST + POST SSE，内部由 LangGraph 6 环节并发状态机调度；PostgreSQL 存 7 张核心表作唯一真相源，Chroma 与 `bm25s`/`jieba` 仅作索引；React 19 静态产物由 FastAPI 单端口托管。

**Tech Stack:** Python (`langchain1.2`), LangGraph 1.1.2, FastAPI 0.135.1, SQLAlchemy 2.0.51 + `psycopg 3.3.3` (sync pool), Chroma 1.5.9, `bm25s` + `jieba`, `sentence-transformers` (`bge-base-zh-v1.5` + `bge-reranker-base`), `openai 2.26.0`, React 19 + Vite + Tailwind v4 + shadcn/ui + Zustand + Motion.

**Spec:** [design-index.md](file:///f:/毕设/evidence_verification_agent/docs/design-index.md) · [design-01](file:///f:/毕设/evidence_verification_agent/docs/design-01-architecture-and-backend.md) · [design-02](file:///f:/毕设/evidence_verification_agent/docs/design-02-api-and-sse-contract.md) · [design-03](file:///f:/毕设/evidence_verification_agent/docs/design-03-frontend-spec.md)

## Global Constraints

- **Python / DB**：`langchain1.2` 环境；Windows 原生 PostgreSQL 16/17（UTF-8，`DATABASE_URL`）；采用**同步 SQLAlchemy 2.0 + `psycopg 3` 连接池**（避免 Windows `ProactorEventLoop` 与 `psycopg` 异步模式不兼容）。
- **文档解析**：白名单 `.md`/`.txt`/文本型 `.pdf`（≤ 20 MB，无 `.docx` 与 OCR）；PDF 平均每页有效字符 < 50 → `422 UNSUPPORTED_SCANNED_PDF`。
- **并发与限流**：共享 `gpu_semaphore = Semaphore(1)` + 入库 `batch_size=16`；LLM `Semaphore(4)` + 单次 30s / 整任务 90s 硬超时。
- **检索与核查**：子项 2–5 平级并发；Top-5 精排且单文档配额 ≤ 3；CRAG 补检 ≤ 2 轮；定向修订 ≤ 1 次。
- **前端与预算**：首屏 JS ≤ 250 KB（gzip）；浅色 stone 令牌 + 12 项核心动效 + `reducedMotion="user"`；API 预算 ¥20–¥60。


## Review Focus（5 项隐含风险与测试钉点）

1. **Windows 异步事件循环与阻塞 I/O**：`psycopg 3` 异步模式在 Windows 默认 `ProactorEventLoop` 下易报错，且 Torch/Chroma/BM25 均为同步阻塞调用。预期：使用同步 SQLAlchemy 池，GPU/索引操作统一包 `asyncio.to_thread`（钉点：Task 1 / Task 3 测试）。
2. **扫描件 PDF 异步关闭隐患**：`UploadFile` 在返回 `202` 后会被 FastAPI 关闭。预期：接口内同步读取字节流并完成大小/格式/扫描件密度校验，不合格直接返 `422`（钉点：Task 2 / Task 6 测试）。
3. **删文档后的历史引用悬空**：删除被历史报告引用的文档后，快照不可断链。预期：`GET /api/runs/{id}` 动态置 `doc_deleted=true`，`GET /context` 返 `404 DOC_DELETED`（钉点：Task 6 测试）。
4. **国产推理模型 `<think>` 标签污染 JSON**：思考块或包裹的 Markdown 代码块会导致 `json.loads` 失败。预期：解析前剥离 `<think>` 并提取外层 JSON，失败附报错修复重试 1 次（钉点：Task 4 测试）。
5. **运行中刷新 `/runs/:id` 断开 SSE**：刷新页面会断开 `fetch` 流。预期：后端任务与 SSE 解耦继续运行并增量落库，前端重新进入后 1.5s 轮询直至完成（钉点：Task 6 / Task 9 测试）。


## 可行性分析（Feasibility Audit — 基于本机实测数据）

| 维度 | 实测现状 / 预算 | 判定 |
| :--- | :--- | :--- |
| **内存（RAM）** | 物理内存 **15.7 GB**；原生 PG 占 ~0.1 GB + Python/模型/Vite/Chrome ~4–5 GB | **可行**（不建议启 Docker WSL2，会吃 1.5–3 GB） |
| **显存（VRAM）** | **RTX 4060 Laptop 8 GB**；`bge-base-zh-v1.5` (~0.4 GB) + `bge-reranker-base` (~1.1 GB) ≈ **1.5 GB** | **可行**（需 `Semaphore(1)` 防并发峰值） |
| **磁盘（F:）** | 可用 **119 GB**；模型缓存+索引+依赖总计 < 5 GB | **充足** |
| **环境依赖** | Python 已装 90%+，仅缺 `jieba`、`pytest-asyncio`、`matplotlib`；`node v24.19` / `npm 11.17` 就绪 | **低风险** |
| **API 成本** | 双轨 80 条全量实验约 550–650 次 + 调试 200 次，配 PG 缓存总预算 **¥20–¥60** | **可控** |
| **单人周期** | P0 核心（后端 2 周 + 前端 1.5–2 周）+ 评测/论文图（1 周）+ P1 缓冲（3–5 天）≈ **5–6 周** | **可执行** |

### 启动前 3 项外部前置条件（需用户手动完成）
1. 安装 **Windows 原生 PostgreSQL 16/17**（UTF-8，建空库 `evidence_verify`，密码避开 `@/#/%`）。
2. 在项目 `.env` 中填入 `DASHSCOPE_API_KEY`（千问兼容平台）与 `DEEPSEEK_API_KEY`（可复用现有 key）及 `DATABASE_URL`。
3. 首次运行允许下载 **`BAAI/bge-reranker-base`**（约 1.1 GB，需镜像或代理，缓存至 `data/models_cache/`）。

## 子计划与执行顺序

1. [plan-01-backend-and-api.md](file:///f:/毕设/evidence_verification_agent/docs/plans/plan-01-backend-and-api.md) — Tasks 1–7（存储、检索、网关、状态机、REST/SSE、契约测试）
2. [plan-02-frontend.md](file:///f:/毕设/evidence_verification_agent/docs/plans/plan-02-frontend.md) — Tasks 8–12（React 工程、SSE、报告/引用/冲突、文档库、12 动效与静态托管）
3. [plan-03-evaluation-and-thesis.md](file:///f:/毕设/evidence_verification_agent/docs/plans/plan-03-evaluation-and-thesis.md) — Tasks 13–15（80 条基准、阈值标定、4 组实验与论文图表）
