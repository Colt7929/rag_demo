import { afterEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { LazyMotion, domAnimation } from "motion/react";
import { apiClient } from "@/api/client";
import { ChunkDrawer } from "@/components/ChunkDrawer";
import { WorkspaceSidebar } from "@/components/WorkspaceSidebar";
import { TooltipProvider } from "@/components/ui/tooltip";
import { getViewportTier } from "@/lib/utils";
import { getIntentLabel } from "@/lib/verdict";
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

describe("Phase C viewport tiers & intent labels", () => {
  it("maps viewport tiers at 1440 / 1280 boundaries", () => {
    expect(getViewportTier(1440)).toBe("wide");
    expect(getViewportTier(1439)).toBe("medium");
    expect(getViewportTier(1280)).toBe("medium");
    expect(getViewportTier(1279)).toBe("narrow");
  });

  it("maps intent enums to Chinese labels", () => {
    expect(getIntentLabel("QUESTION_VERIFY")).toBe("提问核查");
    expect(getIntentLabel("CLAIM_VERIFY")).toBe("声明核查");
    expect(getIntentLabel("CHITCHAT")).toBe("日常对话");
  });
});

describe("Phase C uiStore 3-tier responsive layout", () => {
  it("auto-collapses sidebar on medium when opening inspector and restores on close", () => {
    act(() => {
      useUiStore.getState().setViewportWidth(1360);
      expect(useUiStore.getState().historyOpen).toBe(true);
      useUiStore.getState().openTraceTab();
    });
    expect(useUiStore.getState().inspectorOpen).toBe(true);
    expect(useUiStore.getState().historyOpen).toBe(false);
    act(() => useUiStore.getState().closeInspector());
    expect(useUiStore.getState().historyOpen).toBe(true);
  });

  it("collapses sidebar when entering narrow and keeps it open on wide with inspector", () => {
    act(() => {
      useUiStore.getState().setViewportWidth(1440);
      useUiStore.getState().openTraceTab();
    });
    expect(useUiStore.getState().historyOpen).toBe(true);
    act(() => useUiStore.getState().setViewportWidth(1100));
    expect(useUiStore.getState().viewportTier).toBe("narrow");
    expect(useUiStore.getState().historyOpen).toBe(false);
    act(() => {
      useUiStore.getState().closeInspector();
      useUiStore.getState().setViewportWidth(1440);
    });
    expect(useUiStore.getState().historyOpen).toBe(true);
  });
});

describe("Phase C WorkspaceSidebar & ChunkDrawer", () => {
  it("closes drawer on backdrop click and filters sessions by project_id", async () => {
    const getSpy = vi.spyOn(apiClient, "GET").mockImplementation(async (path: string) => {
      if (path === "/api/projects") {
        return {
          data: [{ project_id: "proj-1", name: "培养方案", description: null, doc_count: 2, ready_doc_count: 2, created_at: "" }],
          response: new Response(null, { status: 200 }),
        } as never;
      }
      if (path === "/api/documents") return { data: [], response: new Response(null, { status: 200 }) } as never;
      return { data: [], response: new Response(null, { status: 200 }) } as never;
    });
    const onClose = vi.fn();
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <TooltipProvider>
          <MemoryRouter>
            <WorkspaceSidebar open={true} isDrawer={true} healthErr={false} onClose={onClose} onOpenModels={vi.fn()} />
          </MemoryRouter>
        </TooltipProvider>
      </QueryClientProvider>,
    );
    await screen.findByText("培养方案");
    fireEvent.change(screen.getByLabelText("按项目筛选会话"), { target: { value: "proj-1" } });
    await waitFor(() => {
      expect(getSpy).toHaveBeenCalledWith(
        "/api/sessions",
        expect.objectContaining({ params: { query: { offset: 0, limit: 50, project_id: "proj-1" } } }),
      );
    });
    fireEvent.click(screen.getByTestId("sidebar-backdrop"));
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});

describe("Phase C ChunkDrawer & LibraryPage", () => {
  it("renders ChunkDrawer backdrop and closes on backdrop click", async () => {
    vi.spyOn(apiClient, "GET").mockResolvedValue({
      data: { total: 0, items: [] },
      response: new Response(null, { status: 200 }),
    } as never);
    const onClose = vi.fn();
    render(
      <LazyMotion features={domAnimation}>
        <ChunkDrawer
          doc={{
            doc_id: "d1",
            doc_seq: 1,
            filename: "test.pdf",
            file_type: "pdf",
            project_id: null,
            status: "READY",
            index_stage: null,
            index_progress: 100,
            error_message: null,
            parent_count: 1,
            evidence_count: 1,
            char_count: 10,
            created_at: new Date().toISOString(),
          }}
          onClose={onClose}
        />
      </LazyMotion>,
    );
    await screen.findByText("无匹配切片");
    fireEvent.click(screen.getByTestId("chunk-drawer-backdrop"));
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("distinguishes empty library vs filtered empty and clears filters", async () => {
    const sampleDoc = {
      doc_id: "d1",
      doc_seq: 1,
      filename: "2025培养方案.pdf",
      file_type: "pdf",
      doc_version: "v2025",
      effective_date: "2025-09-01",
      project_id: "proj-1",
      status: "READY",
      index_stage: null,
      index_progress: 100,
      error_message: null,
      parent_count: 2,
      evidence_count: 5,
      char_count: 500,
      created_at: new Date().toISOString(),
    };
    vi.spyOn(apiClient, "GET").mockImplementation(async (path: string, opts?: unknown) => {
      if (path === "/api/projects") {
        return {
          data: [{ project_id: "proj-1", name: "培养方案", description: null, doc_count: 1, ready_doc_count: 1, created_at: "" }],
          response: new Response(null, { status: 200 }),
        } as never;
      }
      const q = (opts as { params?: { query?: { q?: string } } } | undefined)?.params?.query?.q;
      return {
        data: q ? [] : [sampleDoc],
        response: new Response(null, { status: 200 }),
      } as never;
    });
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <LibraryPage />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    await screen.findByText("2025培养方案.pdf");
    fireEvent.change(screen.getByPlaceholderText("搜索文件名…"), { target: { value: "不存在" } });
    await screen.findByText("未找到匹配文档");
    fireEvent.click(screen.getByRole("button", { name: "清空筛选" }));
    await screen.findByText("2025培养方案.pdf");
  });
});

describe("Phase C LibraryPage project delete & inline PATCH", () => {
  it("shows non-destructive delete notice and saves inline doc metadata via PATCH", async () => {
    const sampleDoc = {
      doc_id: "d1",
      doc_seq: 1,
      filename: "培养方案.pdf",
      file_type: "pdf",
      doc_version: "v2023",
      effective_date: "2023-09-01",
      project_id: "proj-1",
      status: "READY",
      index_stage: null,
      index_progress: 100,
      error_message: null,
      parent_count: 2,
      evidence_count: 5,
      char_count: 500,
      created_at: new Date().toISOString(),
    };
    vi.spyOn(apiClient, "GET").mockImplementation(async (path: string) => {
      if (path === "/api/projects") {
        return {
          data: [{ project_id: "proj-1", name: "培养方案", description: null, doc_count: 1, ready_doc_count: 1, created_at: "" }],
          response: new Response(null, { status: 200 }),
        } as never;
      }
      return { data: [sampleDoc], response: new Response(null, { status: 200 }) } as never;
    });
    const patchSpy = vi.spyOn(apiClient, "PATCH").mockResolvedValue({
      data: { ...sampleDoc, doc_version: "v2025" },
      response: new Response(null, { status: 200 }),
    } as never);
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <LibraryPage />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    const projTab = await screen.findByRole("button", { name: /培养方案\s*1/ });
    fireEvent.click(projTab);
    fireEvent.click(screen.getByRole("button", { name: "删除项目：培养方案" }));
    await screen.findByText(/删除项目不会删除已上传的文档与向量索引，文档将自动归回未分类/);
    fireEvent.click(screen.getByRole("button", { name: "取消" }));

    fireEvent.click(screen.getByRole("button", { name: "编辑元数据：培养方案.pdf" }));
    fireEvent.change(screen.getByLabelText("编辑版本号"), { target: { value: "v2025" } });
    fireEvent.click(screen.getByRole("button", { name: "保存元数据：培养方案.pdf" }));
    await waitFor(() => {
      expect(patchSpy).toHaveBeenCalledWith("/api/documents/{doc_id}", {
        params: { path: { doc_id: "d1" } },
        body: { project_id: "proj-1", doc_version: "v2025", effective_date: "2023-09-01" },
      });
    });
  });
});

import { AppShell } from "@/components/AppShell";

describe("Phase C AppShell collapsed/narrow top-left controls", () => {
  it("renders expand-sidebar and new-chat controls when narrow or collapsed", async () => {
    vi.spyOn(apiClient, "GET").mockResolvedValue({
      data: [],
      response: new Response(null, { status: 200 }),
    } as never);
    Object.defineProperty(window, "innerWidth", { writable: true, configurable: true, value: 1100 });
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={["/verify"]}>
          <AppShell>
            <div>main-content</div>
          </AppShell>
        </MemoryRouter>
      </QueryClientProvider>,
    );
    expect(screen.queryByRole("navigation", { name: "主导航" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "展开侧栏" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "新对话" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "展开侧栏" }));
    expect(await screen.findByLabelText("工作区侧栏")).toBeInTheDocument();
    expect(screen.getByTestId("sidebar-backdrop")).toBeInTheDocument();
  });
});
