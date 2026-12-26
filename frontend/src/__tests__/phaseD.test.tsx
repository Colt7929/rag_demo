import { afterEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { LazyMotion, domAnimation } from "motion/react";
import { apiClient } from "@/api/client";
import type { CitationSnapshot, DocStanceItem } from "@/api/types";
import { CiteBadge } from "@/components/CiteBadge";
import { ConflictCard } from "@/components/ConflictCard";
import { FollowUpChips } from "@/components/FollowUpChips";
import { InputComposer } from "@/components/InputComposer";
import { InspectorPanel } from "@/components/InspectorPanel";
import { ThinkingAccordion } from "@/components/ThinkingAccordion";
import { CompactUploadBar } from "@/components/library/CompactUploadBar";
import { RunPage } from "@/pages/RunPage";
import { useUiStore } from "@/stores/uiStore";
import { useVerifyStore } from "@/stores/verifyStore";

const cite1: CitationSnapshot = {
  cite_index: 1,
  ev_id: "D1_P001_S001",
  doc_id: "doc-1",
  doc_name: "培养方案.pdf",
  doc_version: "v2025",
  effective_date: "2025-09-01",
  section_title: "总则",
  page_no: 2,
  excerpt: "总学分为160学分。",
  hard_audit_passed: true,
  doc_deleted: false,
};

afterEach(() => {
  act(() => {
    useVerifyStore.getState().reset();
    useUiStore.setState({
      inspectorOpen: false,
      inspectorTab: "source",
      inspectorRunId: null,
      inspectorTarget: null,
    });
  });
  vi.useRealTimers();
  vi.restoreAllMocks();
});
describe("Phase D conversational workbench", () => {
  it("ThinkingAccordion starts expanded while running and auto-collapses when completed", () => {
    const onOpenTrace = vi.fn();
    const baseProps = {
      routedIntent: "QUESTION_VERIFY",
      units: [{ item_id: "u1", seq_no: 1, item_text: "总学分要求", item_type: "claim", stage: "retrieving_r1" as const }],
      skippedSentences: [],
      auditStage: null,
      auditPassed: true,
      revisionCount: 0,
      docCount: 2,
      totalLatencyMs: 12700,
      totalTokens: 320,
      estimatedCostCny: 0.002,
      startedAtMs: Date.now() - 1000,
      stepCount: 5,
      llmCallCount: 2,
      onInspectStance: vi.fn(),
      onOpenTrace,
    };

    const { rerender } = render(<ThinkingAccordion {...baseProps} status="RUNNING" />);
    expect(screen.getByTestId("thinking-details")).toBeInTheDocument();
    expect(screen.getByText(/正在跨 2 份文档检索与交叉核对/)).toBeInTheDocument();

    rerender(<ThinkingAccordion {...baseProps} status="COMPLETED" />);
    expect(screen.queryByTestId("thinking-details")).not.toBeInTheDocument();
    const chip = screen.getByRole("button", { name: /已思考并核查 2 份文档/ });
    fireEvent.click(chip);
    expect(screen.getByTestId("thinking-details")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /在右侧查看轨迹瀑布图/ }));
    expect(onOpenTrace).toHaveBeenCalledTimes(1);

    rerender(<ThinkingAccordion {...baseProps} status="COMPLETED" docCount={0} />);
    expect(screen.getByRole("button", { name: /已思考并完成核查/ })).toBeInTheDocument();
  });

  it("FollowUpChips limits to 3 items, fires click, and respects disabled", () => {
    const onSelect = vi.fn();
    const { rerender } = render(
      <FollowUpChips questions={["问1", "问2", "问3", "问4"]} onSelect={onSelect} />,
    );
    expect(screen.getAllByRole("button")).toHaveLength(3);
    fireEvent.click(screen.getByRole("button", { name: "问2" }));
    expect(onSelect).toHaveBeenCalledWith("问2");

    rerender(<FollowUpChips questions={["问1"]} disabled={true} onSelect={onSelect} />);
    expect(screen.getByRole("button", { name: "问1" })).toBeDisabled();
  });
  it("CiteBadge clears hover timer and closes popover immediately on click", () => {
    vi.useFakeTimers();
    const onOpen = vi.fn();
    render(<CiteBadge citeIndex={1} citation={cite1} onOpen={onOpen} />);
    const btn = screen.getByRole("button", { name: /引用 1/ });
    fireEvent.mouseEnter(btn);
    act(() => {
      vi.advanceTimersByTime(160);
    });
    expect(screen.getByText("在原文中查看 →")).toBeInTheDocument();
    fireEvent.click(btn);
    expect(onOpen).toHaveBeenCalledTimes(1);
    act(() => {
      vi.advanceTimersByTime(300);
    });
    expect(screen.queryByText("在原文中查看 →")).not.toBeInTheDocument();
  });

  it("InspectorPanel preserves runId when navigating next/prev citations", async () => {
    const cite2: CitationSnapshot = { ...cite1, cite_index: 2, ev_id: "D1_P002_S001", page_no: 4 };
    vi.spyOn(apiClient, "GET").mockResolvedValue({
      data: undefined,
      error: { message: "not found" },
      response: new Response(null, { status: 404 }),
    } as never);
    act(() => {
      useUiStore.getState().openCitation({
        runId: "turn-run-A",
        docId: "doc-1",
        evId: cite1.ev_id,
        citeIndex: 1,
        fallback: cite1,
        docDeleted: true,
      });
    });
    render(
      <LazyMotion features={domAnimation}>
        <InspectorPanel runId="turn-run-A" citations={[cite1, cite2]} traces={[]} />
      </LazyMotion>,
    );
    fireEvent.click(screen.getByRole("button", { name: /下一处/ }));
    await waitFor(() => {
      expect(useUiStore.getState().inspectorTarget?.runId).toBe("turn-run-A");
      expect(useUiStore.getState().inspectorTarget?.citeIndex).toBe(2);
    });
  });

  it("ConflictCard disambiguates duplicate filenames in select options", () => {
    const stances: DocStanceItem[] = [
      { doc_id: "d1", doc_name: "同一方案.pdf", doc_version: "v2023", page_no: 2, cite_index: 1, stance: "SUPPORTS", ev_id: "EV_000111", excerpt: "A", doc_deleted: false },
      { doc_id: "d1", doc_name: "同一方案.pdf", doc_version: "v2025", page_no: 5, cite_index: 2, stance: "REFUTES", ev_id: "EV_000222", excerpt: "B", doc_deleted: false },
      { doc_id: "d1", doc_name: "同一方案.pdf", doc_version: "v2025", stance: "NEUTRAL", ev_id: "EV_000999", excerpt: "C", doc_deleted: false },
    ];
    render(
      <ConflictCard conflictType="numeric_scope" conflictPoint="学分" stances={stances} onInspectStance={vi.fn()} />,
    );
    const selectA = screen.getByLabelText("选择文档 A") as HTMLSelectElement;
    const labels = Array.from(selectA.options).map((o) => o.text);
    expect(labels[0]).toContain("同一方案.pdf · v2023 · 第2页 · [1]");
    expect(labels[1]).toContain("同一方案.pdf · v2025 · 第5页 · [2]");
    expect(labels[2]).toContain("000999");
  });
  it("RunPage renders standalone view when session_id is null and redirects when present", async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    vi.spyOn(apiClient, "GET").mockResolvedValueOnce({
      data: {
        run_id: "r-null", session_id: null, turn_index: 1, user_input: "单轮兼容问题",
        status: "COMPLETED", pipeline_mode: "full", overall_verdict: "SUPPORTED",
        final_answer: "单轮兼容性答案", skipped_sentences: [], citations: [],
        revision_count: 0, summary_counts: { SUPPORTED: 1 }, total_tokens: 20,
        estimated_cost_cny: 0, created_at: new Date().toISOString(), verdicts: [], traces: [],
      },
      response: new Response(null, { status: 200 }),
    } as never);

    const { unmount } = render(
      <QueryClientProvider client={qc}>
        <LazyMotion features={domAnimation}>
          <MemoryRouter initialEntries={["/runs/r-null"]}>
            <Routes>
              <Route path="/runs/:id" element={<RunPage />} />
              <Route path="/sessions/:sessionId" element={<div>SessionTarget</div>} />
            </Routes>
          </MemoryRouter>
        </LazyMotion>
      </QueryClientProvider>,
    );
    expect(await screen.findByText("单轮兼容性答案")).toBeInTheDocument();
    unmount();

    useVerifyStore.getState().reset();
    vi.spyOn(apiClient, "GET").mockResolvedValueOnce({
      data: {
        run_id: "r-sess", session_id: "s-123", turn_index: 1, user_input: "会话问题",
        status: "COMPLETED", pipeline_mode: "full", overall_verdict: "SUPPORTED",
        final_answer: "ok", skipped_sentences: [], citations: [],
        revision_count: 0, summary_counts: {}, total_tokens: 10,
        estimated_cost_cny: 0, created_at: new Date().toISOString(), verdicts: [], traces: [],
      },
      response: new Response(null, { status: 200 }),
    } as never);
    render(
      <QueryClientProvider client={qc}>
        <LazyMotion features={domAnimation}>
          <MemoryRouter initialEntries={["/runs/r-sess"]}>
            <Routes>
              <Route path="/runs/:id" element={<RunPage />} />
              <Route path="/sessions/:sessionId" element={<div>SessionTarget</div>} />
            </Routes>
          </MemoryRouter>
        </LazyMotion>
      </QueryClientProvider>,
    );
    await waitFor(() => expect(screen.getByText("SessionTarget")).toBeInTheDocument());
  });
  it("InputComposer docked mode renders stop button when running and CompactUploadBar widens inputs", () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const onCancel = vi.fn();
    vi.spyOn(apiClient, "GET").mockResolvedValue({ data: [], response: new Response(null, { status: 200 }) } as never);
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <InputComposer variant="docked" isRunning={true} onSubmit={vi.fn()} onCancel={onCancel} />
          <CompactUploadBar
            projects={[]}
            defaultProjectId=""
            defaultVersion=""
            defaultEffectiveDate=""
            onChangeProject={vi.fn()}
            onChangeVersion={vi.fn()}
            onChangeEffectiveDate={vi.fn()}
            onTriggerUpload={vi.fn()}
          />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    fireEvent.click(screen.getByRole("button", { name: "停止核查" }));
    expect(onCancel).toHaveBeenCalledTimes(1);
    expect(screen.getByLabelText("上传预设版本").className).toContain("w-[116px]");
    expect(screen.getByLabelText("上传预设生效日期").className).toContain("w-[152px]");
  });

  it("ThinkingAccordion shows truthful summary chip for CANCELLED and FAILED turns", () => {
    const common = {
      routedIntent: "QUESTION_VERIFY",
      units: [{ item_id: "u1", seq_no: 1, item_text: "单元1", item_type: "claim", stage: "done" as const }],
      skippedSentences: [],
      auditStage: null,
      auditPassed: null,
      revisionCount: 0,
      docCount: 2,
      totalLatencyMs: 3200,
      totalTokens: 100,
      estimatedCostCny: 0.001,
      startedAtMs: null,
      stepCount: 2,
      llmCallCount: 1,
      onInspectStance: vi.fn(),
      onOpenTrace: vi.fn(),
    };
    const { rerender } = render(<ThinkingAccordion {...common} status="CANCELLED" />);
    expect(screen.getByRole("button", { name: /已中止核查/ })).toBeInTheDocument();
    expect(screen.queryByText(/已思考并核查/)).not.toBeInTheDocument();

    rerender(<ThinkingAccordion {...common} status="FAILED" />);
    expect(screen.getByRole("button", { name: /核查未完成/ })).toBeInTheDocument();
    expect(screen.queryByText(/已思考并完成核查/)).not.toBeInTheDocument();
  });

  it("openTraceTab clears stale citation target from a different turn runId", () => {
    act(() => {
      useUiStore.getState().openCitation({
        runId: "turn-1",
        docId: "doc-1",
        evId: cite1.ev_id,
        citeIndex: 1,
        fallback: cite1,
      });
      useUiStore.getState().openTraceTab("turn-2");
    });
    const st = useUiStore.getState();
    expect(st.inspectorTab).toBe("trace");
    expect(st.inspectorRunId).toBe("turn-2");
    expect(st.inspectorTarget).toBeNull();
  });

  it("InputComposer keeps manual scope tweak when defaultDocIds gets a new identical array ref and uses role=tab", async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    vi.spyOn(apiClient, "GET").mockImplementation(async (path: string) => {
      if (path === "/api/documents") {
        return {
          data: [
            { doc_id: "d1", filename: "方案A.pdf", doc_version: "v2023", project_id: "p1", status: "READY" },
            { doc_id: "d2", filename: "方案B.pdf", doc_version: "v2025", project_id: "p1", status: "READY" },
          ],
          response: new Response(null, { status: 200 }),
        } as never;
      }
      if (path === "/api/projects") {
        return {
          data: [{ project_id: "p1", name: "培养方案" }],
          response: new Response(null, { status: 200 }),
        } as never;
      }
      return { data: { models: [], presets: {} }, response: new Response(null, { status: 200 }) } as never;
    });

    const { rerender } = render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <InputComposer variant="docked" defaultDocIds={["d1"]} onSubmit={vi.fn()} />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    await waitFor(() => expect(screen.getByRole("button", { name: /范围：1 份文档/ })).toBeInTheDocument());
    fireEvent.click(screen.getByRole("button", { name: /范围：1 份文档/ }));
    expect(await screen.findByRole("tab", { name: "培养方案" })).toBeInTheDocument();
    expect(screen.getAllByRole("tab")).toHaveLength(3);
    fireEvent.click(screen.getByRole("tab", { name: "全部" }));
    await waitFor(() => expect(screen.getByRole("button", { name: /范围：2 份文档/ })).toBeInTheDocument());

    rerender(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <InputComposer variant="docked" defaultDocIds={["d1"]} onSubmit={vi.fn()} />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    expect(screen.getByRole("button", { name: /范围：2 份文档/ })).toBeInTheDocument();
  });
});
