# 03. 技术论文出处与主流框架参考

本文列出本次 V2 与网关/超时改造所依据的全部已核验学术文献及主流工程框架机制，并提供论文章节映射，可直接作为开题/正文第 2、3、4、5 章参考文献与论证素材。

## 1. 学术论文出处与代码映射（已核验 arXiv ID）

### 1.1 过度思考与 RAG 检索上下文诱发的 token 爆炸

| 文献 | 出处 / ID | 核心发现 | 对应改动 / 论文作用 |
| :--- | :--- | :--- | :--- |
| Chen et al., *Do NOT Think That Much for 2+3=? On the Overthinking of o1-Like LLMs* | `arXiv:2412.21187` (2024) | 简单任务仍消耗大量无效 CoT tokens | 论证门控/改写/拆解等简单节点必须关闭思考（`thinking=off`） |
| Sui et al., *Stop Overthinking: A Survey on Efficient Reasoning for Large Language Models* | `arXiv:2503.16419` (2025) | 系统总结长推理模型冗余与预算控制方法 | 第 2 章相关工作综述支撑 |
| Cuadrón et al., *The Danger of Overthinking: Examining the Reasoning-Action Dilemma in Agentic Tasks* | `arXiv:2502.08235` (2025) | 智能体任务中过度思考与成功率呈负相关 | 支撑全流程不盲开全局深度思考 |
| Kumar et al., *OverThink: Slowdown Attacks on Reasoning LLMs* | `arXiv:2502.02542` (2025) | RAG 外部文本可诱发 **12×（MuSR）/ 13×（FreshQA）/ 46×（SQuAD）** 思考爆炸 | 直接解释 `4f24a890` 中 30 字审计 JSON 烧掉 `1,243` tokens（~99.2% 为隐藏思考） |

### 1.2 推理幻觉与跨文档冲突推理

| 文献 | 出处 / ID | 核心发现 | 对应改动 / 论文作用 |
| :--- | :--- | :--- | :--- |
| *Are Reasoning Models More Prone to Hallucination?* | `arXiv:2505.23646` (2025) | 长 CoT 存在 *Think-Answer Mismatch* 与 *Flaw Repetition* 风险 | 避免在 `synthesizer`/`auditor` 节点放任无界长思考 |
| Zhang et al., *FaithfulRAG: Fact-Level Conflict Modeling for Context-Faithful RAG* | `arXiv:2506.08938` (2025) | 在事实级冲突定位阶段引入受控自思考可显著提升忠实度 | **差异化分层依据**：`balanced`/`reasoning_balanced` 预设仅在 `verifier` 开启低预算思考 |

### 1.3 测试时计算预算分配与混合思考切换

| 文献 | 出处 / ID | 核心发现 | 对应改动 / 论文作用 |
| :--- | :--- | :--- | :--- |
| Snell et al., *Scaling LLM Test-Time Compute Optimally...* | `arXiv:2408.03314` (**ICLR 2025**) | 按问题难度分配测试时计算显著优于一刀切 | 支撑角色级差异化预算设计 |
| Muennighoff et al., *s1: Simple test-time scaling* | `arXiv:2501.19393` (2025) | 显式 Budget Forcing 可硬控思考长度 | 对应网关 `thinking_budget` 硬上限参数 |
| Han et al., *TALE: Token-Budget-Aware LLM Reasoning* | `arXiv:2412.18547` (**ACL 2025 Findings**) | 预算感知推理可在少损精度前提下大幅压缩 token | 第 3/4 章预算感知机制理论依据 |
| Fang et al., *Thinkless: LLM Learns When to Think* | `arXiv:2505.13379` (2025) | 自适应短/长思考切换可削减 50%–90% 长思考 | 支撑“混合模式按需思考”思路 |
| Zhang et al., *AdaptThink* / Li et al., *SelfBudgeter* | `arXiv:2505.13417` / `2505.11274` (2025) | 简单题直接作答、难题再思考 | 相关工作与未来自适应路由展望 |
| Qwen3 / GLM-4.5 技术报告 | `arXiv:2505.09388` / `2508.06471` (2025) | 原生提供混合思考模式开关 | 支撑 DashScope `enable_thinking` 参数设计 |

### 1.4 模型 × 思考预算联合路由（第 5 章实验升维依据）

| 文献 | 出处 / ID | 核心发现 | 对应改动 / 论文作用 |
| :--- | :--- | :--- | :--- |
| Chen et al., *FrugalGPT* | `arXiv:2305.05176` (**TMLR**) | 级联与异构模型路由可降本增效 | 多模型预设基线依据 |
| Ding et al., *Hybrid LLM* | `arXiv:2404.14618` (**ICLR 2024**) | 按查询难度路由大小模型 | `balanced` 分层路由基础 |
| Hu et al., *RouterBench* | `arXiv:2403.12031` (2024) | 提出成本-质量帕累托评估口径 | 第 5 章表 5-3 评估指标规范 |
| Ong et al., *RouteLLM* | `arXiv:2406.18665` (**ICLR 2025**) | 基于偏好数据路由强弱模型 | 第 2 章路由器演进脉络 |
| Pan et al., *Route to Reason (RTR)* | `arXiv:2505.19435` (2025) | 同一模型在不同思考预算下构成帕累托曲线 | 新增 `fast`/`balanced`/`reasoning_balanced` 三档预设 |
| Xue et al., *R2-Router: A New Paradigm for LLM Routing with Reasoning* | `arXiv:2602.02823` (2026) | 受预算约束的强模型往往在同成本下击败弱模型 | 支撑第 5 章“模型 × 思考预算”实验设计 |

### 1.5 结构化输出格式税与 V2 RAG 核查基础

| 文献 | 出处 / ID | 核心发现 | 对应改动 / 论文作用 |
| :--- | :--- | :--- | :--- |
| Tam et al., *Let Me Speak Freely? A Study on the Impact of Format Restrictions on Performance of LLMs* | `arXiv:2408.02442` (**EMNLP 2024**) | 强格式约束会削弱模型推理性能 | 独立 `reasoning_content` + 宽松 `json_object`/Pydantic 校验 |
| Geng et al., *JSONSchemaBench: A Rigorous Benchmark of Structured Outputs for LLMs* | `arXiv:2501.10868` (2025) | **JSON Schema 字段顺序（先理由后结论 vs 先结论后理由）直接影响自回归推理准确率** | 将 `IntentOutput`/`VerifierOutput`/`FaithfulnessAuditOutput`/`AblationDirectOutput` 的理由字段前置 |
| Yan et al., *Corrective Retrieval Augmented Generation (CRAG)* | `arXiv:2401.15884` (2024) | 检索置信度三区间门控与查询改写补检 | 本系统 `retriever_r1` / 灰区 `query_rewriter` / `retriever_r2` 核心框架 |
| Dhuliawala et al., *Chain-of-Verification Reduces Hallucination in LLMs (CoVe)* | `arXiv:2309.11495` (**ACL 2024 Findings**) | 独立验证隔离可显著降低幻觉与迎合 | 支撑 `verifier`/`faithfulness_auditor` 零历史隔离设计 |
| Choi et al., *Decontextualization: Making Sentences Stand-Alone* | `arXiv:2102.05169` (**TACL 2021**) | 多轮指代去语境化重写 | 支撑 Phase B 多轮追问指代消解机制 |

## 2. 主流智能体与生产框架机制参考

| 框架 / 规范 | 核实机制 | 在本系统的落地方式 |
| :--- | :--- | :--- |
| `badlogic/pi-mono` (`pi-ai`) | `Provider × Model × Compat` 分层、`adjustMaxTokensForThinking`、`idleTimeoutMs`、`maxRetryDelayMs`；规避 `#2927` 协议键覆写缺陷 | 四层 Python 网关 + `adapters.py` 按协议注册适配器、`CompatPolicy` 按 `(provider, model_id)` 挂载 |
| Vercel AI SDK | `{ totalMs, stepMs, firstChunkMs, chunkMs }` 四维超时 | 网关四维活性超时（`10s / 45s / 30s / 120s`） |
| OpenAI SDK (`2.26.0`) / Agents SDK | 默认 `read=600s`、优雅取消保留状态 | 废除 30s 非流式硬切，保留 `best_draft` |
| Anthropic SDK / DashScope / DeepSeek | 思考/长响应强制 SSE 流式；DeepSeek `: keep-alive` 会重置底层 `httpx` 读超时 | 内部强制 `stream=True` + 应用层语义 delta 空闲看门狗 |
| LangGraph (`1.1.2`) | `RemainingSteps` 预算收束而非外层强杀 | `RunBudget` 剩余时间门控（R2 `35s`、修订 `45s`） |
| PydanticAI | `UsageLimits` + `WrapUpAtLimits`（预算将尽前收敛输出） | 修订轮低预算/超时自动交付第 0 轮初稿 |
| Temporal | 分离 `start_to_close_timeout` 与 `heartbeat_timeout`，显式不可重试集 | 短活性探测 + 长总上限 + 仅重试未出内容的可重试错 |
