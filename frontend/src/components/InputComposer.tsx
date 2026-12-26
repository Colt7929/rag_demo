import * as React from "react";
import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, ArrowUp, ChevronDown, FileText, Settings2, Sparkles, Square } from "lucide-react";
import { Link } from "react-router-dom";
import { apiClient } from "@/api/client";
import type { VerifyStreamRequest } from "@/api/types";
import { cn } from "@/lib/utils";
import { PIPELINE_MODE_LABEL } from "@/lib/verdict";
import { Button } from "./ui/button";
import { Checkbox } from "./ui/checkbox";
import { Popover, PopoverContent, PopoverTrigger } from "./ui/popover";

const MAX_LEN = 4000;
const EXAMPLES = [
  {
    title: "跨文档条款对比",
    text: "对比当前选中文档中关于同一主题的核心要求或数值标准，列出相同点与差异。",
  },
  {
    title: "陈述一致性核查",
    text: "请核查：各项核心指标、适用范围与执行期限在多个版本文件中是否完全一致？",
  },
  {
    title: "日常对话门控",
    text: "你好，请简单介绍一下你的主要核查流程与适用场景。",
  },
];

interface InputComposerProps {
  variant?: "hero" | "docked";
  disabled?: boolean;
  submitting?: boolean;
  isRunning?: boolean;
  defaultProjectId?: string | null;
  defaultDocIds?: string[] | null;
  defaultModelPreset?: string;
  defaultSingleModelId?: string | null;
  defaultPipelineMode?: VerifyStreamRequest["pipeline_mode"];
  onSubmit: (req: VerifyStreamRequest) => void;
  onCancel?: () => void;
}

export function InputComposer({
  variant = "hero",
  disabled = false,
  submitting = false,
  isRunning = false,
  defaultProjectId = null,
  defaultDocIds = null,
  defaultModelPreset = "balanced",
  defaultSingleModelId = null,
  defaultPipelineMode = "full",
  onSubmit,
  onCancel,
}: InputComposerProps) {
  const isDocked = variant === "docked";
  const [text, setText] = React.useState("");
  const [docSearch, setDocSearch] = React.useState("");
  const [activeProject, setActiveProject] = React.useState<string>(defaultProjectId ?? "");
  const [selectedIds, setSelectedIds] = React.useState<string[] | null>(defaultDocIds ?? null);
  const [modelPreset, setModelPreset] = React.useState<string>(defaultModelPreset);
  const [singleModelId, setSingleModelId] = React.useState(defaultSingleModelId ?? "");
  const [pipelineMode, setPipelineMode] =
    React.useState<VerifyStreamRequest["pipeline_mode"]>(defaultPipelineMode);
  const [useCache, setUseCache] = React.useState(true);
  const [forceMode, setForceMode] =
    React.useState<NonNullable<VerifyStreamRequest["force_mode"]> | "">("");
  const taRef = React.useRef<HTMLTextAreaElement | null>(null);

  const defaultDocIdsKey = React.useMemo(
    () => (defaultDocIds === null ? "__ALL__" : [...defaultDocIds].sort().join("\0")),
    [defaultDocIds],
  );

  React.useEffect(() => {
    setActiveProject(defaultProjectId ?? "");
  }, [defaultProjectId]);

  React.useEffect(() => {
    setSelectedIds(defaultDocIds === null ? null : [...defaultDocIds]);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [defaultDocIdsKey]);

  React.useEffect(() => {
    setModelPreset(defaultModelPreset);
    if (defaultSingleModelId) setSingleModelId(defaultSingleModelId);
    setPipelineMode(defaultPipelineMode);
  }, [defaultModelPreset, defaultSingleModelId, defaultPipelineMode]);

  const { data: docs = [] } = useQuery({
    queryKey: ["documents", "READY"],
    queryFn: async () => {
      const { data } = await apiClient.GET("/api/documents", {
        params: { query: { status: "READY" } },
      });
      return data ?? [];
    },
  });

  const { data: projects = [] } = useQuery({
    queryKey: ["projects"],
    queryFn: async () => {
      const { data } = await apiClient.GET("/api/projects");
      return data ?? [];
    },
  });

  const { data: modelsResp } = useQuery({
    queryKey: ["models"],
    queryFn: async () => {
      const { data } = await apiClient.GET("/api/models");
      return data ?? null;
    },
  });

  React.useEffect(() => {
    if (!singleModelId && modelsResp?.models?.length) {
      setSingleModelId(modelsResp.models[0].id);
    }
  }, [modelsResp, singleModelId]);

  React.useEffect(() => {
    const el = taRef.current;
    if (!el) return;
    el.style.height = "auto";
    const lineH = 22;
    const minH = isDocked ? lineH + 18 : 24 * 3 + 20;
    const maxH = isDocked ? lineH * 6 + 18 : 24 * 14 + 20;
    el.style.height = `${Math.max(minH, Math.min(maxH, el.scrollHeight))}px`;
  }, [text, isDocked]);

  const effectiveCount = selectedIds === null ? docs.length : selectedIds.length;
  const projectDocs = React.useMemo(() => {
    if (!activeProject) return docs;
    if (activeProject === "unassigned") return docs.filter((d) => !d.project_id);
    return docs.filter((d) => d.project_id === activeProject);
  }, [docs, activeProject]);
  const filteredDocs = projectDocs.filter((d) =>
    `${d.filename} ${d.doc_version ?? ""}`.toLowerCase().includes(docSearch.trim().toLowerCase()),
  );

  const selectProjectScope = (pid: string) => {
    setActiveProject(pid);
    if (!pid) {
      setSelectedIds(null);
      return;
    }
    const matching =
      pid === "unassigned"
        ? docs.filter((d) => !d.project_id).map((d) => d.doc_id)
        : docs.filter((d) => d.project_id === pid).map((d) => d.doc_id);
    setSelectedIds(matching);
  };

  const toggleDoc = (id: string) => {
    const current = selectedIds === null ? docs.map((d) => d.doc_id) : selectedIds;
    const next = current.includes(id) ? current.filter((x) => x !== id) : [...current, id];
    setSelectedIds(next.length === docs.length ? null : next);
  };

  const canSubmit =
    !disabled &&
    !submitting &&
    !isRunning &&
    text.trim().length > 0 &&
    text.length <= MAX_LEN &&
    (modelPreset === "balanced" || Boolean(singleModelId));

  const handleSend = () => {
    if (!canSubmit) return;
    onSubmit({
      user_input: text.trim(),
      project_id: activeProject && activeProject !== "unassigned" ? activeProject : null,
      selected_doc_ids: selectedIds,
      model_preset: modelPreset,
      single_model_id: modelPreset === "single" ? singleModelId : null,
      pipeline_mode: pipelineMode,
      use_cache: useCache,
      force_mode: forceMode || null,
    });
    if (isDocked) setText("");
  };

  return (
    <div className={cn(isDocked ? "space-y-2" : "space-y-4")}>
      {!isDocked && docs.length === 0 && (
        <div className="flex items-center justify-between gap-2 rounded-[10px] border border-[var(--color-border)] bg-[var(--color-subtle)] px-3.5 py-2.5 text-[13px] text-[var(--color-text-secondary)]">
          <span className="inline-flex items-center gap-1.5">
            <FileText className="h-4 w-4 text-[var(--color-text-muted)]" />
            知识库为空，先上传至少两份相关文档以开启跨文档核查。
          </span>
          <Link to="/library" className="font-medium text-[var(--color-accent)] hover:underline shrink-0">
            前往文档库 →
          </Link>
        </div>
      )}

      {pipelineMode !== "full" && (
        <div className="flex items-center gap-2 rounded-[8px] border border-[#fcd34d] bg-[#fffbeb] px-3 py-1.5 text-[12px] text-[#b45309]">
          <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
          当前为实验消融档位：{PIPELINE_MODE_LABEL[pipelineMode] || pipelineMode}
        </div>
      )}

      <div className="rounded-[14px] border border-[var(--color-border)] bg-[var(--color-card)] shadow-[var(--shadow-e1)] focus-within:border-[var(--color-border-strong)] focus-within:shadow-[var(--shadow-e2)] transition-[border-color,box-shadow]">
        <textarea
          ref={taRef}
          value={text}
          maxLength={MAX_LEN}
          disabled={disabled || submitting || isRunning}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
              e.preventDefault();
              handleSend();
            }
          }}
          placeholder={
            isDocked
              ? "继续追问或补充待核查声明…（Ctrl+Enter 发送）"
              : "输入待核查的陈述段落，或提出需要跨文档比对的复杂问题…（Ctrl+Enter 提交）"
          }
          className={cn(
            "w-full resize-none bg-transparent text-[var(--color-text)] placeholder:text-[var(--color-text-muted)] focus:outline-none disabled:opacity-60",
            isDocked ? "px-3.5 pt-2.5 pb-1.5 text-[14px] leading-[22px]" : "px-4 pt-3.5 pb-2 text-[15px] leading-[24px]",
          )}
        />
        <div className="flex items-center justify-between gap-2 px-3 pb-2.5">
          <div className="flex flex-wrap items-center gap-1.5 text-[12px]">
            <Popover>
              <PopoverTrigger asChild>
                <button
                  type="button"
                  className="btn-press inline-flex h-7 items-center gap-1 rounded-[6px] border border-[var(--color-border)] bg-[var(--color-subtle)] px-2 text-[var(--color-text-secondary)] hover:text-[var(--color-text)] cursor-pointer tabular-nums"
                >
                  范围：{effectiveCount} 份文档 <ChevronDown className="h-3 w-3" />
                </button>
              </PopoverTrigger>
              <PopoverContent className="w-[360px] max-w-[calc(100vw-2rem)] p-2.5">
                <div className="mb-2 flex flex-wrap items-center gap-1" role="tablist" aria-label="按项目快选范围">
                  <button
                    type="button"
                    role="tab"
                    aria-selected={!activeProject}
                    onClick={() => selectProjectScope("")}
                    className={cn(
                      "rounded-full border px-2 py-0.5 text-[11px] cursor-pointer transition-colors",
                      !activeProject
                        ? "border-[var(--color-accent)] bg-[var(--color-accent-soft)] font-medium text-[var(--color-accent)]"
                        : "border-[var(--color-border)] bg-[var(--color-subtle)] text-[var(--color-text-secondary)] hover:text-[var(--color-text)]",
                    )}
                  >
                    全部
                  </button>
                  <button
                    type="button"
                    role="tab"
                    aria-selected={activeProject === "unassigned"}
                    onClick={() => selectProjectScope("unassigned")}
                    className={cn(
                      "rounded-full border px-2 py-0.5 text-[11px] cursor-pointer transition-colors",
                      activeProject === "unassigned"
                        ? "border-[var(--color-accent)] bg-[var(--color-accent-soft)] font-medium text-[var(--color-accent)]"
                        : "border-[var(--color-border)] bg-[var(--color-subtle)] text-[var(--color-text-secondary)] hover:text-[var(--color-text)]",
                    )}
                  >
                    未分类
                  </button>
                  {projects.map((p) => (
                    <button
                      key={p.project_id}
                      type="button"
                      role="tab"
                      aria-selected={activeProject === p.project_id}
                      onClick={() => selectProjectScope(p.project_id)}
                      className={cn(
                        "rounded-full border px-2 py-0.5 text-[11px] cursor-pointer transition-colors",
                        activeProject === p.project_id
                          ? "border-[var(--color-accent)] bg-[var(--color-accent-soft)] font-medium text-[var(--color-accent)]"
                          : "border-[var(--color-border)] bg-[var(--color-subtle)] text-[var(--color-text-secondary)] hover:text-[var(--color-text)]",
                      )}
                    >
                      {p.name}
                    </button>
                  ))}
                </div>
                <input
                  type="search"
                  value={docSearch}
                  onChange={(e) => setDocSearch(e.target.value)}
                  placeholder="筛选已就绪文档…"
                  className="mb-2 h-7 w-full rounded-[6px] border border-[var(--color-border)] px-2 text-[12px] focus:border-[var(--color-border-strong)] focus:outline-none"
                />
                <div className="mb-1.5 flex items-center justify-between text-[11px] text-[var(--color-text-muted)]">
                  <span>仅显示已就绪文档</span>
                  <button
                    type="button"
                    onClick={() => {
                      if (!activeProject) {
                        setSelectedIds(null);
                      } else {
                        setSelectedIds(projectDocs.map((d) => d.doc_id));
                      }
                    }}
                    className="text-[var(--color-accent)] hover:underline cursor-pointer"
                  >
                    全选
                  </button>
                </div>
                <div className="max-h-56 space-y-1 overflow-y-auto">
                  {filteredDocs.map((d) => {
                    const checked = selectedIds === null || selectedIds.includes(d.doc_id);
                    const meta = [d.doc_version, d.effective_date].filter(Boolean).join(" · ");
                    return (
                      <label
                        key={d.doc_id}
                        className="flex cursor-pointer items-start gap-2 rounded-[6px] px-1.5 py-1.5 text-[12px] hover:bg-[var(--color-subtle)]"
                      >
                        <Checkbox className="mt-0.5 shrink-0" checked={checked} onCheckedChange={() => toggleDoc(d.doc_id)} />
                        <span className="min-w-0 flex-1">
                          <span className="line-clamp-2 break-words leading-[17px] text-[var(--color-text)]">
                            {d.filename}
                          </span>
                          {meta && (
                            <span className="mt-0.5 block font-mono text-[11px] text-[var(--color-text-muted)] tabular-nums">
                              {meta}
                            </span>
                          )}
                        </span>
                      </label>
                    );
                  })}
                  {filteredDocs.length === 0 && (
                    <p className="py-2 text-center text-[12px] text-[var(--color-text-muted)]">无匹配文档</p>
                  )}
                </div>
              </PopoverContent>
            </Popover>

            <Popover>
              <PopoverTrigger asChild>
                <button
                  type="button"
                  className="btn-press inline-flex h-7 items-center gap-1 rounded-[6px] border border-[var(--color-border)] bg-[var(--color-subtle)] px-2 text-[var(--color-text-secondary)] hover:text-[var(--color-text)] cursor-pointer"
                >
                  模型：{modelPreset === "single" ? singleModelId || "single" : modelPreset}
                  <ChevronDown className="h-3 w-3" />
                </button>
              </PopoverTrigger>
              <PopoverContent className="w-[260px] space-y-2 p-2.5 text-[12px]">
                {(Object.keys(modelsResp?.presets || { balanced: {} })).map((pname) => {
                  const presetLabel: Record<string, string> = {
                    balanced: "均衡路由（balanced）",
                    fast: "极速关思考（fast）",
                    reasoning_balanced: "冲突思考（reasoning_balanced）",
                  };
                  return (
                    <label key={pname} className="flex items-center gap-2 cursor-pointer">
                      <input
                        type="radio"
                        checked={modelPreset === pname}
                        onChange={() => setModelPreset(pname)}
                      />
                      <span>{presetLabel[pname] || pname}</span>
                    </label>
                  );
                })}
                <label className="flex items-center gap-2 cursor-pointer">
                  <input
                    type="radio"
                    checked={modelPreset === "single"}
                    onChange={() => setModelPreset("single")}
                  />
                  <span>单模型对比（single）</span>
                </label>
                {modelPreset === "single" && (
                  <select
                    aria-label="选择单模型"
                    value={singleModelId}
                    onChange={(e) => setSingleModelId(e.target.value)}
                    className="w-full rounded-[6px] border border-[var(--color-border-strong)] bg-white px-2 py-1 text-[12px]"
                  >
                    {(modelsResp?.models || []).map((m) => (
                      <option key={m.id} value={m.id}>
                        {m.id} ({m.provider})
                      </option>
                    ))}
                  </select>
                )}
              </PopoverContent>
            </Popover>

            <Popover>
              <PopoverTrigger asChild>
                <button
                  type="button"
                  className="btn-press inline-flex h-7 items-center gap-1 rounded-[6px] border border-[var(--color-border)] bg-[var(--color-subtle)] px-2 text-[var(--color-text-secondary)] hover:text-[var(--color-text)] cursor-pointer"
                >
                  <Settings2 className="h-3 w-3" /> 高级
                </button>
              </PopoverTrigger>
              <PopoverContent className="w-[260px] space-y-3 p-3 text-[12px]">
                <div>
                  <label className="mb-1 block font-medium text-[var(--color-text)]">实验档位</label>
                  <select
                    value={pipelineMode}
                    onChange={(e) =>
                      setPipelineMode(e.target.value as VerifyStreamRequest["pipeline_mode"])
                    }
                    className="w-full rounded-[6px] border border-[var(--color-border-strong)] bg-white px-2 py-1"
                  >
                    {Object.entries(PIPELINE_MODE_LABEL).map(([k, v]) => (
                      <option key={k} value={k}>
                        {v}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="mb-1 block font-medium text-[var(--color-text)]">强制模式</label>
                  <select
                    value={forceMode}
                    onChange={(e) =>
                      setForceMode(e.target.value as "" | "question_verify" | "claim_verify")
                    }
                    className="w-full rounded-[6px] border border-[var(--color-border-strong)] bg-white px-2 py-1"
                  >
                    <option value="">自动路由</option>
                    <option value="question_verify">问题拆解核查</option>
                    <option value="claim_verify">陈述直接验证</option>
                  </select>
                </div>
                <label className="flex items-center gap-2 cursor-pointer">
                  <Checkbox checked={useCache} onCheckedChange={(v) => setUseCache(Boolean(v))} />
                  <span>启用 LLM 缓存（use_cache）</span>
                </label>
              </PopoverContent>
            </Popover>
          </div>

          <div className="flex items-center gap-2 shrink-0">
            {text.length > 1500 && (
              <span className="font-mono text-[11px] tabular-nums text-[var(--color-text-muted)]">
                {text.length} / {MAX_LEN}
              </span>
            )}
            {isRunning && onCancel ? (
              <Button
                variant="danger"
                size="sm"
                onClick={onCancel}
                aria-label="停止核查"
              >
                <Square className="h-3 w-3 fill-current" />
                停止
              </Button>
            ) : (
              <Button
                variant="primary"
                size="sm"
                disabled={!canSubmit}
                onClick={handleSend}
                aria-label="提交核查"
              >
                <ArrowUp className="h-3.5 w-3.5" />
                {submitting ? "启动中…" : isDocked ? "发送" : "核查"}
              </Button>
            )}
          </div>
        </div>
      </div>

      {!isDocked && effectiveCount === 1 && (
        <p className="text-[12px] text-[#b45309]">
          提示：当前仅选中 1 份文档，无法检测跨文档冲突（仍可正常提交核查）。
        </p>
      )}

      {!isDocked && (
        <div className="grid gap-2.5 sm:grid-cols-3">
          {EXAMPLES.map((ex) => (
            <button
              key={ex.title}
              type="button"
              onClick={() => setText(ex.text)}
              className="btn-press rounded-[10px] border border-[var(--color-border)] bg-[var(--color-card)] p-3 text-left hover:border-[var(--color-border-strong)] cursor-pointer"
            >
              <p className="flex items-center gap-1 text-[12px] font-semibold text-[var(--color-text)]">
                <Sparkles className="h-3.5 w-3.5 text-[var(--color-accent)]" />
                {ex.title}
              </p>
              <p className="mt-1 line-clamp-2 text-[12px] leading-[18px] text-[var(--color-text-secondary)]">
                {ex.text}
              </p>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
