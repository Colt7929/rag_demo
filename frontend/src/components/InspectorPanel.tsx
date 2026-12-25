import * as React from "react";
import { AnimatePresence, m } from "motion/react";
import { ChevronLeft, ChevronRight, FileWarning, X } from "lucide-react";
import { apiClient } from "@/api/client";
import type { CitationSnapshot, EvidenceContextResponse, TraceDetailItem } from "@/api/types";
import { cn } from "@/lib/utils";
import { useUiStore } from "@/stores/uiStore";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "./ui/tabs";
import { TraceWaterfall } from "./TraceWaterfall";

interface InspectorPanelProps {
  runId?: string | null;
  citations: CitationSnapshot[];
  traces: TraceDetailItem[];
}

export function InspectorPanel({ runId, citations, traces }: InspectorPanelProps) {
  const {
    inspectorOpen,
    inspectorTab,
    inspectorTarget,
    viewportTier,
    setInspectorTab,
    closeInspector,
    openCitation,
  } = useUiStore();

  const [ctx, setCtx] = React.useState<EvidenceContextResponse | null>(null);
  const [loading, setLoading] = React.useState(false);
  const [deletedFallback, setDeletedFallback] = React.useState(false);
  const [errorMsg, setErrorMsg] = React.useState<string | null>(null);
  const hlRef = React.useRef<HTMLSpanElement | null>(null);

  React.useEffect(() => {
    if (!inspectorOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !document.querySelector('[role="dialog"]')) closeInspector();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [inspectorOpen, closeInspector]);

  React.useEffect(() => {
    if (!inspectorOpen || inspectorTab !== "source" || !inspectorTarget) return;
    if (inspectorTarget.docDeleted) {
      setLoading(false);
      setCtx(null);
      setDeletedFallback(true);
      setErrorMsg(null);
      return;
    }
    let cancelled = false;
    setLoading(true);
    setDeletedFallback(false);
    setErrorMsg(null);
    apiClient
      .GET("/api/documents/{doc_id}/context", {
        params: {
          path: { doc_id: inspectorTarget.docId },
          query: { ev_id: inspectorTarget.evId },
        },
      })
      .then(({ data, response }) => {
        if (cancelled) return;
        if (response.status === 404) {
          setCtx(null);
          setDeletedFallback(true);
          setLoading(false);
          return;
        }
        if (!data) {
          setCtx(null);
          setDeletedFallback(false);
          setErrorMsg("无法加载原文档上下文。");
          setLoading(false);
          return;
        }
        setCtx(data);
        setLoading(false);
      })
      .catch(() => {
        if (cancelled) return;
        setCtx(null);
        setErrorMsg("网络错误，无法获取原文上下文。");
        setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [inspectorOpen, inspectorTab, inspectorTarget]);

  React.useEffect(() => {
    if (ctx && hlRef.current) {
      hlRef.current.scrollIntoView({ behavior: "smooth", block: "center" });
    }
  }, [ctx, inspectorTarget?.flashKey]);

  const currentCiteIdx =
    inspectorTarget?.citeIndex != null
      ? citations.findIndex((c) => c.cite_index === inspectorTarget.citeIndex)
      : citations.findIndex(
          (c) => c.doc_id === inspectorTarget?.docId && c.ev_id === inspectorTarget?.evId,
        );

  const jumpToCite = (idx: number) => {
    const c = citations[idx];
    if (!c) return;
    openCitation({
      runId: runId ?? inspectorTarget?.runId ?? null,
      docId: c.doc_id,
      evId: c.ev_id,
      citeIndex: c.cite_index,
      fallback: c,
      docDeleted: c.doc_deleted,
    });
  };

  const safeSlices = React.useMemo(() => {
    if (!ctx) return null;
    const text = ctx.parent_content || "";
    const start = Math.max(0, Math.min(text.length, ctx.rel_start ?? 0));
    const end = Math.max(start, Math.min(text.length, ctx.rel_end ?? start));
    return {
      before: text.slice(0, start),
      hit: text.slice(start, end),
      after: text.slice(end),
    };
  }, [ctx]);

  const fallback = inspectorTarget?.fallback;
  const isOverlay = viewportTier === "narrow";

  return (
    <AnimatePresence>
      {inspectorOpen && isOverlay && (
        <m.div
          key="inspector-backdrop"
          aria-hidden="true"
          data-testid="inspector-backdrop"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          transition={{ duration: 0.18 }}
          onClick={closeInspector}
          className="fixed inset-0 z-[29] bg-black/20"
        />
      )}
      {inspectorOpen && (
        <m.aside
          key="inspector-panel"
          aria-label="证据审阅面板"
          initial={{ opacity: 0, x: 24 }}
          animate={{ opacity: 1, x: 0 }}
          exit={{ opacity: 0, x: 24 }}
          transition={{ duration: 0.32, ease: [0.32, 0.72, 0, 1] }}
          className={cn(
            "flex h-full w-[400px] max-w-[100vw] shrink-0 flex-col border-l border-[var(--color-border)] bg-[var(--color-card)]",
            isOverlay && "fixed right-0 top-0 bottom-0 z-[30] shadow-[var(--shadow-e2)]",
          )}
        >
          <div className="flex h-12 shrink-0 items-center justify-between border-b border-[var(--color-border)] px-4">
            <span className="text-[14px] font-semibold text-[var(--color-text)]">审阅面板</span>
            <button
              type="button"
              onClick={closeInspector}
              aria-label="关闭审阅面板"
              className="btn-press rounded-[6px] p-1 text-[var(--color-text-muted)] hover:bg-[var(--color-subtle)] hover:text-[var(--color-text)] cursor-pointer"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
          <Tabs
            value={inspectorTab}
            onValueChange={(v) => setInspectorTab(v as "source" | "trace")}
            className="flex min-h-0 flex-1 flex-col"
          >
            <TabsList className="shrink-0">
              <TabsTrigger value="source">原文</TabsTrigger>
              <TabsTrigger value="trace">
                轨迹{traces.length > 0 ? `（${traces.length}）` : ""}
              </TabsTrigger>
            </TabsList>
            <TabsContent value="source" className="p-4">
              {!inspectorTarget ? (
                <p className="text-[13px] text-[var(--color-text-muted)]">
                  点击报告中的引用编号或冲突卡摘录，可在此定位原文上下文。
                </p>
              ) : loading ? (
                <div className="space-y-2.5">
                  <div className="skeleton h-4 w-2/3" />
                  <div className="skeleton h-3 w-1/2" />
                  <div className="skeleton mt-4 h-32 w-full" />
                </div>
              ) : deletedFallback ? (
                <div className="space-y-3">
                  <div className="flex items-start gap-2 rounded-[8px] border border-[var(--color-border)] bg-[var(--color-subtle)] p-3 text-[13px] text-[var(--color-text-secondary)]">
                    <FileWarning className="mt-0.5 h-4 w-4 shrink-0 text-[#b45309]" />
                    <div>
                      <p className="font-medium text-[var(--color-text)]">
                        {fallback?.doc_name || "原文档已删除"}
                      </p>
                      <p className="mt-0.5 text-[12px]">
                        该来源文档已从知识库移除，以下展示核查当时保存的引用快照。
                      </p>
                    </div>
                  </div>
                  {fallback?.excerpt && (
                    <div
                      data-testid="snapshot-excerpt"
                      className="rounded-[8px] border border-[var(--color-border)] bg-[var(--color-hl-end)]/60 p-3 text-[15px] leading-[27px] text-[var(--color-text)]"
                    >
                      {fallback.excerpt}
                    </div>
                  )}
                </div>
              ) : errorMsg ? (
                <p className="text-[13px] text-[#be123c]">{errorMsg}</p>
              ) : ctx && safeSlices ? (
                <div className="space-y-3">
                  <div className="border-b border-[var(--color-border)] pb-2.5">
                    <p className="text-[14px] font-semibold text-[var(--color-text)]">{ctx.doc_name}</p>
                    <p className="mt-0.5 text-[12px] text-[var(--color-text-muted)] tabular-nums">
                      {[
                        ctx.doc_version,
                        ctx.effective_date ? `生效 ${ctx.effective_date}` : null,
                        ctx.section_title,
                        ctx.page_no ? `第 ${ctx.page_no} 页` : null,
                      ]
                        .filter(Boolean)
                        .join(" · ")}
                    </p>
                    <p className="mt-1 font-mono text-[11px] text-[var(--color-text-muted)]">
                      {ctx.ev_id}
                    </p>
                  </div>
                  <div
                    data-testid="inspector-source-text"
                    className="whitespace-pre-wrap text-[15px] leading-[27px] text-[var(--color-text)]"
                  >
                    <span>{safeSlices.before}</span>
                    <span
                      key={inspectorTarget.flashKey}
                      ref={hlRef}
                      data-testid="inspector-highlight"
                      className="ev-highlight ev-highlight-flash"
                    >
                      {safeSlices.hit || ctx.excerpt}
                    </span>
                    <span>{safeSlices.after}</span>
                  </div>
                </div>
              ) : null}
            </TabsContent>
            <TabsContent value="trace">
              <TraceWaterfall traces={traces} />
            </TabsContent>
          </Tabs>
          {inspectorTab === "source" && citations.length > 0 && (
            <div className="flex h-11 shrink-0 items-center justify-between border-t border-[var(--color-border)] px-4 text-[12px] text-[var(--color-text-secondary)]">
              <button
                type="button"
                disabled={currentCiteIdx <= 0}
                onClick={() => jumpToCite(currentCiteIdx - 1)}
                className="btn-press inline-flex items-center gap-1 hover:text-[var(--color-text)] disabled:opacity-40 cursor-pointer disabled:cursor-not-allowed"
              >
                <ChevronLeft className="h-3.5 w-3.5" /> 上一处
              </button>
              <span className="font-mono tabular-nums">
                {currentCiteIdx >= 0 ? `${currentCiteIdx + 1} / ${citations.length}` : `— / ${citations.length}`}
              </span>
              <button
                type="button"
                disabled={currentCiteIdx < 0 || currentCiteIdx >= citations.length - 1}
                onClick={() => jumpToCite(currentCiteIdx + 1)}
                className="btn-press inline-flex items-center gap-1 hover:text-[var(--color-text)] disabled:opacity-40 cursor-pointer disabled:cursor-not-allowed"
              >
                下一处 <ChevronRight className="h-3.5 w-3.5" />
              </button>
            </div>
          )}
        </m.aside>
      )}
    </AnimatePresence>
  );
}
