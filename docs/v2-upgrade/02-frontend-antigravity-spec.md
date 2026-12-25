# 02 — 前端 Antigravity 对话范式与组件设计规格

> 返回索引：[00-index-and-audit.md](file:///f:/毕设/evidence_verification_agent/docs/v2-upgrade/00-index-and-audit.md)

## 1. 路由表与向下兼容

| 路由 | 页面组件 | 职责 |
| :--- | :--- | :--- |
| `/` | 重定向 | 跳转至 `/verify` |
| `/verify` | `VerifyPage` | 新建会话首屏，居中输入框与项目/文档范围选择 |
| `/sessions/:sessionId` | `SessionPage` | 多轮对话工作台（历史轮次流 + 底部常驻追问栏 + 右侧按需审阅面板） |
| `/runs/:id` | 兼容解析页 | 查询 `GET /api/runs/{id}`：含 `session_id` 则跳 `/sessions/{session_id}#turn-{run_id}`，为 `null` 则直接以单轮视图渲染 |
| `/library` / `/library/:docId` | `LibraryPage` | 项目化文档库与带遮罩分块预览抽屉 |

## 2. 单一左侧栏与响应式规则

取消原 `56px` 独立左轨与 `264px` 历史栏并排结构，合并为单一 `260px` `WorkspaceSidebar`（`AppShell.tsx` 统一挂载）：

- **顶部**：品牌标识 + 收起按钮（`Ctrl+B`）、`+ 新对话` 按钮。
- **导航与筛选**：`文档库管理` 入口（带文档数徽章）、项目下拉筛选（全部 / 未分类 / 自定义项目）。
- **中部**：会话历史列表（按今天/昨天/更早分组，展示标题、轮次徽标、最新裁决四点图与相对时间；支持搜索与二次确认删除，删除图标必带 `aria-label`）。
- **底部**：后端健康圆点与「模型与路由」入口（移除主画布右上角重复按钮）。

### 2.1 三档视口互斥规则

| 视口宽度 | 左侧栏（`260px`） | 右侧审阅面板（`400px`） | 主画布左上角操作 |
| :--- | :--- | :--- | :--- |
| `>= 1440px` | 默认展开（文档流） | 打开时并排显示（文档流） | 仅在左栏收起时显示 `[展开侧栏]` + `[+ 新对话]` |
| `1280px ~ 1439px` | 默认展开；打开审阅面板时**自动收起** | 打开时占文档流右侧 | 同上，关闭审阅面板后恢复原状态 |
| `< 1280px` | 默认收起；展开为**带遮罩抽屉** | 打开为**带遮罩抽屉**（`z-30`） | 固定显示 `[展开侧栏]` + `[+ 新对话]` |

注：遮罩层统一使用 `bg-black/20`，点击遮罩、`Esc` 或选中历史会话自动收起；确保任何视口下 `审阅面板` 不覆盖正文或操作按钮。

## 3. 焦点边框修复与双形态 `InputComposer`

- **焦点样式（`tokens.css`）**：将全局 `:focus-visible` 描边收窄至交互按钮类元素，显式禁止浏览器在 `<input>` / `<textarea>` 内绘制直角蓝框：
  ```css
  input, textarea { outline: none; }
  button:focus-visible, a:focus-visible, [role="button"]:focus-visible,
  [role="tab"]:focus-visible, select:focus-visible {
    outline: 2px solid var(--color-accent);
    outline-offset: 2px;
  }
  ```
- **外层圆角容器高亮**：输入卡片与搜索框统一使用 `focus-within:border-[var(--color-border-strong)] focus-within:shadow-[var(--shadow-e2)]` 实现单层柔和聚焦。
- **双形态支持**：`InputComposer` 新增 `variant: "hero" | "docked"`：
  - `hero`（`/verify`）：居中大输入框 + 示例卡片（示例文案改为通用或匹配当前项目文档）。
  - `docked`（`/sessions/:sessionId`）：固定底部紧凑追问栏（继承会话 `project_id` / `selected_doc_ids` / 模型预设）；流式执行中发送按钮切换为红色「停止」按钮（调用 `POST /api/runs/{run_id}/cancel`）。
- **范围弹窗加宽至 `360px`**：顶部支持「按项目一键切换范围」，下方展示项目内已就绪文档列表（两行显示或截断前保留年份/版本号，移除裸露英文 `READY`）。

## 4. Antigravity 对话轮次组件体系（`SessionPage.tsx`）

每轮对话采用 **“用户气泡 → 折叠思考芯片 → 结构化 Markdown 回答 → 3 个追问建议气泡”** 结构，摒弃三层边框盒子堆叠。

### 4.1 `ThinkingAccordion.tsx`（替代 `StageProgress`）
- **运行中（默认展开，可随时收起）**：顶部单行微光脉冲状态字（如 `正在跨 2 份文档检索与交叉核对 (2/3)… 6.4s`）+ 左侧细竖线时间轴流式追加简洁中文步骤（门控 → 拆解 → 检索/改写 → 核查 → 引用校验）。
- **完成后（平滑自动折叠）**：收拢为单行极简摘要芯片：
  `✦ 已思考并核查 2 份文档（12.7s · 3 项核查 · 引用校验通过） ▸`
- **展开详情区**：按需呈现耗时/Token/估算费用、跳过句说明、各原子核查裁决、`ConflictCard` 与「在右侧查看轨迹瀑布图 →」按钮。

### 4.2 `ReportView.tsx` 与 `AnswerMarkdown` 排版升级
- 新增 `.ev-markdown` 排版规则：段间距 `0.85rem`、行高 `1.75`、标题清晰层级、圆角边框 GFM 对比表格（横向滚动防窄屏溢出）、柔和 `blockquote` 提示条。
- **引用角标 `CiteBadge` 修复**：悬停 150ms 显示轻量预览卡；点击打开右侧审阅面板时**立即关闭悬浮卡**并清空定时器，防止双弹窗残留遮挡。
- **跨轮次隔离**：`InspectorTarget` 增加 `runId` 字段；只有所属轮次内对应 `cite_index` 高亮为激活态，「上一处/下一处」仅在本轮引用列表中跳转。
- **`ConflictCard` 下拉优化**：选项文本包含 `doc_name · 版本 · 第X页 · [引用号]`（无页码时附 `ev_id` 末尾），彻底消除同名 PDF 不可区分问题。

### 4.3 `FollowUpChips.tsx`
- 仅在最新一轮已完成回答下方展示 3 个可点击追问建议气泡（闲聊轮次展示贴合当前文档库的引导问题）。
- 点击后直接复用当前会话的 `project_id` / `selected_doc_ids` / 模型预设发起下一轮流式核查（运行中禁用）。

## 5. 项目化文档库与细节修复（`LibraryPage.tsx`）

- **项目分类栏**：文档库顶部/左侧提供「全部 / 未分类 / 自定义项目」切换标签（含文档数统计）及「+ 新建项目」「重命名」「删除项目」操作；删除确认弹窗明确提示 **“删除项目不会删除已上传的文档与向量索引，文档将自动归回未分类”**。
- **常驻紧凑上传区**：即使已有文档，页头下方仍保留可折叠/紧凑拖拽上传条，明确标注 `.pdf / .md / .txt`（≤ 20 MB），支持在上传前预选目标项目、版本号与生效日期。
- **行内元数据编辑**：支持对已就绪文档（如现有 2023/2025 级培养方案）直接编辑所属项目、`doc_version`、`effective_date`，调用 `PATCH /api/documents/{doc_id}` 即时保存并刷新列表，无需重新上传。
- **表格响应式与空态修复**：
  - 状态徽章、`类型`、`版本`、`生效日期` 统一 `whitespace-nowrap`，窄屏容器 `overflow-x-auto`；修复 `操作` 表头偏移。
  - 区分 **“文档库为空”**（引导上传）与 **“搜索/筛选无匹配”**（显示「未找到匹配文档」+「清空筛选」按钮）。
- **`ChunkDrawer` 遮罩**：右侧抽屉补齐半透明遮罩层（`bg-black/20`），支持点击遮罩或 `Esc` 关闭。

## 6. 术语中文化与无障碍清单

- 顶栏与标签页全面映射中文：`QUESTION_VERIFY` → `提问核查`，`CLAIM_VERIFY` → `声明核查`，`CHITCHAT` → `日常对话`（不再裸露英文枚举）。
- `ModelModal`：仅保留左下角单一触发入口；表格列头加 `whitespace-nowrap`，避免 `输入单/价` 竖向折行；模型描述去除内部实验表备注。
- 所有仅图标操作按钮（删除文档、删除会话、收起/展开侧栏、关闭抽屉）必须具备明确 `aria-label`。
- `verifyStore.ts`：状态重构为 `{ sessionId, title, projectId, turns[], activeRunId }`（无会话重命名状态，项目模型无 `color`），新增轮次采用追加式更新，保留 `loadRun(runId)` 单轮兼容。
