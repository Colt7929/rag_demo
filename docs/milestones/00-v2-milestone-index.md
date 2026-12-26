# V2 阶段性总结索引

- **课题名称**：基于检索增强生成的多文档证据核查智能体设计与实现
- **覆盖分支**：`feat/v2-conversational-workbench`（基于 `main@d0e0e04` 之上的 8 个提交：`8d31d4a..5c90f09`）
- **更新日期**：2026-12-26
- **状态**：所有 V2 功能、网关与超时改造、本地 Chroma 修复均已通过验证，待确认后合并至 `main`

## 文档导航

1. [01-v2-workbench-and-fixes.md](./01-v2-workbench-and-fixes.md) — V2 多轮工作台（Phase A–D）及 PDF NUL 字节 / Chroma Windows 路径热修说明
2. [02-gateway-timeout-changes.md](./02-gateway-timeout-changes.md) — 类 `pi` 四层多模型网关、实网探针校准、四维活性超时、`RunBudget` 与前端断流恢复改动清单
3. [03-literature-and-framework-references.md](./03-literature-and-framework-references.md) — 已核验学术论文出处、主流智能体框架机制依据与论文章节映射

## 提交记录总览（`main..HEAD`）

| 提交 | 阶段 | 核心变更 |
| :--- | :--- | :--- |
| `8d31d4a` | V2 文档 | 代码库漏洞审计、Antigravity 交互规范与分阶段验证计划 |
| `7bf3d41` | V2 文档 | 对齐成熟 Agentic RAG 模式，精简表结构/API 冗余与文本清洗口径 |
| `109dd20` | Phase A | 9 表 PG 结构、原子存储重置脚本、项目/会话 REST API 与 `409 SESSION_BUSY` |
| `fd84c61` | Phase B | 多轮指代消解、CoVe 零历史隔离、Markdown 简洁整合、追问建议与启动恢复 |
| `3f6da81` | Phase C | 单一响应式侧栏、移除默认蓝色焦点框、项目化文档库与行内编辑 |
| `ec2266e` | Phase D | Antigravity 多轮对话画布、`ThinkingAccordion`、追问卡片、`faithfulness_auditor` 元信息修复 |
| `bb0b15c` | 热修 | PDF 解析剥离 NUL/控制字符/孤立代理，修复上传 500 |
| `5c90f09` | 网关/超时 | 类 `pi` 四层网关、四维流式超时、`RunBudget`、三态分离与 Chroma Windows 路径修复 |

## 阶段验证基线（2026-12-26 实测）

| 验证维度 | 命令 / 场景 | 实测结果 |
| :--- | :--- | :--- |
| 后端全量测试（含 PG 17） | `REQUIRE_PG=1 pytest tests/ -v` | **49 passed, 1 warning in 16.45s** |
| 前端类型检查 | `npx tsc --noEmit` | **0 errors** |
| 前端单元测试 | `npm run test -- --run` | **6 files / 37 passed** |
| 前端生产构建 | `npm run build` | 首屏 JS `193.89 kB` gzip（≤ `250 kB` 目标） |
| Chroma 索引重建与跨进程重载 | `scripts/rebuild_chroma.py` | `1,334` 分块，4 个 `.bin` 文件齐全，`FRESH_PROC_OK 1334` |
| 服务健康与模型预热 | `GET /api/health` | `pg/chroma/bm25/gpu/embed_model/reranker_model` 全部 `"ok"` |
| 真实多文档核查端到端 | `POST /api/verify/stream`（`balanced`） | **`completed`，`12.5s`**（原 `glm-5.2` 单跑 `89.975s` 超时中止），`audit_passed=True, revision_count=0` |

## 遗留待办

- 确认前端日常体验稳定后，将 `feat/v2-conversational-workbench` 合并至 `main`（保留 `data/` 不入库）。
- 第 5 章正式评测时，使用 `fast` / `balanced` / `reasoning_balanced` 三组预设补充“模型 × 思考预算”帕累托实验数据。
