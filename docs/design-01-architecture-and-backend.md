# 01 — 总体架构、后端与评测设计

## 一、意图、目标、非目标与红线

- **意图**：构建纯本地、可溯源、可消融验证的多文档证据核查智能体，使题目四个关键词（RAG、多文档、证据核查、智能体）各自对应独立模块与实验证据。
- **核心目标**：
  1. 意图门控拦截闲聊（零检索直出）；
  2. 统一引擎支撑“复杂问题拆解回答再确认”与“待核查文稿直接验证”；
  3. 三级句边界索引 + 混合检索精排 + 跨文档冲突显式四分类；
  4. 声明式多模型适配层接入统一平台（GLM / DeepSeek / Qwen / Kimi / MiniMax）；
  5. 双轨 80 条基准与 4 组定量实验，单人总 API 预算控制在 ¥20–¥60。
- **非目标（Non-Goals）**：不接联网搜索/爬虫；不做扫描件 PDF 的 OCR、图片图表解析或 GraphRAG；不做多用户鉴权与高并发集群。
- **失败红线（Anti-Goals）**：禁止模型编造不存在的引用或篡改摘录；禁止退化为单次检索拼接直接作答的黑盒 RAG。

## 二、技术实现方案对比（Approaches）

实测本机条件：`langchain1.2` 已装 `torch 2.11+cu128`、`langgraph 1.1.2`、`openai 2.26.0`、`chromadb 1.5.9`、`bm25s 0.3.10`、`sentence-transformers 5.6.1`、`fastapi 0.135.1`、`sqlalchemy 2.0.51`、`psycopg 3.3.3`；本地已缓存 `BAAI/bge-base-zh-v1.5`；`node v24.19.0` / `npm 11.17.0`；无运行中的 PostgreSQL/Docker。

| 维度 | 候选方案与取舍 | 选型 |
| :--- | :--- | :--- |
| 后端编排与网关 | **A+** LangGraph + `openai` 轻网关 + FastAPI（90% 已装、消融可控、前后端解耦） vs **B** LlamaIndex + LiteLLM（依赖重易冲突、黑盒难控变量） | **A+** |
| 数据库与向量层 | **PG-1** 原生 PG 主表 + Chroma 纯向量 + `bm25s`/`jieba`（Windows 零编译坑） vs **PG-2** Docker `pgvector` 一库合一（需启用 Docker） | **PG-1** |
| 前端技术栈 | **F1** React 19 + TS + Vite + Tailwind v4 + shadcn/ui（生态与溯源交互最优） vs **F2** Vue 3（后台感重） vs **F3** 零构建原生 JS（难维护） | **F1** |

- **已淘汰方案**：桥接 TypeScript 版 `pi-ai`（双语言运维过重）；Streamlit（与 POST SSE 及精细溯源高亮冲突，观感偏原型）。


## 三、后端五层解耦目录结构

```text
evidence_verification_agent/
├── configs/models.yaml        # 声明式模型目录（平台模型/角色路由/单价/能力）
├── prompts/*.yaml             # 6 个核心节点 Jinja2 模板（含版本号与边界反例）
├── src/
│   ├── api/                   # FastAPI 路由、Pydantic Schema、SSE 推送、静态托管
│   ├── core/
│   │   ├── gateway/           # 类 pi-ai 轻网关（AsyncOpenAI/缓存/限流/修复重试）
│   │   ├── retrieval/         # 文档解析/归一化/三级切分/BGE+BM25+RRF+CrossEncoder
│   │   ├── orchestrator/      # LangGraph 6节点状态机/DAG校验/asyncio并发/消融开关
│   │   └── prompts/           # YAML+Jinja2 渲染与校验
│   ├── storage/               # SQLAlchemy 2.0 + psycopg 3 模型与三路索引同步事务
│   └── eval/                  # 双轨 80 条批跑器、指标计算与图表导出
├── frontend/                  # React + Vite 独立工程（build 产物挂载至 FastAPI）
└── tests/                     # 单元/接口/状态机离线契约测试
```

## 四、方式 PG-1 三路存储一致性设计

- **职责分离与部署锁定（已确认）**：PostgreSQL 为唯一真相源；Chroma 仅存 `ev_id`、`doc_id` 与向量；`bm25s`（配 `jieba` 中文分词）仅存 `ev_id` 与分词索引。检索命中后批量查 PG 拿原文与偏移。部署采用 **Windows 原生本地安装 PostgreSQL 16/17**，经 `DATABASE_URL`（`postgresql+psycopg://...`）连接；安装时确保 UTF-8 编码且密码不含 `@/#/%` 等 URL 特殊字符。
- **两阶段入库**：`documents.status` 状态机为 `INDEXING` → `READY` / `FAILED` / `DELETING`。上传返回 `202` 后进入单并发 GPU 队列（`asyncio.Semaphore(1)`，防并发爆显存）：① PG 写入 `INDEXING` 与父子块 → ② 批量编码 `upsert` Chroma（幂等 ID 为 `ev_id`）→ ③ 内存重建 BM25 并经读写锁 CoW 原子切指针后落盘至 `data/bm25/index.json` → ④ PG 置为 `READY`。
- **反向删除**：先置 PG 为 `DELETING`（检索立即过滤）→ 删 Chroma 中 `where={"doc_id": ...}` → 删 PG 行触发级联 → 原子重建 BM25。
- **启动自愈对账**：启动时比对 PG 中 `READY` 文档的 `ev_id` 集合与 Chroma/BM25；BM25 不一致则从 PG 重建，Chroma 缺块则幂等补写。
- **解析护栏**：格式白名单 `.md` / `.txt`（UTF-8 直读）、文本型 `.pdf`（`pypdf`，零新增解析库），暂不实现 `.docx` 与扫描件 OCR；单文件 ≤ 20 MB；上传字节流直接解析（失败则删除重传）；`sha256` 查重返回 `409`；PDF 平均每页有效字符 < 50 字拒收并返回 `UNSUPPORTED_SCANNED_PDF`。
- **共享 GPU 锁与模型缓存（设计裁定）**：RTX 4060 单卡下，入库 BGE 编码（`batch_size=16` 防长阻塞）与在线查询 Embedding / Cross-Encoder 推理共用全局 `gpu_semaphore = asyncio.Semaphore(1)`；`BAAI/bge-reranker-base` 首次运行从 HF/镜像缓存至 `data/models_cache/`。


## 五、PostgreSQL 数据库设计（9 张核心表，V2）

> 8 张业务实体表（论文第 3 章 E-R 图对象）+ 1 张 `llm_cache` 辅助缓存表；离线评测结果直接落本地 `data/eval_outputs/*.json` 与图表，不耦合业务库。本地库三存储同步重构统一使用 `scripts/reset_local_stores.py`（同步清理 PG、`data/chroma` 与 `data/bm25/index.json`）。

| 表名 | 主键 / 外键 | 关键字段与职责 |
| :--- | :--- | :--- |
| `projects` | `project_id` (UUID PK) | `name` (UNIQUE), `description`, `created_at`（文档库项目分类，删除时文档/会话 `SET NULL` 归回未分类） |
| `documents` | `doc_id` (UUID PK), `project_id` (FK SET NULL) | `doc_seq` (BIGSERIAL 永不复用), `filename`, `file_type`, `sha256` (UNIQUE), `doc_version`, `effective_date`, `status`, `index_stage`, `index_progress`, `error_message`, `char_count`, `created_at` |
| `parent_chunks` | `parent_id` (PK), `doc_id` (FK CASCADE) | 二级父块（章节/页，~600–800 字）：`section_title`, `page_no`, `chunk_order`, `content`, `char_start`, `char_end` |
| `evidence_chunks` | `ev_id` (PK), `parent_id`/`doc_id` (FK CASCADE) | 三级句组证据（~180–250 字，归一化原文唯一真相源）：`rel_start`, `rel_end`（直接对应 `parent.content[rel_start:rel_end]`）, `content` |
| `conversation_sessions` | `session_id` (UUID PK), `project_id` (FK SET NULL) | `title`, `created_at`, `updated_at`（多轮会话主表，按 `turn_index` 串联多轮 `verification_runs`） |
| `verification_runs` | `run_id` (UUID PK), `session_id` (FK CASCADE) | `turn_index`, `project_id`, `user_input`, `routed_intent`, `status` (`RUNNING`/`COMPLETED`/`FAILED`/`CANCELLED`), `error_message`, `selected_doc_ids` (JSONB), `pipeline_mode`, `model_config_json`, `skipped_sentences_json`, `final_answer` (含 `[[cite:n]]`), `suggested_questions_json`, `citations_snapshot_json`, `overall_verdict`, `audit_passed`, `revision_count`, `total_latency_ms`, `total_tokens`, `estimated_cost_cny`, `created_at` |
| `claim_verdicts` | `item_id` (PK), `run_id` (FK CASCADE) | `seq_no`, `item_text`, `item_type`, `verdict`, `conflict_type`, `conflict_point`, `doc_stances_json` (含摘录快照), `rationale` |
| `execution_traces` | `trace_id` (PK), `run_id` (FK CASCADE) | `step_index`, `node_name`, `sub_item_id`, `round_no`, `started_offset_ms`, `duration_ms`, `rerank_top_score`, `rewritten_query`, `top_candidates_json` (含 `filtered_reason`), `payload_json`, `prompt_tokens`, `completion_tokens` |
| `llm_cache` | `cache_key` (SHA256 PK) | `model_id`, `prompt_version`, `schema_hash`, `temperature`, `response_json`, `prompt_tokens`, `completion_tokens`, `created_at` |

- **增量落库与引用快照**：每完成一个 LangGraph 节点立即写入 `verification_runs` 与 `execution_traces`，支撑刷新恢复和异常排查。`citations_snapshot_json` 与 `doc_stances_json` 冗余保存当时的摘录、文档名、版本与位置，确保删除文档后历史报告不断链。


## 六、三级溯源索引与六环节 LangGraph 状态机

### 6.1 归一化切分与双层 ID 隔离
- **三级定位**：文档（`doc_id`, `doc_seq`）→ 章节/页父块（~600–800 字）→ 句组子块（~180–250 字，沿句边界切分）。入库先合并段内异常硬换行并统一空白，**基于归一化文本计算偏移**，确保 `parent.content[rel_start:rel_end] == ev.content` 恒成立。
- **三层 ID 解耦**（避免长 UUID 抄错和删文档重编污染历史）：
  1. 持久主键 `ev_id`：基于永不复用的 `doc_seq` 生成 `D12_P003_S002`；
  2. 模型短期别名 `[E1]`, `[E2]`...：单次运行喂给 LLM 使用，代码层维护 `alias_map` 还原；
  3. 对外引用标记 `[[cite:n]]`：后端出口按正文首次出现顺序重排并附 `citations[]` 快照，前端不接触 `[E1]` 或底层映射。

### 6.2 六环节执行契约（节点内 `asyncio.gather` 并发，状态字典仅传轻量 ID 与摘要）
1. **意图门控（Intent Router）**：规则快路径 + LLM 结构化三分类（`CHITCHAT` / `QUESTION_VERIFY` / `CLAIM_VERIFY`）；闲聊零检索直出。多轮追问时仅向门控与拆解注入最近 ≤ 3 轮结构化已核查命题（首轮不注入）；`available_doc_count == 0` 时直接短路 `INSUFFICIENT`（0 LLM 调用）。
2. **结构化拆解（Decomposer）**：提问拆 2–5 个平级自包含子问题并完成指代消解；文稿吸收 Claimify/VERISCORE，在单次 JSON 中完成筛选（记录 `skipped_sentences`）+ 消歧 + 原子拆解。所有子项统一经 `asyncio.gather` 全并发执行。
3. **分路混合检索 + 补检（Retriever + CRAG Gate）**：BGE(15) + BM25/`jieba`(15) → RRF → `bge-reranker-base`（`sigmoid` 归一到 `(0,1)`）取 Top-5；**单文档配额上限 ≤ 3** 防霸榜掩盖冲突。三区阈值在独立于 80 条基准外的 **10–15 条开发集** 标定。**三区分支（设计裁定）**：`top1 >= HIGH_CONF` 直接放行；`LOW_CONF <= top1 < HIGH_CONF`（灰区）查 Top-3 核心实体覆盖率，达标放行否则改写补检；`top1 < LOW_CONF` 触发第 2 轮改写补检。第 2 轮与首轮按 `ev_id` 去重合并重排，若仍 `< LOW_CONF` 则直接短路判 `INSUFFICIENT`。
4. **跨文档冲突核查（Cross-Doc Verifier）**：按 `doc_id` 分组、遵循 CoVe 隔离原则（不注入任何草稿）；输出四分类（`SUPPORTED` / `REFUTED` / `CONFLICTING` / `INSUFFICIENT`）、`conflict_type`（`temporal_version` / `numeric_scope` / `factual_opposite`）与 `conflict_point`。未限定版本且两版数值不同时必须判 `CONFLICTING (temporal_version)`。
5. **整合与双层确认（Synthesizer + Audit Gate）**：**结构化契约（设计裁定）**：Synthesizer 输出 `{answer_markdown, referenced_quotes: [{alias, quoted_span}], suggested_questions}`（`full` 模式产出 ≤ 3 条追问建议；消融/离线模式返 `[]`；草稿不流式外露）。① 程序硬校验检查 `alias`（`[E\d+]`）合法性与 `quoted_span` 原文子串匹配（或重合度 ≥ 0.85）；② 隔离 LLM 复核忠实度与冲突遗漏。失败触发 ≤ 1 次定向修订；合法项由 PG 原文回填 `excerpt` 并转为 `[[cite:n]]`。
6. **轨迹落库与交付**：汇总指标与轨迹（含 `started_offset_ms`、`top_candidates_json` 与 `filtered_reason`），通过 `try...finally` 保证异常/取消时已执行步骤依然落盘。

### 6.3 结论聚合规则与模式语义（设计裁定）
- **`overall_verdict` 确定性优先级**：任一 `CONFLICTING` → `CONFLICTING`；否则任一 `REFUTED` → `REFUTED`；否则全 `SUPPORTED` → `SUPPORTED`；否则全 `INSUFFICIENT` → `INSUFFICIENT`；`SUPPORTED` 与 `INSUFFICIENT` 混合 → `PARTIALLY_SUPPORTED`。
- **`QUESTION_VERIFY` 子问题语义**：`SUPPORTED`=证据一致充分可答；`CONFLICTING`=多文档答案矛盾；`INSUFFICIENT`=文档未涵盖；`REFUTED`=问题隐含前提被文档否定。
- **`CHITCHAT` 落库语义**：将 `direct_reply` 写入 `verification_runs.final_answer`，`overall_verdict="CHITCHAT"`，并正常发出 `completed` 事件支撑刷新回看。


## 七、提示词工程与类 `pi-ai` 多模型网关

### 7.1 提示词管理与四条硬纪律
- **解耦管理**：6 个核心节点各自维护 `prompts/*.yaml`（含 `version`、`system`、`user_template`、`few_shot`），由 Jinja2 渲染，禁止在代码中硬编码长提示词。
- **封闭世界约束**：严禁调用预训练记忆补全文档未提及内容；证据不足必须输出 `INSUFFICIENT`。
- **CoVe 隔离槽位**：核查与忠实度复核模板物理上不预留“草稿”槽位，仅注入原子单元与 `[E1]` 原文片段。
- **边界 Few-shot**：聚焦三处高频错例——① 门控：带文档关键词的闲聊负例；② 拆解：主观评价与代词混合句；③ 冲突裁决：跨版本数值不一致（须判 `CONFLICTING` + `temporal_version`）。
- **跨厂商 JSON 兼容**：统一采用“提示词声明字段 + `response_format: json_object` + 前置剥离 `<think>...</think>` 与外层 JSON 提取 + Pydantic 强校验 + 附报错修复重试 1 次”。

### 7.2 声明式多模型网关（`ModelGateway`）
- **模型目录（`configs/models.yaml`）**：集中配置 `id`、`provider`、`protocol`（当前仅实现 `openai_compatible`，保留字段名作扩展说明）、`base_url_env`、`api_key_env`、`input_price_per_1m`、`output_price_per_1m`、`supports_json_mode`。
- **双 OpenAI 兼容平台接入（已确认）**：
  1. 阿里云百炼 / 千问平台（`DASHSCOPE_BASE_URL` + `DASHSCOPE_API_KEY`，OpenAI 兼容协议）：统一提供 GLM / DeepSeek / Qwen / Kimi / MiniMax；
  2. DeepSeek 官方平台（`DEEPSEEK_BASE_URL` + `DEEPSEEK_API_KEY`）。
- **角色分层路由与实验模型策略**：`model_preset` 支持 `"balanced"` | `"single"`（配 `single_model_id`）。`balanced` 下门控/改写走千问经济快模型，拆解、冲突裁决、整合（Synthesizer）与忠实度复核走主力模型（如 `deepseek-chat` 或千问主力档）；表 5-3 横向对比从 `DeepSeek / Qwen / GLM（或 Kimi/MiniMax）` 中选 3 款；表 5-2 独立裁判采用与主力异源的千问高阶模型（避免同源偏置）。具体 model ID 在配置 `configs/models.yaml` 时按平台实际可用 ID 填入。
- **缓存与抗限流**：
  - `cache_key = sha256(model_id + prompt_version + rendered_messages + schema_hash + temperature)`；`use_cache=False` 用于测真实延迟；
  - 全局 `asyncio.Semaphore(4)` + `429/502/503/Timeout` 指数退避重试（≤ 2 次）+ 单次 30s / 整任务 90s 硬超时。


## 八、本科论文评测与实验设计（单人预算收敛版）

### 8.1 双轨 80 条基准集
- **公开基准轨（20 条）**：`FaithEval`（ICLR 2025）`inconsistent` 与 `unanswerable` 各抽 10 条。**接入方式（设计裁定）**：英文样本不入中文检索库，由评测脚本直调 `core/orchestrator` 服务函数并经内部参数 `inline_contexts` 旁路检索注入环节 4–5（不暴露至 HTTP API，避免额外多语言模型部署）。评测结果落盘 `data/eval_outputs/*.json` 并由 Python 脚本绘图入论文。
- **中文全链路轨（60 条）**：基于 3 组中文多文档包（培养方案及修订版、开源技术文档多版本、`CRUD-RAG` 同事件多源中文新闻），含 **48 条核查样本**（四类判定各 12 条，提问与声明各 24 条）+ **12 条非核查样本**（含简单问候与带文档关键词困难负样本）。
- **成本控制**：全量实验约 550–650 次调用 + 调试约 200 次，结合 PG 响应缓存与国产常规单价模型，总 API 预算约 **¥20–¥60**，单次消融耗时 ≤ 15 分钟。

### 8.2 四组核心实验
| 编号 | 实验内容 | 核心指标与防质疑口径 |
| :--- | :--- | :--- |
| 表 5-1 | 意图门控（60 条中文） | 三分类路由准确率、闲聊误触发检索率、规则快路径命中率、Token 节省率 |
| 表 5-2 | 递进消融：`B0` Direct → `B1` Naive → `B2` Hybrid+Rerank → `B3` +Decompose&CRAG → `Full` | 检索层（Recall@5、双边召回率）；核查层（Acc / Macro-F1 / Conflict Recall / Abstention F1）；引用层（程序硬算 `ev_id` 合法率 + 独立强裁判忠实度 + 20–30 条人工抽检 Cohen's κ）；效率层（P50/P95 延迟与 Token） |
| 表 5-3 | 多模型横向对比（固定 `Full`，选 3 个国产模型） | Macro-F1、冲突检出率、JSON 一次合法率、延迟与估算费用 |
| 表 5-4 | 并发性能优化与错例归因 | 串行全 LLM 评分 vs `asyncio` 并发 + 本地重排阈值门控；所有错例按拆解/检索/冲突/整合四类归因 |

- *可选低成本加分项*：48 条中文样本上对比“自然语言提示词”与“封闭世界 + 边界 Few-shot + 结构化契约”。

### 8.3 五档消融模块开关真值表（设计裁定）
核查消融统一设置 `force_mode` 排除路由干扰；`B0` 无检索时 `citations=[]`。`b0_direct`–`b3_decompose` 的单步生成提示词均要求输出相同的四分类枚举（`SUPPORTED`/`REFUTED`/`CONFLICTING`/`INSUFFICIENT`），确保表 5-2 的 Macro-F1 与 Conflict Recall 五档口径完全可比（区别在于未做按 `doc_id` 分组与 CoVe 隔离核查）。

| 档位 | 检索方式 | 拆解 + CRAG 补检 | 单文档配额 ≤ 3 | 分文档 CoVe 冲突裁决 | 双层确认 + 修订 |
| :--- | :--- | :-: | :-: | :-: | :-: |
| `b0_direct` | 无检索（仅参数知识） | ✗ | ✗ | ✗ | ✗ |
| `b1_naive` | 纯 BGE 向量 Top-5 | ✗ | ✗ | ✗ | ✗ |
| `b2_hybrid` | BGE+BM25+RRF+精排 Top-5 | ✗ | ✗ | ✗ | ✗ |
| `b3_decompose` | BGE+BM25+RRF+精排 Top-5 | ✓ | ✗ | ✗（拼接直接判） | ✗ |
| `full` | BGE+BM25+RRF+精排 Top-5 | ✓ | ✓ | ✓ | ✓ |
