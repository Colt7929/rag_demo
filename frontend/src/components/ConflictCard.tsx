import * as React from "react";
import { Calendar, ChevronDown, ChevronUp } from "lucide-react";
import type { DocStanceItem } from "@/api/types";
import { cn } from "@/lib/utils";
import { CONFLICT_TYPE_LABEL, STANCE_LABEL } from "@/lib/verdict";

interface ConflictCardProps {
  verdict?: string | null;
  conflictType?: string | null;
  conflictPoint?: string | null;
  stances: DocStanceItem[];
  onInspectStance: (stance: DocStanceItem) => void;
}

function stanceTone(stance: DocStanceItem["stance"]) {
  if (stance === "SUPPORTS") return "text-[#047857] bg-[#ecfdf5] border-[#a7f3d0]";
  if (stance === "REFUTES") return "text-[#be123c] bg-[#fff1f2] border-[#fecdd3]";
  return "text-[#475569] bg-[#f1f5f9] border-[#cbd5e1]";
}

function formatStanceOption(s: DocStanceItem): string {
  const loc = s.page_no
    ? `第${s.page_no}页`
    : s.ev_id
      ? s.ev_id.slice(-6)
      : null;
  return [
    s.doc_name,
    s.doc_version || null,
    loc,
    s.cite_index != null ? `[${s.cite_index}]` : null,
  ]
    .filter(Boolean)
    .join(" · ");
}

export function ConflictCard({
  verdict,
  conflictType,
  conflictPoint,
  stances,
  onInspectStance,
}: ConflictCardProps) {
  const [idxA, setIdxA] = React.useState(0);
  const [idxB, setIdxB] = React.useState(Math.min(1, Math.max(0, stances.length - 1)));
  const [expanded, setExpanded] = React.useState<Record<string, boolean>>({});

  React.useEffect(() => {
    setIdxA(0);
    setIdxB(Math.min(1, Math.max(0, stances.length - 1)));
  }, [stances.length]);

  const datedDocs = stances
    .filter((s) => Boolean(s.effective_date))
    .sort((a, b) => String(a.effective_date).localeCompare(String(b.effective_date)));
  const isConflict =
    verdict === "CONFLICTING" || Boolean(conflictType) || Boolean(conflictPoint);
  const showTimeline = isConflict && datedDocs.length >= 2;
  const docA = stances[idxA] ?? stances[0];
  const docB = stances[idxB] ?? stances[1];
  const typeLabel = conflictType ? CONFLICT_TYPE_LABEL[conflictType] || conflictType : null;
  const pair =
    stances.length >= 2
      ? ([docA, docB].filter(Boolean) as DocStanceItem[])
      : ([docA].filter(Boolean) as DocStanceItem[]);

  return (
    <div
      className={cn(
        "mt-3 rounded-[10px] border p-3.5",
        isConflict
          ? "border-[#fcd34d] bg-[#fffbeb]/60"
          : "border-[var(--color-border)] bg-[var(--color-subtle)]/50",
      )}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2 min-w-0">
          {typeLabel && (
            <span className="rounded-[5px] border border-[#fcd34d] bg-[#fffbeb] px-1.5 py-0.5 text-[12px] font-medium text-[#b45309]">
              {typeLabel}
            </span>
          )}
          {conflictPoint && (
            <p className="text-[13px] font-medium text-[var(--color-text)]">
              分歧点：{conflictPoint}
            </p>
          )}
        </div>
        {stances.length >= 3 && (
          <div className="flex flex-wrap items-center gap-2 text-[12px]">
            <label className="flex items-center gap-1 text-[var(--color-text-secondary)]">
              文档 A
              <select
                aria-label="选择文档 A"
                value={idxA}
                onChange={(e) => setIdxA(Number(e.target.value))}
                className="rounded-[6px] border border-[var(--color-border-strong)] bg-white px-1.5 py-0.5 text-[12px] text-[var(--color-text)]"
              >
                {stances.map((s, i) => (
                  <option key={`${s.doc_id}-${s.ev_id}-a`} value={i}>
                    {formatStanceOption(s)}
                  </option>
                ))}
              </select>
            </label>
            <label className="flex items-center gap-1 text-[var(--color-text-secondary)]">
              文档 B
              <select
                aria-label="选择文档 B"
                value={idxB}
                onChange={(e) => setIdxB(Number(e.target.value))}
                className="rounded-[6px] border border-[var(--color-border-strong)] bg-white px-1.5 py-0.5 text-[12px] text-[var(--color-text)]"
              >
                {stances.map((s, i) => (
                  <option key={`${s.doc_id}-${s.ev_id}-b`} value={i}>
                    {formatStanceOption(s)}
                  </option>
                ))}
              </select>
            </label>
          </div>
        )}
      </div>

      {showTimeline && (
        <div
          data-testid="conflict-timeline"
          className="mt-2.5 flex items-center gap-2 overflow-x-auto rounded-[6px] border border-[#fde68a] bg-white/80 px-2.5 py-1.5 text-[12px]"
        >
          <Calendar className="h-3.5 w-3.5 shrink-0 text-[#b45309]" aria-hidden="true" />
          {datedDocs.map((d, i) => (
            <React.Fragment key={`${d.doc_id}-${d.ev_id}-tl`}>
              {i > 0 && <span className="h-px w-5 shrink-0 bg-[#fcd34d]" aria-hidden="true" />}
              <span className="whitespace-nowrap font-mono text-[11px] tabular-nums text-[var(--color-text-secondary)]">
                {d.effective_date}
                <span className="ml-1 font-sans text-[var(--color-text)]">{d.doc_name}</span>
              </span>
            </React.Fragment>
          ))}
        </div>
      )}

      <div className={cn("mt-3 grid gap-2.5", pair.length >= 2 ? "sm:grid-cols-2" : "grid-cols-1")}>
        {pair.map((s, idx) => {
          const key = `${s.doc_id}-${s.ev_id}-${idx}`;
          const isOpen = Boolean(expanded[key]);
          return (
            <div
              key={key}
              className="rounded-[8px] border border-[var(--color-border)] bg-[var(--color-card)] p-2.5"
            >
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0">
                  <p className="truncate text-[13px] font-medium text-[var(--color-text)]">
                    {s.doc_name}
                    {s.doc_deleted && (
                      <span className="ml-1 text-[11px] text-[var(--color-text-muted)]">（已删）</span>
                    )}
                  </p>
                  <p className="text-[11px] text-[var(--color-text-muted)] tabular-nums">
                    {[s.doc_version, s.effective_date, s.page_no ? `P${s.page_no}` : null]
                      .filter(Boolean)
                      .join(" · ") || s.ev_id}
                  </p>
                </div>
                <span
                  className={cn(
                    "shrink-0 rounded-[5px] border px-1.5 py-0.5 text-[11px] font-medium",
                    stanceTone(s.stance),
                  )}
                >
                  {STANCE_LABEL[s.stance] || s.stance}
                </span>
              </div>
              <button
                type="button"
                onClick={() => onInspectStance(s)}
                className={cn(
                  "btn-press mt-2 block w-full rounded-[6px] bg-[var(--color-subtle)] px-2 py-1.5 text-left text-[13px] leading-[20px] text-[var(--color-text)] hover:bg-[var(--color-hl-end)]/60 cursor-pointer",
                  !isOpen && "line-clamp-3",
                )}
              >
                {s.excerpt}
              </button>
              {s.excerpt.length > 75 && (
                <button
                  type="button"
                  onClick={() => setExpanded((m) => ({ ...m, [key]: !m[key] }))}
                  className="mt-1 inline-flex items-center gap-0.5 text-[12px] text-[var(--color-text-muted)] hover:text-[var(--color-text)] cursor-pointer"
                >
                  {isOpen ? (
                    <>收起摘录 <ChevronUp className="h-3 w-3" /></>
                  ) : (
                    <>展开全文 <ChevronDown className="h-3 w-3" /></>
                  )}
                </button>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}
