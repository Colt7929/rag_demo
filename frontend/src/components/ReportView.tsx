import * as React from "react";
import { m } from "motion/react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { AlertTriangle, Check, ChevronRight, ListTree } from "lucide-react";
import type { CitationSnapshot, DocStanceItem, LiveUnitState } from "@/api/types";
import { formatCost, formatDuration } from "@/lib/format";
import { cn } from "@/lib/utils";
import { getVerdictMeta } from "@/lib/verdict";
import { CiteBadge } from "./CiteBadge";
import { ConflictCard } from "./ConflictCard";
import { VerdictBadge } from "./ui/VerdictBadge";

const CITE_TOKEN_RE = /\[\[cite:(\d+)\]\]/g;

function renderTextWithCitations(
  text: string,
  citeMap: Map<number, CitationSnapshot>,
  activeCiteIndex: number | null,
  onOpenCite: (c: CitationSnapshot) => void,
): React.ReactNode {
  const parts: React.ReactNode[] = [];
  let last = 0;
  let m: RegExpExecArray | null;
  CITE_TOKEN_RE.lastIndex = 0;
  while ((m = CITE_TOKEN_RE.exec(text)) !== null) {
    if (m.index > last) parts.push(text.slice(last, m.index));
    const idx = Number(m[1]);
    const c = citeMap.get(idx);
    if (c) {
      parts.push(
        <CiteBadge
          key={`${idx}-${m.index}`}
          citeIndex={idx}
          citation={c}
          active={activeCiteIndex === idx}
          onOpen={onOpenCite}
        />,
      );
    } else {
      parts.push(m[0]);
    }
    last = m.index + m[0].length;
  }
  if (last < text.length) parts.push(text.slice(last));
  return parts.length > 0 ? parts : text;
}

function transformChildren(
  children: React.ReactNode,
  citeMap: Map<number, CitationSnapshot>,
  activeCiteIndex: number | null,
  onOpenCite: (c: CitationSnapshot) => void,
): React.ReactNode {
  return React.Children.map(children, (child) => {
    if (typeof child === "string") {
      return renderTextWithCitations(child, citeMap, activeCiteIndex, onOpenCite);
    }
    return child;
  });
}

interface CiteCtxValue {
  citeMap: Map<number, CitationSnapshot>;
  activeCiteIndex: number | null;
  onOpenCite: (c: CitationSnapshot) => void;
}
const CiteCtx = React.createContext<CiteCtxValue | null>(null);

function makeMdTag<K extends "p" | "li" | "td" | "th" | "blockquote" | "strong" | "em" | "h1" | "h2" | "h3" | "h4">(Tag: K) {
  const Comp = ({ children }: { children?: React.ReactNode }) => {
    const ctx = React.useContext(CiteCtx);
    const content = ctx
      ? transformChildren(children, ctx.citeMap, ctx.activeCiteIndex, ctx.onOpenCite)
      : children;
    return React.createElement(Tag, null, content);
  };
  Comp.displayName = `Md_${Tag}`;
  return Comp;
}

const MD_COMPONENTS = {
  p: makeMdTag("p"),
  li: makeMdTag("li"),
  td: makeMdTag("td"),
  th: makeMdTag("th"),
  blockquote: makeMdTag("blockquote"),
  strong: makeMdTag("strong"),
  em: makeMdTag("em"),
  h1: makeMdTag("h1"),
  h2: makeMdTag("h2"),
  h3: makeMdTag("h3"),
  h4: makeMdTag("h4"),
};

const AnswerMarkdown = React.memo(function AnswerMarkdown({
  content,
  citations,
  activeCiteIndex,
  onOpenCite,
}: {
  content: string;
  citations: CitationSnapshot[];
  activeCiteIndex: number | null;
  onOpenCite: (c: CitationSnapshot) => void;
}) {
  const citeMap = React.useMemo(() => {
    const map = new Map<number, CitationSnapshot>();
    for (const c of citations) map.set(c.cite_index, c);
    return map;
  }, [citations]);

  const ctxVal = React.useMemo(
    () => ({ citeMap, activeCiteIndex, onOpenCite }),
    [citeMap, activeCiteIndex, onOpenCite],
  );

  return (
    <CiteCtx.Provider value={ctxVal}>
      <div className="space-y-3 text-[16px] leading-[28px] text-[var(--color-text)] [&_ul]:list-disc [&_ul]:pl-5 [&_ol]:list-decimal [&_ol]:pl-5 [&_h2]:mt-4 [&_h2]:text-[17px] [&_h2]:font-semibold [&_h3]:mt-3 [&_h3]:font-semibold [&_table]:w-full [&_table]:border-collapse [&_th]:border [&_th]:border-[var(--color-border)] [&_th]:bg-[var(--color-subtle)] [&_th]:px-2 [&_th]:py-1 [&_td]:border [&_td]:border-[var(--color-border)] [&_td]:px-2 [&_td]:py-1">
        <ReactMarkdown remarkPlugins={[remarkGfm]} components={MD_COMPONENTS}>
          {content}
        </ReactMarkdown>
      </div>
    </CiteCtx.Provider>
  );
});

interface ReportViewProps {
  overallVerdict: string | null;
  finalAnswer: string;
  citations: CitationSnapshot[];
  units: LiveUnitState[];
  summaryCounts: Record<string, number>;
  auditPassed: boolean | null;
  revisionCount: number;
  totalLatencyMs: number | null;
  totalTokens: number;
  estimatedCostCny: number;
  stepCount: number;
  llmCallCount: number;
  activeCiteIndex: number | null;
  onOpenCite: (c: CitationSnapshot) => void;
  onInspectStance: (s: DocStanceItem) => void;
  onOpenTrace: () => void;
}

const SEG_ORDER = [
  { key: "CONFLICTING", label: "冲突", color: "#d97706" },
  { key: "REFUTED", label: "反驳", color: "#e11d48" },
  { key: "SUPPORTED", label: "支持", color: "#059669" },
  { key: "INSUFFICIENT", label: "不足", color: "#64748b" },
];

export function ReportView(props: ReportViewProps) {
  const {
    overallVerdict,
    finalAnswer,
    citations,
    units,
    summaryCounts,
    auditPassed,
    revisionCount,
    totalLatencyMs,
    totalTokens,
    estimatedCostCny,
    stepCount,
    llmCallCount,
    activeCiteIndex,
    onOpenCite,
    onInspectStance,
    onOpenTrace,
  } = props;
  const [openCards, setOpenCards] = React.useState<Record<string, boolean>>({});
  const isExpanded = (u: LiveUnitState) => {
    if (u.item_id in openCards) return openCards[u.item_id];
    return u.verdict === "CONFLICTING" || u.verdict === "REFUTED";
  };

  const segTotal = SEG_ORDER.reduce((acc, s) => acc + (summaryCounts[s.key] || 0), 0);
  const verdictMeta = getVerdictMeta(overallVerdict);

  return (
    <m.div
      initial={{ opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.28, ease: [0.23, 1, 0.32, 1] }}
      className="space-y-6"
    >
      <section className="rounded-[12px] border border-[var(--color-border)] bg-[var(--color-card)] p-4 shadow-[var(--shadow-e1)]">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <VerdictBadge verdict={overallVerdict} />
            {verdictMeta.description && (
              <span className="text-[13px] text-[var(--color-text-secondary)]">
                {verdictMeta.description}
              </span>
            )}
          </div>
          <span
            className={cn(
              "inline-flex items-center gap-1 text-[12px] tabular-nums",
              auditPassed === false ? "text-[#b45309]" : "text-[var(--color-text-secondary)]",
            )}
          >
            {auditPassed === false ? (
              <AlertTriangle className="h-3.5 w-3.5 text-[#b45309]" aria-hidden="true" />
            ) : (
              <Check className="h-3.5 w-3.5 text-[#047857]" aria-hidden="true" />
            )}
            {auditPassed === false ? "引用校验存在告警" : "引用校验通过"} · {revisionCount} 次修订
          </span>
        </div>

        {segTotal > 0 && (
          <div className="mt-3 space-y-1.5">
            <m.div
              initial={{ scaleX: 0 }}
              animate={{ scaleX: 1 }}
              transition={{ duration: 0.42, ease: [0.23, 1, 0.32, 1] }}
              className="flex h-2 w-full overflow-hidden rounded-full bg-[var(--color-subtle)] origin-left"
            >
              {SEG_ORDER.filter((s) => (summaryCounts[s.key] || 0) > 0).map((s) => (
                <div
                  key={s.key}
                  className="h-full"
                  style={{
                    width: `${((summaryCounts[s.key] || 0) / segTotal) * 100}%`,
                    backgroundColor: s.color,
                  }}
                />
              ))}
            </m.div>
            <p className="text-[12px] text-[var(--color-text-secondary)] tabular-nums">
              {SEG_ORDER.filter((s) => (summaryCounts[s.key] || 0) > 0)
                .map((s) => `${summaryCounts[s.key]} ${s.label}`)
                .join(" · ")}
            </p>
          </div>
        )}

        <div className="mt-3 flex flex-wrap items-center gap-4 border-t border-[var(--color-border)] pt-2.5 font-mono text-[12px] tabular-nums text-[var(--color-text-muted)]">
          <span>耗时 {formatDuration(totalLatencyMs)}</span>
          <span>Token {totalTokens}</span>
          <span>估算 {formatCost(estimatedCostCny)}</span>
        </div>
      </section>

      <section className="rounded-[12px] border border-[var(--color-border)] bg-[var(--color-card)] p-5 shadow-[var(--shadow-e1)]">
        <AnswerMarkdown
          content={finalAnswer}
          citations={citations}
          activeCiteIndex={activeCiteIndex}
          onOpenCite={onOpenCite}
        />
      </section>

      {units.length > 0 && (
        <section className="space-y-2.5">
          <h2 className="text-[15px] font-semibold text-[var(--color-text)]">
            核查单元明细（{units.length}）
          </h2>
          {units.map((u) => {
            const expanded = isExpanded(u);
            const hasStances = Array.isArray(u.doc_stances) && u.doc_stances.length > 0;
            return (
              <div
                key={u.item_id}
                className="rounded-[10px] border border-[var(--color-border)] bg-[var(--color-card)] px-4 py-3"
              >
                <button
                  type="button"
                  onClick={() => setOpenCards((m) => ({ ...m, [u.item_id]: !expanded }))}
                  className="flex w-full items-start justify-between gap-3 text-left cursor-pointer"
                >
                  <div className="flex min-w-0 items-start gap-2">
                    <ChevronRight
                      className={cn(
                        "mt-1 h-4 w-4 shrink-0 text-[var(--color-text-muted)] transition-transform duration-200",
                        expanded && "rotate-90",
                      )}
                    />
                    <span className="text-[14px] leading-[22px] font-medium text-[var(--color-text)]">
                      {u.item_text}
                    </span>
                  </div>
                  <VerdictBadge verdict={u.verdict} compact className="shrink-0" />
                </button>

                {expanded && (
                  <div className="mt-2.5 pl-6 ev-page-enter">
                    {u.rationale && (
                      <p className="text-[14px] leading-[22px] text-[var(--color-text-secondary)]">
                        {u.rationale}
                      </p>
                    )}
                    {hasStances && (
                      <ConflictCard
                        verdict={u.verdict}
                        conflictType={u.conflict_type}
                        conflictPoint={u.conflict_point}
                        stances={u.doc_stances!}
                        onInspectStance={onInspectStance}
                      />
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </section>
      )}

      <div className="pt-1">
        <button
          type="button"
          onClick={onOpenTrace}
          className="btn-press inline-flex items-center gap-1.5 rounded-[8px] border border-[var(--color-border)] bg-[var(--color-card)] px-3 py-2 text-[13px] text-[var(--color-text-secondary)] hover:border-[var(--color-border-strong)] hover:text-[var(--color-text)] cursor-pointer tabular-nums"
        >
          <ListTree className="h-4 w-4" aria-hidden="true" />
          查看执行轨迹（{stepCount} 步 · {llmCallCount} 次模型调用）
        </button>
      </div>
    </m.div>
  );
}
