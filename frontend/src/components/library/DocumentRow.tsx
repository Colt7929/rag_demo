import * as React from "react";
import { Check, Eye, Loader2, Pencil, Trash2, X } from "lucide-react";
import type { DocumentItem, DocumentUpdateRequest, ProjectItem } from "@/api/types";
import { formatLocalDateTime } from "@/lib/format";
import { Button } from "@/components/ui/button";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";

const INDEX_STAGE_LABEL: Record<string, string> = {
  chunking: "切分中",
  embedding: "向量化",
  bm25: "构建索引",
  done: "已完成",
  failed: "失败",
  deleting: "删除中",
};

const DOC_STATUS_LABEL: Record<string, string> = {
  READY: "已就绪",
  INDEXING: "索引中",
  DELETING: "删除中",
  FAILED: "失败",
};

interface DocumentRowProps {
  doc: DocumentItem;
  projects: ProjectItem[];
  saving: boolean;
  onPreview: (docId: string) => void;
  onDelete: (doc: DocumentItem) => void;
  onSaveMetadata: (docId: string, body: DocumentUpdateRequest) => Promise<void>;
}

export function DocumentRow({
  doc,
  projects,
  saving,
  onPreview,
  onDelete,
  onSaveMetadata,
}: DocumentRowProps) {
  const [editing, setEditing] = React.useState(false);
  const [projectId, setProjectId] = React.useState(doc.project_id ?? "");
  const [version, setVersion] = React.useState(doc.doc_version ?? "");
  const [effectiveDate, setEffectiveDate] = React.useState(doc.effective_date ?? "");

  const startEdit = () => {
    setProjectId(doc.project_id ?? "");
    setVersion(doc.doc_version ?? "");
    setEffectiveDate(doc.effective_date ?? "");
    setEditing(true);
  };

  const handleSave = async () => {
    try {
      await onSaveMetadata(doc.doc_id, {
        project_id: projectId || null,
        doc_version: version.trim() || null,
        effective_date: effectiveDate.trim() || null,
      });
      setEditing(false);
    } catch {
      // Toast is handled by mutation onError; keep edit row open for retry.
    }
  };

  const handleEditKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "Enter" && !saving) {
      e.preventDefault();
      void handleSave();
    } else if (e.key === "Escape" && !saving) {
      e.preventDefault();
      setEditing(false);
    }
  };

  const projectName = doc.project_id
    ? projects.find((p) => p.project_id === doc.project_id)?.name ?? "已归档"
    : "未分类";

  return (
    <tr className="border-t border-[var(--color-border)] hover:bg-[var(--color-subtle)]/40">
      <td className="max-w-[240px] truncate px-3 py-2.5 font-medium text-[var(--color-text)]" title={doc.filename}>
        {doc.filename}
      </td>
      <td className="whitespace-nowrap px-3 py-2.5 font-mono text-[12px] uppercase text-[var(--color-text-muted)]">
        {doc.file_type}
      </td>
      <td className="whitespace-nowrap px-3 py-2.5 text-[12px] text-[var(--color-text-secondary)]">
        {editing ? (
          <select
            aria-label="编辑所属项目"
            value={projectId}
            onChange={(e) => setProjectId(e.target.value)}
            className="h-7 rounded-[6px] border border-[var(--color-border-strong)] bg-white px-1.5 text-[12px]"
          >
            <option value="">未分类</option>
            {projects.map((p) => (
              <option key={p.project_id} value={p.project_id}>
                {p.name}
              </option>
            ))}
          </select>
        ) : (
          projectName
        )}
      </td>
      <td className="whitespace-nowrap px-3 py-2.5 font-mono text-[12px]">
        {editing ? (
          <input
            aria-label="编辑版本号"
            value={version}
            maxLength={64}
            onChange={(e) => setVersion(e.target.value)}
            onKeyDown={handleEditKeyDown}
            placeholder="v2025"
            className="h-7 w-20 rounded-[6px] border border-[var(--color-border-strong)] bg-white px-1.5 text-[12px]"
          />
        ) : (
          doc.doc_version || "—"
        )}
      </td>
      <td className="whitespace-nowrap px-3 py-2.5 font-mono text-[12px] tabular-nums">
        {editing ? (
          <input
            aria-label="编辑生效日期"
            value={effectiveDate}
            maxLength={32}
            onChange={(e) => setEffectiveDate(e.target.value)}
            onKeyDown={handleEditKeyDown}
            placeholder="2025-09-01"
            className="h-7 w-28 rounded-[6px] border border-[var(--color-border-strong)] bg-white px-1.5 text-[12px]"
          />
        ) : (
          doc.effective_date || "—"
        )}
      </td>

      <td className="whitespace-nowrap px-3 py-2.5">
        {doc.status === "READY" ? (
          <span className="inline-flex items-center gap-1 whitespace-nowrap rounded bg-[#ecfdf5] px-1.5 py-0.5 text-[12px] text-[#047857]">
            已就绪
          </span>
        ) : doc.status === "INDEXING" ? (
          <div className="w-28 space-y-1">
            <span className="inline-flex items-center gap-1 whitespace-nowrap text-[11px] text-[var(--color-accent)]">
              <Loader2 className="h-3 w-3 ev-spin" />
              {(doc.index_stage && INDEX_STAGE_LABEL[doc.index_stage]) || "索引中"} {doc.index_progress}%
            </span>
            <div className="h-1 w-full rounded bg-[var(--color-subtle)] overflow-hidden">
              <div
                className="h-full bg-[var(--color-accent)] transition-all"
                style={{ width: `${doc.index_progress}%` }}
              />
            </div>
          </div>
        ) : (
          <Tooltip>
            <TooltipTrigger asChild>
              <span className="inline-flex items-center gap-1 whitespace-nowrap rounded bg-[#fff1f2] px-1.5 py-0.5 text-[12px] text-[#be123c]">
                <span className="h-1.5 w-1.5 rounded-full bg-[#be123c]" />
                {DOC_STATUS_LABEL[doc.status] ?? doc.status}
              </span>
            </TooltipTrigger>
            <TooltipContent>{doc.error_message || "索引失败"}</TooltipContent>
          </Tooltip>
        )}
      </td>
      <td className="whitespace-nowrap px-3 py-2.5 font-mono text-[12px] tabular-nums">
        {doc.parent_count} / {doc.evidence_count}
      </td>
      <td className="whitespace-nowrap px-3 py-2.5 font-mono text-[12px] tabular-nums">
        {doc.char_count.toLocaleString()}
      </td>
      <td className="whitespace-nowrap px-3 py-2.5 font-mono text-[12px] tabular-nums text-[var(--color-text-muted)]">
        {formatLocalDateTime(doc.created_at)}
      </td>

      <td className="whitespace-nowrap px-3 py-2.5 text-right">
        <div className="inline-flex items-center justify-end gap-0.5">
          {editing ? (
            <>
              <Button
                variant="ghost"
                size="sm"
                disabled={saving}
                aria-label={`保存元数据：${doc.filename}`}
                onClick={() => void handleSave()}
                className="text-[#047857]"
              >
                <Check className="h-3.5 w-3.5" />
              </Button>
              <Button
                variant="ghost"
                size="sm"
                disabled={saving}
                aria-label="取消编辑"
                onClick={() => setEditing(false)}
              >
                <X className="h-3.5 w-3.5" />
              </Button>
            </>
          ) : (
            <>
              <Button
                variant="ghost"
                size="sm"
                aria-label={`预览分块：${doc.filename}`}
                onClick={() => onPreview(doc.doc_id)}
                disabled={doc.status !== "READY"}
              >
                <Eye className="h-3.5 w-3.5" /> 预览
              </Button>
              <Button
                variant="ghost"
                size="sm"
                aria-label={`编辑元数据：${doc.filename}`}
                onClick={startEdit}
              >
                <Pencil className="h-3.5 w-3.5" />
              </Button>
              <Button
                variant="ghost"
                size="sm"
                aria-label={`删除文档：${doc.filename}`}
                onClick={() => onDelete(doc)}
                className="hover:text-[#be123c]"
              >
                <Trash2 className="h-3.5 w-3.5" />
              </Button>
            </>
          )}
        </div>
      </td>
    </tr>
  );
}
