import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { LazyMotion, domAnimation } from "motion/react";
import { apiClient } from "@/api/client";
import { WorkspaceSidebar } from "@/components/WorkspaceSidebar";
import { ReportView } from "@/components/ReportView";
import { TooltipProvider } from "@/components/ui/tooltip";

describe("WorkspaceSidebar active route & ReportView audit alert", () => {
  it("highlights active session in WorkspaceSidebar even when mounted outside <Routes>", async () => {
    vi.spyOn(apiClient, "GET").mockImplementation(async (path: string) => {
      if (path === "/api/projects") return { data: [], response: new Response(null, { status: 200 }) } as never;
      if (path === "/api/documents") return { data: [], response: new Response(null, { status: 200 }) } as never;
      if (path === "/api/sessions") {
        return {
          data: [
            {
              session_id: "sess-active-1",
              title: "当前激活的对话",
              project_id: null,
              turn_count: 2,
              latest_verdict: "SUPPORTED",
              summary_counts: { SUPPORTED: 1 },
              updated_at: new Date().toISOString(),
            },
            {
              session_id: "sess-other-2",
              title: "其他对话",
              project_id: null,
              turn_count: 1,
              latest_verdict: "REFUTED",
              summary_counts: { REFUTED: 1 },
              updated_at: new Date().toISOString(),
            },
          ],
          response: new Response(null, { status: 200 }),
        } as never;
      }
      return { data: [], response: new Response(null, { status: 200 }) } as never;
    });

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <TooltipProvider>
          <MemoryRouter initialEntries={["/sessions/sess-active-1"]}>
            <WorkspaceSidebar
              open={true}
              isDrawer={false}
              healthErr={false}
              onClose={vi.fn()}
              onOpenModels={vi.fn()}
            />
          </MemoryRouter>
        </TooltipProvider>
      </QueryClientProvider>,
    );
    const activeLink = await screen.findByText("当前激活的对话");
    const activeRow = activeLink.closest("li");
    expect(activeRow?.className).toContain("font-medium");
    const otherRow = screen.getByText("其他对话").closest("li");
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
