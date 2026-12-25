# V2 升级规格与审阅索引（Antigravity 对话范式 + 项目化文档库）

- **分支**：`feat/v2-conversational-workbench`（基线 `main@d0e0e04`）
- **状态**：待审阅（未修改 `src/`、`prompts/`、`configs/`、`tests/`、`frontend/`）
- **日期**：2026-12-25

## 1. 文档导航

1. [00-index-and-audit.md](file:///f:/毕设/evidence_verification_agent/docs/v2-upgrade/00-index-and-audit.md) — 裁定基线、浏览器实测 11 项问题、10 项工程纰漏、可行性评估
2. [01-backend-and-prompts-spec.md](file:///f:/毕设/evidence_verification_agent/docs/v2-upgrade/01-backend-and-prompts-spec.md) — 9 表数据模型、幂等迁移、API/SSE、提示词 v2.0
3. [02-frontend-antigravity-spec.md](file:///f:/毕设/evidence_verification_agent/docs/v2-upgrade/02-frontend-antigravity-spec.md) — 统一侧栏抽屉、焦点修复、`ThinkingAccordion`、项目化文档库
4. [03-git-and-phased-verification-plan.md](file:///f:/毕设/evidence_verification_agent/docs/v2-upgrade/03-git-and-phased-verification-plan.md) — 分支规范、Phase A–D 构建与逐步验证门禁

## 2. 已确认设计裁定

1. **删除项目保留文档**：`DELETE /api/projects/{project_id}` 仅置 `documents.project_id = NULL`（归回「未分类」），保留已建 PG 分块、Chroma 与 BM25 索引。
2. **单轮清爽对话态**：默认仅展示顶部 1 行 `ThinkingAccordion` 折叠芯片 + 结构化 Markdown 回答 + 3 个追问建议气泡；子项裁决、冲突对比卡、耗时与 Token 指标收进折叠详情与右侧审阅面板。
3. **单一可折叠左侧栏**：取消 `56px` 独立左轨，合并为 `260px` 统一左侧栏；收起及 `<1280px` 时在主区左上角保留 `[展开侧栏]` 与 `[+ 新对话]`，窄屏以带遮罩抽屉滑出。

## 2.5 现代成熟智能体架构对标与论文映射

| 架构维度 | 对标参考 | 本项目取舍与理由 |
| :--- | :--- | :--- |
| **知识边界** | NotebookLM / Perplexity Spaces | 采用 `Project → Documents` 封闭世界隔离 + 句级偏移高亮；拒绝联网检索漂移 |
| **多轮防污染** | Choi et al. (2021) Decontextualization + Meta CoVe | **非对称上下文**：仅向环节 1–2 传前序**结构化已核查命题**消解代词；环节 3–5 零历史隔离，阻断幻觉累积（Memory Poisoning） |
| **状态持久化** | 应用层关系表 vs LangGraph `PostgresSaver` | 本流程无中途 `interrupt` 人工暂停，采用规范化 9 表持久化；**拒绝** `PostgresSaver`（会引入 3 张不透明二进制表且裁剪状态会破坏 UI 历史） |
| **流式协议** | AG-UI / Vercel AI SDK `reasoning` vs `text` 分离 | POST SSE 将推理过程收敛至可折叠 `ThinkingAccordion`，与最终回答及追问解耦 |

## 3. 浏览器实测与源码审计问题清单（11 项）

| # | 问题 | 精确源码定位 |
| :-: | :--- | :--- |
| 1 | 双左栏定位脱节；`<1280px` 仍硬挤主区；右审阅面板无遮罩覆盖正文及「模型详情」；关侧栏无新建入口 | [AppShell.tsx](file:///f:/毕设/evidence_verification_agent/frontend/src/components/AppShell.tsx#L58-L98)、[HistorySidebar.tsx](file:///f:/毕设/evidence_verification_agent/frontend/src/components/HistorySidebar.tsx#L101-L115)、[InspectorPanel.tsx](file:///f:/毕设/evidence_verification_agent/frontend/src/components/InspectorPanel.tsx#L129-L145) |
| 2 | 全局 `:focus-visible` 在圆角输入框内切出直角蓝框，搜索框叠加双重蓝紫框 | [tokens.css](file:///f:/毕设/evidence_verification_agent/frontend/src/styles/tokens.css#L109-L113) |
| 3 | 文档平铺无项目分类与检索隔离，已上传文档缺版本/生效日期编辑入口 | [models.py](file:///f:/毕设/evidence_verification_agent/src/storage/models.py#L40-L72)、[LibraryPage.tsx](file:///f:/毕设/evidence_verification_agent/frontend/src/pages/LibraryPage.tsx#L36-L119) |
| 4 | `/runs/:id` 为单轮死胡同无追问输入；五圆圈进度条+卡片+骨架屏三层盒堆叠 | [RunPage.tsx](file:///f:/毕设/evidence_verification_agent/frontend/src/pages/RunPage.tsx#L159-L234)、[StageProgress.tsx](file:///f:/毕设/evidence_verification_agent/frontend/src/components/StageProgress.tsx#L30-L106) |
| 5 | 回答冗长防御、不分段，泄露 `I01`/`SUPPORTED`/`定向修订`，角标作名词，无追问建议 | [synthesizer.yaml](file:///f:/毕设/evidence_verification_agent/prompts/synthesizer.yaml#L1-L26)、[ReportView.tsx](file:///f:/毕设/evidence_verification_agent/frontend/src/components/ReportView.tsx#L118-L233) |
| 6 | 点击引用角标同时触发悬浮卡与右审阅面板，易残留遮挡文字 | [CiteBadge.tsx](file:///f:/毕设/evidence_verification_agent/frontend/src/components/CiteBadge.tsx#L50-L82) |
| 7 | 文档库窄屏徽章竖排（`已/就/绪`），搜索 0 结果误渲染初始空库拖拽区 | [LibraryPage.tsx](file:///f:/毕设/evidence_verification_agent/frontend/src/pages/LibraryPage.tsx#L36-L120) |
| 8 | `范围` 下拉框过窄（~256px）在区分年份处截断长文件名，且裸露 `READY` | [InputComposer.tsx](file:///f:/毕设/evidence_verification_agent/frontend/src/components/InputComposer.tsx#L81-L115) |
| 9 | 同一 PDF 命中多处片段时，冲突对比 `<select>` 出现重复同名项 | [ConflictCard.tsx](file:///f:/毕设/evidence_verification_agent/frontend/src/components/ConflictCard.tsx#L73-L90) |
| 10 | 顶栏裸露 `QUESTION_VERIFY`；`models.yaml` 含 `表5-3跨厂商对比用`；`ModelModal` 表头折行且入口重复 | [RunPage.tsx](file:///f:/毕设/evidence_verification_agent/frontend/src/pages/RunPage.tsx#L121-L125)、[models.yaml](file:///f:/毕设/evidence_verification_agent/configs/models.yaml#L53) |
| 11 | `ChunkDrawer` 无背景遮罩切穿表格；删除按钮缺 `aria-label`；PDF 含 `\uf000-\uf8ff` 方块乱码 | [parser.py](file:///f:/毕设/evidence_verification_agent/src/core/retrieval/parser.py#L61-L89) |

## 4. 现有项目深度纰漏排查（10 项工程隐患与根治）

| # | 隐患与代码位置 | 风险后果 | 根治方案 |
| :-: | :--- | :--- | :--- |
| 1 | **空项目 CRAG 重检风暴**（`graph.py:292-353`、`retriever.py:167-169`） | 选定 0 文档或空项目时，`top_score=0.0 < low_conf` 触发最多 5 次无效 `query_rewriter` LLM 调用 | `RetrievalResult` 增加 `available_doc_count`；为 `0` 时直接短路返回 `INSUFFICIENT`（0 LLM 消耗） |
| 2 | **多轮指代丢失与幻觉自污染**（`helpers.py`、`graph.py:194,243`） | 短追问（如“那修业年限呢？”）检索漂移；若把历史回答直接喂给核查器会引发自我印证幻觉 | 仅向 `intent_router`/`decomposer` 注入最近 ≤ 3 轮紧凑摘要（≤ 900 字）消解指代；`retriever`/`verifier` 严格保持 CoVe 隔离 |
| 3 | **同会话并发竞争与引用角标串台**（`app.py:289`、`InspectorPanel.tsx:97`） | 连续快点追问写乱 `turn_index`；不同轮次均含 `[1]` 导致高亮错位与跳转跨轮 | 后端检测同 `session_id` 有 `RUNNING` 任务时返 `409 SESSION_BUSY`；前端 `InspectorTarget` 绑定 `runId`，仅在本轮内高亮与跳转 |
| 4 | **新轮次清空历史状态**（`verifyStore.ts:349-360`） | 现行 `startRun()` 以 `...initialData` 重置整个 Store，直接复用会抹掉上一轮对话 | 重构为 `sessionMeta + turns[]` 追加式流式更新，保留 `loadRun(runId)` 兼容单轮跳转 |
| 5 | **项目动态范围 vs 历史快照** | 用户往项目补传新文档后，若仅存固定 `selected_doc_ids` 新轮次查不到新文档；若不留快照则历史不可复现 | 会话存 `project_id` + 可选子集（`null` 表示项目内全部就绪文档）；每轮 `VerificationRun` 固化当轮解析后的 `selected_doc_ids` |
| 6 | **元数据 `PATCH` 与索引/缓存一致性**（`store.py`、`model_gateway.py`） | 担忧修改版本/生效日期需重建向量或污染缓存 | Chroma/BM25 仅存 `doc_id`，元数据由 PG 实时关联；改版本号会改变提示词从而自动切换 SHA-256 `LLMCache` 键，无需重建索引 |
| 7 | **三存储原子初始化隐患**（`database.py:72`、`test_storage.py:32`） | 仅重置 PG 而不清空 `data/chroma` 与 `bm25_index.json` 会残留幽灵向量；旧测试断言精确 7 张表 | 本地直接初始化：提供 `scripts/reset_local_stores.py` 同步重置 PG 9 表 + Chroma + BM25；更新 `test_storage.py` 为 9 表断言 |
| 8 | **离线 80 条评测兼容性**（`plan-03` Tasks 13–15） | 强制非空 `session_id` 会污染历史列表；新输出字段干扰引用校验 | `VerificationRun.session_id` 保持可空（离线直调不建空会话）；`suggested_questions` 独立字段且不含 `[En]`，不影响 `hard_audit_quotes` |
| 9 | **审计术语反向污染正文**（`graph.py:540-600`） | `synthesizer` 收到 `I01`/`SUPPORTED` 抄进正文；若用正则盲删大写英文会误伤计算机专业术语 | **输入端符号隔离**：模板去掉 `item_id` 与英文枚举，改传 `子项 1..k` + 中文裁决；`sanitize_answer_markdown()` 仅剥离固定标题前缀 |
| 10 | **Windows 文件句柄与多进程锁** | 双进程同时写入 `data/chroma` 或 `bm25.json` 会损坏索引 | 单测强制走独立 `evidence_verify_test` 与临时目录；实盘验收前平滑重启单实例 `:8000` |

## 5. 可行性量化评估

| 评估维度 | V2 增量影响 | 判定 |
| :--- | :--- | :--- |
| **内存 / 显存** | 无新增本地模型，仍约 **1.5 GB VRAM**（`bge-base-zh-v1.5` + `bge-reranker-base`） | **无风险** |
| **API Token 成本** | 历史摘要（≤ 900 字）+ 同次 JSON 输出 3 条追问（零额外 LLM 调用），约增 +150 输入 / +60 输出 tokens（≈ **+¥0.0004/轮**） | **极低** |
| **代码改动面** | 聚焦既有 ORM/API/提示词与前端组件扩展，不更换底层框架 | **可控** |
| **论文贡献度** | 第 3 章增 9 表 E-R 与多轮状态流；第 4 章增“多轮指代消解 + CoVe 隔离”与 Antigravity 交互工作台；不增加第 5 章实验工作量 | **正向增强** |
