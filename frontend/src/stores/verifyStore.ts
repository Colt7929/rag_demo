import { createParser, type EventSourceMessage } from "eventsource-parser";
import { create } from "zustand";
import { apiClient, extractApiError } from "@/api/client";
import type {
  CitationSnapshot,
  LiveUnitState,
  RunDetailResponse,
  SkippedSentence,
  SseEnvelope,
  TraceDetailItem,
  UnitStage,
  VerifyStreamRequest,
} from "@/api/types";

export type RunStatus = "IDLE" | "STARTING" | "RUNNING" | "COMPLETED" | "CANCELLED" | "FAILED";
export type AuditStage =
  | null
  | "synthesizing"
  | "hard_auditing"
  | "faithfulness_checking"
  | "revising";

export interface VerifyStoreState {
  runId: string | null;
  status: RunStatus;
  userInput: string;
  selectedDocIds: string[] | null;
  modelPreset: "balanced" | "single";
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
  pollingActive: boolean;
  sseConnected: boolean;
  lastRequest: VerifyStreamRequest | null;
  applySseEvent: (eventName: string, rawData: string, onCreated?: (runId: string) => void) => void;
  flushPendingEvents: () => void;
  startRun: (req: VerifyStreamRequest, onCreated?: (runId: string) => void) => Promise<void>;
  cancelRun: () => Promise<void>;
  abortActiveStream: () => void;
  loadRun: (runId: string, opts?: { silent?: boolean }) => Promise<void>;
  resumePolling: (runId: string) => void;
  stopPolling: () => void;
  reset: () => void;
}

const initialData = {
  runId: null as string | null,
  status: "IDLE" as RunStatus,
  userInput: "",
  selectedDocIds: null as string[] | null,
  modelPreset: "balanced" as "balanced" | "single",
  singleModelId: null as string | null,
  pipelineMode: "full" as VerifyStreamRequest["pipeline_mode"],
  routedIntent: null as string | null,
  routerMethod: null as string | null,
  directReply: null as string | null,
  units: [] as LiveUnitState[],
  skippedSentences: [] as SkippedSentence[],
  auditStage: null as AuditStage,
  revisionNo: 0,
  auditNote: "",
  overallVerdict: null as string | null,
  finalAnswer: null as string | null,
  citations: [] as CitationSnapshot[],
  auditPassed: null as boolean | null,
  revisionCount: 0,
  summaryCounts: {} as Record<string, number>,
  totalLatencyMs: null as number | null,
  totalTokens: 0,
  estimatedCostCny: 0,
  stepCount: 0,
  llmCallCount: 0,
  traces: [] as TraceDetailItem[],
  startedAtMs: null as number | null,
  errorCode: null as string | null,
  errorMessage: null as string | null,
  retryable: false,
  pollingActive: false,
  sseConnected: false,
  lastRequest: null as VerifyStreamRequest | null,
};

let abortCtrl: AbortController | null = null;
let pollTimer: ReturnType<typeof setTimeout> | null = null;
let rafId: number | null = null;
let loadRunSeq = 0;
let pendingQueue: Array<{ event: string; payload: Record<string, unknown>; onCreated?: (id: string) => void }> = [];

function mapDetailToPatch(detail: RunDetailResponse): Partial<VerifyStoreState> {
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
  const llmCount = traces.filter((t) => (t.prompt_tokens || 0) + (t.completion_tokens || 0) > 0).length;
  return {
    runId: detail.run_id,
    status: (detail.status as RunStatus) || "COMPLETED",
    userInput: detail.user_input,
    selectedDocIds: detail.selected_doc_ids ?? null,
    modelPreset: mc.model_preset === "single" ? "single" : "balanced",
    singleModelId: typeof mc.single_model_id === "string" ? mc.single_model_id : null,
    pipelineMode: (detail.pipeline_mode as VerifyStreamRequest["pipeline_mode"]) || "full",
    routedIntent: detail.routed_intent ?? null,
    directReply: detail.overall_verdict === "CHITCHAT" ? detail.final_answer ?? null : null,
    units,
    skippedSentences: (detail.skipped_sentences || []).map((s) => ({
      text: String(s.text ?? ""),
      reason: s.reason ? String(s.reason) : undefined,
    })),
    overallVerdict: detail.overall_verdict ?? null,
    finalAnswer: detail.final_answer ?? null,
    citations: detail.citations || [],
    auditPassed: detail.audit_passed ?? null,
    revisionCount: detail.revision_count ?? 0,
    summaryCounts: detail.summary_counts || {},
    totalLatencyMs: detail.total_latency_ms ?? null,
    totalTokens: detail.total_tokens ?? 0,
    estimatedCostCny: detail.estimated_cost_cny ?? 0,
    traces,
    stepCount: traces.length,
    llmCallCount: llmCount,
    errorMessage: detail.error_message ?? null,
    auditStage: detail.status === "RUNNING" && units.length > 0 ? "synthesizing" : null,
  };
}

function reduceEvent(
  prev: VerifyStoreState,
  event: string,
  p: Record<string, unknown>,
): Partial<VerifyStoreState> {
  if (event === "run_created") {
    return {
      runId: String(p.run_id ?? prev.runId ?? ""),
      status: "RUNNING",
      startedAtMs: prev.startedAtMs ?? Date.now(),
    };
  }
  if (event === "intent_routed") {
    const intent = typeof p.routed_intent === "string" ? p.routed_intent : null;
    return {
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
    return { units, skippedSentences: skipped };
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
    return { units };
  }
  if (event === "unit_verified") {
    const itemId = String(p.item_id ?? "");
    const found = prev.units.some((u) => u.item_id === itemId);
    const updated: LiveUnitState = {
      ...(found ? prev.units.find((u) => u.item_id === itemId)! : {
        item_id: itemId,
        seq_no: Number(p.seq_no ?? prev.units.length + 1),
        item_text: String(p.item_text ?? ""),
        item_type: String(p.item_type ?? "claim"),
      }),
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
    return { units };
  }
  if (event === "audit_status") {
    return {
      auditStage: (p.stage as AuditStage) ?? null,
      revisionNo: Number(p.revision_no ?? 0),
      auditNote: typeof p.note === "string" ? p.note : "",
    };
  }
  if (event === "completed") {
    return {
      status: "COMPLETED",
      auditStage: null,
      overallVerdict: typeof p.overall_verdict === "string" ? p.overall_verdict : null,
      finalAnswer: typeof p.final_answer === "string" ? p.final_answer : "",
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
    return { status: "CANCELLED", auditStage: null };
  }
  if (event === "error") {
    return {
      status: "FAILED",
      auditStage: null,
      errorCode: typeof p.error_code === "string" ? p.error_code : "ERROR",
      errorMessage: typeof p.message === "string" ? p.message : "核查执行失败。",
      retryable: Boolean(p.retryable),
    };
  }
  return {};
}

function clearTimers() {
  if (pollTimer !== null) {
    clearTimeout(pollTimer);
    pollTimer = null;
  }
  if (rafId !== null && typeof cancelAnimationFrame === "function") {
    cancelAnimationFrame(rafId);
    rafId = null;
  }
}

export const useVerifyStore = create<VerifyStoreState>((set, get) => ({
  ...initialData,

  flushPendingEvents: () => {
    if (rafId !== null && typeof cancelAnimationFrame === "function") {
      cancelAnimationFrame(rafId);
      rafId = null;
    }
    if (pendingQueue.length === 0) return;
    const batch = pendingQueue;
    pendingQueue = [];
    let createdId: string | null = null;
    let createdCb: ((id: string) => void) | undefined;
    set((state) => {
      let next: VerifyStoreState = state;
      for (const item of batch) {
        const patch = reduceEvent(next, item.event, item.payload);
        next = { ...next, ...patch };
        if (item.event === "run_created" && next.runId && item.onCreated) {
          createdId = next.runId;
          createdCb = item.onCreated;
        }
      }
      return next;
    });
    if (createdId && createdCb) createdCb(createdId);
  },

  applySseEvent: (eventName, rawData, onCreated) => {
    let parsed: SseEnvelope;
    try {
      parsed = JSON.parse(rawData) as SseEnvelope;
    } catch {
      return;
    }
    const payload = (parsed?.payload ?? {}) as Record<string, unknown>;
    pendingQueue.push({ event: eventName, payload, onCreated });
    const immediate =
      eventName === "run_created" ||
      eventName === "completed" ||
      eventName === "cancelled" ||
      eventName === "error";
    if (immediate || typeof requestAnimationFrame !== "function") {
      get().flushPendingEvents();
      return;
    }
    if (rafId === null) {
      rafId = requestAnimationFrame(() => {
        get().flushPendingEvents();
      });
    }
  },

  startRun: async (req, onCreated) => {
    loadRunSeq++;
    get().stopPolling();
    abortCtrl?.abort();
    pendingQueue = [];
    abortCtrl = new AbortController();
    set({
      ...initialData,
      status: "STARTING",
      lastRequest: req,
      userInput: req.user_input,
      selectedDocIds: req.selected_doc_ids ?? null,
      modelPreset: req.model_preset ?? "balanced",
      singleModelId: req.single_model_id ?? null,
      pipelineMode: req.pipeline_mode ?? "full",
      startedAtMs: Date.now(),
      sseConnected: true,
    });
    try {
      const resp = await fetch("/api/verify/stream", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(req),
        signal: abortCtrl.signal,
      });
      if (!resp.ok || !resp.body) {
        let msg = `请求失败（HTTP ${resp.status}）`;
        let code = `HTTP_${resp.status}`;
        try {
          const errJson = await resp.json();
          msg = extractApiError(errJson, msg);
          if (errJson?.error_code) code = String(errJson.error_code);
        } catch { /* ignore */ }
        set({
          status: "FAILED",
          errorCode: code,
          errorMessage: msg,
          retryable: resp.status === 429 || resp.status >= 502,
          sseConnected: false,
        });
        return;
      }
      const reader = resp.body.getReader();
      const decoder = new TextDecoder();
      const parser = createParser({
        onEvent: (ev: EventSourceMessage) => {
          get().applySseEvent(ev.event || "message", ev.data, onCreated);
        },
      });
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        parser.feed(decoder.decode(value, { stream: true }));
      }
      const tail = decoder.decode();
      if (tail) parser.feed(tail);
      get().flushPendingEvents();
      set({ sseConnected: false });
      const st = get();
      if (st.status === "COMPLETED" && st.runId) {
        // Hydrate traces and backfilled doc_stances[].cite_index silently.
        void get().loadRun(st.runId, { silent: true });
      } else if (st.status === "RUNNING" && st.runId) {
        get().resumePolling(st.runId);
      } else if (st.status === "STARTING") {
        set({
          status: "FAILED",
          errorCode: "STREAM_ENDED_EARLY",
          errorMessage: "核查连接提前断开，请重试。",
          retryable: true,
        });
      }
    } catch (err) {
      if ((err as Error)?.name === "AbortError") {
        set({ sseConnected: false });
        return;
      }
      set({
        status: "FAILED",
        errorCode: "NETWORK_ERROR",
        errorMessage: "连接中断，请检查服务是否运行后重试。",
        retryable: true,
        sseConnected: false,
      });
    }
  },

  cancelRun: async () => {
    const id = get().runId;
    abortCtrl?.abort();
    get().stopPolling();
    if (!id) {
      set({ status: "CANCELLED", sseConnected: false });
      return;
    }
    try {
      await apiClient.POST("/api/runs/{run_id}/cancel", {
        params: { path: { run_id: id } },
      });
    } catch { /* ignore */ }
    set({ status: "CANCELLED", auditStage: null, sseConnected: false });
  },

  abortActiveStream: () => {
    abortCtrl?.abort();
    abortCtrl = null;
    pendingQueue = [];
    if (rafId !== null && typeof cancelAnimationFrame === "function") {
      cancelAnimationFrame(rafId);
      rafId = null;
    }
    set({ sseConnected: false });
  },

  loadRun: async (runId, opts) => {
    const seq = ++loadRunSeq;
    const silent = Boolean(opts?.silent);
    const { data, error, response } = await apiClient.GET("/api/runs/{run_id}", {
      params: { path: { run_id: runId } },
    });
    if (seq !== loadRunSeq) return;
    if (error || !data) {
      if (silent) return;
      set({
        status: "FAILED",
        errorCode: response.status === 404 ? "RUN_NOT_FOUND" : `HTTP_${response.status}`,
        errorMessage: extractApiError(error, response.status === 404 ? "核查记录不存在。" : "加载报告失败。"),
      });
      return;
    }
    const patch = mapDetailToPatch(data);
    if (silent) {
      const prev = get();
      if (prev.runId !== runId) return;
      const prevById = new Map(prev.units.map((u) => [u.item_id, u]));
      const mergedUnits = (patch.units || []).map((u) => {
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
      set({
        ...patch,
        units: mergedUnits,
        stepCount: patch.stepCount || prev.stepCount,
        llmCallCount: patch.llmCallCount || prev.llmCallCount,
      });
      return;
    }
    set(patch);
  },

  resumePolling: (runId) => {
    get().stopPolling();
    set({ pollingActive: true });
    const tick = async () => {
      if (!get().pollingActive) return;
      const { data, error } = await apiClient.GET("/api/runs/{run_id}", {
        params: { path: { run_id: runId } },
      });
      if (!get().pollingActive) return;
      if (!error && data) {
        set(mapDetailToPatch(data));
        if (data.status !== "RUNNING") {
          set({ pollingActive: false });
          return;
        }
      }
      pollTimer = setTimeout(() => void tick(), 1500);
    };
    pollTimer = setTimeout(() => void tick(), 1500);
  },

  stopPolling: () => {
    if (pollTimer !== null) {
      clearTimeout(pollTimer);
      pollTimer = null;
    }
    set({ pollingActive: false });
  },

  reset: () => {
    loadRunSeq++;
    clearTimers();
    abortCtrl?.abort();
    abortCtrl = null;
    pendingQueue = [];
    set({ ...initialData });
  },
}));
