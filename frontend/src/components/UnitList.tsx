import * as React from "react";
import { m } from "motion/react";
import { ChevronRight, Loader2, RefreshCw } from "lucide-react";
import type { LiveUnitState, SkippedSentence } from "@/api/types";
import { cn } from "@/lib/utils";
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "./ui/tooltip";
import { VerdictBadge } from "./ui/VerdictBadge";

function UnitStagePill({ u }: { u: LiveUnitState }) {
  if (u.stage === "done") {
    return (
      <m.div
        initial={{ opacity: 0, scale: 0.9 }}
        animate={{ opacity: 1, scale: 1 }}
        transition={{ duration: 0.2, ease: [0.23, 1, 0.32, 1] }}
      >
        <VerdictBadge verdict={u.verdict} compact />
      </m.div>
    );
  }
  if (u.stage === "rewriting_r2") {
    const bubble = (
      <span className="inline-flex items-center gap-1 rounded-[6px] border border-[#fcd34d] bg-[#fffbeb] px-2 py-0.5 text-[12px] text-[#b45309]">
        <RefreshCw className="h-3 w-3 ev-spin" />
        补检 · 第 2 轮
      </span>
    );
    if (!u.rewritten_query) return bubble;
    return (
      <Tooltip>
        <TooltipTrigger asChild>{bubble}</TooltipTrigger>
        <TooltipContent>
          <p className="text-[var(--color-text-muted)]">原查询：{u.original_query || u.item_text}</p>
          <p className="mt-1 font-medium text-[var(--color-text)]">改写：{u.rewritten_query}</p>
        </TooltipContent>
      </Tooltip>
    );
  }
  const label =
    u.stage === "retrieving_r1"
      ? "检索 · 第 1 轮"
      : u.stage === "verifying"
        ? "核查中"
        : "等待调度";
  return (
    <span className="inline-flex items-center gap-1 rounded-[6px] border border-[var(--color-border)] bg-[var(--color-subtle)] px-2 py-0.5 text-[12px] text-[var(--color-text-secondary)]">
      {u.stage !== "pending" && <Loader2 className="h-3 w-3 ev-spin" />}
      {label}
    </span>
  );
}

export function UnitList({
  units,
  skippedSentences,
}: {
  units: LiveUnitState[];
  skippedSentences: SkippedSentence[];
}) {
  const [showSkipped, setShowSkipped] = React.useState(false);
  if (units.length === 0 && skippedSentences.length === 0) return null;

  return (
    <TooltipProvider delayDuration={150}>
      <div className="space-y-2.5">
        {units.length > 0 && (
          <div className="space-y-2">
            {units.map((u, idx) => (
              <m.div
                key={u.item_id}
                initial={{ opacity: 0, y: 6 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{
                  duration: 0.22,
                  delay: Math.min(idx * 0.04, 0.24),
                  ease: [0.23, 1, 0.32, 1],
                }}
                className="flex items-start justify-between gap-3 rounded-[10px] border border-[var(--color-border)] bg-[var(--color-card)] px-3.5 py-2.5"
              >
                <div className="flex min-w-0 items-start gap-2.5">
                  <span className="mt-0.5 font-mono text-[11px] tabular-nums text-[var(--color-text-muted)]">
                    #{u.seq_no}
                  </span>
                  <div className="min-w-0">
                    <p className="text-[14px] leading-[22px] text-[var(--color-text)]">
                      {u.item_text}
                    </p>
                    {u.rerank_top_score != null && (
                      <p className="mt-0.5 font-mono text-[11px] tabular-nums text-[var(--color-text-muted)]">
                        最高相关性 {u.rerank_top_score.toFixed(3)}
                      </p>
                    )}
                  </div>
                </div>
                <div className="shrink-0">
                  <UnitStagePill u={u} />
                </div>
              </m.div>
            ))}
          </div>
        )}

        {skippedSentences.length > 0 && (
          <div className="rounded-[8px] border border-[var(--color-border)] bg-[var(--color-subtle)]/70 px-3 py-2">
            <button
              type="button"
              onClick={() => setShowSkipped((v) => !v)}
              className="flex items-center gap-1 text-[12px] text-[var(--color-text-secondary)] hover:text-[var(--color-text)] cursor-pointer"
            >
              <ChevronRight
                className={cn("h-3.5 w-3.5 transition-transform duration-150", showSkipped && "rotate-90")}
              />
              已跳过 {skippedSentences.length} 句（主观表述）
            </button>
            {showSkipped && (
              <ul className="mt-2 space-y-1 pl-5 text-[12px] text-[var(--color-text-secondary)] list-disc">
                {skippedSentences.map((s, i) => (
                  <li key={i}>
                    <span>{s.text}</span>
                    {s.reason && (
                      <span className="ml-1 text-[var(--color-text-muted)]">（{s.reason}）</span>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
      </div>
    </TooltipProvider>
  );
}
