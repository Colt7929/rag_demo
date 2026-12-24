import * as React from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, matchPath, useLocation, useNavigate } from "react-router-dom";
import { Loader2, Plus, Search, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { apiClient } from "@/api/client";
import type { RunSummaryItem } from "@/api/types";
import { dayGroup, formatRelativeTime } from "@/lib/format";
import { cn } from "@/lib/utils";

const DOT_COLORS = [
  { key: "SUPPORTED", color: "#059669" },
  { key: "REFUTED", color: "#e11d48" },
  { key: "CONFLICTING", color: "#d97706" },
  { key: "INSUFFICIENT", color: "#94a3b8" },
];

function RunRowIndicator({ item }: { item: RunSummaryItem }) {
  if (item.status === "RUNNING") {
    return <Loader2 className="h-3.5 w-3.5 shrink-0 text-[var(--color-accent)] ev-spin" />;
  }
  if (item.status === "FAILED") {
    return <span className="h-2.5 w-2.5 shrink-0 rounded-full bg-[#be123c]" aria-label="失败" />;
  }
  if (item.status === "CANCELLED") {
    return <span className="h-2.5 w-2.5 shrink-0 rounded-full bg-[#a8a29e]" aria-label="已取消" />;
  }
  const counts = item.summary_counts || {};
  return (
    <span className="grid shrink-0 grid-cols-2 gap-[2px]" aria-hidden="true">
      {DOT_COLORS.map((d) => (
        <span
          key={d.key}
          className="h-[5px] w-[5px] rounded-full"
          style={{
            backgroundColor: (counts[d.key] || 0) > 0 ? d.color : "#e7e5e4",
          }}
        />
      ))}
    </span>
  );
}

export function HistorySidebar({ open }: { open: boolean }) {
  const { pathname } = useLocation();
  const activeRunId = matchPath("/runs/:id", pathname)?.params.id;
  const navigate = useNavigate();
  const qc = useQueryClient();
  const [searchInput, setSearchInput] = React.useState("");
  const [debouncedQ, setDebouncedQ] = React.useState("");
  const [confirmId, setConfirmId] = React.useState<string | null>(null);

  React.useEffect(() => {
    const t = setTimeout(() => setDebouncedQ(searchInput.trim()), 150);
    return () => clearTimeout(t);
  }, [searchInput]);

  const { data: runs = [], isLoading } = useQuery({
    queryKey: ["runs", debouncedQ],
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/runs", {
        params: { query: { offset: 0, limit: 50, ...(debouncedQ ? { q: debouncedQ } : {}) } },
      });
      if (error) return [];
      return data ?? [];
    },
    refetchInterval: 10_000,
  });

  const delMutation = useMutation({
    mutationFn: async (runId: string) => {
      const { error } = await apiClient.DELETE("/api/runs/{run_id}", {
        params: { path: { run_id: runId } },
      });
      if (error) throw new Error("删除失败");
      return runId;
    },
    onSuccess: (runId) => {
      setConfirmId(null);
      void qc.invalidateQueries({ queryKey: ["runs"] });
      toast.success("已删除历史记录");
      if (activeRunId === runId) navigate("/verify");
    },
    onError: () => toast.error("删除失败，请稍后重试"),
  });

  const grouped = React.useMemo(() => {
    const map: Record<"今天" | "昨天" | "更早", RunSummaryItem[]> = {
      今天: [],
      昨天: [],
      更早: [],
    };
    for (const r of runs) {
      map[dayGroup(r.created_at)].push(r);
    }
    return (["今天", "昨天", "更早"] as const)
      .filter((k) => map[k].length > 0)
      .map((label) => ({ label, items: map[label] }));
  }, [runs]);

  if (!open) return null;

  return (
    <aside
      aria-label="历史核查记录"
      className="flex h-full w-[264px] shrink-0 flex-col border-r border-[var(--color-border)] bg-[var(--color-bg)]"
    >
      <div className="flex h-12 shrink-0 items-center justify-between px-3 border-b border-[var(--color-border)]">
        <span className="text-[13px] font-semibold text-[var(--color-text)]">历史记录</span>
        <Link
          to="/verify"
          className="btn-press inline-flex h-7 items-center gap-1 rounded-[6px] border border-[var(--color-border)] bg-[var(--color-card)] px-2 text-[12px] text-[var(--color-text-secondary)] hover:text-[var(--color-text)]"
        >
          <Plus className="h-3.5 w-3.5" /> 新建
        </Link>
      </div>
      <div className="p-2.5 shrink-0">
        <div className="relative">
          <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-[var(--color-text-muted)]" />
          <input
            type="search"
            value={searchInput}
            onChange={(e) => setSearchInput(e.target.value)}
            placeholder="搜索历史核查…"
            className="h-8 w-full rounded-[7px] border border-[var(--color-border)] bg-[var(--color-card)] pl-8 pr-2 text-[13px] text-[var(--color-text)] placeholder:text-[var(--color-text-muted)] focus:border-[var(--color-accent)] focus:outline-none"
          />
        </div>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto px-2 pb-3">
        {isLoading ? (
          <div className="space-y-2 p-1">
            <div className="skeleton h-9 w-full" />
            <div className="skeleton h-9 w-full" />
            <div className="skeleton h-9 w-4/5" />
          </div>
        ) : grouped.length === 0 ? (
          <p className="px-2 py-6 text-center text-[12px] text-[var(--color-text-muted)]">
            {debouncedQ ? "无匹配记录" : "暂无核查历史"}
          </p>
        ) : (
          grouped.map((g) => (
            <div key={g.label} className="mb-2">
              <div className="sticky top-0 z-[10] bg-[var(--color-bg)]/95 px-2 py-1 text-[11px] font-medium text-[var(--color-text-muted)] backdrop-blur-[2px]">
                {g.label}
              </div>
              <ul className="space-y-0.5">
                {g.items.map((item) => {
                  const active = activeRunId === item.run_id;
                  const snippet = item.user_input.slice(0, 30);
                  const confirming = confirmId === item.run_id;
                  return (
                    <li
                      key={item.run_id}
                      className={cn(
                        "group relative flex items-center gap-2 rounded-[7px] px-2 py-1.5 text-[13px] transition-colors",
                        active
                          ? "bg-[var(--color-accent-soft)] text-[var(--color-text)] font-medium"
                          : "text-[var(--color-text-secondary)] hover:bg-[var(--color-subtle)] hover:text-[var(--color-text)]",
                      )}
                    >
                      <Link
                        to={`/runs/${item.run_id}`}
                        className="flex min-w-0 flex-1 items-center gap-2"
                        title={item.user_input}
                      >
                        <RunRowIndicator item={item} />
                        <span className="truncate flex-1">{snippet}</span>
                        {!confirming && (
                          <span className="shrink-0 text-[11px] text-[var(--color-text-muted)] tabular-nums group-hover:hidden">
                            {formatRelativeTime(item.created_at)}
                          </span>
                        )}
                      </Link>
                      {confirming ? (
                        <div className="flex shrink-0 items-center gap-1">
                          <button
                            type="button"
                            onClick={() => setConfirmId(null)}
                            className="rounded border border-[var(--color-border)] bg-white px-1.5 py-0.5 text-[11px] text-[var(--color-text-secondary)] hover:text-[var(--color-text)] cursor-pointer"
                          >
                            取消
                          </button>
                          <button
                            type="button"
                            onClick={() => delMutation.mutate(item.run_id)}
                            className="rounded bg-[#be123c] px-1.5 py-0.5 text-[11px] text-white cursor-pointer"
                          >
                            确认
                          </button>
                        </div>
                      ) : (
                        <button
                          type="button"
                          aria-label="删除此记录"
                          onClick={(e) => {
                            e.preventDefault();
                            setConfirmId(item.run_id);
                          }}
                          className="hidden shrink-0 rounded p-0.5 text-[var(--color-text-muted)] hover:bg-white hover:text-[#be123c] group-hover:inline-flex cursor-pointer"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      )}
                    </li>
                  );
                })}
              </ul>
            </div>
          ))
        )}
      </div>
    </aside>
  );
}
