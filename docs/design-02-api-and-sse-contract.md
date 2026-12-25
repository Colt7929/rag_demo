# 02 — REST API 与 SSE 实时流契约

## 一、通用约定

- **Base URL**：所有后端接口挂载在 `/api` 前缀下。
- **开发与部署衔接**：
  - 开发期：Vite dev server 监听 `:5173`，将 `/api` 代理至 FastAPI `:8000`；
  - 答辩/演示期：`npm run build` 产出 `frontend/dist/`，由 FastAPI 托管静态资源，非 `/api` 开头的 GET 路由统一 fallback 至 `index.html`（确保刷新 `/runs/:id` 不 404）。
- **类型契约同步**：前端通过 `openapi-typescript` 从 FastAPI `/openapi.json` 生成 TypeScript 类型，配合 `openapi-fetch` 调用，禁止手写重复接口类型。
- **统一错误响应体**：
  ```json
  {
    "error_code": "UNSUPPORTED_SCANNED_PDF",
    "message": "检测为扫描件 PDF，暂不支持 OCR 解析。",
    "detail": { "avg_chars_per_page": 12 }
  }
  ```
- **常用 HTTP 状态码**：
  - `200 OK` / `202 Accepted`（异步入库）/ `204 No Content`
  - `400 Bad Request` / `404 Not Found` / `409 Conflict`（重复文档）
  - `422 Unprocessable Content`（参数校验或扫描件拒收）
  - `429 Too Many Requests` / `502` / `503` / `504`（上游模型异常）


## 二、文档库与溯源上下文接口

| 方法与路径 | 说明 | 关键参数 / 响应 |
| :--- | :--- | :--- |
| `POST /api/documents/upload` | 异步上传入库 | `multipart/form-data`: `file`（`.md/.txt/.pdf`，≤ 20 MB）, 可选 `project_id`, `doc_version`, `effective_date` → `202 {doc_id, status: "INDEXING"}`；重复返 `409`；扫描件/非法格式返 `422` |
| `GET /api/documents` | 文档列表 | Query: `status`, `sort`, `q`, `project_id`（支持 `unassigned`）→ 返回文档元数据、项目信息与 SQL 聚合块数 |
| `PATCH /api/documents/{doc_id}` | 更新文档元数据 | Body: `{project_id?, doc_version?, effective_date?}` → 即时更新无需重传 |
| `GET/POST /api/projects` | 项目列表/新建 | `POST {name, description?}` → `201 ProjectItem`（无 `color` 字段） |
| `PATCH/DELETE /api/projects/{project_id}` | 重命名/删除项目 | `DELETE` 仅将文档与会话的 `project_id` 置 `NULL` 归回未分类，不删文档与索引 |
| `DELETE /api/documents/{doc_id}` | 删除文档与索引 | 反向删除事务 → `204` |
| `GET /api/documents/{doc_id}/context` | 引用精确溯源上下文 | Query: `ev_id` → 返回所属父块全文、`rel_start`/`rel_end` 及文档元数据；文档已删返 `404 DOC_DELETED` |
| `GET /api/documents/{doc_id}/chunks` | 分页切分预览 | Query: `offset=0`, `limit=100`, `q` → 返回 `{total, items[]}`；按 `(chunk_order, rel_start)` 排序，每项含 `ev_id`, `parent_id`, `section_title`, `page_no`, `chunk_order`, `rel_start`, `rel_end`, `content` |


## 三、核查执行与 POST SSE 流契约

### 3.1 请求体（`POST /api/verify/stream`）
```json
{
  "user_input": "那修业年限呢？",
  "session_id": "uuid-session-or-null",
  "project_id": "uuid-project-or-null",
  "selected_doc_ids": ["uuid-1", "uuid-2"],
  "model_preset": "balanced",
  "single_model_id": null,
  "pipeline_mode": "full",
  "use_cache": true,
  "force_mode": null
}
```
- `selected_doc_ids`：`null` 表示检索全部 `READY` 文档，数组表示限定文档白名单。
- `model_preset`：`"balanced"` | `"single"`（配 `single_model_id`）（设计裁定）。
- `pipeline_mode`：`b0_direct` | `b1_naive` | `b2_hybrid` | `b3_decompose` | `full`（默认）。
- `force_mode`：`null` | `question_verify` | `claim_verify`（答辩/评测用）。
- 离线评测与单元测试直接调用 Python `core/orchestrator` 服务函数，不额外暴露同步 HTTP `/api/verify` 接口。

### 3.2 SSE 传输硬约束
- 强制响应头：
  - `Content-Type: text/event-stream; charset=utf-8`
  - `Cache-Control: no-cache`
  - `X-Accel-Buffering: no`
- **禁止 GZip 压缩 SSE**：若启用 GZip 中间件，必须跳过 `text/event-stream`，否则事件会被缓冲卡死。
- **统一事件信封**：
  ```text
  event: <event_type>
  data: {"seq": 1, "run_id": "...", "ts_offset_ms": 120, "payload": {...}}

  ```
- **前端消费方式**：使用 `fetch` + `eventsource-parser`（原生 `EventSource` 仅支持 GET）。**断连不取消后台协程（设计裁定）**：刷新页面导致 SSE 断开时后端仅停止推送、任务继续运行并增量落库，前端重新进入 `/runs/:id` 后自动 1.5s 轮询恢复；仅显式调用 `POST /api/runs/{run_id}/cancel` 或触发 90s 硬超时才取消协程并置 `CANCELLED`。


## 四、SSE 事件类型全集

| 事件名 `event` | 触发时机 | `payload` 核心字段 |
| :--- | :--- | :--- |
| `run_created` | **首帧必发**（任务落库后） | `run_id`, `session_id`, `turn_index`, `status: "RUNNING"`（前端跳转 `/sessions/:session_id`） |
| `intent_routed` | 环节 1 完成 | `routed_intent`, `router_method` (`rule`/`llm`), `direct_reply`（仅 `CHITCHAT` 非空，随后紧发 `completed` 且 `overall_verdict="CHITCHAT"`, `citations=[]`） |
| `decomposed` | 环节 2 完成 | `units[]` (`item_id`, `seq_no`, `item_text`, `item_type`), `skipped_sentences[]` (`text`, `reason`) |
| `unit_status` | 单单元阶段变化 | `item_id`, `stage` (`retrieving_r1`/`rewriting_r2`/`verifying`), `original_query`, `rewritten_query`, `rerank_top_score` |
| `unit_verified` | 单单元核查完成 | `item_id`, `verdict`, `conflict_type`, `conflict_point`, `doc_stances[]`, `rationale`, `duration_ms` |
| `audit_status` | 环节 5 子阶段推进 | `stage` (`synthesizing`/`hard_auditing`/`faithfulness_checking`/`revising`), `revision_no`, `note` |
| `completed` | 全部确认完成 | `status: "COMPLETED"`, `overall_verdict`, `final_answer` (含 `[[cite:n]]`), `suggested_questions[]`, `citations[]`, `audit_passed`, `revision_count`, `summary_counts`, `total_latency_ms`, `total_tokens`, `estimated_cost_cny`, `step_count`, `llm_call_count` |
| `cancelled` | 显式取消或 90s 硬超时 | `status: "CANCELLED"`, `completed_units` |
| `error` | 不可恢复异常 | `error_code`, `message`, `retryable` |

### `citations[]` 单条结构（快照防删文档断链）
```json
{
  "cite_index": 1,
  "ev_id": "D12_P003_S002",
  "doc_id": "uuid",
  "doc_name": "2024培养方案.pdf",
  "doc_version": "v2024",
  "effective_date": "2024-09-01",
  "section_title": "第 3 章 毕业要求",
  "page_no": 12,
  "excerpt": "……归一化句组原文……",
  "hard_audit_passed": true,
  "doc_deleted": false
}
```
> 注：`doc_deleted` **非静态冻结于快照 JSON**，而由 `GET /api/runs/{run_id}` 读取时按当前 `documents` 表是否存在 `status='READY'` 记录动态计算。

### `doc_stances[]` 单条结构（设计裁定）
```json
{
  "doc_id": "uuid",
  "doc_name": "2024培养方案.pdf",
  "doc_version": "v2024",
  "effective_date": "2024-09-01",
  "stance": "SUPPORTS",
  "ev_id": "D12_P003_S002",
  "cite_index": null,
  "section_title": "第 3 章 毕业要求",
  "page_no": 12,
  "excerpt": "……归一化句组原文……",
  "doc_deleted": false
}
```
> 注：`stance` 枚举为 `"SUPPORTS"` | `"REFUTES"` | `"NEUTRAL"`。`cite_index` 类型为 `int | null`：`unit_verified` 阶段尚未生成正文编号，固定为 `null`；环节 5 完成后在 `completed` 与 `GET /api/runs/{run_id}` 中回填（若未被正文行内直接引用则保持 `null`）。前端点击立场摘录始终按 `(doc_id, ev_id)` 定位上下文。


## 五、历史回放、取消、模型与健康接口

| 方法与路径 | 说明 | 关键行为 / 响应 |
| :--- | :--- | :--- |
| `GET /api/sessions` | 多轮会话列表 | Query: `offset`, `limit`, `q`, `project_id` → 返回 `session_id`, `title`, `project_id`, `turn_count`, `latest_verdict`, `summary_counts`, `updated_at` |
| `GET /api/sessions/{session_id}` | 会话详情 | 返回会话元数据与按 `turn_index` 升序排列的 `turns[]`（每轮同 `RunDetailResponse`）；并发同会话发起新轮返 `409 SESSION_BUSY` |
| `DELETE /api/sessions/{session_id}` | 删除会话 | 级联删除其下全部轮次、裁决与轨迹 → `204` |
| `GET /api/runs` | 历史核查列表（兼容） | Query: `offset=0`, `limit=30`, `q` → 返回 `run_id`, `user_input` (摘要), `status`, `overall_verdict`, `summary_counts`, `created_at` |
| `GET /api/runs/{run_id}` | 报告详情与恢复 | `RUNNING` 时返回已完成增量单元供刷新 1.5s 轮询恢复；完成后返回完整报告、`citations[]` 快照、`verdicts[]` 与 `traces[]`（含 `started_offset_ms`, `duration_ms`, `top_candidates`） |
| `POST /api/runs/{run_id}/cancel` | 显式取消运行任务 | 置状态 `CANCELLED` 并取消后端协程 → `200` |
| `DELETE /api/runs/{run_id}` | 删除历史记录 | 级联删除裁决与轨迹 → `204` |
| `GET /api/models` | 模型清单与路由 | 返回 `models.yaml` 清单、单价、`supports_json_mode` 与角色映射预设（供工作台顶栏只读弹窗展示） |
| `GET /api/health` | 系统健康状态 | 返回 `{pg: ok, chroma: ok, bm25: ok, gpu: ok, embed_model: ok, reranker_model: ok}` 供左导航健康圆点展示 |
