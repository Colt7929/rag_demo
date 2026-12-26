# 多文档证据核查智能体（后端）

基于检索增强生成（RAG）、三级句边界溯源与 LangGraph 六环节状态机的多文档证据核查系统后端。

## 本科毕设与离线验证

**另一台电脑接手**　[给 Gemini 的启动指令](docs/thesis/GEMINI-START.md) · [真实环境联调步骤](docs/thesis/04-gemini-handoff.md) · [12 条开发样例](docs/thesis/dev-set/cases.json) · [测试报告模板](docs/thesis/05-test-report-template.md)

本轮以声明核查为主，问答为辅。先阅读[实施计划](docs/thesis/01-implementation-plan.md)、[证据选择与裁决设计](docs/thesis/02-evidence-design.md)和[验证记录与实验方案](docs/thesis/03-validation-and-experiments.md)。旧版设计与里程碑保留作演进记录。

使用独立 Python 3.12 环境即可运行以下命令。默认测试使用模拟数据和临时库，不需要 PostgreSQL、模型权重或密钥。

```powershell
python -m pip install -r requirements-mock.txt
$env:REQUIRE_PG = '0'
$env:ANONYMIZED_TELEMETRY = 'False'
$env:HF_HUB_OFFLINE = '1'
$env:LANGSMITH_TRACING = 'false'
python -m pytest tests -q -o addopts= -rs
python -m scripts.handoff
python -m scripts.score_evidence docs/thesis/mock-run.json --group old new --group direct
```

## 目录结构
- `configs/models.yaml` — 声明式多模型目录与角色预设（DashScope 千问兼容 + DeepSeek 官方）
- `prompts/*.yaml` — 6 个核心节点 + 1 个消融基线 YAML/Jinja2 模板
- `src/config.py` — 环境变量配置（所有缓存与运行时目录均位于项目目录，不占 C 盘）
- `src/storage/` — SQLAlchemy 2.0 + `psycopg 3` 同步连接池与 9 张核心表
- `src/core/retrieval/` — 解析/归一化、三级切分、`TriStore`（PG+Chroma+`bm25s`/`jieba`）、混合检索精排
- `src/core/prompts/` — YAML + Jinja2 严格渲染器
- `src/core/gateway/` — `ModelGateway`（`<think>` 剥离、JSON 修复重试、缓存、退避限流）
- `src/core/orchestrator/` — LangGraph 六环节状态机与五档消融开关
- `src/api/` — FastAPI REST 接口、解耦 POST SSE 与静态资源 SPA 回退
- `scripts/init_local_pg.ps1` — 便携版 PostgreSQL 17（位于 `runtime/pgsql/`）启停脚本
- `scripts/export_openapi.py` — 离线导出 `docs/openapi.json`
- `tests/` — Tasks 1–6 单元与接口契约测试

## 完整系统启动（需要 PostgreSQL 与模型）

1. 复制 `.env.example` 为 `.env`，填入 `DASHSCOPE_API_KEY` 与 `DEEPSEEK_API_KEY`。
2. 初始化并启动便携版 PostgreSQL 17（UTF-8，`127.0.0.1:5432/evidence_verify`）：
   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts/init_local_pg.ps1 -Action init
   ```
3. 运行测试与导出 OpenAPI：
   ```powershell
   E:\Anaconda\envs\langchain1.2\python.exe -m pytest tests/ -v
   E:\Anaconda\envs\langchain1.2\python.exe scripts/export_openapi.py
   ```
4. 启动服务：
   ```powershell
   E:\Anaconda\envs\langchain1.2\python.exe -m uvicorn src.api.app:app --host 127.0.0.1 --port 8000
   ```

> 原运行机使用本地模型缓存。缓存目录 `data/models_cache/`、`runtime/` 和 `.env` 已加入 `.gitignore`，克隆仓库不会同步这些内容。
