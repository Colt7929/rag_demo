# 04. 类 pi 多模型网关、四维活性超时与 Chroma Windows 路径修复

本文档记录在 `feat/v2-conversational-workbench` 分支上针对网关扩展、超时治理及 Windows 本地 ChromaDB 索引崩溃问题所做的设计与实测依据。

## 1. ChromaDB Windows 非 ASCII 路径崩溃修复

- **实测根因**：在 `chromadb 1.5.9` 下，当 `PersistentClient(path=...)` 收到含中文的 Windows 绝对路径（如 `F:\毕设\evidence_verification_agent\data\chroma`）时，`hnswlib` 无法生成/读取 `.bin` 索引文件（`data_level0.bin`/`header.bin`/`length.bin`/`link_lists.bin` 缺失），进程重启后报 `Error loading hnsw index`。
- **修复**：`src/core/retrieval/store.py` 新增 `_resolve_chroma_path()`，在 Windows 非 ASCII 路径下优先转为相对 ASCII 路径（`data\chroma`），其次回退 8.3 短路径；并提供 `scripts/rebuild_chroma.py` 从 PG `READY` 分块无损重建索引并跨进程校验重载。
- **GPU 互斥与预热**：针对 `asyncio.shield` 取消仍会提前释放 `asyncio.Semaphore` 的风险，在 `TriStore._encode_texts` 与 `HybridRetriever._rerank_sync` 外加真实 `threading.Lock`；服务 `lifespan` 启动后异步后台预热嵌入与重排模型，消除首请求 ~14s 冷启动。

## 2. 类 pi 四层声明式多模型网关

将网关解耦为 `providers × models × compat × presets` 四层（[catalog.py](../../src/core/gateway/catalog.py)、[adapters.py](../../src/core/gateway/adapters.py)、[types.py](../../src/core/gateway/types.py)）：

- 按协议注册 Wire Adapter（当前落地 `openai_completions`，预留 `register_adapter()`），而 `CompatPolicy` 挂在 `(provider, model_id)` 上，避免多个 OpenAI-compatible 厂商相互覆盖。
- 实网最小探针实测矩阵（`stream=True + json_object + include_usage`，总消耗 < ¥0.002）：
  - `qwen-flash` / `qwen-plus` / `glm-5.2` / `kimi-k2.5`：支持 `enable_thinking: false` 与 `enable_thinking: true + thinking_budget`。
  - `MiniMax-M2.5`：禁止 `enable_thinking: false`（HTTP 400），配置 `min_thinking_level: low` 自动裁剪。
  - `deepseek-flash`（官方）：默认开启思考，需显式传 `thinking: {"type": "disabled"}` 关闭；`deepseek-chat` 与 `qwen-max` 设为 `thinking_format: none`。
- 配套能力：`adjust_max_tokens_for_thinking` 为可见 JSON 预留 ≥512 余量；`finish_reason=="length"` 截断感知与修复强制 `thinking=off`；缓存键纳入 `api_model_id / thinking_level / thinking_budget / max_output_tokens`；缓存命中 `billed_cost_cny = 0.0`；理由字段前置缓解无思考格式税。

## 3. 四维活性超时、RunBudget 与 Anytime 降级

- **网关内部流式 + 四维超时**：`connect_s=10`、`first_chunk_s=45`、`chunk_idle_s=30`（按语义 `content`/`reasoning_content` delta 计时，避免空心跳掩盖卡死）、`call_total_s=120`。仅在未收到部分内容且属可重试错误/首包超时时退避重试（上限 `max_retry_delay_s=30`），记录 `retry_count`。
- **线上线下统一 `RunBudget`**：默认 `180s`（`reasoning_balanced` 或单测思考模型 `300s`）；进入 CRAG R2 前检查 `35s`、进入 `synthesizer_revise` 前检查 `45s`。不足或修订轮超时时保留已通过语义审计的初稿（`COMPLETED, audit_passed=False`），杜绝整轮白费。
- **三态分离与断流恢复**：显式拆出 `LLMTimeoutError` 与 `RunTimeoutError`（均不继承 `TimeoutError`，规避 Python 3.11+ `asyncio.TimeoutError is TimeoutError` 脑裂）。终态严格三分：`CANCELLED` / `TIMED_OUT` / `FAILED`。SSE 每 15s 输出 `: keepalive\n\n`；前端异常断链时若已获真实 `runId` 自动转指数退避轮询恢复（防 `409 SESSION_BUSY` 死锁）。
