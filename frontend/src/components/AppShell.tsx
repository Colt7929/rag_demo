import * as React from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { PanelLeft, Plus } from "lucide-react";
import { apiClient } from "@/api/client";
import { useUiStore } from "@/stores/uiStore";
import { WorkspaceSidebar } from "./WorkspaceSidebar";
import { TooltipProvider } from "./ui/tooltip";

const ModelModal = React.lazy(() =>
  import("./ModelModal").then((m) => ({ default: m.ModelModal })),
);

export function AppShell({ children }: { children: React.ReactNode }) {
  const {
    viewportTier,
    historyOpen,
    toggleHistory,
    setHistoryOpen,
    setViewportWidth,
    setModelModalOpen,
  } = useUiStore();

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

  const offline = healthErr || (health != null && health.pg !== "ok");
  const isNarrow = viewportTier === "narrow";
  const showTopControls = !historyOpen || isNarrow;

  return (
    <TooltipProvider delayDuration={150}>
      <div className="flex h-full w-full overflow-hidden bg-[var(--color-bg)]">
        <WorkspaceSidebar
          open={historyOpen}
          isDrawer={isNarrow}
          health={health}
          healthErr={healthErr}
          onClose={() => setHistoryOpen(false)}
          onOpenModels={() => setModelModalOpen(true)}
        />

        <div className="flex min-w-0 flex-1 flex-col overflow-hidden">
          {showTopControls && (
            <div className="flex h-11 shrink-0 items-center gap-2 border-b border-[var(--color-border)] bg-[var(--color-card)] px-3">
              <button
                type="button"
                onClick={() => setHistoryOpen(true)}
                aria-label="展开侧栏"
                className="btn-press inline-flex h-7 items-center gap-1.5 rounded-[6px] border border-[var(--color-border)] bg-[var(--color-bg)] px-2 text-[12px] font-medium text-[var(--color-text-secondary)] hover:border-[var(--color-border-strong)] hover:text-[var(--color-text)] cursor-pointer"
              >
                <PanelLeft className="h-3.5 w-3.5" />
                <span>展开侧栏</span>
              </button>
              <Link
                to="/verify"
                className="btn-press inline-flex h-7 items-center gap-1 rounded-[6px] border border-[var(--color-border)] bg-[var(--color-bg)] px-2 text-[12px] font-medium text-[var(--color-text-secondary)] hover:border-[var(--color-border-strong)] hover:text-[var(--color-text)]"
              >
                <Plus className="h-3.5 w-3.5" />
                <span>新对话</span>
              </Link>
            </div>
          )}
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
