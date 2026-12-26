import { Link } from "react-router-dom";
import { Trash2 } from "lucide-react";
import type { SessionSummaryItem } from "@/api/types";
import { formatRelativeTime } from "@/lib/format";
import { cn } from "@/lib/utils";

const DOT_COLORS = [
  { key: "SUPPORTED", color: "#059669" },
  { key: "REFUTED", color: "#e11d48" },
  { key: "CONFLICTING", color: "#d97706" },
  { key: "INSUFFICIENT", color: "#94a3b8" },
];

function VerdictDots({ item }: { item: SessionSummaryItem }) {
  const counts = item.summary_counts || {};
  const hasAnyCount = DOT_COLORS.some((d) => (counts[d.key] || 0) > 0);
  return (
    <span className="grid shrink-0 grid-cols-2 gap-[2px]" aria-hidden="true">
      {DOT_COLORS.map((d) => {
        const active = hasAnyCount
          ? (counts[d.key] || 0) > 0
          : item.latest_verdict === d.key ||
            (item.latest_verdict === "PARTIALLY_SUPPORTED" &&
              (d.key === "SUPPORTED" || d.key === "INSUFFICIENT"));
        return (
          <span
            key={d.key}
            className="h-[5px] w-[5px] rounded-full"
            style={{ backgroundColor: active ? d.color : "#e7e5e4" }}
          />
        );
      })}
    </span>
  );
}

interface SessionListItemProps {
  item: SessionSummaryItem;
  active: boolean;
  confirming: boolean;
  deleting?: boolean;
  onSelect: () => void;
  onRequestDelete: () => void;
  onCancelDelete: () => void;
  onConfirmDelete: () => void;
}

export function SessionListItem({
  item,
  active,
  confirming,
  deleting = false,
  onSelect,
  onRequestDelete,
  onCancelDelete,
  onConfirmDelete,
}: SessionListItemProps) {
  return (
    <li
      className={cn(
        "group relative flex items-center gap-1.5 rounded-[7px] px-2 py-1.5 text-[13px] transition-colors",
        active
          ? "bg-[var(--color-accent-soft)] text-[var(--color-text)] font-medium"
          : "text-[var(--color-text-secondary)] hover:bg-[var(--color-subtle)] hover:text-[var(--color-text)]",
      )}
    >
      <Link
        to={`/sessions/${item.session_id}`}
        onClick={onSelect}
        className="flex min-w-0 flex-1 items-center gap-2"
        title={item.title}
      >
        <VerdictDots item={item} />
        <span className="truncate flex-1">{item.title || "未命名对话"}</span>
        {!confirming && (
          <span className="flex shrink-0 items-center gap-1 text-[11px] text-[var(--color-text-muted)] tabular-nums group-hover:hidden group-focus-within:hidden">
            <span className="rounded bg-[var(--color-subtle)] px-1 py-0.2 text-[10px]">
              {item.turn_count}轮
            </span>
            <span>{formatRelativeTime(item.updated_at)}</span>
          </span>
        )}
      </Link>
      {confirming ? (
        <div className="flex shrink-0 items-center gap-1">
          <button
            type="button"
            disabled={deleting}
            onClick={onCancelDelete}
            className="rounded border border-[var(--color-border)] bg-white px-1.5 py-0.5 text-[11px] text-[var(--color-text-secondary)] hover:text-[var(--color-text)] cursor-pointer disabled:opacity-50"
          >
            取消
          </button>
          <button
            type="button"
            disabled={deleting}
            onClick={onConfirmDelete}
            className="rounded bg-[#be123c] px-1.5 py-0.5 text-[11px] text-white cursor-pointer disabled:opacity-50"
          >
            {deleting ? "…" : "确认"}
          </button>
        </div>
      ) : (
        <button
          type="button"
          aria-label={`删除会话：${item.title || "未命名对话"}`}
          onClick={(e) => {
            e.preventDefault();
            onRequestDelete();
          }}
          className="shrink-0 rounded p-0.5 text-[var(--color-text-muted)] opacity-0 group-hover:opacity-100 focus-visible:opacity-100 hover:bg-white hover:text-[#be123c] cursor-pointer"
        >
          <Trash2 className="h-3.5 w-3.5" />
        </button>
      )}
    </li>
  );
}
