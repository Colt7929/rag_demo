import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useVerifyStore } from "@/stores/verifyStore";
import { apiClient } from "@/api/client";

function env(event: string, runId: string, payload: Record<string, unknown>, seq = 1) {
  return { event, raw: JSON.stringify({ seq, run_id: runId, ts_offset_ms: seq * 50, payload }) };
}

describe("verifyStore POST SSE & polling recovery", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    useVerifyStore.getState().reset();
  });

  afterEach(() => {
    useVerifyStore.getState().reset();
    vi.restoreAllMocks();
    vi.useRealTimers();
  });

  it("merges full SSE lifecycle per frame and never exposes draft before completed", () => {
    const rafQueue: FrameRequestCallback[] = [];
    vi.stubGlobal("requestAnimationFrame", (cb: FrameRequestCallback) => {
      rafQueue.push(cb);
      return rafQueue.length;
    });
    vi.stubGlobal("cancelAnimationFrame", vi.fn());

    const onCreated = vi.fn();
    const s = useVerifyStore.getState();

    const e1 = env("run_created", "run-1", { run_id: "run-1", status: "RUNNING" }, 1);
    s.applySseEvent(e1.event, e1.raw, onCreated);
    expect(onCreated).toHaveBeenCalledWith("run-1");
    expect(useVerifyStore.getState().status).toBe("RUNNING");
    expect(useVerifyStore.getState().finalAnswer).toBeNull();

    const e2 = env("intent_routed", "run-1", { routed_intent: "claim_verify", router_method: "llm" }, 2);
    const e3 = env("decomposed", "run-1", {
      units: [{ item_id: "u1", seq_no: 1, item_text: "总学分160", item_type: "claim" }],
      skipped_sentences: [{ text: "我觉得不错", reason: "主观表述" }],
    }, 3);
    const e4 = env("unit_status", "run-1", {
      item_id: "u1",
      stage: "rewriting_r2",
      original_query: "总学分160",
      rewritten_query: "2024 培养方案 总学分",
      rerank_top_score: 0.42,
    }, 4);
    s.applySseEvent(e2.event, e2.raw);
    s.applySseEvent(e3.event, e3.raw);
    s.applySseEvent(e4.event, e4.raw);

    // Coalesced into a single animation frame before flush
    expect(rafQueue.length).toBe(1);
    expect(useVerifyStore.getState().units.length).toBe(0);
    rafQueue.shift()!(16);
    expect(useVerifyStore.getState().units[0].stage).toBe("rewriting_r2");
    expect(useVerifyStore.getState().skippedSentences).toHaveLength(1);
    expect(useVerifyStore.getState().finalAnswer).toBeNull();

    const e5 = env("unit_verified", "run-1", {
      item_id: "u1",
      verdict: "SUPPORTED",
      rationale: "原文一致",
      duration_ms: 320,
    }, 5);
    const e6 = env("audit_status", "run-1", { stage: "faithfulness_checking", revision_no: 0 }, 6);
    s.applySseEvent(e5.event, e5.raw);
    s.applySseEvent(e6.event, e6.raw);
    useVerifyStore.getState().flushPendingEvents();
    expect(useVerifyStore.getState().units[0].stage).toBe("done");
    expect(useVerifyStore.getState().units[0].verdict).toBe("SUPPORTED");
    expect(useVerifyStore.getState().auditStage).toBe("faithfulness_checking");
    expect(useVerifyStore.getState().finalAnswer).toBeNull();

    const e7 = env("completed", "run-1", {
      status: "COMPLETED",
      overall_verdict: "SUPPORTED",
      final_answer: "确认总学分为160[[cite:1]]。",
      citations: [],
      audit_passed: true,
      revision_count: 0,
      summary_counts: { SUPPORTED: 1 },
      total_latency_ms: 900,
      total_tokens: 120,
      estimated_cost_cny: 0.001,
      step_count: 4,
      llm_call_count: 2,
    }, 7);
    s.applySseEvent(e7.event, e7.raw);
    const done = useVerifyStore.getState();
    expect(done.status).toBe("COMPLETED");
    expect(done.finalAnswer).toContain("[[cite:1]]");
    expect(done.auditStage).toBeNull();
  });

  it("skips verification units for CHITCHAT intent", () => {
    const s = useVerifyStore.getState();
    s.applySseEvent("intent_routed", env("intent_routed", "run-2", {
      routed_intent: "CHITCHAT",
      router_method: "rule",
      direct_reply: "你好！",
    }).raw);
    s.flushPendingEvents();
    expect(useVerifyStore.getState().routedIntent).toBe("CHITCHAT");
    expect(useVerifyStore.getState().units).toEqual([]);
    expect(useVerifyStore.getState().directReply).toBe("你好！");
  });

  it("switches to 1.5s polling when resuming a RUNNING run", async () => {
    const getSpy = vi.spyOn(apiClient, "GET");
    getSpy
      .mockResolvedValueOnce({
        data: {
          run_id: "run-poll",
          user_input: "测试",
          status: "RUNNING",
          pipeline_mode: "full",
          skipped_sentences: [],
          citations: [],
          revision_count: 0,
          summary_counts: {},
          total_tokens: 0,
          estimated_cost_cny: 0,
          created_at: new Date().toISOString(),
          verdicts: [],
          traces: [],
        },
        response: new Response(null, { status: 200 }),
      } as never)
      .mockResolvedValueOnce({
        data: {
          run_id: "run-poll",
          user_input: "测试",
          status: "COMPLETED",
          pipeline_mode: "full",
          overall_verdict: "SUPPORTED",
          final_answer: "已完成",
          skipped_sentences: [],
          citations: [],
          revision_count: 0,
          summary_counts: { SUPPORTED: 1 },
          total_tokens: 50,
          estimated_cost_cny: 0.001,
          created_at: new Date().toISOString(),
          verdicts: [],
          traces: [],
        },
        response: new Response(null, { status: 200 }),
      } as never);

    useVerifyStore.getState().resumePolling("run-poll");
    await vi.advanceTimersByTimeAsync(1500);
    expect(getSpy).toHaveBeenCalledTimes(1);
    expect(useVerifyStore.getState().pollingActive).toBe(true);
    await vi.advanceTimersByTimeAsync(1500);
    expect(getSpy).toHaveBeenCalledTimes(2);
    expect(useVerifyStore.getState().status).toBe("COMPLETED");
    expect(useVerifyStore.getState().pollingActive).toBe(false);
  });
});
