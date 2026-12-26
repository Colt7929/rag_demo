import { afterEach, describe, expect, it, vi } from "vitest";
import { act, render, screen, waitFor } from "@testing-library/react";
import { LazyMotion, domAnimation } from "motion/react";
import { apiClient } from "@/api/client";
import type { CitationSnapshot, DocStanceItem } from "@/api/types";
import { ConflictCard } from "@/components/ConflictCard";
import { InspectorPanel } from "@/components/InspectorPanel";
import { ReportView } from "@/components/ReportView";
import { TraceWaterfall } from "@/components/TraceWaterfall";
import { useUiStore } from "@/stores/uiStore";

const sampleCite: CitationSnapshot = {
  cite_index: 1,
  ev_id: "D1_P001_S001",
  doc_id: "doc-1",
  doc_name: "2024培养方案.pdf",
  doc_version: "v2024",
  effective_date: "2024-09-01",
  section_title: "第 1 章",
  page_no: 2,
  excerpt: "总学分为160学分。",
  hard_audit_passed: true,
  doc_deleted: false,
};

afterEach(() => {
  act(() => {
    useUiStore.setState({
      inspectorOpen: false,
      inspectorTab: "source",
      inspectorTarget: null,
      historyOpenBeforeInspector: null,
    });
  });
  vi.restoreAllMocks();
});

describe("ReportView, InspectorPanel & ConflictCard", () => {
  it("only renders whitelisted [[cite:n]] indices as clickable citation pills", () => {
    render(
      <LazyMotion features={domAnimation}>
        <ReportView
        overallVerdict="SUPPORTED"
        finalAnswer="结论为160学分[[cite:1]]，未知引用[[cite:99]]。"
        citations={[sampleCite]}
        units={[]}
        summaryCounts={{ SUPPORTED: 1 }}
        auditPassed={true}
        revisionCount={0}
        totalLatencyMs={500}
        totalTokens={100}
        estimatedCostCny={0.002}
        stepCount={3}
        llmCallCount={1}
        activeCiteIndex={null}
        onOpenCite={vi.fn()}
        onInspectStance={vi.fn()}
        onOpenTrace={vi.fn()}
      />
      </LazyMotion>,
    );
    expect(screen.getByRole("button", { name: /引用 1/ })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /引用 99/ })).not.toBeInTheDocument();
    expect(screen.getByText(/\[\[cite:99\]\]/)).toBeInTheDocument();
  });

  it("renders InspectorPanel highlight using 3 pure React slices without innerHTML injection", async () => {
    vi.spyOn(apiClient, "GET").mockResolvedValueOnce({
      data: {
        doc_id: "doc-1",
        doc_name: "2024培养方案.pdf",
        doc_version: "v2024",
        effective_date: "2024-09-01",
        ev_id: "D1_P001_S001",
        parent_id: "D1_P001",
        section_title: "第 1 章",
        page_no: 2,
        parent_content: "前文<b>safe</b>命中原文后文",
        rel_start: 13,
        rel_end: 17,
        excerpt: "命中原文",
      },
      response: new Response(null, { status: 200 }),
    } as never);

    act(() => {
      useUiStore.getState().openCitation({
        docId: "doc-1",
        evId: "D1_P001_S001",
        citeIndex: 1,
        fallback: sampleCite,
        docDeleted: false,
      });
    });
    render(
      <LazyMotion features={domAnimation}>
        <InspectorPanel citations={[sampleCite]} traces={[]} />
      </LazyMotion>,
    );
    await waitFor(() => expect(screen.getByTestId("inspector-highlight")).toBeInTheDocument());
    expect(screen.getByTestId("inspector-highlight")).toHaveTextContent("命中原文");
    const box = screen.getByTestId("inspector-source-text");
    expect(box.textContent).toBe("前文<b>safe</b>命中原文后文");
    expect(box.querySelector("b")).toBeNull();
  });

  it("degrades to snapshot excerpt when doc_deleted=true", async () => {
    act(() => {
      useUiStore.getState().openCitation({
        docId: "doc-del",
        evId: "D9_P001_S001",
        citeIndex: 1,
        fallback: { ...sampleCite, doc_id: "doc-del", doc_deleted: true, excerpt: "历史快照原文" },
        docDeleted: true,
      });
    });
    render(
      <LazyMotion features={domAnimation}>
        <InspectorPanel citations={[{ ...sampleCite, doc_deleted: true }]} traces={[]} />
      </LazyMotion>,
    );
    expect(await screen.findByTestId("snapshot-excerpt")).toHaveTextContent("历史快照原文");
  });

  it("degrades to snapshot excerpt when API returns 404 DOC_DELETED", async () => {
    vi.spyOn(apiClient, "GET").mockResolvedValueOnce({
      data: undefined,
      error: { error_code: "DOC_DELETED", message: "原文档已被删除。" },
      response: new Response(null, { status: 404 }),
    } as never);
    act(() => {
      useUiStore.getState().openCitation({
        docId: "doc-gone",
        evId: "D8_P001_S001",
        citeIndex: 1,
        fallback: { ...sampleCite, doc_id: "doc-gone", excerpt: "404降级快照" },
        docDeleted: false,
      });
    });
    render(
      <LazyMotion features={domAnimation}>
        <InspectorPanel citations={[sampleCite]} traces={[]} />
      </LazyMotion>,
    );
    expect(await screen.findByTestId("snapshot-excerpt")).toHaveTextContent("404降级快照");
  });

  it("renders A/B selectors for >=3 docs and hides mini timeline when effective_date is missing", () => {
    const stances: DocStanceItem[] = [
      { doc_id: "a", doc_name: "文档A", stance: "SUPPORTS", ev_id: "E1", excerpt: "立场A", doc_deleted: false },
      { doc_id: "b", doc_name: "文档B", stance: "REFUTES", ev_id: "E2", excerpt: "立场B", doc_deleted: false },
      { doc_id: "c", doc_name: "文档C", stance: "NEUTRAL", ev_id: "E3", excerpt: "立场C", doc_deleted: false },
    ];
    render(
      <ConflictCard
        conflictType="version_evolution"
        conflictPoint="学分总数"
        stances={stances}
        onInspectStance={vi.fn()}
      />,
    );
    expect(screen.getByLabelText("选择文档 A")).toBeInTheDocument();
    expect(screen.getByLabelText("选择文档 B")).toBeInTheDocument();
    expect(screen.queryByTestId("conflict-timeline")).not.toBeInTheDocument();
  });

  it("maps real backend conflict types, avoids duplicating single stance, and shows HTTP 500 errors", async () => {
    const { rerender } = render(
      <ConflictCard
        verdict="SUPPORTED"
        conflictType="temporal_version"
        conflictPoint="学分"
        stances={[
          { doc_id: "only", doc_name: "唯一文档", stance: "SUPPORTS", ev_id: "E1", excerpt: "仅一条", doc_deleted: false },
        ]}
        onInspectStance={vi.fn()}
      />,
    );
    expect(screen.getByText("版本演进")).toBeInTheDocument();
    expect(screen.getAllByText("唯一文档")).toHaveLength(1);

    rerender(
      <LazyMotion features={domAnimation}>
        <TraceWaterfall
          traces={[
            {
              trace_id: "t1", step_index: 1, node_name: "retriever_r1", round_no: 1,
              started_offset_ms: 0, duration_ms: 120, prompt_tokens: 0, completion_tokens: 0,
              reasoning_tokens: 0, retry_count: 0,
            },
            {
              trace_id: "t2", step_index: 2, node_name: "retriever_r2", round_no: 2,
              started_offset_ms: 120, duration_ms: 80, prompt_tokens: 10, completion_tokens: 5,
              reasoning_tokens: 0, retry_count: 0,
            },
            {
              trace_id: "t3", step_index: 3, node_name: "synthesizer_revise", round_no: 1,
              started_offset_ms: 200, duration_ms: 150, prompt_tokens: 50, completion_tokens: 20,
              reasoning_tokens: 0, retry_count: 0,
            },
          ]}
        />
      </LazyMotion>,
    );
    expect(screen.getAllByText(/混合检索 R1/).length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText(/补检 R2/).length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText(/定向修订/).length).toBeGreaterThanOrEqual(1);

    vi.spyOn(apiClient, "GET").mockResolvedValueOnce({
      data: undefined,
      error: { message: "server error" },
      response: new Response(null, { status: 500 }),
    } as never);
    act(() => {
      useUiStore.getState().openCitation({
        docId: "doc-500",
        evId: "E500",
        citeIndex: 1,
        fallback: sampleCite,
        docDeleted: false,
      });
    });
    rerender(
      <LazyMotion features={domAnimation}>
        <InspectorPanel citations={[sampleCite]} traces={[]} />
      </LazyMotion>,
    );
    expect(await screen.findByText("无法加载原文档上下文。")).toBeInTheDocument();
    expect(screen.queryByTestId("snapshot-excerpt")).not.toBeInTheDocument();
  });
});
