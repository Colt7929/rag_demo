import * as React from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AnimatePresence } from "motion/react";
import { useNavigate, useParams } from "react-router-dom";
import { Search, Upload } from "lucide-react";
import { toast } from "sonner";
import { apiClient, extractApiError } from "@/api/client";
import type { DocumentItem, DocumentUpdateRequest, ProjectItem } from "@/api/types";
import { ChunkDrawer } from "@/components/ChunkDrawer";
import { CompactUploadBar } from "@/components/library/CompactUploadBar";
import { DocumentRow } from "@/components/library/DocumentRow";
import { ProjectBar } from "@/components/library/ProjectBar";
import { ProjectDeleteDialog, ProjectFormDialog } from "@/components/library/ProjectDialogs";
import { UploadConfirmDialog, type PendingFile } from "@/components/library/UploadConfirmDialog";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { TooltipProvider } from "@/components/ui/tooltip";

export function LibraryPage() {
  const { docId } = useParams<{ docId?: string }>();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const fileInputRef = React.useRef<HTMLInputElement | null>(null);
  const dragDepthRef = React.useRef(0);
  const [dragging, setDragging] = React.useState(false);
  const [pending, setPending] = React.useState<PendingFile[]>([]);
  const [uploading, setUploading] = React.useState(false);
  const [selectedProject, setSelectedProject] = React.useState("");
  const [uploadProjectId, setUploadProjectId] = React.useState("");
  const [uploadVersion, setUploadVersion] = React.useState("");
  const [uploadEffectiveDate, setUploadEffectiveDate] = React.useState("");
  const [search, setSearch] = React.useState("");
  const [statusFilter, setStatusFilter] = React.useState("");
  const [sort, setSort] = React.useState("created_at_desc");
  const [deleteTarget, setDeleteTarget] = React.useState<DocumentItem | null>(null);
  const [projectDialog, setProjectDialog] = React.useState<{
    open: boolean;
    mode: "create" | "rename";
    target?: ProjectItem | null;
  }>({ open: false, mode: "create" });
  const [deleteProjectTarget, setDeleteProjectTarget] = React.useState<ProjectItem | null>(null);

  const { data: projects = [] } = useQuery({
    queryKey: ["projects"],
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/projects");
      if (error) return [];
      return data ?? [];
    },
  });

  const { data: allDocs = [] } = useQuery({
    queryKey: ["documents", "count"],
    queryFn: async () => {
      const { data } = await apiClient.GET("/api/documents");
      return data ?? [];
    },
  });

  const { data: docs = [], isLoading } = useQuery({
    queryKey: ["documents", statusFilter, sort, search, selectedProject],
    queryFn: async () => {
      const { data } = await apiClient.GET("/api/documents", {
        params: {
          query: {
            ...(statusFilter ? { status: statusFilter } : {}),
            ...(search.trim() ? { q: search.trim() } : {}),
            ...(selectedProject ? { project_id: selectedProject } : {}),
            sort,
          },
        },
      });
      return data ?? [];
    },
    refetchInterval: (query) => {
      const list = query.state.data ?? [];
      return list.some((d) => d.status === "INDEXING" || d.status === "DELETING") ? 1000 : false;
    },
  });

  const totalDocCount = Math.max(allDocs.length, docs.length);
  const unassignedCount = allDocs.filter((d) => !d.project_id).length;
  const hasActiveFilters = Boolean(search.trim() || statusFilter || selectedProject);

  const handleSelectProject = (val: string) => {
    setSelectedProject(val);
    setUploadProjectId(val && val !== "unassigned" ? val : "");
  };

  const activeDoc = React.useMemo(() => {
    if (!docId) return null;
    const hit = docs.find((d) => d.doc_id === docId) ?? allDocs.find((d) => d.doc_id === docId);
    if (hit) return hit;
    return {
      doc_id: docId,
      doc_seq: 0,
      filename: docId.slice(0, 8),
      file_type: "",
      project_id: null,
      status: "READY",
      index_stage: null,
      index_progress: 100,
      error_message: null,
      parent_count: 0,
      evidence_count: 0,
      char_count: 0,
      created_at: "",
    } as DocumentItem;
  }, [docId, docs, allDocs]);

  const queueFiles = (fileList: FileList | null) => {
    if (!fileList || fileList.length === 0) return;
    setPending(
      Array.from(fileList).map((f) => ({
        file: f,
        projectId: uploadProjectId,
        version: uploadVersion.trim(),
        effectiveDate: uploadEffectiveDate.trim(),
      })),
    );
  };

  const handleUploadAll = async () => {
    setUploading(true);
    const remaining: PendingFile[] = [];
    for (const item of pending) {
      const fd = new FormData();
      fd.append("file", item.file);
      if (item.projectId) fd.append("project_id", item.projectId);
      if (item.version.trim()) fd.append("doc_version", item.version.trim());
      if (item.effectiveDate.trim()) fd.append("effective_date", item.effectiveDate.trim());
      try {
        const res = await fetch("/api/documents/upload", { method: "POST", body: fd });
        if (res.status === 202) {
          toast.success(`已接收：${item.file.name}（正在建索引）`);
        } else {
          const body = await res.json().catch(() => ({}));
          if (res.status === 409 && body?.detail?.existing_doc_id) {
            const existId = String(body.detail.existing_doc_id);
            toast.warning(`文档已存在：${item.file.name}`, {
              action: { label: "查看", onClick: () => navigate(`/library/${existId}`) },
            });
          } else {
            remaining.push({ ...item, error: extractApiError(body, `上传失败 (${res.status})`) });
          }
        }
      } catch {
        remaining.push({ ...item, error: "网络错误，上传失败" });
      }
    }
    setUploading(false);
    setPending(remaining);
    void qc.invalidateQueries({ queryKey: ["documents"] });
    void qc.invalidateQueries({ queryKey: ["projects"] });
  };

  const refreshLibrary = () => {
    void qc.invalidateQueries({ queryKey: ["documents"] });
    void qc.invalidateQueries({ queryKey: ["projects"] });
  };

  const deleteMutation = useMutation({
    mutationFn: async (id: string) => {
      const { error } = await apiClient.DELETE("/api/documents/{doc_id}", {
        params: { path: { doc_id: id } },
      });
      if (error) throw new Error("删除失败");
      return id;
    },
    onSuccess: (id) => {
      toast.success("文档及对应索引已删除，历史报告快照保留。");
      setDeleteTarget(null);
      if (docId === id) navigate("/library");
      refreshLibrary();
    },
    onError: () => toast.error("删除失败，请重试。"),
  });

  const updateDocMutation = useMutation({
    mutationFn: async ({ id, body }: { id: string; body: DocumentUpdateRequest }) => {
      const { error } = await apiClient.PATCH("/api/documents/{doc_id}", {
        params: { path: { doc_id: id } },
        body,
      });
      if (error) throw new Error(extractApiError(error, "更新失败"));
    },
    onSuccess: () => {
      toast.success("文档信息已更新");
      refreshLibrary();
    },
    onError: (err) => toast.error(err instanceof Error ? err.message : "更新失败，请重试。"),
  });

  const saveProjectMutation = useMutation({
    mutationFn: async ({ name, description }: { name: string; description: string }) => {
      if (projectDialog.mode === "rename" && projectDialog.target) {
        const { error } = await apiClient.PATCH("/api/projects/{project_id}", {
          params: { path: { project_id: projectDialog.target.project_id } },
          body: { name, description: description || null },
        });
        if (error) throw new Error(extractApiError(error, "重命名失败"));
        return "rename";
      }
      const { error } = await apiClient.POST("/api/projects", {
        body: { name, description: description || null },
      });
      if (error) throw new Error(extractApiError(error, "创建失败"));
      return "create";
    },
    onSuccess: (mode) => {
      toast.success(mode === "create" ? "已创建项目" : "已重命名项目");
      setProjectDialog({ open: false, mode: "create" });
      refreshLibrary();
    },
    onError: (err) => toast.error(err instanceof Error ? err.message : "操作失败"),
  });

  const deleteProjectMutation = useMutation({
    mutationFn: async (projectId: string) => {
      const { error } = await apiClient.DELETE("/api/projects/{project_id}", {
        params: { path: { project_id: projectId } },
      });
      if (error) throw new Error("删除项目失败");
      return projectId;
    },
    onSuccess: (projectId) => {
      toast.success("已删除项目，相关文档已归回未分类");
      if (selectedProject === projectId) handleSelectProject("");
      setDeleteProjectTarget(null);
      refreshLibrary();
    },
    onError: () => toast.error("删除项目失败，请重试。"),
  });

  const clearFilters = () => {
    setSearch("");
    setStatusFilter("");
    handleSelectProject("");
  };

  return (
    <TooltipProvider delayDuration={150}>
      <div
        className="relative flex h-full w-full flex-col overflow-hidden ev-page-enter"
        onDragEnter={(e) => {
          if (!e.dataTransfer.types.includes("Files")) return;
          e.preventDefault();
          dragDepthRef.current += 1;
          setDragging(true);
        }}
        onDragOver={(e) => {
          if (e.dataTransfer.types.includes("Files")) e.preventDefault();
        }}
        onDragLeave={() => {
          if (dragDepthRef.current === 0) return;
          dragDepthRef.current = Math.max(0, dragDepthRef.current - 1);
          if (dragDepthRef.current === 0) setDragging(false);
        }}
        onDrop={(e) => {
          if (!e.dataTransfer.types.includes("Files")) return;
          e.preventDefault();
          dragDepthRef.current = 0;
          setDragging(false);
          queueFiles(e.dataTransfer.files);
        }}
      >
        {dragging && (
          <div className="pointer-events-none fixed inset-0 z-[50] flex items-center justify-center bg-[var(--color-accent)]/10 backdrop-blur-[2px] ev-page-enter">
            <div className="rounded-[14px] border-2 border-dashed border-[var(--color-accent)] bg-white/95 px-8 py-6 text-center shadow-[var(--shadow-e2)]">
              <Upload className="mx-auto h-8 w-8 text-[var(--color-accent)]" />
              <p className="mt-2 text-[15px] font-semibold text-[var(--color-text)]">
                松开以上传 .pdf / .md / .txt（≤ 20 MB）
              </p>
            </div>
          </div>
        )}
        <input
          ref={fileInputRef}
          type="file"
          multiple
          accept=".md,.txt,.pdf"
          className="hidden"
          onChange={(e) => {
            queueFiles(e.target.files);
            e.target.value = "";
          }}
        />

        <header className="flex h-13 shrink-0 items-center justify-between gap-3 border-b border-[var(--color-border)] bg-[var(--color-card)] px-6">
          <h1 className="text-[17px] font-semibold text-[var(--color-text)]">文档库管理</h1>
          <span className="font-mono text-[12px] tabular-nums text-[var(--color-text-muted)]">
            共 {totalDocCount} 份文档
          </span>
        </header>

        <ProjectBar
          projects={projects}
          selectedProject={selectedProject}
          totalDocCount={totalDocCount}
          unassignedCount={unassignedCount}
          onSelectProject={handleSelectProject}
          onCreateProject={() => setProjectDialog({ open: true, mode: "create" })}
          onRenameProject={(p) => setProjectDialog({ open: true, mode: "rename", target: p })}
          onDeleteProject={(p) => setDeleteProjectTarget(p)}
        />

        <CompactUploadBar
          projects={projects}
          defaultProjectId={uploadProjectId}
          defaultVersion={uploadVersion}
          defaultEffectiveDate={uploadEffectiveDate}
          onChangeProject={setUploadProjectId}
          onChangeVersion={setUploadVersion}
          onChangeEffectiveDate={setUploadEffectiveDate}
          onTriggerUpload={() => fileInputRef.current?.click()}
        />

        <div className="flex flex-wrap items-center gap-2 border-b border-[var(--color-border)] bg-[var(--color-bg)] px-6 py-2.5 text-[12px]">
          <div className="flex h-7 w-60 items-center gap-1.5 rounded-[6px] border border-[var(--color-border)] bg-white px-2 focus-within:border-[var(--color-border-strong)] transition-colors">
            <Search className="h-3.5 w-3.5 shrink-0 text-[var(--color-text-muted)]" />
            <input
              type="search"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="搜索文件名…"
              className="h-full w-full bg-transparent text-[12px] text-[var(--color-text)] placeholder:text-[var(--color-text-muted)] outline-none"
            />
          </div>
          <select
            aria-label="按状态筛选"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="h-7 rounded-[6px] border border-[var(--color-border)] bg-white px-2"
          >
            <option value="">全部状态</option>
            <option value="READY">已就绪</option>
            <option value="INDEXING">索引中</option>
            <option value="FAILED">失败</option>
          </select>
          <select
            aria-label="排序方式"
            value={sort}
            onChange={(e) => setSort(e.target.value)}
            className="h-7 rounded-[6px] border border-[var(--color-border)] bg-white px-2"
          >
            <option value="created_at_desc">最新上传</option>
            <option value="created_at_asc">最早上传</option>
            <option value="filename_asc">按名称</option>
          </select>
        </div>

        <div className="min-h-0 flex-1 overflow-auto px-6 py-4">
          {isLoading ? (
            <div className="space-y-2">
              <div className="skeleton h-10 w-full" />
              <div className="skeleton h-10 w-full" />
            </div>
          ) : docs.length === 0 ? (
            totalDocCount === 0 && !hasActiveFilters ? (
              <div className="flex flex-col items-center justify-center rounded-[12px] border border-dashed border-[var(--color-border-strong)] bg-[var(--color-card)] py-16 text-center">
                <Upload className="h-8 w-8 text-[var(--color-text-muted)]" />
                <p className="mt-3 text-[14px] font-medium text-[var(--color-text)]">
                  知识库为空，拖拽或点击上方上传至少两份相关文档
                </p>
                <p className="mt-1 text-[12px] text-[var(--color-text-muted)]">
                  支持 .pdf / .md / .txt，单文件不超过 20 MB
                </p>
              </div>
            ) : (
              <div className="flex flex-col items-center justify-center rounded-[12px] border border-[var(--color-border)] bg-[var(--color-card)] py-14 text-center">
                <p className="text-[14px] font-medium text-[var(--color-text)]">未找到匹配文档</p>
                <p className="mt-1 text-[12px] text-[var(--color-text-muted)]">
                  当前项目、状态或搜索条件下暂无文档。
                </p>
                <Button variant="secondary" size="sm" className="mt-3" onClick={clearFilters}>
                  清空筛选
                </Button>
              </div>
            )
          ) : (
            <div className="overflow-x-auto rounded-[10px] border border-[var(--color-border)] bg-[var(--color-card)]">
              <table className="w-full text-left text-[13px]">
                <thead className="bg-[var(--color-subtle)] text-[12px] text-[var(--color-text-secondary)]">
                  <tr>
                    <th className="whitespace-nowrap px-3 py-2.5 font-medium">名称</th>
                    <th className="whitespace-nowrap px-3 py-2.5 font-medium">类型</th>
                    <th className="whitespace-nowrap px-3 py-2.5 font-medium">所属项目</th>
                    <th className="whitespace-nowrap px-3 py-2.5 font-medium">版本</th>
                    <th className="whitespace-nowrap px-3 py-2.5 font-medium">生效日期</th>
                    <th className="whitespace-nowrap px-3 py-2.5 font-medium">状态</th>
                    <th className="whitespace-nowrap px-3 py-2.5 font-medium">父块/句组</th>
                    <th className="whitespace-nowrap px-3 py-2.5 font-medium">字数</th>
                    <th className="whitespace-nowrap px-3 py-2.5 font-medium">上传时间</th>
                    <th className="whitespace-nowrap px-3 py-2.5 text-right font-medium">操作</th>
                  </tr>
                </thead>

                <tbody>
                  {docs.map((d) => (
                    <DocumentRow
                      key={d.doc_id}
                      doc={d}
                      projects={projects}
                      saving={updateDocMutation.isPending}
                      onPreview={(id) => navigate(`/library/${id}`)}
                      onDelete={setDeleteTarget}
                      onSaveMetadata={async (id, body) => {
                        await updateDocMutation.mutateAsync({ id, body });
                      }}
                    />
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        <AnimatePresence>
          {activeDoc && <ChunkDrawer doc={activeDoc} onClose={() => navigate("/library")} />}
        </AnimatePresence>

        <UploadConfirmDialog
          pending={pending}
          projects={projects}
          uploading={uploading}
          onUpdate={(idx, patch) =>
            setPending((arr) => arr.map((it, i) => (i === idx ? { ...it, ...patch } : it)))
          }
          onClose={() => setPending([])}
          onConfirm={() => void handleUploadAll()}
        />

        <ProjectFormDialog
          open={projectDialog.open}
          mode={projectDialog.mode}
          initial={projectDialog.target}
          submitting={saveProjectMutation.isPending}
          onOpenChange={(o) => !o && setProjectDialog({ open: false, mode: "create" })}
          onSubmit={(payload) => saveProjectMutation.mutate(payload)}
        />

        <ProjectDeleteDialog
          project={deleteProjectTarget}
          submitting={deleteProjectMutation.isPending}
          onOpenChange={(o) => !o && setDeleteProjectTarget(null)}
          onConfirm={(id) => deleteProjectMutation.mutate(id)}
        />

        <Dialog open={Boolean(deleteTarget)} onOpenChange={(o) => !o && setDeleteTarget(null)}>
          <DialogContent>
            <DialogTitle>确认删除文档？</DialogTitle>
            <DialogDescription>
              将移除「{deleteTarget?.filename}」及其 {deleteTarget?.evidence_count ?? 0} 条证据切片与向量/BM25 索引。
              已被历史报告引用的证据将继续保留快照，不会导致历史报告断链。
            </DialogDescription>
            <div className="mt-4 flex justify-end gap-2">
              <Button variant="secondary" size="sm" onClick={() => setDeleteTarget(null)}>
                取消
              </Button>
              <Button
                variant="danger"
                size="sm"
                disabled={deleteMutation.isPending}
                onClick={() => deleteTarget && deleteMutation.mutate(deleteTarget.doc_id)}
              >
                {deleteMutation.isPending ? "删除中…" : "确认删除"}
              </Button>
            </div>
          </DialogContent>
        </Dialog>
      </div>
    </TooltipProvider>
  );
}
