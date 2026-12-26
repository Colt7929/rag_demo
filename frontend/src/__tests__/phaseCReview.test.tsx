import { afterEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { apiClient } from "@/api/client";
import { DocumentRow } from "@/components/library/DocumentRow";
import { WorkspaceSidebar } from "@/components/WorkspaceSidebar";
import { TooltipProvider } from "@/components/ui/tooltip";
import { LibraryPage } from "@/pages/LibraryPage";
import { useUiStore } from "@/stores/uiStore";

afterEach(() => {
  vi.restoreAllMocks();
  act(() => {
    useUiStore.setState({
      viewportTier: "wide",
      historyOpen: true,
      historyOpenBeforeInspector: null,
      inspectorOpen: false,
      inspectorTab: "source",
      inspectorTarget: null,
      modelModalOpen: false,
    });
  });
});

describe("Phase C review regressions", () => {
  it("keeps sidebar and inspector drawers mutually exclusive on narrow viewport", () => {
    act(() => {
      useUiStore.getState().setViewportWidth(1100);
      useUiStore.getState().setHistoryOpen(true);
    });
    expect(useUiStore.getState().historyOpen).toBe(true);
    act(() => useUiStore.getState().openTraceTab());
    expect(useUiStore.getState().inspectorOpen).toBe(true);
    expect(useUiStore.getState().historyOpen).toBe(false);
    act(() => useUiStore.getState().toggleHistory());
    expect(useUiStore.getState().historyOpen).toBe(true);
    expect(useUiStore.getState().inspectorOpen).toBe(false);
  });

  it("ignores Escape on drawer when a dialog is open and resets orphaned projectFilter", async () => {
    let projects = [
      { project_id: "proj-1", name: "已删项目", description: null, doc_count: 0, ready_doc_count: 0, created_at: "" },
    ];
    const getSpy = vi.spyOn(apiClient, "GET").mockImplementation(async (path: string) => {
      if (path === "/api/projects") return { data: projects, response: new Response(null, { status: 200 }) } as never;
      return { data: [], response: new Response(null, { status: 200 }) } as never;
    });
    const onClose = vi.fn();
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <TooltipProvider>
          <MemoryRouter>
            <WorkspaceSidebar open={true} isDrawer={true} healthErr={false} onClose={onClose} onOpenModels={vi.fn()} />
            <div role="dialog">modal</div>
          </MemoryRouter>
        </TooltipProvider>
      </QueryClientProvider>,
    );
    await screen.findByText("已删项目");
    fireEvent.keyDown(window, { key: "Escape" });
    expect(onClose).not.toHaveBeenCalled();

    fireEvent.change(screen.getByLabelText("按项目筛选会话"), { target: { value: "proj-1" } });
    await waitFor(() => {
      expect(getSpy).toHaveBeenCalledWith(
        "/api/sessions",
        expect.objectContaining({ params: { query: { offset: 0, limit: 50, project_id: "proj-1" } } }),
      );
    });
    projects = [];
    await act(async () => {
      await qc.invalidateQueries({ queryKey: ["projects"] });
    });
    await waitFor(() => {
      expect((screen.getByLabelText("按项目筛选会话") as HTMLSelectElement).value).toBe("");
    });
  });

  it("localizes INDEXING/DELETING and keeps row editable on save error", async () => {
    const baseDoc = {
      doc_id: "d1",
      doc_seq: 1,
      filename: "a.pdf",
      file_type: "pdf",
      project_id: null,
      status: "INDEXING",
      index_stage: "embedding",
      index_progress: 45,
      error_message: null,
      parent_count: 1,
      evidence_count: 2,
      char_count: 100,
      created_at: new Date().toISOString(),
    };
    const onSave = vi.fn().mockRejectedValueOnce(new Error("boom"));
    const { rerender } = render(
      <TooltipProvider>
        <table><tbody>
          <DocumentRow doc={baseDoc} projects={[]} saving={false} onPreview={vi.fn()} onDelete={vi.fn()} onSaveMetadata={onSave} />
        </tbody></table>
      </TooltipProvider>,
    );
    expect(screen.getByText(/向量化 45%/)).toBeInTheDocument();

    rerender(
      <TooltipProvider>
        <table><tbody>
          <DocumentRow doc={{ ...baseDoc, status: "DELETING", index_stage: "deleting" }} projects={[]} saving={false} onPreview={vi.fn()} onDelete={vi.fn()} onSaveMetadata={onSave} />
        </tbody></table>
      </TooltipProvider>,
    );
    expect(screen.getByText("删除中")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "编辑元数据：a.pdf" }));
    fireEvent.change(screen.getByLabelText("编辑版本号"), { target: { value: "v2" } });
    fireEvent.click(screen.getByRole("button", { name: "保存元数据：a.pdf" }));
    await waitFor(() => expect(onSave).toHaveBeenCalledTimes(1));
    expect(screen.getByLabelText("编辑版本号")).toBeInTheDocument();
  });

  it("shows initial empty-library prompt when 0 docs and no filters", async () => {
    vi.spyOn(apiClient, "GET").mockResolvedValue({ data: [], response: new Response(null, { status: 200 }) } as never);
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={qc}><MemoryRouter><LibraryPage /></MemoryRouter></QueryClientProvider>);
    expect(await screen.findByText(/知识库为空/)).toBeInTheDocument();
  });
});
