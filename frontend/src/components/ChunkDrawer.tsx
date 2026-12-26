import * as React from "react";
import { useVirtualizer } from "@tanstack/react-virtual";
import { m } from "motion/react";
import { Search, X } from "lucide-react";
import { apiClient } from "@/api/client";
import type { ChunkItem, DocumentItem } from "@/api/types";
import { cn } from "@/lib/utils";

interface ChunkDrawerProps {
  doc: DocumentItem | null;
  onClose: () => void;
}

export function ChunkDrawer({ doc, onClose }: ChunkDrawerProps) {
  const [items, setItems] = React.useState<ChunkItem[]>([]);
  const [total, setTotal] = React.useState(0);
  const [loading, setLoading] = React.useState(false);
  const [search, setSearch] = React.useState("");
  const [debouncedQ, setDebouncedQ] = React.useState("");
  const [showParentBoundary, setShowParentBoundary] = React.useState(true);
  const [showEvBoundary, setShowEvBoundary] = React.useState(true);
  const scrollRef = React.useRef<HTMLDivElement | null>(null);
  const reqSeqRef = React.useRef(0);

  React.useEffect(() => {
    setSearch("");
    setDebouncedQ("");
  }, [doc?.doc_id]);

  React.useEffect(() => {
    const t = setTimeout(() => setDebouncedQ(search.trim()), 200);
    return () => clearTimeout(t);
  }, [search]);

  React.useEffect(() => {
    if (!doc) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [doc, onClose]);

  const loadPage = React.useCallback(
    async (offset: number, append: boolean) => {
      if (!doc) return;
      const seq = ++reqSeqRef.current;
      setLoading(true);
      try {
        const { data } = await apiClient.GET("/api/documents/{doc_id}/chunks", {
          params: {
            path: { doc_id: doc.doc_id },
            query: { offset, limit: 100, ...(debouncedQ ? { q: debouncedQ } : {}) },
          },
        });
        if (seq !== reqSeqRef.current || !data) return;
        setTotal(data.total);
        setItems((prev) => (append ? [...prev, ...data.items] : data.items));
      } finally {
        if (seq === reqSeqRef.current) setLoading(false);
      }
    },
    [doc, debouncedQ],
  );

  React.useEffect(() => {
    if (!doc) return;
    setItems([]);
    void loadPage(0, false);
  }, [doc, debouncedQ, loadPage]);

  const virtualizer = useVirtualizer({
    count: items.length,
    getScrollElement: () => scrollRef.current,
    estimateSize: () => 116,
    overscan: 6,
  });

  React.useEffect(() => {
    virtualizer.measure();
  }, [showParentBoundary, showEvBoundary, virtualizer]);

  if (!doc) return null;

  return (
    <m.div
      key="chunk-drawer-root"
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0 }}
      transition={{ duration: 0.2 }}
      className="fixed inset-0 z-[40] flex justify-end"
    >
      <div
        aria-hidden="true"
        data-testid="chunk-drawer-backdrop"
        onClick={onClose}
        className="absolute inset-0 bg-black/20"
      />
      <m.div
        initial={{ opacity: 0, x: 24 }}
        animate={{ opacity: 1, x: 0 }}
        exit={{ opacity: 0, x: 24 }}
        transition={{ duration: 0.32, ease: [0.32, 0.72, 0, 1] }}
        className="relative flex h-full w-[640px] max-w-[100vw] flex-col border-l border-[var(--color-border)] bg-[var(--color-card)] shadow-[var(--shadow-e3)]"
        role="dialog"
        aria-label={`切分预览：${doc.filename}`}
      >
      <div className="flex h-12 shrink-0 items-center justify-between border-b border-[var(--color-border)] px-4">
        <div className="min-w-0">
          <p className="truncate text-[14px] font-semibold text-[var(--color-text)]">{doc.filename}</p>
        </div>
        <button
          type="button"
          onClick={onClose}
          aria-label="关闭切分预览"
          className="btn-press rounded-[6px] p-1 text-[var(--color-text-muted)] hover:bg-[var(--color-subtle)] cursor-pointer"
        >
          <X className="h-4 w-4" />
        </button>
      </div>
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--color-border)] px-4 py-2.5 text-[12px]">
        <div className="relative flex-1 min-w-[180px]">
          <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-[var(--color-text-muted)]" />
          <input
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="文内搜索切片…"
            className="h-7 w-full rounded-[6px] border border-[var(--color-border)] pl-8 pr-2 text-[12px] focus:border-[var(--color-border-strong)] focus:outline-none"
          />
        </div>
        <div className="flex items-center gap-3 text-[var(--color-text-secondary)]">
          <label className="inline-flex items-center gap-1 cursor-pointer">
            <input
              type="checkbox"
              checked={showParentBoundary}
              onChange={(e) => setShowParentBoundary(e.target.checked)}
            />
            父块边界
          </label>
          <label className="inline-flex items-center gap-1 cursor-pointer">
            <input
              type="checkbox"
              checked={showEvBoundary}
              onChange={(e) => setShowEvBoundary(e.target.checked)}
            />
            句组边界
          </label>
          <span className="font-mono tabular-nums text-[var(--color-text-muted)]">
            {items.length}/{total}
          </span>
        </div>
      </div>

      <div ref={scrollRef} className="min-h-0 flex-1 overflow-y-auto px-4 py-3">
        {loading && items.length === 0 ? (
          <div className="space-y-2.5">
            <div className="skeleton h-20 w-full" />
            <div className="skeleton h-20 w-full" />
          </div>
        ) : items.length === 0 ? (
          <p className="py-10 text-center text-[13px] text-[var(--color-text-muted)]">无匹配切片</p>
        ) : (
          <div style={{ height: `${virtualizer.getTotalSize()}px`, position: "relative" }}>
            {virtualizer.getVirtualItems().map((vRow) => {
              const item = items[vRow.index];
              const prev = vRow.index > 0 ? items[vRow.index - 1] : null;
              const isNewParent = showParentBoundary && (!prev || prev.parent_id !== item.parent_id);
              return (
                <div
                  key={item.ev_id}
                  data-index={vRow.index}
                  ref={virtualizer.measureElement}
                  style={{
                    position: "absolute",
                    top: 0,
                    left: 0,
                    width: "100%",
                    transform: `translateY(${vRow.start}px)`,
                  }}
                  className="pb-2"
                >
                  {isNewParent && (
                    <div className="mb-1 flex items-center justify-between text-[11px] font-medium text-[var(--color-accent)]">
                      <span>父块 · {item.section_title || item.parent_id}</span>
                      {item.page_no != null && <span className="font-mono">P{item.page_no}</span>}
                    </div>
                  )}
                  <div
                    className={cn(
                      "flex gap-2.5 rounded-[7px] px-2.5 py-2",
                      vRow.index % 2 === 0 ? "bg-[var(--color-subtle)]/70" : "bg-[var(--color-card)]",
                      showEvBoundary && "border border-[var(--color-border)]",
                    )}
                  >
                    <span className="w-[104px] shrink-0 font-mono text-[11px] text-[var(--color-text-muted)]">
                      {item.ev_id}
                    </span>
                    <p className="min-w-0 flex-1 text-[13px] leading-[21px] text-[var(--color-text)] whitespace-pre-wrap">
                      {item.content}
                    </p>
                  </div>
                </div>
              );
            })}
          </div>
        )}
        {items.length < total && (
          <div className="py-3 text-center">
            <button
              type="button"
              disabled={loading}
              onClick={() => void loadPage(items.length, true)}
              className="btn-press rounded-[7px] border border-[var(--color-border)] bg-[var(--color-card)] px-3 py-1.5 text-[12px] text-[var(--color-text-secondary)] hover:text-[var(--color-text)] cursor-pointer disabled:opacity-50"
            >
              {loading ? "加载中…" : `加载更多（剩余 ${total - items.length}）`}
            </button>
          </div>
        )}
      </div>
      </m.div>
    </m.div>
  );
}
