import * as React from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useNavigate, useParams } from "react-router-dom";
import { AlertTriangle, ChevronDown, ChevronUp, Square } from "lucide-react";
import type { CitationSnapshot, DocStanceItem } from "@/api/types";
import { InspectorPanel } from "@/components/InspectorPanel";
import { ReportView } from "@/components/ReportView";
import { StageProgress } from "@/components/StageProgress";
import { UnitList } from "@/components/UnitList";
import { Button } from "@/components/ui/button";
import { VerdictBadge } from "@/components/ui/VerdictBadge";
import { formatDuration } from "@/lib/format";
import { getIntentLabel, PIPELINE_MODE_LABEL } from "@/lib/verdict";
import { useUiStore } from "@/stores/uiStore";
import { useVerifyStore } from "@/stores/verifyStore";

const AUDIT_LABEL: Record<string, string> = {
  synthesizing: "整合中…",
  hard_auditing: "引用校验中…",
  faithfulness_checking: "忠实度复核中…",
  revising: "定向修订 1/1…",
};

export function RunPage() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const store = useVerifyStore();
  const { inspectorTarget, openCitation, openTraceTab, closeInspector } = useUiStore();
  const [expandPrompt, setExpandPrompt] = React.useState(false);
  const [elapsedMs, setElapsedMs] = React.useState(0);

  React.useEffect(() => {
    if (!id) return;
    const cur = useVerifyStore.getState();
    if (cur.runId !== id || cur.status === "IDLE") {
      closeInspector();
      if (cur.sseConnected && cur.runId && cur.runId !== id) {
        cur.abortActiveStream();
      }
      void cur.loadRun(id).then(() => {
        const after = useVerifyStore.getState();
        if (after.runId === id && after.sessionId) {
          navigate(`/sessions/${after.sessionId}#turn-${id}`, { replace: true });
          return;
        }
        if (after.runId === id && after.status === "RUNNING" && !after.sseConnected) {
          after.resumePolling(id);
        }
      });
    } else if (cur.sessionId) {
      navigate(`/sessions/${cur.sessionId}#turn-${id}`, { replace: true });
    } else if (cur.status === "RUNNING" && !cur.sseConnected && !cur.pollingActive) {
      cur.resumePolling(id);
    }
    return () => {
      useVerifyStore.getState().stopPolling();
    };
  }, [id, closeInspector, navigate]);

  React.useEffect(() => {
    if (store.status === "COMPLETED" || store.status === "CANCELLED" || store.status === "FAILED") {
      void qc.invalidateQueries({ queryKey: ["runs"] });
      void qc.invalidateQueries({ queryKey: ["sessions"] });
    }
  }, [store.status, qc]);

  React.useEffect(() => {
    if (store.status !== "RUNNING" && store.status !== "STARTING") return;
    const base = store.startedAtMs ?? Date.now();
    const tick = () => setElapsedMs(Date.now() - base);
    tick();
    const timer = setInterval(tick, 200);
    return () => clearInterval(timer);
  }, [store.status, store.startedAtMs]);

  const handleOpenCite = React.useCallback(
    (c: CitationSnapshot) => {
      openCitation({
        runId: id ?? null,
        docId: c.doc_id,
        evId: c.ev_id,
        citeIndex: c.cite_index,
        fallback: c,
        docDeleted: c.doc_deleted,
      });
    },
    [id, openCitation],
  );

  const handleInspectStance = React.useCallback(
    (s: DocStanceItem) => {
      openCitation({
        runId: id ?? null,
        docId: s.doc_id,
        evId: s.ev_id,
        citeIndex: s.cite_index ?? null,
        fallback: {
          cite_index: s.cite_index ?? 0,
          ev_id: s.ev_id,
          doc_id: s.doc_id,
          doc_name: s.doc_name,
          doc_version: s.doc_version,
          effective_date: s.effective_date,
          section_title: s.section_title,
          page_no: s.page_no,
          excerpt: s.excerpt,
          hard_audit_passed: true,
          doc_deleted: s.doc_deleted,
        },
        docDeleted: s.doc_deleted,
      });
    },
    [id, openCitation],
  );

  const isRunning = store.status === "RUNNING" || store.status === "STARTING";
  const isChitchat = store.routedIntent === "CHITCHAT" || store.overallVerdict === "CHITCHAT";
  const nonFull = store.pipelineMode && store.pipelineMode !== "full";

  return (
    <div className="flex h-full w-full overflow-hidden">
      <div className="flex min-w-0 flex-1 flex-col overflow-hidden">
        <header className="flex h-12 shrink-0 items-center justify-between gap-2 border-b border-[var(--color-border)] bg-[var(--color-card)] px-5">
          <div className="flex min-w-0 items-center gap-3 text-[12px] text-[var(--color-text-secondary)]">
            <span className="font-mono text-[var(--color-text-muted)] truncate">
              {id?.slice(0, 8)}
            </span>
            {store.routedIntent && (
              <span className="whitespace-nowrap rounded bg-[var(--color-subtle)] px-1.5 py-0.5 font-medium">
                {getIntentLabel(store.routedIntent)}
              </span>
            )}
            <span className="tabular-nums">
              范围：{store.selectedDocIds ? `${store.selectedDocIds.length} 份` : "全部"}
            </span>
            <span>
              模型：{store.modelPreset === "single" ? store.singleModelId || "single" : store.modelPreset}
            </span>
            <span className="font-mono tabular-nums text-[var(--color-text-muted)]">
              {isRunning ? formatDuration(elapsedMs) : formatDuration(store.totalLatencyMs)}
            </span>
          </div>
          {isRunning && (
            <div className="flex items-center gap-2 shrink-0">
              <Button variant="danger" size="sm" onClick={() => void store.cancelRun()}>
                <Square className="h-3 w-3" /> 取消
              </Button>
            </div>
          )}
        </header>

        {nonFull && (
          <div className="flex shrink-0 items-center justify-center gap-2 border-b border-[#fcd34d] bg-[#fffbeb] px-4 py-1.5 text-[12px] text-[#b45309]">
            <AlertTriangle className="h-3.5 w-3.5" />
            实验消融模式：{PIPELINE_MODE_LABEL[store.pipelineMode] || store.pipelineMode}（结果仅供参考对比）
          </div>
        )}

        <div className="min-h-0 flex-1 overflow-y-auto px-6 py-6 ev-page-enter">
          <div className="mx-auto w-full max-w-[720px] space-y-5">
            {store.userInput && (
              <blockquote className="rounded-[10px] border-l-[3px] border-[var(--color-border-strong)] bg-[var(--color-subtle)]/70 px-4 py-3 text-[14px] leading-[22px] text-[var(--color-text)]">
                <p className={expandPrompt ? "whitespace-pre-wrap" : "line-clamp-3 whitespace-pre-wrap"}>
                  {store.userInput}
                </p>
                {store.userInput.length > 140 && (
                  <button
                    type="button"
                    onClick={() => setExpandPrompt((v) => !v)}
                    className="mt-1 inline-flex items-center gap-0.5 text-[12px] text-[var(--color-text-muted)] hover:text-[var(--color-text)] cursor-pointer"
                  >
                    {expandPrompt ? (
                      <>收起 <ChevronUp className="h-3 w-3" /></>
                    ) : (
                      <>展开全文 <ChevronDown className="h-3 w-3" /></>
                    )}
                  </button>
                )}
              </blockquote>
            )}

            {(isRunning || store.status === "CANCELLED") && (
              <StageProgress
                status={store.status}
                routedIntent={store.routedIntent}
                units={store.units}
                auditStage={store.auditStage}
              />
            )}

            {isChitchat && (store.directReply || store.finalAnswer) && (
              <div className="rounded-[12px] border border-[var(--color-border)] bg-[var(--color-card)] p-5 shadow-[var(--shadow-e1)] space-y-3">
                <VerdictBadge verdict="CHITCHAT" />
                <p className="whitespace-pre-wrap text-[16px] leading-[28px] text-[var(--color-text)]">
                  {store.directReply || store.finalAnswer}
                </p>
              </div>
            )}

            {isRunning && !isChitchat && (
              <>
                <UnitList units={store.units} skippedSentences={store.skippedSentences} />
                <div className="rounded-[12px] border border-[var(--color-border)] bg-[var(--color-card)] p-5 space-y-3">
                  <p aria-live="polite" className="text-[13px] font-medium text-[var(--color-accent)]">
                    {(store.auditStage && AUDIT_LABEL[store.auditStage]) || "证据检索与并发核查中…"}
                  </p>
                  <div className="skeleton h-4 w-full" />
                  <div className="skeleton h-4 w-11/12" />
                  <div className="skeleton h-4 w-3/4" />
                </div>
              </>
            )}

            {store.status === "COMPLETED" && !isChitchat && (
              <ReportView
                overallVerdict={store.overallVerdict}
                finalAnswer={store.finalAnswer || ""}
                citations={store.citations}
                units={store.units}
                summaryCounts={store.summaryCounts}
                auditPassed={store.auditPassed}
                revisionCount={store.revisionCount}
                totalLatencyMs={store.totalLatencyMs}
                totalTokens={store.totalTokens}
                estimatedCostCny={store.estimatedCostCny}
                stepCount={store.stepCount}
                llmCallCount={store.llmCallCount}
                activeCiteIndex={inspectorTarget?.citeIndex ?? null}
                onOpenCite={handleOpenCite}
                onInspectStance={handleInspectStance}
                onOpenTrace={() => openTraceTab(id ?? null)}
              />
            )}

            {store.status === "CANCELLED" && (
              <div className="space-y-4">
                <div className="rounded-[10px] border border-[var(--color-border)] bg-[var(--color-subtle)] p-4 text-[13px] text-[var(--color-text-secondary)]">
                  任务已取消，已完成的核查步骤已保留在下方。
                </div>
                <UnitList units={store.units} skippedSentences={store.skippedSentences} />
              </div>
            )}

            {store.status === "TIMED_OUT" && (
              <div className="space-y-4">
                <div className="rounded-[10px] border border-[#fcd34d] bg-[#fffbeb] p-4 text-[13px] text-[#92400e] space-y-2">
                  <p className="font-semibold">核查超时</p>
                  <p>{store.errorMessage || "本轮核查超出总预算，已完成步骤已保留在下方。"}</p>
                  <div className="flex flex-wrap items-center gap-2 pt-1">
                    {store.userInput && (
                      <Button
                        variant="primary"
                        size="sm"
                        onClick={() =>
                          void store.startRun(
                            store.lastRequest ?? {
                              user_input: store.userInput,
                              selected_doc_ids: store.selectedDocIds,
                              model_preset: store.modelPreset,
                              single_model_id: store.singleModelId,
                              pipeline_mode: store.pipelineMode,
                              use_cache: true,
                            },
                            (newId, sid) => {
                              void qc.invalidateQueries({ queryKey: ["runs"] });
                              void qc.invalidateQueries({ queryKey: ["sessions"] });
                              navigate(sid ? `/sessions/${sid}` : `/runs/${newId}`);
                            },
                          )
                        }
                      >
                        重试
                      </Button>
                    )}
                    <Button variant="secondary" size="sm" onClick={() => navigate("/verify")}>
                      返回新建核查 / 切换模型
                    </Button>
                  </div>
                </div>
                {store.units.length > 0 && (
                  <UnitList units={store.units} skippedSentences={store.skippedSentences} />
                )}
              </div>
            )}

            {store.status === "FAILED" && (
              <div className="space-y-4">
                <div className="rounded-[10px] border border-[#fecdd3] bg-[#fff1f2] p-4 text-[13px] text-[#be123c] space-y-2">
                  <p className="font-semibold">核查失败：{store.errorCode || "ERROR"}</p>
                  <p>{store.errorMessage || "上游服务异常，请重试或切换模型。"}</p>
                  <div className="flex flex-wrap items-center gap-2 pt-1">
                    {store.retryable && store.lastRequest && (
                      <Button
                        variant="primary"
                        size="sm"
                        onClick={() =>
                          void store.startRun(store.lastRequest!, (newId, sid) => {
                            void qc.invalidateQueries({ queryKey: ["runs"] });
                            void qc.invalidateQueries({ queryKey: ["sessions"] });
                            navigate(sid ? `/sessions/${sid}` : `/runs/${newId}`);
                          })
                        }
                      >
                        重试
                      </Button>
                    )}
                    <Button variant="secondary" size="sm" onClick={() => navigate("/verify")}>
                      返回新建核查 / 切换模型
                    </Button>
                  </div>
                </div>
                {store.units.length > 0 && (
                  <UnitList units={store.units} skippedSentences={store.skippedSentences} />
                )}
              </div>
            )}
          </div>
        </div>
      </div>

      <InspectorPanel runId={id ?? null} citations={store.citations} traces={store.traces} />
    </div>
  );
}
