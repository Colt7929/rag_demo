import type {
  CitationSnapshot,
  LiveUnitState,
  RunDetailResponse,
  SkippedSentence,
  TraceDetailItem,
  UnitStage,
  VerifyStreamRequest,
} from "@/api/types";

export type RunStatus =
  | "IDLE"
  | "STARTING"
  | "RUNNING"
  | "COMPLETED"
  | "CANCELLED"
  | "TIMED_OUT"
  | "FAILED";
export type AuditStage =
  | null
  | "synthesizing"
  | "hard_auditing"
  | "faithfulness_checking"
  | "revising";

export interface TurnState {
  runId: string;
  turnIndex: number;
  status: RunStatus;
  userInput: string;
  selectedDocIds: string[] | null;
  modelPreset: string;
  singleModelId: string | null;
  pipelineMode: VerifyStreamRequest["pipeline_mode"];
  routedIntent: string | null;
  routerMethod: string | null;
  directReply: string | null;
  units: LiveUnitState[];
  skippedSentences: SkippedSentence[];
  auditStage: AuditStage;
  revisionNo: number;
  auditNote: string;
  overallVerdict: string | null;
  finalAnswer: string | null;
  suggestedQuestions: string[];
  citations: CitationSnapshot[];
  auditPassed: boolean | null;
  revisionCount: number;
  summaryCounts: Record<string, number>;
  totalLatencyMs: number | null;
  totalTokens: number;
  estimatedCostCny: number;
  stepCount: number;
  llmCallCount: number;
  traces: TraceDetailItem[];
  startedAtMs: number | null;
  errorCode: string | null;
  errorMessage: string | null;
  retryable: boolean;
}

export function createEmptyTurn(req: VerifyStreamRequest, runId: string, turnIndex: number): TurnState {
  return {
    runId,
    turnIndex,
    status: "STARTING",
    userInput: req.user_input,
    selectedDocIds: req.selected_doc_ids ?? null,
    modelPreset: req.model_preset ?? "balanced",
    singleModelId: req.single_model_id ?? null,
    pipelineMode: req.pipeline_mode ?? "full",
    routedIntent: null,
    routerMethod: null,
    directReply: null,
    units: [],
    skippedSentences: [],
    auditStage: null,
    revisionNo: 0,
    auditNote: "",
    overallVerdict: null,
    finalAnswer: null,
    suggestedQuestions: [],
    citations: [],
    auditPassed: null,
    revisionCount: 0,
    summaryCounts: {},
    totalLatencyMs: null,
    totalTokens: 0,
    estimatedCostCny: 0,
    stepCount: 0,
    llmCallCount: 0,
    traces: [],
    startedAtMs: Date.now(),
    errorCode: null,
    errorMessage: null,
    retryable: false,
  };
}
export function mapDetailToTurn(detail: RunDetailResponse): TurnState {
  const units: LiveUnitState[] = (detail.verdicts || []).map((v) => ({
    item_id: v.item_id,
    seq_no: v.seq_no,
    item_text: v.item_text,
    item_type: v.item_type,
    stage: "done",
    verdict: v.verdict,
    conflict_type: v.conflict_type,
    conflict_point: v.conflict_point,
    doc_stances: v.doc_stances,
    rationale: v.rationale,
  }));
  const mc = (detail.model_config_json || {}) as Record<string, unknown>;
  const traces = detail.traces || [];
  const llmCount = traces.filter(
    (t) => (t.prompt_tokens || 0) + (t.completion_tokens || 0) > 0,
  ).length;
  return {
    runId: detail.run_id,
    turnIndex: detail.turn_index ?? 1,
    status: (detail.status as RunStatus) || "COMPLETED",
    userInput: detail.user_input,
    selectedDocIds: detail.selected_doc_ids ?? null,
    modelPreset: typeof mc.model_preset === "string" && mc.model_preset ? mc.model_preset : "balanced",
    singleModelId: typeof mc.single_model_id === "string" ? mc.single_model_id : null,
    pipelineMode: (detail.pipeline_mode as VerifyStreamRequest["pipeline_mode"]) || "full",
    routedIntent: detail.routed_intent ?? null,
    routerMethod: null,
    directReply: detail.overall_verdict === "CHITCHAT" ? detail.final_answer ?? null : null,
    units,
    skippedSentences: (detail.skipped_sentences || []).map((s) => ({
      text: String(s.text ?? ""),
      reason: s.reason ? String(s.reason) : undefined,
    })),
    auditStage: detail.status === "RUNNING" && units.length > 0 ? "synthesizing" : null,
    revisionNo: 0,
    auditNote: "",
    overallVerdict: detail.overall_verdict ?? null,
    finalAnswer: detail.final_answer ?? null,
    suggestedQuestions: Array.isArray(detail.suggested_questions) ? detail.suggested_questions : [],
    citations: detail.citations || [],
    auditPassed: detail.audit_passed ?? null,
    revisionCount: detail.revision_count ?? 0,
    summaryCounts: detail.summary_counts || {},
    totalLatencyMs: detail.total_latency_ms ?? null,
    totalTokens: detail.total_tokens ?? 0,
    estimatedCostCny: detail.estimated_cost_cny ?? 0,
    stepCount: traces.length,
    llmCallCount: llmCount,
    traces,
    startedAtMs: null,
    errorCode: detail.status === "TIMED_OUT" ? "TIMED_OUT" : null,
    errorMessage: detail.error_message ?? null,
    retryable: detail.status === "TIMED_OUT" || detail.status === "FAILED",
  };
}

export function mergeHydratedTurn(prev: TurnState | undefined, next: TurnState): TurnState {
  if (!prev) return next;
  const prevById = new Map(prev.units.map((u) => [u.item_id, u]));
  const mergedUnits = next.units.map((u) => {
    const old = prevById.get(u.item_id);
    return old
      ? {
          ...u,
          original_query: old.original_query,
          rewritten_query: old.rewritten_query,
          rerank_top_score: old.rerank_top_score,
          duration_ms: old.duration_ms,
        }
      : u;
  });
  return {
    ...next,
    units: mergedUnits,
    stepCount: next.stepCount || prev.stepCount,
    llmCallCount: next.llmCallCount || prev.llmCallCount,
    startedAtMs: prev.startedAtMs ?? next.startedAtMs,
    routerMethod: prev.routerMethod ?? next.routerMethod,
  };
}

export function reduceTurnEvent(
  prev: TurnState,
  event: string,
  p: Record<string, unknown>,
): TurnState {
  if (event === "run_created") {
    return {
      ...prev,
      runId: String(p.run_id ?? prev.runId),
      turnIndex: typeof p.turn_index === "number" ? p.turn_index : prev.turnIndex,
      status: "RUNNING",
      startedAtMs: prev.startedAtMs ?? Date.now(),
    };
  }
  if (event === "intent_routed") {
    const intent = typeof p.routed_intent === "string" ? p.routed_intent : null;
    return {
      ...prev,
      routedIntent: intent,
      routerMethod: typeof p.router_method === "string" ? p.router_method : null,
      directReply: typeof p.direct_reply === "string" ? p.direct_reply : null,
      ...(intent === "CHITCHAT" ? { units: [] } : {}),
    };
  }
  if (event === "decomposed") {
    const rawUnits = Array.isArray(p.units) ? p.units : [];
    const units: LiveUnitState[] = rawUnits.map((u, idx) => {
      const obj = u as Record<string, unknown>;
      return {
        item_id: String(obj.item_id ?? idx),
        seq_no: Number(obj.seq_no ?? idx + 1),
        item_text: String(obj.item_text ?? ""),
        item_type: String(obj.item_type ?? "claim"),
        stage: "pending",
      };
    });
    const skipped = Array.isArray(p.skipped_sentences)
      ? (p.skipped_sentences as SkippedSentence[])
      : [];
    return { ...prev, units, skippedSentences: skipped };
  }
  if (event === "unit_status") {
    const itemId = String(p.item_id ?? "");
    const stage = (p.stage as UnitStage) || "retrieving_r1";
    const units = prev.units.map((u) =>
      u.item_id === itemId && u.stage !== "done"
        ? {
            ...u,
            stage,
            original_query: (p.original_query as string | null | undefined) ?? u.original_query,
            rewritten_query: (p.rewritten_query as string | null | undefined) ?? u.rewritten_query,
            rerank_top_score:
              typeof p.rerank_top_score === "number" ? p.rerank_top_score : u.rerank_top_score,
          }
        : u,
    );
    return { ...prev, units };
  }
  if (event === "unit_verified") {
    const itemId = String(p.item_id ?? "");
    const found = prev.units.some((u) => u.item_id === itemId);
    const base = found
      ? prev.units.find((u) => u.item_id === itemId)!
      : {
          item_id: itemId,
          seq_no: Number(p.seq_no ?? prev.units.length + 1),
          item_text: String(p.item_text ?? ""),
          item_type: String(p.item_type ?? "claim"),
        };
    const updated: LiveUnitState = {
      ...base,
      stage: "done",
      verdict: typeof p.verdict === "string" ? p.verdict : null,
      conflict_type: (p.conflict_type as string | null | undefined) ?? null,
      conflict_point: (p.conflict_point as string | null | undefined) ?? null,
      doc_stances: Array.isArray(p.doc_stances)
        ? (p.doc_stances as LiveUnitState["doc_stances"])
        : [],
      rationale: typeof p.rationale === "string" ? p.rationale : "",
      duration_ms: typeof p.duration_ms === "number" ? p.duration_ms : null,
    };
    const units = found
      ? prev.units.map((u) => (u.item_id === itemId ? updated : u))
      : [...prev.units, updated];
    return { ...prev, units };
  }
  if (event === "audit_status") {
    return {
      ...prev,
      auditStage: (p.stage as AuditStage) ?? null,
      revisionNo: Number(p.revision_no ?? 0),
      auditNote: typeof p.note === "string" ? p.note : "",
    };
  }
  if (event === "completed") {
    return {
      ...prev,
      status: "COMPLETED",
      auditStage: null,
      overallVerdict: typeof p.overall_verdict === "string" ? p.overall_verdict : null,
      finalAnswer: typeof p.final_answer === "string" ? p.final_answer : "",
      suggestedQuestions: Array.isArray(p.suggested_questions)
        ? (p.suggested_questions as string[])
        : prev.suggestedQuestions,
      citations: Array.isArray(p.citations) ? (p.citations as CitationSnapshot[]) : [],
      auditPassed: typeof p.audit_passed === "boolean" ? p.audit_passed : null,
      revisionCount: Number(p.revision_count ?? 0),
      summaryCounts: (p.summary_counts as Record<string, number>) || {},
      totalLatencyMs: typeof p.total_latency_ms === "number" ? p.total_latency_ms : null,
      totalTokens: Number(p.total_tokens ?? 0),
      estimatedCostCny: Number(p.estimated_cost_cny ?? 0),
      stepCount: Number(p.step_count ?? prev.stepCount),
      llmCallCount: Number(p.llm_call_count ?? prev.llmCallCount),
    };
  }
  if (event === "cancelled") {
    return { ...prev, status: "CANCELLED", auditStage: null };
  }
  if (event === "timeout") {
    return {
      ...prev,
      status: "TIMED_OUT",
      auditStage: null,
      errorCode: "TIMED_OUT",
      errorMessage:
        typeof p.message === "string" && p.message
          ? p.message
          : "核查任务超出总预算，已完成步骤已保留。",
      retryable: true,
    };
  }
  if (event === "error") {
    return {
      ...prev,
      status: "FAILED",
      auditStage: null,
      errorCode: typeof p.error_code === "string" ? p.error_code : "ERROR",
      errorMessage: typeof p.message === "string" ? p.message : "核查执行失败。",
      retryable: Boolean(p.retryable),
    };
  }
  return prev;
}

export function sortTurns(turns: TurnState[]): TurnState[] {
  return [...turns].sort((a, b) => a.turnIndex - b.turnIndex);
}
