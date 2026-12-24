# 03 — 双轨评测、阈值标定与论文图表计划（Tasks 13–15）

> 所属总计划：[plan-index.md](file:///f:/毕设/evidence_verification_agent/docs/plans/plan-index.md)

## 文件映射（Evaluation File Map）

- 基准数据：`data/benchmarks/dev_calibration.jsonl`（10–15 条）、`data/benchmarks/zh_eval_60.jsonl`、`data/benchmarks/faitheval_20.jsonl`
- 脚本模块：`src/eval/calibrate_reranker.py`、`src/eval/metrics.py`、`src/eval/runner.py`、`src/eval/export_charts.py`
- 产物目录：`data/eval_outputs/`（JSON 原始结果、CSV 汇总表、人工抽检表、300-DPI PNG/PDF 矢量图）
- 测试：`tests/test_eval_metrics.py`

### Task 13: 双轨 80 条基准构建与重排三区阈值标定

**Files:** Create `data/benchmarks/*.jsonl`, `src/eval/calibrate_reranker.py`, `configs/reranker_thresholds.json`, `tests/test_eval_metrics.py`
**Interfaces:**
- Consumes: Task 3 `HybridRetriever`
- Produces: 80 条正式评测集（零泄露于 10–15 条开发集）与 `reranker_thresholds.json`（`high_conf`, `low_conf`, `entity_cov_min`）

- [ ] **Step 1: 编写基准合法性与零泄露校验测试** — `tests/test_eval_metrics.py::test_benchmark_balance_and_no_leakage`：断言中文 48 条核查四类各 12 条（24 提问 + 24 声明）+ 12 条 `CHITCHAT`、`FaithEval` 20 条（`inconsistent`/`unanswerable` 各 10）、开发集与正式集问题文本零交集。
- [ ] **Step 2: 准备语料与构建 JSONL** — 导入 3 组中文文档包（培养方案及修订版、开源技术文档多版本、`CRUD-RAG` 多源新闻），人工核对真值标签、证据 `ev_id` 与 `FaithEval` 英文内联上下文；准备独立 10–15 条开发集。
- [ ] **Step 3: 运行 `calibrate_reranker.py` 标定阈值** — 在开发集上扫描 `sigmoid` 后分数，确定最大化证据召回与拒答 F1 的 `high_conf` / `low_conf` 写入 `configs/reranker_thresholds.json`。
- [ ] **Step 4: 验证通过** — Run: `pytest tests/test_eval_metrics.py::test_benchmark_balance_and_no_leakage -v`（Expected: PASS）。
- [ ] **Step 5: 提交** — `git add data/benchmarks/ configs/reranker_thresholds.json src/eval/calibrate_reranker.py tests/test_eval_metrics.py && git commit -m "feat: add 80-sample benchmark and reranker calibration"`.


### Task 14: 指标计算引擎与 4 组实验批跑脚本

**Files:** Create `src/eval/metrics.py`, `src/eval/runner.py`, `tests/test_eval_metrics.py`
**Interfaces:**
- Consumes: Task 5 `run_verification_sync(..., inline_contexts=...)`, Task 13 JSONL 基准与阈值
- Produces: `compute_classification_metrics()`, `compute_retrieval_metrics()`, `compute_cohens_kappa()`, `data/eval_outputs/*.json`

- [ ] **Step 1: 写指标单测** — `tests/test_eval_metrics.py`：用固定小样本校验 `Accuracy`、`Macro-F1`、`Conflict Recall`、`Abstention F1`、`Evidence Recall@5`、双边文档同时召回率、程序 `ev_id` 合法率、`P50/P95` 延迟与 `Cohen's κ`。
- [ ] **Step 2: 验证失败** — Run: `pytest tests/test_eval_metrics.py -v`（Expected: FAIL）。
- [ ] **Step 3: 实现 `metrics.py` 与 `runner.py`** — CLI 支持 `--exp router|ablation|models|perf|all`：
  - 表 5-1（门控）：60 条中文样本；
  - 表 5-2（消融）：`b0_direct`→`full` 统一 `force_mode`，`FaithEval` 走 `inline_contexts`；独立异源强裁判评忠实度，并导出 25 条人工抽检 CSV；
  - 表 5-3（多模型）：固定 `full` 切换 3 款国产模型（`single_model_id`）；
  - 表 5-4（性能与错例）：强制 `use_cache=False` 对比串行 vs 并发延迟，导出全部错例 CSV 供人工四类归因。
- [ ] **Step 4: 验证通过** — Run: `pytest tests/test_eval_metrics.py -v`（Expected: PASS）。
- [ ] **Step 5: 提交** — `git add src/eval/metrics.py src/eval/runner.py tests/test_eval_metrics.py && git commit -m "feat: add eval metrics engine and 4-experiment runner"`.


### Task 15: 论文图表导出与答辩演练验收

**Files:** Create `src/eval/export_charts.py`, `docs/defense-checklist.md`
**Interfaces:**
- Consumes: Task 14 `data/eval_outputs/*.json`
- Produces: 300-DPI PNG + PDF 矢量图（消融柱状图、多模型对比图、4×4 混淆矩阵热力图、并发延迟对比图、错例四类归因饼/柱图）及 Markdown/CSV 论文表

- [ ] **Step 1: 实现 `export_charts.py`** — 使用 `matplotlib`（设置中文字体回退 `Microsoft YaHei` + 统一四态色板）导出全部表 5-1~5-4 对应图与表格至 `data/eval_outputs/figures/`。
- [ ] **Step 2: 执行图表生成并核验产物** — Run: `python -m src.eval.export_charts`（Expected: 全部 PNG/PDF 非空且无字体缺字警告）。
- [ ] **Step 3: 编写答辩演练清单 `docs/defense-checklist.md`** — 核对：本地 PG 服务启动、单端口 `http://localhost:8000` 打开与 `/runs/:id` 刷新不 404、`hello` 闲聊零检索演示、跨文档冲突版本演进演示、`[[cite:n]]` 精确高亮演示、并发瀑布图展示、累计 API 账单 ≤ ¥60。
- [ ] **Step 4: 提交** — `git add src/eval/export_charts.py docs/defense-checklist.md && git commit -m "feat: add thesis chart exporter and defense checklist"`.
