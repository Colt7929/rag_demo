import * as React from "react";
import type { CitationSnapshot } from "@/api/types";
import { cn } from "@/lib/utils";
import { Popover, PopoverContent, PopoverTrigger } from "./ui/popover";

interface CiteBadgeProps {
  citeIndex: number;
  citation: CitationSnapshot;
  active?: boolean;
  onOpen: (citation: CitationSnapshot) => void;
}

export function CiteBadge({ citeIndex, citation, active = false, onOpen }: CiteBadgeProps) {
  const [open, setOpen] = React.useState(false);
  const openTimer = React.useRef<ReturnType<typeof setTimeout> | null>(null);
  const closeTimer = React.useRef<ReturnType<typeof setTimeout> | null>(null);

  const clearTimers = () => {
    if (openTimer.current) clearTimeout(openTimer.current);
    if (closeTimer.current) clearTimeout(closeTimer.current);
    openTimer.current = null;
    closeTimer.current = null;
  };

  React.useEffect(() => clearTimers, []);

  const handleEnter = () => {
    if (closeTimer.current) {
      clearTimeout(closeTimer.current);
      closeTimer.current = null;
    }
    openTimer.current = setTimeout(() => setOpen(true), 150);
  };

  const handleLeave = () => {
    if (openTimer.current) {
      clearTimeout(openTimer.current);
      openTimer.current = null;
    }
    closeTimer.current = setTimeout(() => setOpen(false), 120);
  };

  const closeAndOpen = () => {
    clearTimers();
    setOpen(false);
    onOpen(citation);
  };

  const invalid = citation.hard_audit_passed === false;
  const deleted = citation.doc_deleted === true;
  const locationParts = [citation.section_title, citation.page_no ? `第 ${citation.page_no} 页` : null]
    .filter(Boolean)
    .join(" · ");

  return (
    <Popover
      open={open}
      onOpenChange={(next) => {
        if (!next) setOpen(false);
      }}
    >
      <PopoverTrigger asChild>
        <button
          type="button"
          data-cite-index={citeIndex}
          onMouseEnter={handleEnter}
          onMouseLeave={handleLeave}
          onPointerDown={clearTimers}
          onClick={closeAndOpen}
          aria-label={`引用 ${citeIndex}：${citation.doc_name}${deleted ? "（原文档已删除）" : ""}${invalid ? "（校验未通过）" : ""}`}
          className={cn(
            "btn-press mx-0.5 inline-flex h-[18px] min-w-[18px] items-center justify-center rounded-[5px] px-1 align-super font-mono text-[11px] leading-none tabular-nums cursor-pointer",
            active
              ? "bg-[var(--color-text)] text-white"
              : invalid
                ? "border border-dashed border-[#be123c] bg-[#fff1f2] text-[#be123c]"
                : deleted
                  ? "border border-[var(--color-border)] bg-[var(--color-subtle)] text-[var(--color-text-muted)] line-through"
                  : "border border-[var(--color-border)] bg-[var(--color-subtle)] text-[var(--color-text-secondary)] hover:border-[var(--color-border-strong)] hover:text-[var(--color-text)]",
          )}
        >
          {citeIndex}
        </button>
      </PopoverTrigger>
      <PopoverContent
        onMouseEnter={handleEnter}
        onMouseLeave={handleLeave}
        onOpenAutoFocus={(e) => e.preventDefault()}
        className="w-[320px] p-3"
      >
        <div className="flex items-start justify-between gap-2">
          <div className="min-w-0">
            <p className="truncate text-[13px] font-semibold text-[var(--color-text)]">
              {citation.doc_name}
            </p>
            <p className="mt-0.5 text-[12px] text-[var(--color-text-muted)]">
              {[citation.doc_version, locationParts].filter(Boolean).join(" · ") || citation.ev_id}
            </p>
          </div>
          <span className="font-mono text-[11px] text-[var(--color-text-muted)] shrink-0">
            [{citeIndex}]
          </span>
        </div>
        {deleted && (
          <p className="mt-2 rounded-[6px] bg-[var(--color-subtle)] px-2 py-1 text-[12px] text-[var(--color-text-secondary)]">
            原文档已删除，当前展示引用快照。
          </p>
        )}
        {invalid && (
          <p className="mt-2 rounded-[6px] bg-[#fff1f2] px-2 py-1 text-[12px] text-[#be123c]">
            硬校验未通过，请谨慎核对原文。
          </p>
        )}
        <p className="mt-2 line-clamp-3 rounded-[6px] bg-[var(--color-hl-end)]/70 px-2 py-1.5 text-[13px] leading-[20px] text-[var(--color-text)]">
          {citation.excerpt}
        </p>
        <button
          type="button"
          onPointerDown={clearTimers}
          onClick={closeAndOpen}
          className="btn-press mt-2.5 text-[12px] font-medium text-[var(--color-accent)] hover:text-[var(--color-accent-hover)] cursor-pointer"
        >
          在原文中查看 →
        </button>
      </PopoverContent>
    </Popover>
  );
}
