# 01 — 后端数据模型、API/SSE 与提示词 v2.0 规格

> 返回索引：[00-index-and-audit.md](file:///f:/毕设/evidence_verification_agent/docs/v2-upgrade/00-index-and-audit.md)

## 1. 数据模型扩展（7 表 → 9 表）

在现有 PG 7 张核心表基础上新增 `projects` 与 `conversation_sessions`，并向 `documents`、`verification_runs` 增加可空外键列以兼容存量数据与离线评测：

| 表名 | 变更 | 核心字段与约束 |
| :--- | :--- | :--- |
| `projects` | 新增 | `project_id UUID PK`, `name VARCHAR(120) UNIQUE NOT NULL`, `description VARCHAR(255) NULL`, `color VARCHAR(24) NOT NULL DEFAULT '#4f46e5'`, `created_at TIMESTAMPTZ` |
| `conversation_sessions` | 新增 | `session_id UUID PK`, `title VARCHAR(200) NOT NULL`, `project_id UUID NULL FK(projects) ON DELETE SET NULL`, `selected_doc_ids JSONB NULL`, `created_at TIMESTAMPTZ`, `updated_at TIMESTAMPTZ` |
| `documents` | 加列 | `project_id UUID NULL FK(projects) ON DELETE SET NULL`（索引） |
| `verification_runs` | 加列 | `session_id UUID NULL FK(conversation_sessions) ON DELETE CASCADE`（索引）、`turn_index INT NOT NULL DEFAULT 1`、`project_id UUID NULL`、`suggested_questions_json JSONB NULL` |

注：`verification_runs.project_id` 与 `selected_doc_ids` 记录该轮**执行瞬间的范围快照**，用于审计复现；`session.selected_doc_ids = NULL` 代表动态覆盖当前项目下全部 `READY` 文档。

## 2. 幂等数据库迁移与存量数据保护（`database.py`）

`init_db()` 不可仅依赖 `Base.metadata.create_all()`（不会给存量表补加新列），需追加幂等迁移逻辑：

1. 调用 `Base.metadata.create_all(bind=target)` 创建新表 `projects` 与 `conversation_sessions`。
2. 通过 `inspect(target).get_columns(table)` 检查现有列，缺列时执行方言兼容的 `ALTER TABLE ... ADD COLUMN`：
   - `documents` 补 `project_id`（`UUID` / SQLite `CHAR(32)`，可空）；
   - `verification_runs` 补 `session_id`、`turn_index`（默认 `1`）、`project_id`、`suggested_questions_json`。
3. **存量外键回填**：对 `session_id IS NULL` 且非评测直调的既有 `verification_runs`，在单事务内按 `run_id` 幂等创建对应 `conversation_sessions`（标题取 `user_input[:60]`），并回填 `session_id` 与 `turn_index = 1`。
4. **注意**：离线评测脚本直调 `run_verification_sync` 时保持 `session_id = NULL`，不在前端历史栏产生脏会话。

## 3. REST 与 POST SSE 接口契约变更

### 3.1 项目管理与文档增强
| 方法与路径 | 说明 | 关键参数 / 响应 |
| :--- | :--- | :--- |
| `GET /api/projects` | 项目列表 | 返回 `project_id`, `name`, `description`, `color`, `doc_count`, `ready_doc_count`, `created_at` |
| `POST /api/projects` | 创建项目 | Body: `{name, description?, color?}` → `201`；重名返 `409 DUPLICATE_PROJECT` |
| `PATCH /api/projects/{project_id}` | 更新项目 | Body: `{name?, description?, color?}` → `200` |
| `DELETE /api/projects/{project_id}` | 删除项目 | 仅置属下 `documents.project_id = NULL`，保留文档与索引 → `204` |
| `POST /api/documents/upload` | 异步上传 | 新增可选表单字段 `project_id`（不存在返 `404 PROJECT_NOT_FOUND`） |
| `GET /api/documents` | 文档列表 | 新增 Query `project_id`（支持 UUID 或 `"unassigned"`） |
| `PATCH /api/documents/{doc_id}` | 编辑元数据 | Body: `{project_id?, doc_version?, effective_date?}` → `200`（不触发向量重建） |

### 3.2 多轮会话与核查流接口
| 方法与路径 | 说明 | 关键参数 / 响应 |
| :--- | :--- | :--- |
| `GET /api/sessions` | 会话列表 | Query: `offset`, `limit`, `q`, `project_id` → 返回 `session_id`, `title`, `project_id`, `turn_count`, `latest_verdict`, `summary_counts`, `updated_at` |
| `GET /api/sessions/{session_id}` | 会话详情 | 返回会话元数据及按 `turn_index` 升序排列的 `turns: RunDetailResponse[]` |
| `PATCH /api/sessions/{session_id}` | 编辑会话 | Body: `{title?, project_id?, selected_doc_ids?}` → `200` |
| `DELETE /api/sessions/{session_id}` | 删除会话 | 级联删除属下全部 `verification_runs` → `204` |
| `POST /api/verify/stream` | 发起首轮/追问 | 请求体新增可选 `session_id`, `project_id`；同会话存在 `RUNNING` 任务返 `409 SESSION_BUSY` |
| `GET /api/runs/{run_id}` | 单轮详情（兼容） | 响应同步新增 `session_id`, `turn_index`, `project_id`, `suggested_questions` |

- **SSE 事件载荷扩展**：
  - `run_created`：`{run_id, session_id, turn_index, status: "RUNNING"}`（未传 `session_id` 时自动新建会话并返回）。
  - `completed`：在现有字段基础上追加 `suggested_questions: string[]`（最多 3 条）。
- **范围解析规则**：`selected_doc_ids` 优先；若为 `null` 且存在 `project_id`，则限定该 `project_id` 下全部 `READY` 文档（项目下 0 篇就绪文档时传入空集 `[]` 触发空库短路，不回退全库）。

## 4. 多轮编排与提示词 v2.0 规范

### 4.1 历史摘要注入与 CoVe 严格隔离
- `build_conversation_history(turns)`：提取同会话最近 ≤ 3 轮已完成非闲聊轮次的 `user_input` 与回答首句结论摘要（总长硬截断 `900` 字）。
- **注入边界**：仅传给 `intent_router` 与 `decomposer` 做指代消解（如将“那修业年限呢？”补全为“2023级与2025级培养方案的修业年限有何变化？”）；`retriever`、`verifier` 与 `faithfulness_auditor` **绝不接收历史回答文本**，守住证据核查零自污染底线。
- **空库短路**：`RetrievalResult` 增加 `available_doc_count: int`；为 `0` 时 `node_retrieve_and_verify` 直接判 `INSUFFICIENT` 并跳过 `query_rewriter` 与 `verifier`。

### 4.2 `synthesizer.yaml v2.0` 与 `faithfulness_auditor.yaml v2.0`
- **输出结构扩展**：`SynthesizerOutput` 新增 `suggested_questions: list[str] = Field(default_factory=list, max_length=3)`（同次 JSON 返回，零额外 LLM 调用与延迟）。
- **`synthesizer.yaml` 写作硬规范**：
  1. 首段**一句话加粗直答**核心结论；
  2. 多版本/多维度差异优先使用 **Markdown 对比表格**或分点小标题，每段不超过 3 行；
  3. 多个“证据不足/未提及”项合并为末尾单行提示，禁止逐条罗列防御性免责长文；
  4. **黑名单**：严禁输出 `I01`、`SUPPORTED`、`REFUTED`、`INSUFFICIENT`、`CONFLICTING`、`原子裁决`、`定向修订`、`封闭世界`，严禁把 `[E1]` 当作句子主语或宾语；
  5. 产出 3 条 `12~26` 字、贴合证据缺口或相邻条款的具体追问。
- **`helpers.py` 兜底清洗**：`sanitize_answer_markdown(text)` 移除偶发残留的 `（定向修订）`、`(I\d+)` 及大写英文枚举标签。
- **`faithfulness_auditor.yaml v2.0`**：明确允许省略内部枚举与合并未提及项，仅拦截事实越界、数值篡改、冲突漏报与引用错配。
- **闲聊分支**：直接返回友好中文回复及 3 条贴合当前项目文档的引导问题；`parser.py` 在 `normalize_text()` 清理 `[\uf000-\uf8ff]` PDF 私有区乱码；`models.yaml` 移除 `表5-3跨厂商对比用` 备注。
