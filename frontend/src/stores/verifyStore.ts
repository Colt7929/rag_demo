import { createParser, type EventSourceMessage } from "eventsource-parser";
import { create } from "zustand";
import { apiClient, extractApiError } from "@/api/client";
import type { SseEnvelope, VerifyStreamRequest } from "@/api/types";
import {
  createEmptyTurn,
  mapDetailToTurn,
  mergeHydratedTurn,
  reduceTurnEvent,
  sortTurns,
  type AuditStage,
  type RunStatus,
  type TurnState,
} from "./verifyTypes";

export type { AuditStage, RunStatus, TurnState };

type OnCreatedFn = (runId: string, sessionId?: string | null) => void;

export interface VerifyStoreState extends Omit<TurnState, "runId" | "turnIndex"> {
  runId: string | null;
  turnIndex: number;
  sessionId: string | null;
  title: string;
  projectId: string | null;
  turns: TurnState[];
  activeRunId: string | null;
  loadingSession: boolean;
  sessionError: string | null;
  pollingActive: boolean;
  sseConnected: boolean;
  lastRequest: VerifyStreamRequest | null;
  applySseEvent: (eventName: string, rawData: string, onCreated?: OnCreatedFn) => void;
  flushPendingEvents: () => void;
  startRun: (req: VerifyStreamRequest, onCreated?: OnCreatedFn) => Promise<void>;
  cancelRun: (targetRunId?: string) => Promise<void>;
  abortActiveStream: () => void;
  loadSession: (sessionId: string, opts?: { silent?: boolean }) => Promise<void>;
  loadRun: (runId: string, opts?: { silent?: boolean }) => Promise<void>;
  resumePolling: (runId: string) => void;
  stopPolling: () => void;
  reset: () => void;
}
const emptyMirror = {
  runId: null as string | null,
  turnIndex: 1,
  status: "IDLE" as RunStatus,
  userInput: "",
  selectedDocIds: null as string[] | null,
  modelPreset: "balanced" as string,
  singleModelId: null as string | null,
  pipelineMode: "full" as VerifyStreamRequest["pipeline_mode"],
  routedIntent: null as string | null,
  routerMethod: null as string | null,
  directReply: null as string | null,
  units: [],
  skippedSentences: [],
  auditStage: null as AuditStage,
  revisionNo: 0,
  auditNote: "",
  overallVerdict: null as string | null,
  finalAnswer: null as string | null,
  suggestedQuestions: [] as string[],
  citations: [],
  auditPassed: null as boolean | null,
  revisionCount: 0,
  summaryCounts: {} as Record<string, number>,
  totalLatencyMs: null as number | null,
  totalTokens: 0,
  estimatedCostCny: 0,
  stepCount: 0,
  llmCallCount: 0,
  traces: [],
  startedAtMs: null as number | null,
  errorCode: null as string | null,
  errorMessage: null as string | null,
  retryable: false,
};

const initialSession = {
  ...emptyMirror,
  sessionId: null as string | null,
  title: "",
  projectId: null as string | null,
  turns: [] as TurnState[],
  activeRunId: null as string | null,
  loadingSession: false,
  sessionError: null as string | null,
  pollingActive: false,
  sseConnected: false,
  lastRequest: null as VerifyStreamRequest | null,
};
let abortCtrl: AbortController | null = null;
let pollTimer: ReturnType<typeof setTimeout> | null = null;
let rafId: number | null = null;
let loadSeq = 0;
let streamSeq = 0;
let pollSeq = 0;
let pendingSeq = 0;
let streamingTempId: string | null = null;
let pendingQueue: Array<{
  event: string;
  runId: string;
  payload: Record<string, unknown>;
  onCreated?: OnCreatedFn;
}> = [];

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

function mirrorOf(turn: TurnState | undefined) {
  if (!turn) return emptyMirror;
  return { ...turn };
}

function findStreamTargetIndex(turns: TurnState[], eventRunId: string): number {
  if (streamingTempId) {
    const tmpIdx = turns.findIndex((t) => t.runId === streamingTempId);
    if (tmpIdx >= 0) return tmpIdx;
  }
  if (eventRunId) {
    const byId = turns.findIndex((t) => t.runId === eventRunId);
    if (byId >= 0) return byId;
  }
  return turns.length - 1;
}

function upsertTurn(turns: TurnState[], nextTurn: TurnState): TurnState[] {
  const idx = turns.findIndex((t) => t.runId === nextTurn.runId);
  if (idx >= 0) {
    const copy = [...turns];
    copy[idx] = nextTurn;
    return sortTurns(copy);
  }
  return sortTurns([...turns, nextTurn]);
}
export const useVerifyStore = create<VerifyStoreState>((set, get) => ({
  ...initialSession,

  flushPendingEvents: () => {
    if (rafId !== null && typeof cancelAnimationFrame === "function") {
      cancelAnimationFrame(rafId);
      rafId = null;
    }
    if (pendingQueue.length === 0) return;
    const batch = pendingQueue;
    pendingQueue = [];
    let created: { runId: string; sessionId: string | null; cb: OnCreatedFn } | null = null;
    set((state) => {
      let turns = state.turns;
      let sessionId = state.sessionId;
      let activeRunId = state.activeRunId;
      let latestIdx = -1;
      for (const item of batch) {
        const p = item.payload;
        if (item.event === "run_created" && typeof p.session_id === "string") {
          sessionId = p.session_id;
        }
        let idx = findStreamTargetIndex(turns, item.runId);
        if (idx < 0) {
          const rid = String(p.run_id ?? item.runId ?? `run-${++pendingSeq}`);
          const synthetic = createEmptyTurn(
            state.lastRequest ?? {
              user_input: state.userInput,
              model_preset: state.modelPreset,
              pipeline_mode: state.pipelineMode,
              use_cache: true,
            },
            rid,
            typeof p.turn_index === "number" ? p.turn_index : 1,
          );
          turns = [...turns, synthetic];
          idx = turns.length - 1;
        }
        const prevTurn = turns[idx];
        const nextTurn = reduceTurnEvent(prevTurn, item.event, p);
        turns = [...turns];
        turns[idx] = nextTurn;
        latestIdx = idx;
        if (item.event === "run_created") {
          streamingTempId = null;
          activeRunId = nextTurn.runId;
          if (item.onCreated) {
            created = { runId: nextTurn.runId, sessionId, cb: item.onCreated };
          }
        } else if (
          item.event === "completed" ||
          item.event === "cancelled" ||
          item.event === "error"
        ) {
          if (activeRunId === nextTurn.runId) activeRunId = null;
        }
      }
      const mirror = latestIdx >= 0 ? mirrorOf(turns[latestIdx]) : mirrorOf(turns[turns.length - 1]);
      return { ...state, ...mirror, sessionId, activeRunId, turns };
    });
    if (created) {
      const c: { runId: string; sessionId: string | null; cb: OnCreatedFn } = created;
      if (c.sessionId) c.cb(c.runId, c.sessionId);
      else c.cb(c.runId);
    }
  },
  applySseEvent: (eventName, rawData, onCreated) => {
    let parsed: SseEnvelope;
    try {
      parsed = JSON.parse(rawData) as SseEnvelope;
    } catch {
      return;
    }
    const payload = (parsed?.payload ?? {}) as Record<string, unknown>;
    pendingQueue.push({
      event: eventName,
      runId: String(parsed?.run_id ?? payload.run_id ?? ""),
      payload,
      onCreated,
    });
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
      rafId = requestAnimationFrame(() => get().flushPendingEvents());
    }
  },

  startRun: async (req, onCreated) => {
    loadSeq++;
    const myStreamSeq = ++streamSeq;
    get().stopPolling();
    abortCtrl?.abort();
    pendingQueue = [];
    const myCtrl = new AbortController();
    abortCtrl = myCtrl;
    const prev = get();
    const appendMode = Boolean(req.session_id && prev.sessionId === req.session_id);
    const maxTurn = appendMode ? prev.turns.reduce((m, t) => Math.max(m, t.turnIndex), 0) : 0;
    const tempId = `__pending__${++pendingSeq}`;
    streamingTempId = tempId;
    const newTurn = createEmptyTurn(req, tempId, maxTurn + 1);
    const nextTurns = appendMode ? [...prev.turns, newTurn] : [newTurn];
    set({
      ...(appendMode ? prev : initialSession),
      ...mirrorOf(newTurn),
      sessionId: appendMode ? prev.sessionId : (req.session_id ?? null),
      projectId: req.project_id ?? (appendMode ? prev.projectId : null),
      turns: nextTurns,
      activeRunId: tempId,
      lastRequest: req,
      sseConnected: true,
      sessionError: null,
    });
    const patchActiveTurn = (patch: Partial<TurnState>) => {
      set((state) => {
        const idx = findStreamTargetIndex(state.turns, state.activeRunId || "");
        if (idx < 0) return { ...state, ...patch, sseConnected: false, activeRunId: null };
        const updated: TurnState = { ...state.turns[idx], ...patch };
        const turns = [...state.turns];
        turns[idx] = updated;
        return {
          ...state,
          ...mirrorOf(updated),
          turns,
          sseConnected: false,
          activeRunId: updated.status === "RUNNING" ? updated.runId : null,
        };
      });
    };
    try {
      const resp = await fetch("/api/verify/stream", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(req),
        signal: myCtrl.signal,
      });
      if (myStreamSeq !== streamSeq) return;
      if (!resp.ok || !resp.body) {
        let msg = `请求失败（HTTP ${resp.status}）`;
        let code = `HTTP_${resp.status}`;
        try {
          const errJson = await resp.json();
          msg = extractApiError(errJson, msg);
          if (errJson?.error_code) code = String(errJson.error_code);
        } catch { /* ignore */ }
        if (myStreamSeq !== streamSeq) return;
        patchActiveTurn({
          status: "FAILED",
          errorCode: code,
          errorMessage: msg,
          retryable: resp.status === 429 || resp.status >= 502,
        });
        streamingTempId = null;
        return;
      }
      const reader = resp.body.getReader();
      const decoder = new TextDecoder();
      const parser = createParser({
        onEvent: (ev: EventSourceMessage) => {
          if (myStreamSeq !== streamSeq) return;
          get().applySseEvent(ev.event || "message", ev.data, onCreated);
        },
      });
      while (true) {
        const { done, value } = await reader.read();
        if (myStreamSeq !== streamSeq) return;
        if (done) break;
        parser.feed(decoder.decode(value, { stream: true }));
      }
      if (myStreamSeq !== streamSeq) return;
      const tail = decoder.decode();
      if (tail) parser.feed(tail);
      get().flushPendingEvents();
      set({ sseConnected: false });
      const st = get();
      if (st.status === "COMPLETED" && st.runId) {
        void get().loadRun(st.runId, { silent: true });
      } else if (st.status === "RUNNING" && st.runId && !st.runId.startsWith("__pending__")) {
        get().resumePolling(st.runId);
      } else if (st.status === "STARTING") {
        patchActiveTurn({
          status: "FAILED",
          errorCode: "STREAM_ENDED_EARLY",
          errorMessage: "核查连接提前断开，请重试。",
          retryable: true,
        });
      }
      streamingTempId = null;
    } catch (err) {
      if (myStreamSeq !== streamSeq) return;
      streamingTempId = null;
      if ((err as Error)?.name === "AbortError") {
        set({ sseConnected: false });
        return;
      }
      const cur = get();
      const realId =
        cur.activeRunId && !cur.activeRunId.startsWith("__pending__")
          ? cur.activeRunId
          : cur.runId && !cur.runId.startsWith("__pending__")
            ? cur.runId
            : null;
      if (realId) {
        set({ sseConnected: false });
        get().resumePolling(realId);
        return;
      }
      patchActiveTurn({
        status: "FAILED",
        errorCode: "NETWORK_ERROR",
        errorMessage: "连接中断，请检查服务是否运行后重试。",
        retryable: true,
      });
    }
  },

  cancelRun: async (targetRunId) => {
    const id = targetRunId || get().activeRunId || get().runId;
    streamSeq++;
    abortCtrl?.abort();
    abortCtrl = null;
    streamingTempId = null;
    get().stopPolling();
    const markCancelled = () => {
      set((state) => {
        if (!id) return { ...state, status: "CANCELLED", sseConnected: false, activeRunId: null };
        const idx = state.turns.findIndex((t) => t.runId === id);
        if (idx < 0) {
          return { ...state, status: "CANCELLED", auditStage: null, sseConnected: false, activeRunId: null };
        }
        const updated: TurnState = { ...state.turns[idx], status: "CANCELLED", auditStage: null };
        const turns = [...state.turns];
        turns[idx] = updated;
        return { ...state, ...mirrorOf(updated), turns, sseConnected: false, activeRunId: null };
      });
    };
    if (!id || id.startsWith("__pending__")) {
      markCancelled();
      return;
    }
    try {
      await apiClient.POST("/api/runs/{run_id}/cancel", {
        params: { path: { run_id: id } },
      });
    } catch { /* ignore */ }
    markCancelled();
  },

  abortActiveStream: () => {
    streamSeq++;
    abortCtrl?.abort();
    abortCtrl = null;
    streamingTempId = null;
    pendingQueue = [];
    if (rafId !== null && typeof cancelAnimationFrame === "function") {
      cancelAnimationFrame(rafId);
      rafId = null;
    }
    set({ sseConnected: false, activeRunId: null });
  },

  loadSession: async (sessionId, opts) => {
    const seq = ++loadSeq;
    const silent = Boolean(opts?.silent);
    if (!silent) {
      get().stopPolling();
      if (get().sessionId !== sessionId && get().sseConnected) {
        get().abortActiveStream();
      }
      set({ loadingSession: true, sessionError: null });
    }
    const { data, error, response } = await apiClient.GET("/api/sessions/{session_id}", {
      params: { path: { session_id: sessionId } },
    });
    if (seq !== loadSeq) return;
    if (error || !data) {
      if (silent) return;
      set({
        loadingSession: false,
        sessionError: extractApiError(
          error,
          response.status === 404 ? "会话不存在或已删除。" : "加载会话失败。",
        ),
        errorCode: response.status === 404 ? "SESSION_NOT_FOUND" : `HTTP_${response.status}`,
      });
      return;
    }
    const prev = get();
    const prevMap = new Map(prev.sessionId === sessionId ? prev.turns.map((t) => [t.runId, t]) : []);
    const turns = sortTurns((data.turns || []).map((d) => {
      const mapped = mapDetailToTurn(d);
      return silent ? mergeHydratedTurn(prevMap.get(mapped.runId), mapped) : mapped;
    }));
    const running = turns.find((t) => t.status === "RUNNING");
    const focusTurn = running ?? turns[turns.length - 1];
    set({
      sessionId: data.session_id,
      title: data.title,
      projectId: data.project_id ?? null,
      turns,
      activeRunId: running?.runId ?? null,
      loadingSession: false,
      sessionError: null,
      ...mirrorOf(focusTurn),
    });
  },

  loadRun: async (runId, opts) => {
    const seq = ++loadSeq;
    const silent = Boolean(opts?.silent);
    const { data, error, response } = await apiClient.GET("/api/runs/{run_id}", {
      params: { path: { run_id: runId } },
    });
    if (seq !== loadSeq) return;
    if (error || !data) {
      if (silent) return;
      set({
        status: "FAILED",
        errorCode: response.status === 404 ? "RUN_NOT_FOUND" : `HTTP_${response.status}`,
        errorMessage: extractApiError(
          error,
          response.status === 404 ? "核查记录不存在。" : "加载报告失败。",
        ),
      });
      return;
    }
    const mapped = mapDetailToTurn(data);
    if (silent) {
      const prev = get();
      const existing = prev.turns.find((t) => t.runId === runId);
      if (prev.runId !== runId && !existing) return;
      const merged = mergeHydratedTurn(existing, mapped);
      const turns = upsertTurn(prev.turns, merged);
      set({
        ...prev,
        ...(prev.runId === runId ? mirrorOf(merged) : {}),
        sessionId: prev.sessionId ?? data.session_id ?? null,
        projectId: prev.projectId ?? data.project_id ?? null,
        turns,
      });
      return;
    }
    set({
      ...mirrorOf(mapped),
      sessionId: data.session_id ?? null,
      projectId: data.project_id ?? null,
      turns: [mapped],
      activeRunId: mapped.status === "RUNNING" ? mapped.runId : null,
      sessionError: null,
    });
  },
  resumePolling: (runId) => {
    get().stopPolling();
    const myPollSeq = ++pollSeq;
    let attempts = 0;
    const maxAttempts = 120;
    set({ pollingActive: true });
    const tick = async () => {
      if (myPollSeq !== pollSeq || !get().pollingActive) return;
      attempts += 1;
      const { data, error } = await apiClient.GET("/api/runs/{run_id}", {
        params: { path: { run_id: runId } },
      });
      if (myPollSeq !== pollSeq || !get().pollingActive) return;
      if (!error && data) {
        const curSession = get().sessionId;
        if (curSession && data.session_id && data.session_id !== curSession) {
          set({ pollingActive: false });
          return;
        }
        const mapped = mapDetailToTurn(data);
        set((state) => {
          const prev = state.turns.find((t) => t.runId === runId);
          const merged = mergeHydratedTurn(prev, mapped);
          const turns = upsertTurn(state.turns, merged);
          const isFocus = state.runId === runId || state.activeRunId === runId || state.turns.length <= 1;
          return {
            ...state,
            ...(isFocus ? mirrorOf(merged) : {}),
            turns,
            activeRunId: merged.status === "RUNNING" ? merged.runId : (state.activeRunId === runId ? null : state.activeRunId),
          };
        });
        if (data.status !== "RUNNING") {
          set({ pollingActive: false });
          return;
        }
      }
      if (attempts >= maxAttempts) {
        set({ pollingActive: false });
        return;
      }
      const delay =
        attempts <= 3
          ? 1500
          : Math.min(5000, Math.round(1500 * Math.pow(1.15, Math.min(attempts - 3, 10))));
      pollTimer = setTimeout(() => void tick(), delay);
    };
    pollTimer = setTimeout(() => void tick(), 1500);
  },

  stopPolling: () => {
    pollSeq++;
    if (pollTimer !== null) {
      clearTimeout(pollTimer);
      pollTimer = null;
    }
    set({ pollingActive: false });
  },

  reset: () => {
    loadSeq++;
    streamSeq++;
    pollSeq++;
    clearTimers();
    abortCtrl?.abort();
    abortCtrl = null;
    streamingTempId = null;
    pendingQueue = [];
    set({ ...initialSession });
  },
}));
