# 01 — 后端核心与 REST/SSE 实施计划（Tasks 1–7）

> 所属总计划：[plan-index.md](file:///f:/毕设/evidence_verification_agent/docs/plans/plan-index.md)

## 文件映射（Backend File Map）

- 配置与提示词：`configs/models.yaml`、`prompts/*.yaml`（6 份）、`src/config.py`
- 存储层：`src/storage/database.py`、`src/storage/models.py`、`src/storage/repositories.py`
- 检索层：`src/core/retrieval/parser.py`、`src/core/retrieval/chunker.py`、`src/core/retrieval/store.py`
- 提示词与网关：`src/core/prompts/loader.py`、`src/core/gateway/model_gateway.py`
- 状态机编排：`src/core/orchestrator/schemas.py`、`src/core/orchestrator/graph.py`、`src/core/orchestrator/service.py`
- API 与脚本：`src/api/schemas.py`、`src/api/app.py`、`scripts/export_openapi.py`
- 测试：`tests/test_storage.py`、`tests/test_chunker.py`、`tests/test_retriever.py`、`tests/test_gateway.py`、`tests/test_graph.py`、`tests/test_api.py`

### Task 1: 项目初始化、配置与 PG 7 张表模型

**Files:** Create `src/config.py`, `src/storage/database.py`, `src/storage/models.py`, `tests/test_storage.py`
**Interfaces:**
- Produces: `Settings` (`database_url`, `chroma_dir`, `bm25_path`, `models_cache_dir`, `dashscope_api_key`, `deepseek_api_key`), `init_db()`, `get_session()`, 7 ORM models (`Document`, `ParentChunk`, `EvidenceChunk`, `VerificationRun`, `ClaimVerdict`, `ExecutionTrace`, `LLMCache`)

- [ ] **Step 1: 安装缺失 Python 包并写失败测试** — 在 `langchain1.2` 中 `pip install jieba pytest-asyncio matplotlib`；编写 `tests/test_storage.py::test_7_tables_and_cascade`（建库→插入 Doc+Parent+Evidence→删 Doc 断言外键级联清零，断言 `doc_seq` 单调递增不复用）。
- [ ] **Step 2: 验证失败** — Run: `pytest tests/test_storage.py -v`（Expected: `ModuleNotFoundError`）。
- [ ] **Step 3: 实现 `Settings` 与同步 SQLAlchemy 2.0 + `psycopg 3` 模型** — 严格对齐 `design-01` §五 7 张表列定义（`evidence_chunks` 仅含 `rel_start`/`rel_end`/`content`；`claim_verdicts` 无 `depends_on`/`cited_ev_ids`；`verification_runs` 无 `run_source`；无 `eval_*` 表）。
- [ ] **Step 4: 验证通过** — Run: `pytest tests/test_storage.py -v`（Expected: PASS）。
- [ ] **Step 5: Git 初始化与提交** — `git init && git add src/config.py src/storage/ tests/test_storage.py && git commit -m "feat: scaffold config and PG 7-table models"`.


### Task 2: 文档解析、文本归一化与三级句边界切分

**Files:** Create `src/core/retrieval/parser.py`, `src/core/retrieval/chunker.py`, `tests/test_chunker.py`
**Interfaces:**
- Produces: `parse_document(raw_bytes: bytes, file_type: str) -> ParsedDocument`（扫描件抛 `ScannedPDFError`）, `chunk_document(doc_seq: int, parsed: ParsedDocument) -> tuple[list[ParentChunkData], list[EvidenceChunkData]]`

- [ ] **Step 1: 写失败测试** — `tests/test_chunker.py`：覆盖 `.md`/`.txt`/文本 `.pdf` 归一化（合并异常硬换行与连续空白）、扫描件 `< 50 chars/page` 抛 `ScannedPDFError`、父块 600–800 字与句组 180–250 字沿句边界切分、断言每条 `parent.content[ev.rel_start:ev.rel_end] == ev.content` 与 `ev_id == f"D{doc_seq}_P{p:03d}_S{s:03d}"`。
- [ ] **Step 2: 验证失败** — Run: `pytest tests/test_chunker.py -v`（Expected: FAIL）。
- [ ] **Step 3: 实现解析器与切分器** — `.md`/`.txt` UTF-8 解码，`.pdf` 用 `pypdf` 逐页提取；`chunker` 在归一化后文本上切片并同步记录 `rel_start`/`rel_end`。
- [ ] **Step 4: 验证通过** — Run: `pytest tests/test_chunker.py -v`（Expected: PASS）。
- [ ] **Step 5: 提交** — `git add src/core/retrieval/parser.py src/core/retrieval/chunker.py tests/test_chunker.py && git commit -m "feat: add parser, normalizer, and 3-level chunker"`.

### Task 3: PG-1 三路存储、GPU 共享锁与混合精排检索

**Files:** Create `src/core/retrieval/store.py`, `src/core/retrieval/retriever.py`, `tests/test_retriever.py`
**Interfaces:**
- Consumes: Task 1 ORM models, Task 2 chunk dataclasses
- Produces: `gpu_semaphore = asyncio.Semaphore(1)`, `TriStore` (`ingest_document`, `delete_document`, `reconcile_on_startup`), `HybridRetriever.retrieve(query, selected_doc_ids, top_k=5, mode="hybrid") -> list[RetrievedCandidate]`

- [ ] **Step 1: 写失败测试** — `tests/test_retriever.py`：验证两阶段入库（Chroma 抛错时状态置 `FAILED` 且不污染检索）、反向删除 `DELETING` 过滤、启动自愈重建 BM25、`jieba` 中文分词命中、RRF 融合与 Cross-Encoder `sigmoid` 归一、单文档配额 `<= 3` 并标记 `filtered_reason="per_doc_quota"`、均经 `asyncio.to_thread` 非阻塞执行。
- [ ] **Step 2: 验证失败** — Run: `pytest tests/test_retriever.py -v`（Expected: FAIL）。
- [ ] **Step 3: 实现 `TriStore` 与 `HybridRetriever`** — 复用 `agent_demo/data/embeddings_cache` 中的 `BAAI/bge-base-zh-v1.5`；`CrossEncoder` 载入 `BAAI/bge-reranker-base` 至 `data/models_cache/`；入库编码 `batch_size=16` 与在线推理共用 `gpu_semaphore`；BM25 用 `threading.RLock` + CoW 替换指针。
- [ ] **Step 4: 验证通过** — Run: `pytest tests/test_retriever.py -v`（Expected: PASS）。
- [ ] **Step 5: 提交** — `git add src/core/retrieval/ tests/test_retriever.py && git commit -m "feat: add PG-1 tri-store and hybrid reranking retriever"`.


### Task 4: YAML+Jinja2 提示词模板与声明式 `ModelGateway`

**Files:** Create `configs/models.yaml`, `prompts/*.yaml`（6 份）, `src/core/prompts/loader.py`, `src/core/gateway/model_gateway.py`, `tests/test_gateway.py`
**Interfaces:**
- Consumes: Task 1 `Settings`, `LLMCache`
- Produces: `render_prompt(name: str, vars: dict) -> RenderedPrompt`, `ModelGateway.complete_json(role, rendered, schema, *, single_model_id=None, use_cache=True) -> GatewayResult[T]`

- [ ] **Step 1: 写失败测试** — `tests/test_gateway.py`：mock `AsyncOpenAI`，断言① `<think>...</think>` 与 Markdown 围栏被剥离后 Pydantic 校验通过；② 首次 JSON 报错自动带错误信息修复重试 1 次；③ `cache_key` 包含 `prompt_version`、`schema_hash`、`temperature`，且 `use_cache=False` 跳过缓存；④ `429` 触发指数退避 ≤ 2 次；⑤ 按 `models.yaml` 单价准确计算 `estimated_cost_cny`。
- [ ] **Step 2: 验证失败** — Run: `pytest tests/test_gateway.py -v`（Expected: FAIL）。
- [ ] **Step 3: 编写 6 份 `prompts/*.yaml`、`configs/models.yaml` 与 `ModelGateway`** — 严格落实封闭世界约束、CoVe 隔离槽位（核查/复核无草稿槽位）、3 处边界 Few-shot；双端点（百炼千问 + DeepSeek 官方）；`balanced` / `single` 路由；全局 `Semaphore(4)` 与 30s 超时。
- [ ] **Step 4: 验证通过** — Run: `pytest tests/test_gateway.py -v`（Expected: PASS）。
- [ ] **Step 5: 提交** — `git add configs/ prompts/ src/core/prompts/ src/core/gateway/ tests/test_gateway.py && git commit -m "feat: add YAML prompts and declarative ModelGateway"`.


### Task 5: LangGraph 六环节状态机与五档消融开关

**Files:** Create `src/core/orchestrator/schemas.py`, `src/core/orchestrator/graph.py`, `src/core/orchestrator/service.py`, `tests/test_graph.py`
**Interfaces:**
- Consumes: Task 3 `HybridRetriever`, Task 4 `render_prompt` & `ModelGateway`
- Produces: `PipelineConfig`, `run_verification_stream(req, emit_cb)`, `run_verification_sync(req, *, inline_contexts=None) -> VerificationResult`

- [ ] **Step 1: 写失败测试** — `tests/test_graph.py`（mock 网关与检索）：① `CHITCHAT` 零检索且 `direct_reply` 写入 `final_answer`；② CRAG 灰区与低分第 2 轮仍低于 `low_conf` 短路判 `INSUFFICIENT`；③ `overall_verdict` 确定性优先级（含 `PARTIALLY_SUPPORTED`）；④ Synthesizer 引用伪造或摘录不匹配（<0.85）触发修订 1 次，仍失败则置 `hard_audit_passed=false`；⑤ 5 档 `pipeline_mode` 严格按 `design-01` §八.3 真值表启用节点；⑥ `inline_contexts` 旁路检索直进环节 4–5。
- [ ] **Step 2: 验证失败** — Run: `pytest tests/test_graph.py -v`（Expected: FAIL）。
- [ ] **Step 3: 实现 6 节点 `StateGraph` 与 `service.py`** — 状态字典仅传轻量 ID 与摘要；平级子项 `asyncio.gather` 并发；出口将 `[E\d+]` 规范化为 `[[cite:n]]` + `citations[]` 快照，并回填 `doc_stances[].cite_index`；`try...finally` 确保异常/取消时已执行 `execution_traces` 落库。
- [ ] **Step 4: 验证通过** — Run: `pytest tests/test_graph.py -v`（Expected: PASS）。
- [ ] **Step 5: 提交** — `git add src/core/orchestrator/ tests/test_graph.py && git commit -m "feat: implement LangGraph 6-stage verification pipeline"`.


### Task 6: FastAPI REST 接口、解耦 POST SSE 与单端口静态托管

**Files:** Create `src/api/schemas.py`, `src/api/app.py`, `scripts/export_openapi.py`, `tests/test_api.py`
**Interfaces:**
- Consumes: Task 3 `TriStore`, Task 5 `run_verification_stream`
- Produces: FastAPI `app`（全部 `design-02` 接口 + `docs/openapi.json` 导出 + `frontend/dist` SPA fallback）

- [ ] **Step 1: 写 API 失败测试** — `tests/test_api.py`（`httpx.AsyncClient`）：① 扫描件 PDF 同步返 `422`；重复 `sha256` 返 `409`；正常上传返 `202`；② POST `/api/verify/stream` 首帧为 `run_created` 且响应头含 `Cache-Control: no-cache` 与 `X-Accel-Buffering: no`（无 `content-encoding: gzip`）；③ **断开 SSE 不取消后台协程**，重查 `GET /api/runs/{id}` 可达 `COMPLETED`；④ 显式 `POST /api/runs/{id}/cancel` 置 `CANCELLED`；⑤ 删文档后 `GET /api/runs/{id}` 动态计算 `doc_deleted=true`，`GET /context` 返 `404 DOC_DELETED`；⑥ `GET /api/documents/{id}/chunks` 按 `(chunk_order, rel_start)` 排序分页。
- [ ] **Step 2: 验证失败** — Run: `pytest tests/test_api.py -v`（Expected: FAIL）。
- [ ] **Step 3: 实现路由、任务注册表与离线 OpenAPI 导出** — 维护 `_active_runs: dict[str, asyncio.Task]`（90s 超时保护）；`scripts/export_openapi.py` 无须启动 PG/GPU 即可导出 `docs/openapi.json`；挂载 `frontend/dist` 并对非 `/api` GET 路由回退 `index.html`。
- [ ] **Step 4: 验证通过** — Run: `pytest tests/test_api.py -v && python scripts/export_openapi.py`（Expected: PASS 且生成 `docs/openapi.json`）。
- [ ] **Step 5: 提交** — `git add src/api/ scripts/export_openapi.py tests/test_api.py && git commit -m "feat: add FastAPI REST, decoupled SSE, and OpenAPI exporter"`.

### Task 7: 后端全链路集成门禁

- [ ] **Step 1: 跑全量后端测试** — Run: `pytest tests/ -v`（Expected: Tasks 1–6 全绿，0 跳过关键断言）。
- [ ] **Step 2: 校验 Review Focus 前 4 项** — 确认 `ProactorEventLoop`/同步 pool、扫描件同步 `422`、删文档动态 `doc_deleted`、`<think>` 剥离与 JSON 修复重试、断连不杀任务均已通过断言。
