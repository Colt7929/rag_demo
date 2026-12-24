import * as React from "react";
import type { TraceDetailItem } from "@/api/types";
import { formatDuration } from "@/lib/format";

const NODE_LABEL: Record<string, string> = {
  intent_router: "意图门控",
  decomposer: "任务拆解",
  retriever_r1: "混合检索 R1",
  retrieve_r1: "混合检索 R1",
  query_rewriter: "CRAG 改写",
  retriever_r2: "补检 R2",
  retrieve_r2: "补检 R2",
  verifier: "逐项核查",
  synthesizer: "结论整合",
  synthesizer_revise: "定向修订",
  hard_audit: "引用硬校验",
  faithfulness_auditor: "忠实度复核",
  reviser: "定向修订",
  ablation_direct: "直接作答",
};

const NODE_COLOR: Record<string, string> = {
  intent_router: "#64748b",
  decomposer: "#6366f1",
  retriever_r1: "#0284c7",
  retrieve_r1: "#0284c7",
  query_rewriter: "#d97706",
  retriever_r2: "#0ea5e9",
  retrieve_r2: "#0ea5e9",
  verifier: "#4f46e5",
  synthesizer: "#047857",
  synthesizer_revise: "#be123c",
  hard_audit: "#0d9488",
  faithfulness_auditor: "#7c3aed",
  reviser: "#be123c",
  ablation_direct: "#475569",
};

export function TraceWaterfall({ traces }: { traces: TraceDetailItem[] }) {
  const [expanded, setExpanded] = React.useState<string | null>(null);

  if (traces.length === 0) {
    return (
      <div className="p-5 text-[13px] text-[var(--color-text-muted)]">
        暂无执行轨迹记录（任务运行完成后可查看详细步骤与并发瀑布图）。
      </div>
    );
  }

  const maxEnd = Math.max(
    1,
    ...traces.map((t) => (t.started_offset_ms || 0) + Math.max(1, t.duration_ms || 0)),
  );
  const maxDur = Math.max(1, ...traces.map((t) => t.duration_ms || 0));

  return (
    <div className="space-y-5 p-4 text-[13px]">
      <section>
        <div className="mb-2 flex items-center justify-between">
          <h3 className="font-semibold text-[var(--color-text)]">并发瀑布图</h3>
          <span className="font-mono text-[11px] text-[var(--color-text-muted)] tabular-nums">
            总跨度 {formatDuration(maxEnd)}
          </span>
        </div>
        <div className="space-y-1.5 rounded-[8px] border border-[var(--color-border)] bg-[var(--color-subtle)]/60 p-2.5">
          {traces.map((t) => {
            const leftPct = Math.min(98, ((t.started_offset_ms || 0) / maxEnd) * 100);
            const widthPct = Math.max(2, (Math.max(1, t.duration_ms || 0) / maxEnd) * 100);
            const color = NODE_COLOR[t.node_name] || "#4f46e5";
            return (
              <div key={`wf-${t.trace_id}`} className="flex items-center gap-2">
                <span className="w-28 shrink-0 truncate text-[12px] text-[var(--color-text-secondary)]">
                  {NODE_LABEL[t.node_name] || t.node_name}
                  {t.sub_item_id ? ` · ${t.sub_item_id.slice(-3)}` : ""}
                </span>
                <div className="relative h-3.5 flex-1 rounded-[3px] bg-white border border-[var(--color-border)]/70">
                  <div
                    className="absolute top-0.5 bottom-0.5 rounded-[2px]"
                    style={{
                      left: `${leftPct}%`,
                      width: `${Math.min(100 - leftPct, widthPct)}%`,
                      backgroundColor: color,
                    }}
                    title={`${NODE_LABEL[t.node_name] || t.node_name}: +${t.started_offset_ms}ms / ${t.duration_ms}ms`}
                  />
                </div>
                <span className="w-14 shrink-0 text-right font-mono text-[11px] tabular-nums text-[var(--color-text-muted)]">
                  {formatDuration(t.duration_ms)}
                </span>
              </div>
            );
          })}
        </div>
      </section>

      <section>
        <h3 className="mb-2 font-semibold text-[var(--color-text)]">步骤时间轴（{traces.length} 步）</h3>
        <div className="space-y-2">
          {traces.map((t) => {
            const hasCandidates = Array.isArray(t.top_candidates) && t.top_candidates.length > 0;
            const isOpen = expanded === t.trace_id;
            const tokens = (t.prompt_tokens || 0) + (t.completion_tokens || 0);
            return (
              <div
                key={t.trace_id}
                className="rounded-[8px] border border-[var(--color-border)] bg-[var(--color-card)] p-2.5"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-medium text-[var(--color-text)]">
                    #{t.step_index} {NODE_LABEL[t.node_name] || t.node_name}
                    {t.round_no > 1 && (
                      <span className="ml-1 rounded bg-[#fffbeb] px-1 text-[11px] text-[#b45309]">
                        R{t.round_no}
                      </span>
                    )}
                  </span>
                  <span className="font-mono text-[11px] tabular-nums text-[var(--color-text-muted)]">
                    {formatDuration(t.duration_ms)}
                    {tokens > 0 ? ` · ${tokens} tok` : ""}
                  </span>
                </div>
                <div className="mt-1.5 h-1.5 w-full rounded-full bg-[var(--color-subtle)] overflow-hidden">
                  <div
                    className="h-full rounded-full"
                    style={{
                      width: `${Math.max(3, ((t.duration_ms || 0) / maxDur) * 100)}%`,
                      backgroundColor: NODE_COLOR[t.node_name] || "#4f46e5",
                    }}
                  />
                </div>
                {t.rewritten_query && (
                  <p className="mt-1.5 text-[12px] text-[var(--color-text-secondary)]">
                    改写查询：{t.rewritten_query}
                  </p>
                )}
                {t.rerank_top_score != null && (
                  <p className="mt-1 font-mono text-[11px] tabular-nums text-[var(--color-text-muted)]">
                    精排最高分：{t.rerank_top_score.toFixed(3)}
                  </p>
                )}
                {hasCandidates && (
                  <button
                    type="button"
                    onClick={() => setExpanded(isOpen ? null : t.trace_id)}
                    className="mt-1.5 text-[12px] text-[var(--color-accent)] hover:underline cursor-pointer"
                  >
                    {isOpen ? "收起候选明细" : `查看候选证据（${t.top_candidates!.length} 条）`}
                  </button>
                )}
                {isOpen && hasCandidates && (
                  <div className="mt-2 overflow-x-auto rounded-[6px] border border-[var(--color-border)]">
                    <table className="w-full text-left text-[11px]">
                      <thead className="bg-[var(--color-subtle)] text-[var(--color-text-secondary)]">
                        <tr>
                          <th className="px-2 py-1 font-medium">ev_id</th>
                          <th className="px-2 py-1 font-medium">分数</th>
                          <th className="px-2 py-1 font-medium">状态/截断原因</th>
                        </tr>
                      </thead>
                      <tbody>
                        {t.top_candidates!.map((c, idx) => {
                          const row = c as Record<string, unknown>;
                          const reason = row.filtered_reason ? String(row.filtered_reason) : "入选";
                          const score = typeof row.rerank_score === "number" ? row.rerank_score : row.score;
                          return (
                            <tr key={idx} className="border-t border-[var(--color-border)]">
                              <td className="px-2 py-1 font-mono">{String(row.ev_id ?? "-")}</td>
                              <td className="px-2 py-1 font-mono tabular-nums">
                                {typeof score === "number" ? score.toFixed(3) : "—"}
                              </td>
                              <td className="px-2 py-1 text-[var(--color-text-secondary)]">{reason}</td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </section>
    </div>
  );
}
