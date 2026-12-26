# 多文档证据核查智能体 — 设计文档索引

- **课题名称**：基于检索增强生成的多文档证据核查智能体设计与实现
- **课题定位**：本科毕业设计（单人独立完成，预算与工期受控）
- **文档状态**：正式设计稿（已完成冗余精简与跨文档一致性核验，待最终批准）
- **日期**：2026-12-24
- **历史草案**：[2026-12-23-discussion-baseline.md](file:///f:/毕设/evidence_verification_agent/docs/2026-12-23-discussion-baseline.md)（仅作讨论溯源归档，实现以本套 4 份文档为准）

## 文档导航

1. [design-01-architecture-and-backend.md](file:///f:/毕设/evidence_verification_agent/docs/design-01-architecture-and-backend.md) — 范围、选型对比、PG-1 存储与 9 张表（V2）、六环节状态机、多轮指代消解与追问建议、提示词与多模型网关、评测方案
2. [design-02-api-and-sse-contract.md](file:///f:/毕设/evidence_verification_agent/docs/design-02-api-and-sse-contract.md) — 项目/文档/会话/核查 REST 接口、POST SSE 实时事件流、错误码与 OpenAPI 类型生成契约
3. [design-03-frontend-spec.md](file:///f:/毕设/evidence_verification_agent/docs/design-03-frontend-spec.md) — F1 技术栈、设计令牌、单一响应式侧栏、Antigravity 多轮对话工作台、项目化文档库、动效与无障碍
4. [milestones/00-v2-milestone-index.md](file:///f:/毕设/evidence_verification_agent/docs/milestones/00-v2-milestone-index.md) — V2 阶段性总结（含功能与热修台账、网关/超时改动明细、实测校准表及已核验论文出处）

## 论文章节与模块映射

| 论文章节 | 核心内容 | 对应文档 |
| :--- | :--- | :--- |
| 第 3 章 总体设计 | 需求、五层解耦架构、PG 9 张表（8 业务实体 E-R + 1 缓存表）、项目/会话 API 与 SSE 契约 | `design-01` / `design-02` |
| 第 4 章 核心实现 | 三级溯源混合检索、六环节状态机、多轮指代消解、提示词工程 v2.0、多模型网关、Antigravity 前端工作台 | `design-01` / `design-03` |
| 第 5 章 测试与实验 | 双轨 80 条基准、4 组定量实验（门控/消融/多模型/并发与失败归因） | `design-01` 第八节 |

## 明确留给实现者决定的事项（What's Left to the Builder）

以下细节不改变外部行为或论文结论，由实现阶段自行敲定：
- 各目录内辅助模块/函数拆分方式与文件命名；
- SQLAlchemy 2.0 ORM 非主键辅助索引、非核心审计字段类型微调；
- 建表方式选择（Alembic 迁移或启动期幂等 `create_all` 脚本）；
- Tailwind CSS 类名组织、内部 React 组件拆分与单元测试 fixture 结构；
- 后端结构化日志格式与本地调试脚本细节。
