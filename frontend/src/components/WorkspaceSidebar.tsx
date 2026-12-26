import * as React from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, matchPath, useLocation, useNavigate } from "react-router-dom";
import { FileStack, PanelLeftClose, Plus, Search, ShieldCheck } from "lucide-react";
import { toast } from "sonner";
import { apiClient } from "@/api/client";
import type { HealthResponse, SessionSummaryItem } from "@/api/types";
import { dayGroup } from "@/lib/format";
import { cn } from "@/lib/utils";
import { SessionListItem } from "./SessionListItem";
import { SidebarHealthFooter } from "./SidebarHealthFooter";

interface WorkspaceSidebarProps {
  open: boolean;
  isDrawer: boolean;
  health?: HealthResponse;
  healthErr: boolean;
  onClose: () => void;
  onOpenModels: () => void;
}

export function WorkspaceSidebar({
  open,
  isDrawer,
  health,
  healthErr,
  onClose,
  onOpenModels,
}: WorkspaceSidebarProps) {
  const { pathname } = useLocation();
  const activeSessionId = matchPath("/sessions/:sessionId", pathname)?.params.sessionId;
  const isLibrary = pathname.startsWith("/library");
  const navigate = useNavigate();
  const qc = useQueryClient();
  const [searchInput, setSearchInput] = React.useState("");
  const [debouncedQ, setDebouncedQ] = React.useState("");
  const [projectFilter, setProjectFilter] = React.useState("");
  const [confirmId, setConfirmId] = React.useState<string | null>(null);

  React.useEffect(() => {
    const t = setTimeout(() => setDebouncedQ(searchInput.trim()), 150);
    return () => clearTimeout(t);
  }, [searchInput]);

  React.useEffect(() => {
    if (!open || !isDrawer) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !document.querySelector('[role="dialog"]')) onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, isDrawer, onClose]);

  const { data: projects = [], isFetched: projectsFetched } = useQuery({
    queryKey: ["projects"],
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/projects");
      if (error) return [];
      return data ?? [];
    },
  });

  React.useEffect(() => {
    if (!projectsFetched || !projectFilter || projectFilter === "unassigned") return;
    if (!projects.some((p) => p.project_id === projectFilter)) {
      setProjectFilter("");
    }
  }, [projectsFetched, projects, projectFilter]);

  React.useEffect(() => {
    setConfirmId(null);
  }, [projectFilter, debouncedQ]);

  const { data: docs = [] } = useQuery({
    queryKey: ["documents", "count"],
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/documents");
      if (error) return [];
      return data ?? [];
    },
  });

  const { data: sessions = [], isLoading } = useQuery({
    queryKey: ["sessions", debouncedQ, projectFilter],
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/sessions", {
        params: {
          query: {
            offset: 0,
            limit: 50,
            ...(debouncedQ ? { q: debouncedQ } : {}),
            ...(projectFilter ? { project_id: projectFilter } : {}),
          },
        },
      });
      if (error) return [];
      return data ?? [];
    },
    refetchInterval: 10_000,
  });

  const delMutation = useMutation({
    mutationFn: async (sessionId: string) => {
      const { error } = await apiClient.DELETE("/api/sessions/{session_id}", {
        params: { path: { session_id: sessionId } },
      });
      if (error) throw new Error("删除失败");
      return sessionId;
    },
    onSuccess: (sessionId) => {
      setConfirmId(null);
      void qc.invalidateQueries({ queryKey: ["sessions"] });
      toast.success("已删除会话记录");
      if (activeSessionId === sessionId) navigate("/verify");
    },
    onError: () => toast.error("删除失败，请稍后重试"),
  });

  const grouped = React.useMemo(() => {
    const map: Record<"今天" | "昨天" | "更早", SessionSummaryItem[]> = {
      今天: [],
      昨天: [],
      更早: [],
    };
    for (const s of sessions) {
      map[dayGroup(s.updated_at)].push(s);
    }
    return (["今天", "昨天", "更早"] as const)
      .filter((k) => map[k].length > 0)
      .map((label) => ({ label, items: map[label] }));
  }, [sessions]);

  if (!open) return null;

  const closeIfDrawer = () => {
    if (isDrawer) onClose();
  };

  const sidebarContent = (
    <aside
      aria-label="工作区侧栏"
      className={cn(
        "flex h-full w-[260px] shrink-0 flex-col border-r border-[var(--color-border)] bg-[var(--color-card)]",
        isDrawer && "fixed left-0 top-0 bottom-0 z-[31] max-w-[85vw] shadow-[var(--shadow-e3)]",
      )}
    >
      <div className="flex h-12 shrink-0 items-center justify-between px-3">
        <Link
          to="/verify"
          onClick={closeIfDrawer}
          className="flex min-w-0 items-center gap-2 text-[14px] font-semibold text-[var(--color-text)]"
        >
          <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-[7px] bg-[var(--color-accent-soft)] text-[var(--color-accent)]">
            <ShieldCheck className="h-4 w-4" />
          </span>
          <span className="truncate">证据核查工作台</span>
        </Link>
        <button
          type="button"
          onClick={onClose}
          aria-label="收起侧栏"
          title="收起侧栏（Ctrl+B）"
          className="btn-press rounded-[6px] p-1.5 text-[var(--color-text-secondary)] hover:bg-[var(--color-subtle)] hover:text-[var(--color-text)] cursor-pointer"
        >
          <PanelLeftClose className="h-4 w-4" />
        </button>
      </div>

      <div className="space-y-1.5 px-2.5 pb-2 shrink-0">
        <Link
          to="/verify"
          onClick={closeIfDrawer}
          className="btn-press flex h-8 w-full items-center justify-center gap-1.5 rounded-[8px] border border-[var(--color-border)] bg-[var(--color-subtle)] text-[13px] font-medium text-[var(--color-text)] hover:border-[var(--color-border-strong)]"
        >
          <Plus className="h-3.5 w-3.5" />
          <span>新对话</span>
        </Link>
        <Link
          to="/library"
          onClick={closeIfDrawer}
          className={cn(
            "btn-press flex h-8 w-full items-center justify-between rounded-[7px] px-2.5 text-[13px]",
            isLibrary
              ? "bg-[var(--color-accent-soft)] font-medium text-[var(--color-accent)]"
              : "text-[var(--color-text-secondary)] hover:bg-[var(--color-subtle)] hover:text-[var(--color-text)]",
          )}
        >
          <span className="inline-flex items-center gap-2">
            <FileStack className="h-4 w-4" />
            文档库管理
          </span>
          <span className="rounded-full bg-[var(--color-subtle)] px-1.5 py-0.5 font-mono text-[11px] tabular-nums text-[var(--color-text-muted)]">
            {docs.length}
          </span>
        </Link>
      </div>

      <div className="space-y-2 border-y border-[var(--color-border)] px-2.5 py-2 shrink-0">
        <select
          aria-label="按项目筛选会话"
          value={projectFilter}
          onChange={(e) => setProjectFilter(e.target.value)}
          className="h-7 w-full rounded-[6px] border border-[var(--color-border)] bg-[var(--color-bg)] px-2 text-[12px] text-[var(--color-text-secondary)]"
        >
          <option value="">全部项目</option>
          <option value="unassigned">未分类</option>
          {projects.map((p) => (
            <option key={p.project_id} value={p.project_id}>
              {p.name}
            </option>
          ))}
        </select>
        <div className="flex h-8 items-center gap-1.5 rounded-[7px] border border-[var(--color-border)] bg-[var(--color-bg)] px-2 focus-within:border-[var(--color-border-strong)] transition-colors">
          <Search className="h-3.5 w-3.5 shrink-0 text-[var(--color-text-muted)]" />
          <input
            type="search"
            value={searchInput}
            onChange={(e) => setSearchInput(e.target.value)}
            placeholder="搜索会话…"
            className="h-full w-full bg-transparent text-[13px] text-[var(--color-text)] placeholder:text-[var(--color-text-muted)] outline-none"
          />
        </div>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto px-2 py-2">
        {isLoading ? (
          <div className="space-y-2 p-1">
            <div className="skeleton h-9 w-full" />
            <div className="skeleton h-9 w-full" />
            <div className="skeleton h-9 w-4/5" />
          </div>
        ) : grouped.length === 0 ? (
          <p className="px-2 py-6 text-center text-[12px] text-[var(--color-text-muted)]">
            {debouncedQ || projectFilter ? "无匹配会话" : "暂无历史对话"}
          </p>
        ) : (
          grouped.map((g) => (
            <div key={g.label} className="mb-2">
              <div className="sticky top-0 z-[10] bg-[var(--color-card)]/95 px-2 py-1 text-[11px] font-medium text-[var(--color-text-muted)] backdrop-blur-[2px]">
                {g.label}
              </div>
              <ul className="space-y-0.5">
                {g.items.map((item) => (
                  <SessionListItem
                    key={item.session_id}
                    item={item}
                    active={activeSessionId === item.session_id}
                    confirming={confirmId === item.session_id}
                    deleting={delMutation.isPending && delMutation.variables === item.session_id}
                    onSelect={closeIfDrawer}
                    onRequestDelete={() => setConfirmId(item.session_id)}
                    onCancelDelete={() => setConfirmId(null)}
                    onConfirmDelete={() => delMutation.mutate(item.session_id)}
                  />
                ))}
              </ul>
            </div>
          ))
        )}
      </div>

      <SidebarHealthFooter
        health={health}
        healthErr={healthErr}
        onOpenModels={() => {
          closeIfDrawer();
          onOpenModels();
        }}
      />
    </aside>
  );

  if (!isDrawer) return sidebarContent;
  return (
    <>
      <div
        aria-hidden="true"
        data-testid="sidebar-backdrop"
        onClick={onClose}
        className="fixed inset-0 z-[30] bg-black/20"
      />
      {sidebarContent}
    </>
  );
}
