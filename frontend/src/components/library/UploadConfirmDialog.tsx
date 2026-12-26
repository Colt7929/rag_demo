import type { ProjectItem } from "@/api/types";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";

export interface PendingFile {
  file: File;
  projectId: string;
  version: string;
  effectiveDate: string;
  error?: string;
}

interface UploadConfirmDialogProps {
  pending: PendingFile[];
  projects: ProjectItem[];
  uploading: boolean;
  onUpdate: (index: number, patch: Partial<PendingFile>) => void;
  onClose: () => void;
  onConfirm: () => void;
}

export function UploadConfirmDialog({
  pending,
  projects,
  uploading,
  onUpdate,
  onClose,
  onConfirm,
}: UploadConfirmDialogProps) {
  return (
    <Dialog open={pending.length > 0} onOpenChange={(o) => !o && !uploading && onClose()}>
      <DialogContent>
        <DialogTitle>确认上传文档（{pending.length} 份）</DialogTitle>
        <DialogDescription>
          可为每份文档设置所属项目、版本号与生效日期（可留空，上传后仍可行内编辑）。
        </DialogDescription>
        <div className="mt-3 max-h-[50vh] space-y-3 overflow-y-auto pr-1">
          {pending.map((p, i) => (
            <div key={`${p.file.name}-${i}`} className="rounded-[8px] border border-[var(--color-border)] p-3 space-y-2">
              <p className="truncate text-[13px] font-medium text-[var(--color-text)]">{p.file.name}</p>
              <select
                aria-label="选择目标项目"
                value={p.projectId}
                onChange={(e) => onUpdate(i, { projectId: e.target.value })}
                className="h-8 w-full rounded-[6px] border border-[var(--color-border)] bg-white px-2 text-[12px]"
              >
                <option value="">未分类</option>
                {projects.map((proj) => (
                  <option key={proj.project_id} value={proj.project_id}>
                    {proj.name}
                  </option>
                ))}
              </select>
              <div className="grid grid-cols-2 gap-2">
                <input
                  aria-label="文档版本号"
                  value={p.version}
                  maxLength={64}
                  onChange={(e) => onUpdate(i, { version: e.target.value })}
                  placeholder="版本，如 v2024"
                  className="h-8 rounded-[6px] border border-[var(--color-border)] px-2 text-[12px] focus:border-[var(--color-border-strong)]"
                />
                <input
                  aria-label="文档生效日期"
                  value={p.effectiveDate}
                  maxLength={32}
                  onChange={(e) => onUpdate(i, { effectiveDate: e.target.value })}
                  placeholder="生效日，如 2024-09-01"
                  className="h-8 rounded-[6px] border border-[var(--color-border)] px-2 text-[12px] focus:border-[var(--color-border-strong)]"
                />
              </div>
              {p.error && <p className="text-[12px] text-[#be123c]">{p.error}</p>}
            </div>
          ))}
        </div>
        <div className="mt-4 flex justify-end gap-2">
          <Button variant="secondary" size="sm" disabled={uploading} onClick={onClose}>
            取消
          </Button>
          <Button variant="primary" size="sm" disabled={uploading} onClick={onConfirm}>
            {uploading ? "上传中…" : "确认上传"}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
