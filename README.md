# 多文档证据核查智能体（后端）

基于检索增强生成（RAG）、三级句边界溯源与 LangGraph 六环节状态机的多文档证据核查系统后端。

## 目录结构
- `configs/models.yaml` — 声明式多模型目录与角色预设（DashScope 千问兼容 + DeepSeek 官方）
- `prompts/*.yaml` — 6 个核心节点 + 1 个消融基线 YAML/Jinja2 模板
- `src/config.py` — 环境变量配置（所有缓存与运行时目录均位于项目目录，不占 C 盘）
- `src/storage/` — SQLAlchemy 2.0 + `psycopg 3` 同步连接池与 7 张核心表
- `src/core/retrieval/` — 解析/归一化、三级切分、`TriStore`（PG+Chroma+`bm25s`/`jieba`）、混合检索精排
- `src/core/prompts/` — YAML + Jinja2 严格渲染器
- `src/core/gateway/` — `ModelGateway`（`<think>` 剥离、JSON 修复重试、缓存、退避限流）
- `src/core/orchestrator/` — LangGraph 六环节状态机与五档消融开关
- `src/api/` — FastAPI REST 接口、解耦 POST SSE 与静态资源 SPA 回退
- `scripts/init_local_pg.ps1` — 便携版 PostgreSQL 17（位于 `runtime/pgsql/`）启停脚本
- `scripts/export_openapi.py` — 离线导出 `docs/openapi.json`
- `tests/` — Tasks 1–6 单元与接口契约测试

## 快速启动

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

> 本地模型缓存说明：`BAAI/bge-base-zh-v1.5` 已从参考资料**复制**到 `data/models_cache/`（未直接引用参考目录）。`runtime/`、`data/models_cache/` 与 `.env` 均已加入 `.gitignore`。
