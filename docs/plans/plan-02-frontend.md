# 02 — React 19 前端审阅工作台实施计划（Tasks 8–12）

> 所属总计划：[plan-index.md](file:///f:/毕设/evidence_verification_agent/docs/plans/plan-index.md)

## 文件映射（Frontend File Map）

- 工程配置：`frontend/package.json`、`frontend/vite.config.ts`、`frontend/src/styles/tokens.css`
- API 与状态：`frontend/src/api/schema.d.ts`（自动生成）、`frontend/src/api/client.ts`、`frontend/src/stores/verifyStore.ts`
- 页面：`frontend/src/pages/VerifyPage.tsx`（`/verify`）、`frontend/src/pages/RunPage.tsx`（`/runs/:id`）、`frontend/src/pages/LibraryPage.tsx`（`/library` & `/library/:docId`）
- 组件：`AppShell.tsx`、`HistorySidebar.tsx`、`InputComposer.tsx`、`StageProgress.tsx`、`UnitList.tsx`、`ConflictCard.tsx`、`CiteBadge.tsx`、`InspectorPanel.tsx`、`TraceWaterfall.tsx`、`ChunkDrawer.tsx`、`ModelModal.tsx`
- 测试：`frontend/src/__tests__/verifyStore.test.ts`、`frontend/src/__tests__/report.test.tsx`

### Task 8: 工程脚手架、OpenAPI 客户端与四区 AppShell

**Files:** Create `frontend/*`, `frontend/src/styles/tokens.css`, `frontend/src/api/client.ts`, `frontend/src/components/AppShell.tsx`
**Interfaces:**
- Consumes: `docs/openapi.json`（由 Task 6 `scripts/export_openapi.py` 导出）
- Produces: `apiClient`（`openapi-fetch` 实例）、CSS 令牌、四区骨架与 3 档视口断点

- [ ] **Step 1: 初始化 Vite React TS 工程并安装依赖** — 安装 Tailwind v4、shadcn/ui（Radix）、`react-router-dom`、`@tanstack/react-query`、`zustand`、`eventsource-parser`、`openapi-typescript`、`openapi-fetch`、`motion`、`@tanstack/react-virtual`、`react-markdown`、`remark-gfm`、`lucide-react`、`sonner`、`vitest`、`@testing-library/react`。
- [ ] **Step 2: 配置 Vite 代理与类型生成脚本** — `vite.config.ts` 将 `/api` 代理至 `http://127.0.0.1:8000`；`package.json` 增加 `"gen:api": "openapi-typescript ../docs/openapi.json -o src/api/schema.d.ts"`。
- [ ] **Step 3: 写入 `tokens.css` 与 `AppShell.tsx`** — 严格抄录 `design-03` §二全部色板/字阶/`tabular-nums`/阴影/层级与 5 条缓动令牌（本地打包 Inter）；四区结构为 56px 图标栏（核查/文档库 + 健康圆点）+ 264px 历史侧栏（`Ctrl+B`）+ 最大 720px 阅读区 + 默认收起 420px 固定宽审阅面板（`≥1536` / `1280–1535` / `<1280` 三档规则）。
- [ ] **Step 4: 验证构建与类型** — Run: `cd frontend && npm run gen:api && npx tsc --noEmit`（Expected: 0 error）。
- [ ] **Step 5: 提交** — `git add frontend/ && git commit -m "feat: scaffold React app shell and OpenAPI client"`.


### Task 9: `/verify` 输入区、POST SSE 状态仓库与 `/runs/:id` 运行中视图

**Files:** Create `frontend/src/stores/verifyStore.ts`, `frontend/src/components/InputComposer.tsx`, `frontend/src/components/StageProgress.tsx`, `frontend/src/components/UnitList.tsx`, `frontend/src/pages/VerifyPage.tsx`, `frontend/src/pages/RunPage.tsx`, `frontend/src/__tests__/verifyStore.test.ts`
**Interfaces:**
- Consumes: `apiClient`, SSE events from `design-02` §四
- Produces: `useVerifyStore` (`startRun`, `cancelRun`, `resumePolling`, `reset`)

- [ ] **Step 1: 写 store 失败测试** — `verifyStore.test.ts`：模拟 `run_created → intent_routed → decomposed → unit_status → unit_verified → audit_status → completed` 事件序列，断言按帧合并更新、草稿不流式暴露、`CHITCHAT` 跳过核查单元、刷新时 `RUNNING` 自动切换 1.5s 轮询。
- [ ] **Step 2: 验证失败** — Run: `cd frontend && npx vitest run`（Expected: FAIL）。
- [ ] **Step 3: 实现 `verifyStore` 与页面** — `fetch` POST `/api/verify/stream` + `eventsource-parser`；首帧 `run_created` 立即跳转 `/runs/:id`；`InputComposer` 支持 3–14 行自适应、4000 字限长、`Ctrl+Enter`、范围勾选（1 份提示冲突受限）、模型预设（`balanced`/`single`）、高级弹出（`B0`–`Full`/`use_cache`/`force_mode`，非 `Full` 顶部显示琥珀色实验横幅）、3 张示例卡；`RunPage` 含 `CHITCHAT` 200ms 收起阶段条、补检悬停改写词、跳过句折叠、结论骨架占位与取消按钮。
- [ ] **Step 4: 验证通过** — Run: `cd frontend && npx vitest run && npx tsc --noEmit`（Expected: PASS）。
- [ ] **Step 5: 提交** — `git add frontend/src/ && git commit -m "feat: add verify composer, POST SSE store, and running view"`.


### Task 10: 已确认报告、内嵌冲突卡、`[[cite:n]]` 原文高亮与历史侧栏

**Files:** Create `frontend/src/components/ReportView.tsx`, `frontend/src/components/ConflictCard.tsx`, `frontend/src/components/CiteBadge.tsx`, `frontend/src/components/InspectorPanel.tsx`, `frontend/src/components/HistorySidebar.tsx`, `frontend/src/__tests__/report.test.tsx`
**Interfaces:**
- Consumes: `useVerifyStore`, `apiClient`（`/api/runs`, `/api/documents/{id}/context`）
- Produces: 报告正文渲染、悬停卡、审阅面板（原文/轨迹双 Tab）、历史侧栏

- [ ] **Step 1: 写组件失败测试** — `report.test.tsx`：断言① 仅 `citations[]` 白名单内 `[[cite:n]]` 渲染为可点击胶囊；② 审阅面板用纯 React 3 段切片渲染高亮且无 `dangerouslySetInnerHTML`；③ `doc_deleted=true` 时降级展示快照 `excerpt`；④ ≥3 份文档冲突卡渲染 A/B 下拉且缺 `effective_date` 隐藏迷你时间轴。
- [ ] **Step 2: 验证失败** — Run: `cd frontend && npx vitest run`（Expected: FAIL）。
- [ ] **Step 3: 实现报告与侧栏组件** — 摘要条（含 `PARTIALLY_SUPPORTED` 徽章）+ 比例条；Memo 缓存 Markdown；悬停 150ms/120ms 弹出卡；点击打开固定 420px 审阅面板并原生 `scrollIntoView({behavior:"smooth", block:"center"})` + `prev/next` 引用导航 + 键盘 `Tab/Enter/Esc`；立场摘录按 `(doc_id, ev_id)` 跳转；历史侧栏分组吸顶 + 150ms 防抖搜索 + 轻量确认即时 `DELETE`。
- [ ] **Step 4: 验证通过** — Run: `cd frontend && npx vitest run && npx tsc --noEmit`（Expected: PASS）。
- [ ] **Step 5: 提交** — `git add frontend/src/ && git commit -m "feat: add confirmed report, conflict card, citation inspector, and history"`.


### Task 11: `/library` 文档管理、切分预览抽屉与 P1 轨迹瀑布图

**Files:** Create `frontend/src/pages/LibraryPage.tsx`, `frontend/src/components/ChunkDrawer.tsx`, `frontend/src/components/TraceWaterfall.tsx`, `frontend/src/components/ModelModal.tsx`
**Interfaces:**
- Consumes: `/api/documents*`, `/api/models`, `/api/runs/{id}` `traces[]`
- Produces: 文档管理全流程、640px 虚拟滚动切分抽屉、轨迹瀑布图与模型只读弹窗

- [ ] **Step 1: 实现 `LibraryPage.tsx`** — 全页拖拽上传 → 确认弹窗可选填版本号/生效日期（留空+示例 placeholder）→ 列表（可排序筛选）→ `INDEXING` 1s 轮询进度条 → `409` 提示附查看 → `FAILED` 悬停原因+删除 → 确认删除框说明影响范围与历史快照保留。
- [ ] **Step 2: 实现 P1 `ChunkDrawer.tsx` 与 `TraceWaterfall.tsx` 及 `ModelModal.tsx`** — 640px 抽屉调用 `GET /chunks` 分页 + `@tanstack/react-virtual` 虚拟滚动、双边界开关、文内搜索；轨迹 Tab 含耗时时间轴、Top-5 截断原因表、纯 `div` 并发瀑布图；顶栏只读 `ModelModal` 展示 `models.yaml` 清单/单价/路由。
- [ ] **Step 3: 验证类型与构建** — Run: `cd frontend && npx tsc --noEmit && npm run build`（Expected: PASS）。
- [ ] **Step 4: 提交** — `git add frontend/src/ && git commit -m "feat: add document library, chunk drawer, trace waterfall, and model modal"`.

### Task 12: 12 项核心动效、无障碍、包体积预算与单端口联调门禁

**Files:** Modify `frontend/src/main.tsx`, `frontend/src/styles/tokens.css`, `frontend/src/components/*`
- [ ] **Step 1: 接入 12 项动效与减弱动效降级** — 按 `design-03` §八严格配置 `--ease-out-strong` 等 5 条曲线与 12 项动画（仅 `transform`/`opacity`，高亮背景除外）；根部包裹 `MotionConfig reducedMotion="user"`；核查 `aria-live` 进度播报与 `focus-visible`。
- [ ] **Step 2: 校验包体积预算** — Run: `cd frontend && npm run build` 并检查 `dist/assets/*.js` gzip 总量 ≤ **250 KB**。
- [ ] **Step 3: 联调单端口 SPA 托管** — 启动 FastAPI 打开 `http://localhost:8000/runs/test-id` 刷新确认不 404，`/api/health` 返回正常 JSON。
- [ ] **Step 4: 提交** — `git add frontend/ && git commit -m "feat: polish 12 core motions, a11y, and single-port bundle"`.
