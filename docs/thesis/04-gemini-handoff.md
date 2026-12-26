# Gemini 交接单 · 真实环境联调

**本轮目标是复现并记录，不改论文题目，不重构系统。** 在有原运行环境的电脑上，依次完成离线回归、PG 与索引验证、少量端到端对照，最后提交脱敏测试记录。正式评测等开发样本验收后再做。

| 项目 | 约定 |
|---|---|
| 固定题目 | 基于检索增强生成的多文档证据核查智能体设计与实现 |
| 阶段 | 本科计科，开题前。通用文档场景，以声明核查为主、问答为辅 |
| 代码 | `feat/thesis-evidence-verification`。原型基线 `ef3f20d`，第一轮改造 `ac2bcf9`，联调记录用本机实际 HEAD |
| 研究问题 | 同样的 Top-5 预算能否更完整地找齐证据？区分适用条件能否减少冲突误报？ |
| 先读 | [计划](01-implementation-plan.md) → [设计和局限](02-evidence-design.md) → [验证与实验](03-validation-and-experiments.md) → [合成案例](dev-set/cases.json) |
| 本次交付 | [测试工具](../../scripts/handoff.py)、8 份虚构材料、12 条开发声明、[报告模板](05-test-report-template.md) |

## 1. 安全接手

在另一台机器的原仓库执行。当前有本地修改时保留原目录，以下命令建立一个相邻工作树，不需要重置、清理或覆盖原分支。目标目录若已存在，请选新的空目录名。

```powershell
git status --short --branch
git remote get-url origin
git fetch origin feat/thesis-evidence-verification
git worktree add -b test/gemini-env ../rag_demo-env-check FETCH_HEAD
Set-Location ../rag_demo-env-check
git log -1 --oneline
git rev-parse HEAD
```

如果拿到的是增量 Git 包，原仓库需已含 `ef3f20d`。将上面的 `git fetch origin ...` 换成以下两行。包路径按实际文件位置调整，之后仍使用 `FETCH_HEAD`。

```powershell
git bundle verify ../rag_demo-thesis.bundle
git fetch ../rag_demo-thesis.bundle refs/heads/feat/thesis-evidence-verification
```

如果下载的是源代码 ZIP，解压到新目录直接执行第 2 节。ZIP 不包含 Git 历史、密钥、PG、模型权重及已有文档。不要将 ZIP 直接解压覆盖旧工作区。

## 2. 先跑无费用回归

在原先成功运行的 Python 环境中执行。先核对 `python -V`、`python -m pip check`。若旧环境缺依赖，在独立环境中依据 `requirements.txt` 补齐，保留原有 CUDA 及 PyTorch 的可用环境。仅离线回归可使用 `requirements-mock.txt`。

```powershell
$env:PYTHONUTF8 = '1'
$env:REQUIRE_PG = '0'
$env:HF_HUB_OFFLINE = '1'
$env:ANONYMIZED_TELEMETRY = 'False'
$env:LANGSMITH_TRACING = 'false'
python -m pytest tests -q -o addopts= --tb=short -rs
python -m scripts.handoff
python -m scripts.handoff --case C01
python -m scripts.score_evidence docs/thesis/mock-run.json --group old new --group direct
```

预期读取 8 份材料、12 条样例。3 个 PG 测试默认跳过。模拟轨迹应为首轮不完整、合并后完整。联调新增的接口测试使用假网关、假向量模型和临时库。

## 3. 隔离旧数据，验证原机 PG、BGE 与前端

1. 原机的历史库、原始文档、索引和已保存的运行记录留在原位。新工作树不自带 `.env`。在本机私下配置新工作树的环境变量或本地忽略的 `.env`，不要将凭据交给模型或写入报告。检查当前进程环境的覆盖项，尤其是绝对路径。原机已有的便携 PG 继续从原目录管理，不要在新工作树盲目初始化。
2. 使用两个独立的可丢弃库。联调服务的 `DATABASE_URL` 指向空的联调库，`TEST_DATABASE_URL` 指向另一个自动化测试库。为 `CHROMA_DIR`、`BM25_PATH`、`DATA_DIR`、`UPLOADS_DIR` 分配新位置，`MODELS_CACHE_DIR` 可指向已有模型缓存。启动会恢复过期任务并对账索引，不要让两个后端共享旧库或同一索引目录。不要运行 `reset_local_stores.py` 或清库脚本。
3. 明确检查独立库后，才启用 PG 集成测试。若库未就绪，记录阻塞，继续离线检查。以下示例要求在当前终端显式配置专用测试库地址，避免落到默认库。

```powershell
if (-not $env:TEST_DATABASE_URL -or $env:TEST_DATABASE_URL -eq $env:DATABASE_URL) {
    throw '请先配置独立的 TEST_DATABASE_URL 并确认目标为测试库'
}
$env:REQUIRE_PG = '1'
try { python -m pytest tests/test_storage.py -q -o addopts= --tb=short -rs }
finally { $env:REQUIRE_PG = '0' }
```

4. 在单独终端进入新工作树并激活同一 Python 环境。确认本地缓存有嵌入模型和重排模型。缺权重时先报告，避免意外下载。

```powershell
$env:HF_HUB_OFFLINE = '1'
$env:ANONYMIZED_TELEMETRY = 'False'
python -m uvicorn src.api.app:app --host 127.0.0.1 --port 8000
```

5. 另一终端先确认端口属于刚启动的隔离服务，再准备数据。健康检查中的 `lazy` 仅说明尚未载入，不能替代真实检索成功。准备命令只向本机服务写入一个合成项目及 8 份材料，不请求大语言模型。中断后可重跑，同名文档会核对版本、标题路径和正文。若提示文档重复或内容不匹配，先核对库和项目，不要删除历史数据。

```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/health
python -m scripts.handoff --prepare
```

6. 在新工作树的 `frontend` 目录，使用原机的 Node 环境依次运行 `npm ci`、`npm run typecheck`、`npm test`、`npm run build`。需要查看页面时运行 `npm run dev`，访问 `http://localhost:5173`。检查运行详情、引用跳转、章节路径、失败提示和会话历史。新接口已有可选的 `applicability` 和 `execution_error`，旧 UI 可能未单独展示，核对接口 JSON 后再记录差异。

## 4. 少量真实模型联调

仅在服务、数据隔离与计费配置已确认后执行。按顺序一次运行一条。第一轮推荐 C01、C02，成功后再验证 C03、C05。遇到失败先留证排查，避免循环付费。不要自动跑满 12 条。

```powershell
python -m scripts.handoff --case C01 --live
python -m scripts.handoff --case C02 --live
```

脚本只连本机 `127.0.0.1:8000`，请求 `full`、`claim_verify`、单模型 `qwen-flash`、开启缓存。每条新建一次核查任务，一个任务可能有多次付费调用，包括分解、裁决、生成、复核、改写或修复。和只调用两次核查器的 `smoke_verifier` 不同。脚本不自动重试任务，客户端断开后后台仍可能执行，请先按已打印的 run_id 查详情再决定。

| 顺序 | 案例和材料 | 观察重点 |
|---|---|---|
| 1 | C01 用 A、B。C02 用 B、C | 同一句先支持后冲突。C02 必须同时引用双方，核对原文与数值 |
| 2 | C03 用 A、B。C05 只给 B | 翻倍声明在证据完整时受支持，缺一侧时应拒绝定论。证据已全时不要求触发补检 |
| 3 | C06、C07、C09 | 未限定版本、团队版与个人版、不同读者群。检查是否把差异误判成冲突 |
| 4 | C08、C11 | 等价证据组以及无关属性差异。不要要求包含所有可替代材料 |
| 5 | C04、C10、C12 | 明确反例、另一场景真冲突、完全未说明的金额 |

脚本逐条校验 `sources/` 原文与服务器切块，再把标注中的 A 至 H 映射为真实文档 ID 和证据 ID。只向核查服务交付本条声明、选定文档范围和调用参数。**不要上传 cases.json、交接说明或预期标签作为证据。** 当前材料刻意做短，每份应只有一个证据片段。C06 的 A、B 用于解释条件差异，C05 与 C12 没有完整证据组，不计入完整组命中率。样例数量少，无法估计总体效果，也不保证真实排序一定触发补检。

## 5. 记录与反馈

结果保存在本地忽略目录 `data/eval_outputs/handoff/<case>-<run_id>.json`。先保留原结果，再填[报告模板](05-test-report-template.md)。若任务失败或拆解为多个单元，单独报告，不要强行将首个子项代表整题。每条记录核对以下信息。

- 实际文档范围、拆解后的比较标签、首轮入选 ID、是否缺项、补检原因、合并入选 ID 和证据回链。
- 核查器的原判和最终裁决、适用性、冲突双方、引用正文、`execution_error` 与 `audit_passed`。运行状态为 COMPLETED 也可能存在未完成子项。
- 模型、缓存、修复、请求次数估算、总 token、耗时与估算费用。若日志包含密钥、连接串、私有文本或个人目录，先脱敏。
- 记录可复现步骤、预期与实测、异常所在阶段及最小修复建议。先记录原始失败，再另开修复提交。不要为通过样例修改预期标签、清空数据、批量换模型或直接合并 main。

本阶段结束后再讨论独立评测集。三个检索策略 `original / reselect / targeted` 只在 Python 请求对象上可切换。HTTP 联调验证默认策略，不能据此声称已完成消融实验。
