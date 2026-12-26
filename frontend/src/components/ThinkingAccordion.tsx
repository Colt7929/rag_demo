import * as React from "react";
import { AlertTriangle, Check, ChevronRight, ListTree, Loader2, Sparkles } from "lucide-react";
import type { DocStanceItem, LiveUnitState, SkippedSentence } from "@/api/types";
import { formatCost, formatDuration } from "@/lib/format";
import { cn } from "@/lib/utils";
import { getIntentLabel } from "@/lib/verdict";
import type { AuditStage, RunStatus } from "@/stores/verifyStore";
import { ConflictCard } from "./ConflictCard";
import { VerdictBadge } from "./ui/VerdictBadge";

const AUDIT_TEXT: Record<string, string> = {
  synthesizing: "正在整合核查结论",
  hard_auditing: "正在执行引用硬校验",
  faithfulness_checking: "正在复核结论忠实度",
  revising: "正在定向修订草稿",
};

const STEPS = [
  { key: "gate", label: "门控" },
  { key: "decompose", label: "拆解" },
  { key: "retrieve", label: "检索/改写" },
  { key: "verify", label: "核查" },
  { key: "audit", label: "引用校验" },
];

function computeStepIdx(
  status: RunStatus,
  intent: string | null,
  units: LiveUnitState[],
  auditStage: AuditStage,
): number {
  if (status === "COMPLETED") return 5;
  if (auditStage) return 4;
  if (units.some((u) => u.stage === "verifying" || u.stage === "done")) return 3;
  if (units.some((u) => u.stage === "retrieving_r1" || u.stage === "rewriting_r2")) return 2;
  if (units.length > 0) return 2;
  if (intent) return 1;
  return 0;
}
interface ThinkingAccordionProps {
  status: RunStatus;
  routedIntent: string | null;
  units: LiveUnitState[];
  skippedSentences: SkippedSentence[];
  auditStage: AuditStage;
  auditPassed: boolean | null;
  revisionCount: number;
  docCount: number;
  totalLatencyMs: number | null;
  totalTokens: number;
  estimatedCostCny: number;
  startedAtMs: number | null;
  stepCount: number;
  llmCallCount: number;
  onInspectStance: (s: DocStanceItem) => void;
  onOpenTrace: () => void;
}

function buildSummaryChip(p: {
  status: RunStatus;
  isChitchat: boolean;
  docCount: number;
  totalLatencyMs: number | null;
  unitCount: number;
  auditPassed: boolean | null;
}): string {
  if (p.status === "CANCELLED") {
    const parts: string[] = [];
    if (p.totalLatencyMs != null) parts.push(formatDuration(p.totalLatencyMs));
    if (p.unitCount > 0) parts.push(`${p.unitCount} 项已处理`);
    return parts.length > 0 ? `已中止核查（${parts.join(" · ")}）` : "已中止核查";
  }
  if (p.status === "TIMED_OUT") {
    const parts: string[] = [];
    if (p.totalLatencyMs != null) parts.push(formatDuration(p.totalLatencyMs));
    if (p.unitCount > 0) parts.push(`${p.unitCount} 项已处理`);
    return parts.length > 0 ? `核查超时（${parts.join(" · ")}）` : "核查超时";
  }
  if (p.status === "FAILED") {
    const dur = p.totalLatencyMs != null ? `（${formatDuration(p.totalLatencyMs)}）` : "";
    return `核查未完成${dur}`;
  }
  if (p.isChitchat) {
    const dur = p.totalLatencyMs != null ? `（${formatDuration(p.totalLatencyMs)}）` : "";
    return `已识别为日常对话${dur}`;
  }
  const head = p.docCount > 0 ? `已思考并核查 ${p.docCount} 份文档` : "已思考并完成核查";
  const parts: string[] = [];
  if (p.totalLatencyMs != null) parts.push(formatDuration(p.totalLatencyMs));
  if (p.unitCount > 0) parts.push(`${p.unitCount} 项核查`);
  if (p.auditPassed === true) parts.push("引用校验通过");
  else if (p.auditPassed === false) parts.push("引用校验告警");
  return parts.length > 0 ? `${head}（${parts.join(" · ")}）` : head;
}

function buildLiveTicker(p: {
  docCount: number;
  units: LiveUnitState[];
  auditStage: AuditStage;
  routedIntent: string | null;
}): string {
  if (p.auditStage && AUDIT_TEXT[p.auditStage]) return `${AUDIT_TEXT[p.auditStage]}…`;
  if (p.routedIntent === "CHITCHAT") return "日常对话，无需检索文档…";
  const total = p.units.length;
  const done = p.units.filter((u) => u.stage === "done").length;
  const progress = total > 0 ? ` (${done}/${total})` : "";
  if (p.docCount > 0) return `正在跨 ${p.docCount} 份文档检索与交叉核对${progress}…`;
  return total > 0 ? `正在检索与交叉核对${progress}…` : "正在分析问题意图与拆解核查项…";
}
export function ThinkingAccordion(props: ThinkingAccordionProps) {
  const {
    status,
    routedIntent,
    units,
    skippedSentences,
    auditStage,
    auditPassed,
    revisionCount,
    docCount,
    totalLatencyMs,
    totalTokens,
    estimatedCostCny,
    startedAtMs,
    stepCount,
    llmCallCount,
    onInspectStance,
    onOpenTrace,
  } = props;
  const isRunning = status === "RUNNING" || status === "STARTING";
  const isChitchat = routedIntent === "CHITCHAT";
  const [expanded, setExpanded] = React.useState(isRunning);
  const prevRunningRef = React.useRef(isRunning);
  const [elapsedMs, setElapsedMs] = React.useState(0);

  React.useEffect(() => {
    if (prevRunningRef.current && !isRunning) {
      setExpanded(false);
    } else if (!prevRunningRef.current && isRunning) {
      setExpanded(true);
    }
    prevRunningRef.current = isRunning;
  }, [isRunning]);

  React.useEffect(() => {
    if (!isRunning) return;
    const base = startedAtMs ?? Date.now();
    const tick = () => setElapsedMs(Date.now() - base);
    tick();
    const t = setInterval(tick, 200);
    return () => clearInterval(t);
  }, [isRunning, startedAtMs]);

  const activeIdx = computeStepIdx(status, routedIntent, units, auditStage);
  const ticker = buildLiveTicker({ docCount, units, auditStage, routedIntent });
  const chipText = buildSummaryChip({
    status,
    isChitchat,
    docCount,
    totalLatencyMs,
    unitCount: units.length,
    auditPassed,
  });
  return (
    <div className="space-y-2" data-testid="thinking-accordion">
      <button
        type="button"
        aria-expanded={expanded}
        onClick={() => setExpanded((v) => !v)}
        className={cn(
          "btn-press inline-flex max-w-full items-center gap-1.5 rounded-full px-3 py-1 text-[12.5px] cursor-pointer transition-colors",
          isRunning
            ? "bg-[var(--color-accent-soft)]/70 text-[var(--color-accent)] border border-[var(--color-partial-border)]"
            : "bg-[var(--color-subtle)] text-[var(--color-text-secondary)] border border-[var(--color-border)] hover:border-[var(--color-border-strong)] hover:text-[var(--color-text)]",
        )}
      >
        {isRunning ? (
          <Loader2 className="h-3.5 w-3.5 shrink-0 ev-spin" aria-hidden="true" />
        ) : (
          <Sparkles className="h-3.5 w-3.5 shrink-0 text-[var(--color-accent)]" aria-hidden="true" />
        )}
        <span className={cn("truncate", isRunning && "ev-ticker-shimmer font-medium")}>
          {isRunning ? ticker : chipText}
        </span>
        {isRunning && (
          <span className="shrink-0 font-mono text-[11px] tabular-nums text-[var(--color-text-muted)]">
            {formatDuration(elapsedMs)}
          </span>
        )}
        <ChevronRight
          className={cn(
            "h-3.5 w-3.5 shrink-0 text-[var(--color-text-muted)] transition-transform duration-200",
            expanded && "rotate-90",
          )}
          aria-hidden="true"
        />
      </button>

      {expanded && (
        <div
          data-testid="thinking-details"
          className="ml-2 border-l border-[var(--color-border-strong)] pl-4 py-1 space-y-3 text-[12.5px] ev-page-enter"
        >
          {!isChitchat && (
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
              {STEPS.map((st, i) => {
                const done = i < activeIdx || status === "COMPLETED";
                const cur = !done && i === activeIdx && isRunning;
                return (
                  <span
                    key={st.key}
                    className={cn(
                      "inline-flex items-center gap-1 whitespace-nowrap",
                      done
                        ? "text-[#047857]"
                        : cur
                          ? "font-medium text-[var(--color-accent)]"
                          : "text-[var(--color-text-muted)]",
                    )}
                  >
                    {done ? (
                      <Check className="h-3 w-3" aria-hidden="true" />
                    ) : cur ? (
                      <Loader2 className="h-3 w-3 ev-spin" aria-hidden="true" />
                    ) : (
                      <span className="h-1.5 w-1.5 rounded-full bg-current" aria-hidden="true" />
                    )}
                    {st.label}
                  </span>
                );
              })}
            </div>
          )}
          {(routedIntent || status === "COMPLETED") && (
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1 font-mono text-[11.5px] tabular-nums text-[var(--color-text-muted)]">
              {routedIntent && (
                <span className="font-sans rounded bg-[var(--color-subtle)] px-1.5 py-0.5 text-[11px] text-[var(--color-text-secondary)]">
                  {getIntentLabel(routedIntent)}
                </span>
              )}
              {totalLatencyMs != null && <span>耗时 {formatDuration(totalLatencyMs)}</span>}
              {totalTokens > 0 && <span>Token {totalTokens}</span>}
              {estimatedCostCny > 0 && <span>估算 {formatCost(estimatedCostCny)}</span>}
              {revisionCount > 0 && <span>修订 {revisionCount} 次</span>}
              {auditPassed === false && (
                <span className="inline-flex items-center gap-1 font-sans text-[#b45309]">
                  <AlertTriangle className="h-3 w-3" aria-hidden="true" /> 引用校验存在告警
                </span>
              )}
            </div>
          )}

          {skippedSentences.length > 0 && (
            <div className="rounded-[8px] border border-[var(--color-border)] bg-[var(--color-subtle)]/70 px-3 py-2 text-[12px] text-[var(--color-text-secondary)]">
              <p className="font-medium text-[var(--color-text)]">跳过非核查语句（{skippedSentences.length}）</p>
              <ul className="mt-1 list-disc pl-4 space-y-0.5">
                {skippedSentences.map((s, i) => (
                  <li key={`${i}-${s.text.slice(0, 12)}`}>
                    {s.text}{s.reason ? `（${s.reason}）` : ""}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {units.length > 0 && (
            <div className="space-y-2">
              {units.map((u) => (
                <div
                  key={u.item_id}
                  className="rounded-[8px] border border-[var(--color-border)] bg-[var(--color-card)] px-3 py-2"
                >
                  <div className="flex items-start justify-between gap-2">
                    <span className="text-[13px] leading-[19px] text-[var(--color-text)]">
                      {u.seq_no}. {u.item_text}
                    </span>
                    {u.stage === "done" && u.verdict ? (
                      <VerdictBadge verdict={u.verdict} compact className="shrink-0" />
                    ) : (
                      <span className="shrink-0 text-[11px] text-[var(--color-text-muted)]">
                        {u.stage === "rewriting_r2" ? "补检改写中" : u.stage === "verifying" ? "核查中" : u.stage === "retrieving_r1" ? "检索中" : "待处理"}
                      </span>
                    )}
                  </div>
                  {u.rationale && (
                    <p className="mt-1 text-[12px] leading-[18px] text-[var(--color-text-secondary)]">
                      {u.rationale}
                    </p>
                  )}
                  {u.rewritten_query && (
                    <p className="mt-1 text-[11px] text-[var(--color-text-muted)]">
                      补检改写：<span className="font-mono">{u.rewritten_query}</span>
                    </p>
                  )}
                  {Array.isArray(u.doc_stances) && u.doc_stances.length > 0 && (
                    <ConflictCard
                      verdict={u.verdict}
                      conflictType={u.conflict_type}
                      conflictPoint={u.conflict_point}
                      stances={u.doc_stances}
                      onInspectStance={onInspectStance}
                    />
                  )}
                </div>
              ))}
            </div>
          )}

          {status === "COMPLETED" && (
            <button
              type="button"
              onClick={onOpenTrace}
              className="btn-press inline-flex items-center gap-1 text-[12px] font-medium text-[var(--color-accent)] hover:text-[var(--color-accent-hover)] cursor-pointer tabular-nums"
            >
              <ListTree className="h-3.5 w-3.5" aria-hidden="true" />
              在右侧查看轨迹瀑布图（{stepCount} 步 · {llmCallCount} 次模型调用） →
            </button>
          )}
        </div>
      )}
    </div>
  );
}
