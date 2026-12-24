import * as React from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AnimatePresence } from "motion/react";
import { useNavigate, useParams } from "react-router-dom";
import { Eye, Loader2, Search, Trash2, Upload } from "lucide-react";
import { toast } from "sonner";
import { apiClient, extractApiError } from "@/api/client";
import type { DocumentItem } from "@/api/types";
import { formatLocalDateTime } from "@/lib/format";
import { ChunkDrawer } from "@/components/ChunkDrawer";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "@/components/ui/tooltip";

interface PendingFile {
  file: File;
  version: string;
  effectiveDate: string;
  error?: string;
}

export function LibraryPage() {
  const { docId } = useParams<{ docId?: string }>();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const fileInputRef = React.useRef<HTMLInputElement | null>(null);
  const dragDepthRef = React.useRef(0);
  const [dragging, setDragging] = React.useState(false);
  const [pending, setPending] = React.useState<PendingFile[]>([]);
  const [uploading, setUploading] = React.useState(false);
  const [search, setSearch] = React.useState("");
  const [statusFilter, setStatusFilter] = React.useState("");
  const [sort, setSort] = React.useState("created_at_desc");
  const [deleteTarget, setDeleteTarget] = React.useState<DocumentItem | null>(null);

  const { data: docs = [], isLoading } = useQuery({
    queryKey: ["documents", statusFilter, sort, search],
    queryFn: async () => {
      const { data } = await apiClient.GET("/api/documents", {
        params: {
          query: {
            ...(statusFilter ? { status: statusFilter } : {}),
            ...(search.trim() ? { q: search.trim() } : {}),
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

  const activeDoc = React.useMemo(() => {
    if (!docId) return null;
    const hit = docs.find((d) => d.doc_id === docId);
    if (hit) return hit;
    const all = qc.getQueryData<DocumentItem[]>(["documents", "", "created_at_desc", ""]);
    const fromCache = all?.find((d) => d.doc_id === docId);
    if (fromCache) return fromCache;
    return {
      doc_id: docId,
      doc_seq: 0,
      filename: docId.slice(0, 8),
      file_type: "",
      status: "READY",
      index_stage: null,
      index_progress: 100,
      error_message: null,
      parent_count: 0,
      evidence_count: 0,
      char_count: 0,
      created_at: "",
    } as DocumentItem;
  }, [docId, docs, qc]);

  const queueFiles = (fileList: FileList | null) => {
    if (!fileList || fileList.length === 0) return;
    const next: PendingFile[] = Array.from(fileList).map((f) => ({
      file: f,
      version: "",
      effectiveDate: "",
    }));
    setPending(next);
  };

  const handleUploadAll = async () => {
    setUploading(true);
    const remaining: PendingFile[] = [];
    for (const item of pending) {
      const fd = new FormData();
      fd.append("file", item.file);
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
      void qc.invalidateQueries({ queryKey: ["documents"] });
    },
    onError: () => toast.error("删除失败，请重试。"),
  });

  return (
    <TooltipProvider delayDuration={150}>
      <div
        className="relative flex h-full w-full flex-col overflow-hidden ev-page-enter"
        onDragEnter={(e) => {
          e.preventDefault();
          dragDepthRef.current += 1;
          setDragging(true);
        }}
        onDragOver={(e) => {
          e.preventDefault();
        }}
        onDragLeave={() => {
          dragDepthRef.current = Math.max(0, dragDepthRef.current - 1);
          if (dragDepthRef.current === 0) setDragging(false);
        }}
        onDrop={(e) => {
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
                松开以上传 .md / .txt / 文本型 .pdf
              </p>
            </div>
          </div>
        )}

        <header className="flex h-14 shrink-0 items-center justify-between gap-3 border-b border-[var(--color-border)] bg-[var(--color-card)] px-6">
          <div>
            <h1 className="text-[17px] font-semibold text-[var(--color-text)]">文档库</h1>
          </div>
          <div className="flex items-center gap-2">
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
            <Button variant="primary" size="sm" onClick={() => fileInputRef.current?.click()}>
              <Upload className="h-3.5 w-3.5" /> 上传文档
            </Button>
          </div>
        </header>

        <div className="flex flex-wrap items-center gap-2 border-b border-[var(--color-border)] bg-[var(--color-bg)] px-6 py-2.5 text-[12px]">
          <div className="relative w-60">
            <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-[var(--color-text-muted)]" />
            <input
              type="search"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="搜索文件名…"
              className="h-7 w-full rounded-[6px] border border-[var(--color-border)] bg-white pl-8 pr-2"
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
            <div className="flex flex-col items-center justify-center rounded-[12px] border border-dashed border-[var(--color-border-strong)] bg-[var(--color-card)] py-16 text-center">
              <Upload className="h-8 w-8 text-[var(--color-text-muted)]" />
              <p className="mt-3 text-[14px] font-medium text-[var(--color-text)]">
                拖拽或点击上传至少两份相关文档
              </p>
              <p className="mt-1 text-[12px] text-[var(--color-text-muted)]">
                支持 .md / .txt / 文本型 .pdf，单文件不超过 20 MB
              </p>
            </div>
          ) : (
            <div className="overflow-x-auto rounded-[10px] border border-[var(--color-border)] bg-[var(--color-card)]">
              <table className="w-full text-left text-[13px]">
                <thead className="bg-[var(--color-subtle)] text-[12px] text-[var(--color-text-secondary)]">
                  <tr>
                    <th className="px-3 py-2.5 font-medium">名称</th>
                    <th className="px-3 py-2.5 font-medium">类型</th>
                    <th className="px-3 py-2.5 font-medium">版本</th>
                    <th className="px-3 py-2.5 font-medium">生效日期</th>
                    <th className="px-3 py-2.5 font-medium">状态</th>
                    <th className="px-3 py-2.5 font-medium">父块/句组</th>
                    <th className="px-3 py-2.5 font-medium">字数</th>
                    <th className="px-3 py-2.5 font-medium">上传时间</th>
                    <th className="px-3 py-2.5 font-medium text-right">操作</th>
                  </tr>
                </thead>
                <tbody>
                  {docs.map((d) => (
                    <tr key={d.doc_id} className="border-t border-[var(--color-border)] hover:bg-[var(--color-subtle)]/40">
                      <td className="max-w-[240px] truncate px-3 py-2.5 font-medium text-[var(--color-text)]">
                        {d.filename}
                      </td>
                      <td className="px-3 py-2.5 font-mono text-[12px] uppercase text-[var(--color-text-muted)]">
                        {d.file_type}
                      </td>
                      <td className="px-3 py-2.5 font-mono text-[12px]">{d.doc_version || "—"}</td>
                      <td className="px-3 py-2.5 font-mono text-[12px] tabular-nums">{d.effective_date || "—"}</td>
                      <td className="px-3 py-2.5">
                        {d.status === "READY" ? (
                          <span className="inline-flex items-center gap-1 rounded bg-[#ecfdf5] px-1.5 py-0.5 text-[12px] text-[#047857]">
                            已就绪
                          </span>
                        ) : d.status === "INDEXING" ? (
                          <div className="w-28 space-y-1">
                            <span className="inline-flex items-center gap-1 text-[11px] text-[var(--color-accent)]">
                              <Loader2 className="h-3 w-3 ev-spin" />
                              {d.index_stage || "索引中"} {d.index_progress}%
                            </span>
                            <div className="h-1 w-full rounded bg-[var(--color-subtle)] overflow-hidden">
                              <div
                                className="h-full bg-[var(--color-accent)] transition-all"
                                style={{ width: `${d.index_progress}%` }}
                              />
                            </div>
                          </div>
                        ) : (
                          <Tooltip>
                            <TooltipTrigger asChild>
                              <span className="inline-flex items-center gap-1 rounded bg-[#fff1f2] px-1.5 py-0.5 text-[12px] text-[#be123c]">
                                <span className="h-1.5 w-1.5 rounded-full bg-[#be123c]" />
                                {d.status === "FAILED" ? "失败" : d.status}
                              </span>
                            </TooltipTrigger>
                            <TooltipContent>{d.error_message || "索引失败"}</TooltipContent>
                          </Tooltip>
                        )}
                      </td>
                      <td className="px-3 py-2.5 font-mono text-[12px] tabular-nums">
                        {d.parent_count} / {d.evidence_count}
                      </td>
                      <td className="px-3 py-2.5 font-mono text-[12px] tabular-nums">
                        {d.char_count.toLocaleString()}
                      </td>
                      <td className="px-3 py-2.5 font-mono text-[12px] tabular-nums text-[var(--color-text-muted)]">
                        {formatLocalDateTime(d.created_at)}
                      </td>
                      <td className="px-3 py-2.5 text-right whitespace-nowrap">
                        <Button
                          variant="ghost"
                          size="sm"
                          onClick={() => navigate(`/library/${d.doc_id}`)}
                          disabled={d.status !== "READY"}
                        >
                          <Eye className="h-3.5 w-3.5" /> 预览
                        </Button>
                        <Button
                          variant="ghost"
                          size="sm"
                          onClick={() => setDeleteTarget(d)}
                          className="hover:text-[#be123c]"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </Button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        <AnimatePresence>
          {activeDoc && <ChunkDrawer doc={activeDoc} onClose={() => navigate("/library")} />}
        </AnimatePresence>

        <Dialog open={pending.length > 0} onOpenChange={(o) => !o && !uploading && setPending([])}>
          <DialogContent>
            <DialogTitle>确认上传文档（{pending.length} 份）</DialogTitle>
            <DialogDescription>
              可选填写版本号与生效日期，用于跨文档冲突时间轴展示（可留空）。
            </DialogDescription>
            <div className="mt-3 max-h-[50vh] space-y-3 overflow-y-auto pr-1">
              {pending.map((p, i) => (
                <div key={`${p.file.name}-${i}`} className="rounded-[8px] border border-[var(--color-border)] p-3 space-y-2">
                  <p className="truncate text-[13px] font-medium text-[var(--color-text)]">{p.file.name}</p>
                  <div className="grid grid-cols-2 gap-2">
                    <input
                      value={p.version}
                      onChange={(e) =>
                        setPending((arr) =>
                          arr.map((it, idx) => (idx === i ? { ...it, version: e.target.value } : it)),
                        )
                      }
                      placeholder="版本，如 v2024"
                      className="h-8 rounded-[6px] border border-[var(--color-border)] px-2 text-[12px]"
                    />
                    <input
                      value={p.effectiveDate}
                      onChange={(e) =>
                        setPending((arr) =>
                          arr.map((it, idx) => (idx === i ? { ...it, effectiveDate: e.target.value } : it)),
                        )
                      }
                      placeholder="生效日，如 2024-09-01"
                      className="h-8 rounded-[6px] border border-[var(--color-border)] px-2 text-[12px]"
                    />
                  </div>
                  {p.error && <p className="text-[12px] text-[#be123c]">{p.error}</p>}
                </div>
              ))}
            </div>
            <div className="mt-4 flex justify-end gap-2">
              <Button variant="secondary" size="sm" disabled={uploading} onClick={() => setPending([])}>
                取消
              </Button>
              <Button variant="primary" size="sm" disabled={uploading} onClick={() => void handleUploadAll()}>
                {uploading ? "上传中…" : "确认上传"}
              </Button>
            </div>
          </DialogContent>
        </Dialog>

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
