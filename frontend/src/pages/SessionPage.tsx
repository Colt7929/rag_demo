import * as React from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useLocation, useNavigate, useParams } from "react-router-dom";
import { AlertTriangle } from "lucide-react";
import { apiClient } from "@/api/client";
import type { CitationSnapshot, DocStanceItem, VerifyStreamRequest } from "@/api/types";
import { FollowUpChips } from "@/components/FollowUpChips";
import { InputComposer } from "@/components/InputComposer";
import { InspectorPanel } from "@/components/InspectorPanel";
import { AnswerMarkdown } from "@/components/ReportView";
import { ThinkingAccordion } from "@/components/ThinkingAccordion";
import { Button } from "@/components/ui/button";
import { getIntentLabel, PIPELINE_MODE_LABEL } from "@/lib/verdict";
import { useUiStore } from "@/stores/uiStore";
import { useVerifyStore, type TurnState } from "@/stores/verifyStore";

function countTurnDocs(turn: TurnState): number {
  const ids = new Set<string>();
  for (const c of turn.citations) if (c.doc_id) ids.add(c.doc_id);
  for (const u of turn.units) {
    for (const s of u.doc_stances || []) if (s.doc_id) ids.add(s.doc_id);
  }
  if (ids.size > 0) return ids.size;
  return turn.selectedDocIds?.length ?? 0;
}

export function SessionPage() {
  const { sessionId } = useParams<{ sessionId: string }>();
  const { hash } = useLocation();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const store = useVerifyStore();
  const { inspectorTarget, inspectorTab, inspectorRunId, openCitation, openTraceTab, closeInspector } = useUiStore();
  const scrollRef = React.useRef<HTMLDivElement | null>(null);
  const bottomRef = React.useRef<HTMLDivElement | null>(null);
  const prevTurnCountRef = React.useRef(0);
  const titleSyncedForRef = React.useRef<string | null>(null);

  const { data: health, isError: healthErr } = useQuery({
    queryKey: ["health"],
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/health");
      if (error || !data) throw new Error("offline");
      return data;
    },
    refetchInterval: 30_000,
    retry: 1,
  });
  const offline = healthErr || (health != null && health.pg !== "ok");
  React.useEffect(() => {
    if (!sessionId) return;
    const cur = useVerifyStore.getState();
    if (cur.sessionId !== sessionId || (cur.turns.length === 0 && !cur.sseConnected)) {
      closeInspector();
      if (cur.sseConnected && cur.sessionId !== sessionId) {
        cur.abortActiveStream();
      }
      void cur.loadSession(sessionId).then(() => {
        const after = useVerifyStore.getState();
        const running = after.turns.find((t) => t.status === "RUNNING");
        if (after.sessionId === sessionId && running && !after.sseConnected) {
          after.resumePolling(running.runId);
        }
      });
    } else {
      const running = cur.turns.find((t) => t.status === "RUNNING");
      if (running && !cur.sseConnected && !cur.pollingActive) {
        cur.resumePolling(running.runId);
      }
    }
    return () => {
      useVerifyStore.getState().stopPolling();
    };
  }, [sessionId, closeInspector]);

  React.useEffect(() => {
    if (!hash || store.loadingSession) return;
    const targetId = hash.slice(1);
    const el = document.getElementById(targetId);
    if (el) el.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [hash, store.loadingSession, store.turns.length]);

  React.useEffect(() => {
    if (store.turns.length > prevTurnCountRef.current && prevTurnCountRef.current > 0) {
      bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
    }
    prevTurnCountRef.current = store.turns.length;
  }, [store.turns.length]);

  React.useEffect(() => {
    if (store.status === "COMPLETED" || store.status === "CANCELLED" || store.status === "FAILED") {
      void qc.invalidateQueries({ queryKey: ["sessions"] });
      void qc.invalidateQueries({ queryKey: ["runs"] });
      if (
        sessionId &&
        store.sessionId === sessionId &&
        !store.title &&
        !store.sseConnected &&
        titleSyncedForRef.current !== sessionId
      ) {
        titleSyncedForRef.current = sessionId;
        void useVerifyStore.getState().loadSession(sessionId, { silent: true });
      }
    }
  }, [store.status, store.sessionId, store.title, store.sseConnected, sessionId, qc]);
  const isAnyRunning = store.turns.some(
    (t) => t.status === "RUNNING" || t.status === "STARTING",
  );
  const latestTurn = store.turns[store.turns.length - 1];
  const latestCompletedIdx = React.useMemo(() => {
    for (let i = store.turns.length - 1; i >= 0; i--) {
      if (store.turns[i].status === "COMPLETED") return i;
    }
    return -1;
  }, [store.turns]);

  const sendTurn = React.useCallback(
    (req: VerifyStreamRequest) => {
      if (!sessionId || isAnyRunning) return;
      void store.startRun(
        {
          ...req,
          session_id: sessionId,
          project_id: req.project_id ?? store.projectId ?? null,
        },
        () => {
          void qc.invalidateQueries({ queryKey: ["sessions"] });
        },
      );
    },
    [sessionId, isAnyRunning, store, qc],
  );

  const handleFollowUp = React.useCallback(
    (question: string) => {
      if (!latestTurn || isAnyRunning) return;
      sendTurn({
        user_input: question,
        session_id: sessionId ?? null,
        project_id: store.projectId ?? null,
        selected_doc_ids: latestTurn.selectedDocIds,
        model_preset: latestTurn.modelPreset,
        single_model_id: latestTurn.modelPreset === "single" ? latestTurn.singleModelId : null,
        pipeline_mode: latestTurn.pipelineMode,
        use_cache: true,
        force_mode: null,
      });
    },
    [latestTurn, isAnyRunning, sendTurn, sessionId, store.projectId],
  );

  const handleOpenCite = React.useCallback(
    (turnRunId: string, c: CitationSnapshot) => {
      openCitation({
        runId: turnRunId,
        docId: c.doc_id,
        evId: c.ev_id,
        citeIndex: c.cite_index,
        fallback: c,
        docDeleted: c.doc_deleted,
      });
    },
    [openCitation],
  );
  const handleInspectStance = React.useCallback(
    (turnRunId: string, s: DocStanceItem) => {
      openCitation({
        runId: turnRunId,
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
    [openCitation],
  );

  const runningTurn = store.turns.find(
    (t) => t.status === "RUNNING" || t.status === "STARTING",
  );
  const owningRunId =
    inspectorTab === "trace"
      ? (inspectorRunId ?? inspectorTarget?.runId ?? latestTurn?.runId ?? null)
      : (inspectorTarget?.runId ?? inspectorRunId ?? latestTurn?.runId ?? null);
  const owningTurn = store.turns.find((t) => t.runId === owningRunId) ?? latestTurn;
  const nonFull = latestTurn?.pipelineMode && latestTurn.pipelineMode !== "full";

  return (
    <div className="flex h-full w-full overflow-hidden">
      <div className="flex min-w-0 flex-1 flex-col overflow-hidden">
        <header className="flex h-12 shrink-0 items-center justify-between gap-3 border-b border-[var(--color-border)] bg-[var(--color-card)] px-5">
          <div className="flex min-w-0 items-center gap-2.5 text-[12.5px]">
            <h1 className="truncate font-semibold text-[var(--color-text)]">
              {store.title || store.turns[0]?.userInput || "核查对话"}
            </h1>
            {latestTurn?.routedIntent && (
              <span className="shrink-0 whitespace-nowrap rounded bg-[var(--color-subtle)] px-1.5 py-0.5 text-[11px] font-medium text-[var(--color-text-secondary)]">
                {getIntentLabel(latestTurn.routedIntent)}
              </span>
            )}
            <span className="shrink-0 text-[11.5px] text-[var(--color-text-muted)] tabular-nums">
              {store.turns.length} 轮
            </span>
          </div>
        </header>

        {nonFull && (
          <div className="flex shrink-0 items-center justify-center gap-2 border-b border-[#fcd34d] bg-[#fffbeb] px-4 py-1.5 text-[12px] text-[#b45309]">
            <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
            实验消融模式：{PIPELINE_MODE_LABEL[latestTurn.pipelineMode] || latestTurn.pipelineMode}
          </div>
        )}
        <div ref={scrollRef} className="min-h-0 flex-1 overflow-y-auto px-5 py-6 ev-page-enter">
          <div className="mx-auto w-full max-w-[740px] space-y-8">
            {store.loadingSession && store.turns.length === 0 && (
              <div className="space-y-3 py-8">
                <div className="skeleton h-10 w-2/3 ml-auto rounded-[12px]" />
                <div className="skeleton h-6 w-48 rounded-full" />
                <div className="skeleton h-4 w-full" />
                <div className="skeleton h-4 w-5/6" />
              </div>
            )}

            {store.sessionError && (
              <div className="rounded-[10px] border border-[#fecdd3] bg-[#fff1f2] p-4 text-[13px] text-[#be123c] space-y-2">
                <p className="font-semibold">无法加载会话</p>
                <p>{store.sessionError}</p>
                <Button variant="secondary" size="sm" onClick={() => navigate("/verify")}>
                  返回新建对话
                </Button>
              </div>
            )}

            {store.turns.map((turn, idx) => {
              const turnRunning = turn.status === "RUNNING" || turn.status === "STARTING";
              const isChitchat = turn.routedIntent === "CHITCHAT" || turn.overallVerdict === "CHITCHAT";
              const turnActiveCite =
                inspectorTarget?.runId === turn.runId ? inspectorTarget.citeIndex : null;
              const docCount = countTurnDocs(turn);
              const showFollowUps =
                idx === latestCompletedIdx &&
                turn.status === "COMPLETED" &&
                turn.suggestedQuestions.length > 0;

              return (
                <article
                  key={turn.runId}
                  id={`turn-${turn.runId}`}
                  data-testid={`turn-${turn.turnIndex}`}
                  className="space-y-3.5 scroll-mt-4"
                >
                  <div className="flex justify-end">
                    <div className="max-w-[85%] rounded-[14px] rounded-tr-[4px] bg-[var(--color-subtle)] border border-[var(--color-border)] px-4 py-2.5 text-[14.5px] leading-[23px] text-[var(--color-text)] whitespace-pre-wrap">
                      {turn.userInput}
                    </div>
                  </div>
                  <ThinkingAccordion
                    status={turn.status}
                    routedIntent={turn.routedIntent}
                    units={turn.units}
                    skippedSentences={turn.skippedSentences}
                    auditStage={turn.auditStage}
                    auditPassed={turn.auditPassed}
                    revisionCount={turn.revisionCount}
                    docCount={docCount}
                    totalLatencyMs={turn.totalLatencyMs}
                    totalTokens={turn.totalTokens}
                    estimatedCostCny={turn.estimatedCostCny}
                    startedAtMs={turn.startedAtMs}
                    stepCount={turn.stepCount}
                    llmCallCount={turn.llmCallCount}
                    onInspectStance={(s) => handleInspectStance(turn.runId, s)}
                    onOpenTrace={() => openTraceTab(turn.runId)}
                  />

                  {turn.status === "COMPLETED" && (
                    <div className="pl-1">
                      <AnswerMarkdown
                        content={isChitchat ? (turn.directReply || turn.finalAnswer || "") : (turn.finalAnswer || "")}
                        citations={turn.citations}
                        activeCiteIndex={turnActiveCite}
                        onOpenCite={(c) => handleOpenCite(turn.runId, c)}
                      />
                    </div>
                  )}

                  {turnRunning && isChitchat && turn.directReply && (
                    <div className="pl-1 text-[15px] leading-[1.75] text-[var(--color-text)] whitespace-pre-wrap">
                      {turn.directReply}
                    </div>
                  )}

                  {turn.status === "CANCELLED" && (
                    <div className="rounded-[10px] border border-[var(--color-border)] bg-[var(--color-subtle)] px-3.5 py-2.5 text-[13px] text-[var(--color-text-secondary)]">
                      本轮核查已取消，已完成步骤已保留在上方折叠区。
                    </div>
                  )}

                  {turn.status === "TIMED_OUT" && (
                    <div className="rounded-[10px] border border-[#fcd34d] bg-[#fffbeb] p-3.5 text-[13px] text-[#92400e] space-y-2">
                      <p className="font-semibold">核查超时</p>
                      <p>{turn.errorMessage || "本轮核查超出总预算，已完成步骤已保留在上方折叠区。"}</p>
                      <Button
                        variant="primary"
                        size="sm"
                        onClick={() => handleFollowUp(turn.userInput)}
                      >
                        重试本轮
                      </Button>
                    </div>
                  )}

                  {turn.status === "FAILED" && (
                    <div className="rounded-[10px] border border-[#fecdd3] bg-[#fff1f2] p-3.5 text-[13px] text-[#be123c] space-y-2">
                      <p className="font-semibold">核查失败：{turn.errorCode || "ERROR"}</p>
                      <p>{turn.errorMessage || "上游服务异常，请重试或切换模型。"}</p>
                      {turn.retryable && (
                        <Button
                          variant="primary"
                          size="sm"
                          onClick={() => handleFollowUp(turn.userInput)}
                        >
                          重试本轮
                        </Button>
                      )}
                    </div>
                  )}

                  {showFollowUps && (
                    <FollowUpChips
                      questions={turn.suggestedQuestions}
                      disabled={isAnyRunning || offline}
                      onSelect={handleFollowUp}
                    />
                  )}
                </article>
              );
            })}
            <div ref={bottomRef} />
          </div>
        </div>
        <div className="shrink-0 border-t border-[var(--color-border)] bg-[var(--color-card)] px-5 py-3">
          <div className="mx-auto w-full max-w-[740px]">
            <InputComposer
              variant="docked"
              disabled={offline || Boolean(store.sessionError)}
              isRunning={isAnyRunning}
              defaultProjectId={store.projectId}
              defaultDocIds={latestTurn?.selectedDocIds ?? null}
              defaultModelPreset={latestTurn?.modelPreset ?? "balanced"}
              defaultSingleModelId={latestTurn?.singleModelId ?? null}
              defaultPipelineMode={latestTurn?.pipelineMode ?? "full"}
              onSubmit={sendTurn}
              onCancel={() => void store.cancelRun(store.activeRunId ?? runningTurn?.runId)}
            />
          </div>
        </div>
      </div>

      <InspectorPanel
        runId={owningTurn?.runId ?? null}
        citations={owningTurn?.citations ?? []}
        traces={owningTurn?.traces ?? []}
      />
    </div>
  );
}
