# 02. 网关、超时机制与 Schema 改动明细（`5c90f09`）

本文件记录针对 `run_id = 4f24a890`（单跑 `glm-5.2` 在 `89.975s` 被误报“已取消”）及截图 `Error loading hnsw index` 所做的全部代码改动。

## 1. 类 `pi` 四层多模型网关

将原先扁平的 `model_gateway.py` 拆分为 **4 个职责清晰的模块**与 **4 层 YAML 目录**：

- [types.py](../../src/core/gateway/types.py)：定义 `ThinkingLevel`（7 档：`off`–`max`）、`ProviderSpec`、`CompatPolicy`、`RoleRouteSpec`、`ModelSpec`、`ModelCatalog`、`TimeoutPolicy`、`LLMTimeoutError` 与扩展后的 `GatewayResult`。
- [catalog.py](../../src/core/gateway/catalog.py)：加载 `configs/models.yaml` 中的 `providers × models × compat × presets`，兼容简写字符串与 `{model, thinking_level, thinking_budget, max_output_tokens}` 对象。
- [adapters.py](../../src/core/gateway/adapters.py)：按 Wire Protocol 注册适配器（当前落地 `openai_completions`，预留 `register_adapter()`），避免按协议字符串覆盖多个 OpenAI-compatible 厂商（规避 `pi-mono#2927` 坑）；`normalize_params()` 完成档位裁剪、`adjust_max_tokens_for_thinking()`（正文硬预留 ≥512 token）及参数映射。
- [model_gateway.py](../../src/core/gateway/model_gateway.py)：改用按 Provider 独立的 `asyncio.Semaphore`；增加内部流式聚合与 `aclose()`；修复 `resolve_route()` 正确透传 `model_preset`（未知预设抛 `ValueError` 而非静默回退）；扩展缓存键签名至 `api_model_id / thinking_level / thinking_budget / max_output_tokens / structured_output_mode`；缓存命中区分 `theoretical_cost_cny` 与 `billed_cost_cny = 0.0`。
- [config.py](../../src/config.py)：显式调用 `load_dotenv(PROJECT_ROOT / ".env", override=False)`，解决 `Settings(extra="ignore")` 导致新增厂商密钥静默读空的问题。

## 2. 实网最小探针实测校准（DashScope + DeepSeek 官方）

通过 `stream=True + response_format={"type":"json_object"} + stream_options={"include_usage":true}` 最小探针（总花费 < ¥0.002）核实并固化到 `configs/models.yaml`：

| 模型 ID | 平台 | 实测结论 | 网关 `compat` 配置 |
| :--- | :--- | :--- | :--- |
| `qwen-flash` / `qwen-plus` | DashScope | 支持 `enable_thinking: false` 与 `true + thinking_budget` | `thinking_format: dashscope_qwen`，默认 `"off"` |
| `qwen-max` | DashScope | 非思考模式正常返回；开/关思考参数易超时 | `thinking_format: none`，`reasoning_capable: false` |
| `glm-5.2` | DashScope | **默认开启深度思考**；支持 `enable_thinking` 与 `thinking_budget` | `thinking_format: dashscope_glm`，默认 `"off"` |
| `kimi-k2.5` | DashScope | 支持 `enable_thinking: false` 与 `true + thinking_budget` | `thinking_format: dashscope_qwen`，默认 `"off"` |
| `MiniMax-M2.5` | DashScope | **禁止 `enable_thinking: false`（HTTP 400）** | `thinking_format: dashscope_always_on`，`min_thinking_level: low`，默认预算 `256` |
| `deepseek-flash` | DeepSeek 官方 | **默认也开启思考**；支持 `thinking: {"type":"disabled"|"enabled"}` | `thinking_format: deepseek`，默认 `"off"` |
| `deepseek-chat` | DeepSeek 官方 | 通用无思考对话模型正常 | `thinking_format: none`，`reasoning_capable: false` |
| `deepseek-v3.2` | DashScope | 返回 HTTP 404 `model_not_found` | 未纳入目录 |

3 组预设路由：`balanced`（仅 `verifier` 开 `deepseek-flash` `low/512`）、`fast`（全节点关思考）、`reasoning_balanced`（`verifier` 走 `glm-5.2` `low/512`，其余关思考，支持论文帕累托实验）。

## 3. 四维活性超时、`RunBudget` 与三态分离

- **内部流式 + 四维超时**（`src/config.py` & `model_gateway.py`）：
  - `llm_connect_timeout_s = 10.0`、`llm_first_chunk_timeout_s = 45.0`、`llm_chunk_idle_timeout_s = 30.0`（在应用层按语义 `content`/`reasoning_content` delta 更新计时，避免传输层空保活蒙蔽读超时）、`llm_call_total_timeout_s = 120.0`。
  - 仅在未收到部分内容且命中 `429/5xx`/建连/首包超时时退避重试（`max_retry_delay_s = 30.0` 截断超长 `Retry-After`）；遇 `finish_reason == "length"` 或 JSON 校验失败时，修复调用强制降档为 `thinking="off"` 并扩容 `max_tokens`。
- **线上线下统一 `RunBudget` + Anytime 降级**（`graph.py` & `service.py`）：
  - 默认 `run_timeout_s = 180.0`，`reasoning_balanced` 或单测思考模型自动切换 `reasoning_run_timeout_s = 300.0`；`run_verification_sync` 与在线 SSE 共用同一预算逻辑。
  - 进入 CRAG R2 补检前检查剩余 ≥ `35s`；进入 `synthesizer_revise` 前检查剩余 ≥ `45s`。预算不足或修订轮抛 `LLMTimeoutError` 时保留第 0 轮 `best_draft`（`COMPLETED, audit_passed=False`）。
  - `node_retrieve_and_verify` 单子项超时仅将该子项降级为 `INSUFFICIENT`，不连坐其他并发子项。

- **消除 Python 3.13 脑裂与三态分离**（`types.py`、`graph.py`、`service.py`、`app.py`）：
  - `LLMTimeoutError(Exception)` 与 `RunTimeoutError(Exception)` 不再继承 `TimeoutError`（规避 Python 3.11+ `asyncio.TimeoutError is TimeoutError` 导致内层网关超时被外层混捕为 `CANCELLED` 的问题）。
  - 终态严格三分：`CANCELLED`（仅用户主动取消/关服）、`TIMED_OUT`（外层预算耗尽且无草稿可降级，推送独立 `timeout` 事件）、`FAILED`（内层 `LLM_TIMEOUT` 等错误，附非空中文原因与 `retryable: true`）。
- **SSE 保活与前端自动转轮询恢复**：
  - `app.py` 在 SSE 队列空闲每 `15s` 输出 `: keepalive\n\n`。
  - `verifyStore.ts` 异常断流且已获得真实 `runId` 时自动转入 `resumePolling(runId)`（前 3 次 `1.5s`，之后指数退避至 `5s` 上限，最多 `120` 次，并通过 `mergeHydratedTurn` 保留实时字段），杜绝 `409 SESSION_BUSY` 死锁。
  - `SessionPage.tsx`、`RunPage.tsx`、`ThinkingAccordion.tsx` 新增黄色 `TIMED_OUT` 状态与“重试本轮”按钮；`mapDetailToTurn` 对 `TIMED_OUT`/`FAILED` 置 `retryable = true`。

## 4. Schema 字段序、提示词、增量表结构与前端联动

- **理由前置（缓解格式税）**：`src/core/orchestrator/schemas.py` 将理由字段移至结论之前（`IntentOutput.reason`、`VerifierOutput.rationale`、`FaithfulnessAuditOutput.issues`、`AblationDirectOutput.rationale`）。
- **提示词与硬审计**：升级 `verifier.yaml` (`1.1`)、`faithfulness_auditor.yaml` (`2.2`)、`synthesizer.yaml` (`2.1`，明禁 `quoted_span` 使用 `...` 省略号)；`helpers.py` 统一 Unicode 破折号（`–`/`—`/`−`/`－` → `-`）并支持省略号分段按序匹配（各段 ≥4 字且重合度 ≥0.85），防止无害长列表缩写烧毁整轮修订。
- **零数据丢失增量迁移**：`src/storage/models.py` 与 `database.py` 新增幂等 `_ensure_additive_columns()`（PG 使用 `ALTER TABLE ... ADD COLUMN IF NOT EXISTS`），补齐 `verification_runs.billed_cost_cny`、`execution_traces.{reasoning_tokens, retry_count}`、`llm_cache.{reasoning_tokens, cached_tokens}`。
- **多预设 API 与 UI**：`VerifyStreamRequest.model_preset` 放宽为动态字符串并对照网关目录校验；`GET /api/models` 统一读取 `state.gateway.catalog` 并返回 `reasoning_capable`、`default_thinking_level`、`preset_details`；更新 `InputComposer.tsx`、`ModelModal.tsx`、`docs/openapi.json` 及 `frontend/src/api/schema.d.ts`。
