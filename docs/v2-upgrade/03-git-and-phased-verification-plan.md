# 03 — Git 分支规范与分阶段构建验证计划

> 返回索引：[00-index-and-audit.md](file:///f:/毕设/evidence_verification_agent/docs/v2-upgrade/00-index-and-audit.md)

## 1. Git 管理规范

- **工作分支**：全部 V2 改动在 `feat/v2-conversational-workbench` 进行，`main` 保持在稳定基线 `d0e0e04` 以便随时对比或回退。
- **提交粒度**：严格按 Phase A → B → C → D 逐阶段提交，每个阶段使用 Conventional Commits 且仅包含本阶段改动与对应测试，禁止跨阶段混杂。
- **准入门禁**：上一阶段测试门禁未全绿，绝不进入下一阶段开发；本地库重构统一走 `scripts/reset_local_stores.py` 三存储同步重置，避免 PG 与 Chroma/BM25 不一致。
- **合入条件**：Phase A–D 全部门禁通过并经用户确认后，再合入 `main`。

## 2. 阶段总览

| 阶段 | 核心交付 | 提交信息 |
| :--- | :--- | :--- |
| **Phase A** | 9 表精简模型、`reset_local_stores.py`、项目管理与会话 API、PDF 乱码清洗 | `feat(backend): add 9-table schema, atomic store reset, and project/session APIs` |
| **Phase B** | 空库短路、多轮指代消解、CoVe 隔离、v2.0 提示词与追问建议、OpenAPI 导出 | `feat(orchestrator): support multi-turn coreference, concise markdown synthesis, and follow-up suggestions` |
| **Phase C** | 焦点框修复、单一响应式侧栏抽屉、项目化文档库、`ChunkDrawer` 遮罩 | `feat(frontend): unify responsive sidebar, fix focus rings, and add project-based library` |
| **Phase D** | 多轮对话流、`ThinkingAccordion`、Markdown 与 `FollowUpChips`、设计文档同步 | `feat(workbench): implement Antigravity multi-turn canvas, ThinkingAccordion, and follow-up chips` |

## 3. 分阶段实施与验证门禁（做完一部分，验证一部分）

### Phase A：精简 9 表模型、三存储重置与项目/会话 API
- **改动文件**：`src/storage/models.py`, `database.py`, `repositories.py`, `src/api/schemas.py`, `app.py`, `scripts/reset_local_stores.py`, `src/core/retrieval/parser.py`, `configs/models.yaml`, `tests/test_storage.py`, `tests/test_api.py`, `tests/test_chunker.py`。
- **关键校验项**：
  1. 9 表纯净 `create_all`（去 `color`、去 `sessions.selected_doc_ids`、去 `PATCH /api/sessions`）；
  2. 项目 CRUD、`DELETE` 保留文档归回「未分类」、`PATCH /api/documents/{id}` 更新元数据；
  3. `GET/DELETE /api/sessions`、`409 SESSION_BUSY` 防同会话并发；
  4. `parser.py` 清除 `\uf000-\uf8ff` 乱码；`models.yaml` 清除开发备注。
- **验证门禁（0 LLM Token）**：
  - `REQUIRE_PG=1 pytest tests/test_storage.py tests/test_api.py tests/test_chunker.py -v` 全绿（基于 `evidence_verify_test` 与 9 表断言）；
  - 停服运行 `scripts/reset_local_stores.py` 完成 PG/Chroma/BM25 同步初始化自检，验证空库项目与会话 API 正常。
- **通过后动作**：提交 Phase A。

### Phase B：多轮防幻觉编排、空库短路与提示词 v2.0
- **改动文件**：`src/core/retrieval/retriever.py`, `src/core/orchestrator/{schemas,helpers,graph,service}.py`, `prompts/{intent_router,decomposer,synthesizer,faithfulness_auditor}.yaml`, `tests/test_graph.py`, `tests/test_gateway.py`, `scripts/export_openapi.py`, `docs/openapi.json`。
- **关键校验项**：
  1. `available_doc_count == 0` 时直接短路 `INSUFFICIENT`（0 LLM 调用）；
  2. 仅 `intent_router`/`decomposer` 接收最近 ≤ 3 轮结构化已核查命题（首轮不注入），`retriever`/`verifier` 严格 CoVe 隔离；
  3. 模板输入端符号隔离 + `sanitize_answer_markdown` 仅剥固定标题前缀；`full` 模式产出 3 条 `suggested_questions`，消融/离线模式返 `[]`。
- **验证门禁（最小 Token 实测）**：
  - `REQUIRE_PG=1 pytest tests/ -v` 全套后端测试全绿；
  - 临时 `uvicorn` 实盘跑 1 次 2 轮 SSE（第 1 轮提问 + 第 2 轮代词追问 `"那修业年限呢？"`），验证指代消解、无枚举泄露、Markdown 分段/表格及 3 条追问返回，随后清理测试会话与文档。
- **通过后动作**：提交 Phase B。

### Phase C：前端焦点样式修复、统一侧栏抽屉与项目化文档库
- **改动文件**：`frontend/src/api/schema.d.ts`（`openapi-typescript` 重新生成）、`tokens.css`, `uiStore.ts`, `AppShell.tsx`, `WorkspaceSidebar.tsx`（或重构 `HistorySidebar.tsx`）, `LibraryPage.tsx`, `ChunkDrawer.tsx`, `ModelModal.tsx`, `lib/verdict.ts`。
- **关键校验项**：
  1. `<input>` / `<textarea>` 无直角蓝框与双重焦点环；
  2. 单一 `260px` 左侧栏，`>=1440px` / `1280~1439px` / `<1280px` 三档互斥与带遮罩抽屉正常；
  3. 文档库项目分类、新建/重命名/删除保留文档、上传预设项目、已有 PDF 行内编辑、常驻上传区、窄屏无竖排折行、0 搜索空态正确；
  4. `ChunkDrawer` 带遮罩，全部内部枚举中文化，`ModelModal` 表头单行不折行，删除按钮补齐 `aria-label`。
- **验证门禁**：
  - `npx tsc --noEmit`、`npx vitest run`、`npm run build` 全绿；
  - `browser` 子智能体在 `1440×900` 与 `1100×800` 模拟点击排查焦点框、侧栏抽屉、项目分类与行内编辑（0 LLM Token 消耗）。
- **通过后动作**：提交 Phase C。

### Phase D：Antigravity 多轮对话工作台与全链路联调
- **改动文件**：`verifyStore.ts`, `InputComposer.tsx`, `SessionPage.tsx`, `ThinkingAccordion.tsx`, `FollowUpChips.tsx`, `ReportView.tsx`, `CiteBadge.tsx`, `ConflictCard.tsx`, `InspectorPanel.tsx`, `App.tsx`, `frontend/src/__tests__/*`；同步更新 `docs/design-01..03.md` 与 `docs/design-index.md`。
- **关键校验项**：
  1. `SessionPage` 历史轮次流 + 底部常驻追问栏（运行中变「停止」）+ `/runs/:id` 兼容跳转；
  2. `ThinkingAccordion` 实时脉冲流与完成后自动折叠为单行芯片；
  3. `.ev-markdown` 表格/列表渲染、`CiteBadge` 无双弹窗残留、`InspectorTarget` 跨轮次引用隔离、`FollowUpChips` 点击接续第 2 轮。
- **验证门禁**：
  - 后端 `REQUIRE_PG=1 pytest tests/ -v` 全绿；
  - 前端 `npx tsc --noEmit`、`npx vitest run`、`npm run build`（首屏 JS gzip ≤ 250 KB）；
  - 平滑重启单端口 `:8000` 托管静态产物后，由 `browser` 子智能体模拟真人完整走通「首问 → 实时思考流 → 自动折叠 → 表格/引用定位 → 点击追问气泡接续第 2 轮 → 窄屏抽屉与刷新恢复」。
- **通过后动作**：提交 Phase D，汇报验收结果并经用户确认后合入 `main`。

## 4. 风险回滚与文档同步检查点

- **回滚策略**：任一阶段发现不可预期回归时，仅在 `feat/v2-conversational-workbench` 上通过 `git revert` 或 `git reset --hard <上一阶段提交>` 回退；`main` 始终保持在 `d0e0e04` 未受污染。
- **存量数据库保护**：每次实盘启动新后端前确认运行的是单实例进程（严禁新旧双写 `data/chroma`），且不在自动化测试中触碰 `evidence_verify`（测试严格使用 `evidence_verify_test` 与临时目录）。
- **设计文档同步**：仅在 Phase D 全链路验证通过后，同步更新 `docs/design-index.md`、`docs/design-01-architecture-and-backend.md`、`docs/design-02-api-and-sse-contract.md` 与 `docs/design-03-frontend-spec.md`（保持与论文第 3/4 章一致）。

## 5. 待用户审阅确认

- 本套 4 份文档仅记录规格与验证计划，**尚未改动任何项目源码、提示词、配置或运行中服务**。
- 审阅通过后回复 **“开始执行 Phase A”**（或提出修改意见），我将严格按 `Phase A → 验证 → 提交 → 汇报` 的节奏逐阶段推进。
