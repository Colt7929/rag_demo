import * as React from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useLocation } from "react-router-dom";
import { Cpu, FileStack, PanelLeft, ShieldCheck } from "lucide-react";
import { apiClient } from "@/api/client";
import { cn } from "@/lib/utils";
import { useUiStore } from "@/stores/uiStore";
import { HistorySidebar } from "./HistorySidebar";
const ModelModal = React.lazy(() =>
  import("./ModelModal").then((m) => ({ default: m.ModelModal })),
);
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "./ui/tooltip";

function dotColor(val?: string) {
  if (val === "ok") return "#059669";
  if (val === "lazy" || val === "cpu" || val === "uninitialized") return "#d97706";
  return "#be123c";
}

export function AppShell({ children }: { children: React.ReactNode }) {
  const { pathname } = useLocation();
  const { historyOpen, toggleHistory, setViewportWidth, setModelModalOpen } = useUiStore();

  React.useEffect(() => {
    const onResize = () => setViewportWidth(window.innerWidth);
    onResize();
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, [setViewportWidth]);

  React.useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "b") {
        e.preventDefault();
        toggleHistory();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [toggleHistory]);

  const { data: health, isError: healthErr } = useQuery({
    queryKey: ["health"],
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/health");
      if (error || !data) throw new Error("health unavailable");
      return data;
    },
    refetchInterval: 30_000,
    retry: 1,
  });

  const isLibrary = pathname.startsWith("/library");
  const offline = healthErr || (health != null && health.pg !== "ok");

  return (
    <TooltipProvider delayDuration={150}>
      <div className="flex h-full w-full overflow-hidden bg-[var(--color-bg)]">
        <nav
          aria-label="主导航"
          className="flex h-full w-[56px] shrink-0 flex-col items-center justify-between border-r border-[var(--color-border)] bg-[var(--color-card)] py-3"
        >
          <div className="flex flex-col items-center gap-2">
            <Link
              to="/verify"
              aria-label="核查工作台"
              className={cn(
                "btn-press flex h-9 w-9 items-center justify-center rounded-[9px]",
                !isLibrary
                  ? "bg-[var(--color-accent-soft)] text-[var(--color-accent)]"
                  : "text-[var(--color-text-secondary)] hover:bg-[var(--color-subtle)]",
              )}
            >
              <ShieldCheck className="h-5 w-5" />
            </Link>
            <Link
              to="/library"
              aria-label="文档库"
              className={cn(
                "btn-press flex h-9 w-9 items-center justify-center rounded-[9px]",
                isLibrary
                  ? "bg-[var(--color-accent-soft)] text-[var(--color-accent)]"
                  : "text-[var(--color-text-secondary)] hover:bg-[var(--color-subtle)]",
              )}
            >
              <FileStack className="h-5 w-5" />
            </Link>
            <button
              type="button"
              onClick={toggleHistory}
              aria-label="切换历史侧栏（Ctrl+B）"
              title="切换历史侧栏（Ctrl+B）"
              className="btn-press flex h-9 w-9 items-center justify-center rounded-[9px] text-[var(--color-text-secondary)] hover:bg-[var(--color-subtle)] cursor-pointer"
            >
              <PanelLeft className="h-4 w-4" />
            </button>
          </div>

          <div className="flex flex-col items-center gap-3">
            <Tooltip>
              <TooltipTrigger asChild>
                <button
                  type="button"
                  onClick={() => setModelModalOpen(true)}
                  aria-label="模型详情"
                  className="btn-press flex h-9 w-9 items-center justify-center rounded-[9px] text-[var(--color-text-secondary)] hover:bg-[var(--color-subtle)] cursor-pointer"
                >
                  <Cpu className="h-4 w-4" />
                </button>
              </TooltipTrigger>
              <TooltipContent side="right">查看模型详情与路由</TooltipContent>
            </Tooltip>

            <Tooltip>
              <TooltipTrigger asChild>
                <div className="flex flex-col items-center gap-1.5" aria-label="系统健康状态">
                  <span
                    className="h-2 w-2 rounded-full"
                    style={{ backgroundColor: healthErr ? "#be123c" : dotColor(health?.pg) }}
                  />
                  <span
                    className="h-2 w-2 rounded-full"
                    style={{ backgroundColor: healthErr ? "#be123c" : dotColor(health?.bm25) }}
                  />
                  <span
                    className="h-2 w-2 rounded-full"
                    style={{ backgroundColor: healthErr ? "#be123c" : dotColor(health?.gpu) }}
                  />
                </div>
              </TooltipTrigger>
              <TooltipContent side="right">
                {healthErr ? (
                  <p className="text-[#be123c]">无法连接后端服务</p>
                ) : (
                  <div className="space-y-0.5 font-mono text-[11px]">
                    <p>PG: {health?.pg ?? "检查中"}</p>
                    <p>Chroma: {health?.chroma ?? "—"}</p>
                    <p>BM25: {health?.bm25 ?? "—"}</p>
                    <p>GPU: {health?.gpu ?? "—"}</p>
                    <p>Embed: {health?.embed_model ?? "—"}</p>
                    <p>Rerank: {health?.reranker_model ?? "—"}</p>
                  </div>
                )}
              </TooltipContent>
            </Tooltip>
          </div>
        </nav>

        <HistorySidebar open={historyOpen} />

        <div className="flex min-w-0 flex-1 flex-col overflow-hidden">
          {offline && (
            <div className="shrink-0 border-b border-[#fecdd3] bg-[#fff1f2] px-4 py-1.5 text-center text-[12px] text-[#be123c]">
              {healthErr
                ? "后端服务离线或不可达，核查提交已暂时禁用。"
                : "PostgreSQL 数据库当前不可用，请先启动本地数据库。"}
            </div>
          )}
          <main className="flex min-h-0 min-w-0 flex-1 overflow-hidden">{children}</main>
        </div>

        <React.Suspense fallback={null}>
          <ModelModal />
        </React.Suspense>
      </div>
    </TooltipProvider>
  );
}
