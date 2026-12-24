import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { LazyMotion, domAnimation } from "motion/react";
import { apiClient } from "@/api/client";
import { HistorySidebar } from "@/components/HistorySidebar";
import { ReportView } from "@/components/ReportView";

describe("HistorySidebar active route & ReportView audit alert", () => {
  it("highlights active run in HistorySidebar even when mounted outside <Routes>", async () => {
    vi.spyOn(apiClient, "GET").mockResolvedValueOnce({
      data: [
        {
          run_id: "run-active-1",
          user_input: "当前激活的核查记录",
          status: "COMPLETED",
          overall_verdict: "SUPPORTED",
          summary_counts: { SUPPORTED: 1 },
          created_at: new Date().toISOString(),
        },
        {
          run_id: "run-other-2",
          user_input: "其他核查记录",
          status: "COMPLETED",
          overall_verdict: "REFUTED",
          summary_counts: { REFUTED: 1 },
          created_at: new Date().toISOString(),
        },
      ],
      response: new Response(null, { status: 200 }),
    } as never);
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={["/runs/run-active-1"]}>
          <HistorySidebar open={true} />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    const activeLink = await screen.findByText("当前激活的核查记录");
    const activeRow = activeLink.closest("li");
    expect(activeRow?.className).toContain("font-medium");
    const otherRow = screen.getByText("其他核查记录").closest("li");
    expect(otherRow?.className).not.toContain("font-medium");
  });

  it("renders amber warning styling when auditPassed is false", () => {
    render(
      <LazyMotion features={domAnimation}>
        <ReportView
          overallVerdict="CONFLICTING"
          finalAnswer="测试告警"
          citations={[]}
          units={[]}
          summaryCounts={{ CONFLICTING: 1 }}
          auditPassed={false}
          revisionCount={1}
          totalLatencyMs={1200}
          totalTokens={200}
          estimatedCostCny={0.002}
          stepCount={5}
          llmCallCount={2}
          activeCiteIndex={null}
          onOpenCite={vi.fn()}
          onInspectStance={vi.fn()}
          onOpenTrace={vi.fn()}
        />
      </LazyMotion>,
    );
    const badge = screen.getByText(/引用校验存在告警/);
    expect(badge.className).toContain("b45309");
  });
});
