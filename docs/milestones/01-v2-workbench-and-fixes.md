# 01. V2 多轮工作台与稳定性热修总结

本文件按“问题 → 根因/设计 → 改动文件与符号 → 验证结果”梳理 Phase A–D 与两次本地热修。

## 1. Phase A：9 表存储、项目分类与会话接口（`109dd20`）

- **问题**：原系统缺少项目分类与多轮会话表；文档无法按项目归类；并发提交同一会话缺少互斥保护。
- **改动**：
  - 数据库升级为 9 张核心表：`projects`、`conversation_sessions`、`documents`（新增 `project_id` `ON DELETE SET NULL`）、`verification_runs`（新增 `session_id`、`turn_index` 默认 `1`、`project_id`、`suggested_questions_json`）等。
  - 新增项目 CRUD（`/api/projects`）、文档行内更新（`PATCH /api/documents/{doc_id}`）、会话接口（`/api/sessions`）及 `409 SESSION_BUSY` 并发保护。
  - 新增 `scripts/reset_local_stores.py`（检查端口 `8000` 未占用后原子重置 PG / Chroma / BM25）。
  - 剥离 PDF 私用区字符 `\uf000-\uf8ff`，并移除测试阶段遗留注释。

## 2. Phase B：多轮指代、CoVe 隔离与简洁整合（`fd84c61`）

- **问题**：不支持多轮追问指代；回答冗长防御性强、缺少 Markdown 表格；启动时未恢复崩溃遗留的 `RUNNING` 任务。
- **改动**：
  - `build_conversation_history` 按最新优先截断至 ≤3 轮、≤800 字符（首轮省略）；在 `retriever`、`verifier`、`faithfulness_auditor` 保持 CoVe 零历史隔离，防止前轮误导本轮证据裁决。
  - 输入侧进行符号隔离（`子项 1..k` 与中文枚举），避免内部编号 `I01`/`SUPPORTED` 泄漏到正文。
  - 新增 `available_doc_count == 0` 零 LLM 短路；将前缀清洗 `sanitize_answer_markdown` 移至审计前执行；追问建议仅在 `full` 模式与会话场景生成（≤3 条）。
  - 服务启动阶段调用 `recover_stale_running_runs()` 回收异常中断的 `RUNNING` 记录；升级提示词至 v2.0 并刷新 `docs/openapi.json`。

## 3. Phase C & D：统一侧栏、项目化文档库与 Antigravity 画布（`3f6da81`, `ec2266e`）

- **Phase C（`3f6da81`）**：
  - 重新生成 `frontend/src/api/schema.d.ts`；移除 `<input>`/`<textarea>` 默认蓝色外框与双重焦点环（`tokens.css`）。
  - 统一 `260px` `WorkspaceSidebar` 并实现 3 档响应式抽屉与遮罩；`LibraryPage` 支持按项目筛选、紧凑上传条与行内 `PATCH` 编辑；统一左下角 `ModelModal` 入口并补全中文枚举与 `aria-label`。
- **Phase D（`ec2266e`）**：
  - 重构 `verifyStore.ts`（`turns[]`、`streamSeq`/`pollSeq` 防竞态、`/runs/:id` 无会话回退）。
  - 新增 `SessionPage.tsx`、`ThinkingAccordion.tsx`（实时时间线 → 完成后自动折叠为摘要胶囊，支持 `CANCELLED`/`FAILED` 态）、`FollowUpChips.tsx` 与 GFM Markdown 渲染（`.ev-markdown`）。
  - 实现 `InspectorPanel` 按 `runId` 轮次隔离；修复 `faithfulness_auditor` 看不到文档元信息导致的误判（升级至 v2.1，`graph.py` 传入 `doc_name`/`doc_version`/`effective_date`）。
  - 同步更新 `docs/design-index.md` 与 `docs/design-01..03.md`。

## 4. 两次本地关键热修（`bb0b15c`, `5c90f09`）

- **PDF 上传 HTTP 500（`bb0b15c`）**：
  - *现象*：`iwr1843aop.pdf` 上传返回 500（`psycopg.DataError: PostgreSQL text fields cannot contain NUL (0x00) bytes`）。
  - *修复*：在 `src/core/retrieval/parser.py` 剥离 `[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff\uf000-\uf8ff]`，在 `src/core/retrieval/store.py` 对元数据字段过滤 `\x00`。
- **ChromaDB Windows 中文路径 `Error loading hnsw index`（`5c90f09`）**：
  - *现象*：重启服务后所有核查失败，提示 `Error creating hnsw segment reader: Error loading hnsw index`。
  - *根因*：`chromadb 1.5.9` 底层 C++ `hnswlib` 接收含中文绝对路径（`F:\毕设\...`）时无法落盘 `.bin` 文件（目录仅余 `index_metadata.pickle`）。
  - *修复*：`store.py` 新增 `_resolve_chroma_path()` 优先转为 ASCII 相对路径（`data\chroma`），其次回退 8.3 短路径；新增 `scripts/rebuild_chroma.py` 从 PG 无损重建 1,334 条分块并通过新子进程重载验证；在 `store.py`/`retriever.py` 增加真实 `threading.Lock` 保护 CUDA 并发（取代易被取消提前释放的纯 `asyncio.Semaphore`）；`app.py` `lifespan` 启动后后台预热嵌入与重排模型。
