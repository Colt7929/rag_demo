import * as React from "react";
import type { ProjectItem } from "@/api/types";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";

interface ProjectFormDialogProps {
  open: boolean;
  mode: "create" | "rename";
  initial?: ProjectItem | null;
  submitting: boolean;
  onOpenChange: (open: boolean) => void;
  onSubmit: (payload: { name: string; description: string }) => void;
}

export function ProjectFormDialog({
  open,
  mode,
  initial,
  submitting,
  onOpenChange,
  onSubmit,
}: ProjectFormDialogProps) {
  const [name, setName] = React.useState("");
  const [description, setDescription] = React.useState("");

  React.useEffect(() => {
    if (!open) return;
    setName(mode === "rename" ? initial?.name ?? "" : "");
    setDescription(mode === "rename" ? initial?.description ?? "" : "");
  }, [open, mode, initial]);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = name.trim();
    if (!trimmed) return;
    onSubmit({ name: trimmed, description: description.trim() });
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogTitle>{mode === "create" ? "新建项目" : "重命名项目"}</DialogTitle>
        <DialogDescription>
          项目用于按主题组织文档与会话，不改变底层向量索引结构。
        </DialogDescription>
        <form onSubmit={handleSubmit} className="mt-4 space-y-3">
          <div>
            <label htmlFor="project-name-input" className="mb-1 block text-[12px] font-medium text-[var(--color-text)]">
              项目名称
            </label>
            <input
              id="project-name-input"
              value={name}
              maxLength={120}
              autoFocus
              onChange={(e) => setName(e.target.value)}
              placeholder="例如：本科培养方案"
              className="h-9 w-full rounded-[7px] border border-[var(--color-border)] bg-[var(--color-card)] px-3 text-[13px] focus:border-[var(--color-border-strong)]"
            />
          </div>
          <div>
            <label htmlFor="project-desc-input" className="mb-1 block text-[12px] font-medium text-[var(--color-text)]">
              备注说明（可选）
            </label>
            <input
              id="project-desc-input"
              value={description}
              maxLength={240}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="简短描述该项目包含的文档范围"
              className="h-9 w-full rounded-[7px] border border-[var(--color-border)] bg-[var(--color-card)] px-3 text-[13px] focus:border-[var(--color-border-strong)]"
            />
          </div>
          <div className="flex justify-end gap-2 pt-1">
            <Button type="button" variant="secondary" size="sm" disabled={submitting} onClick={() => onOpenChange(false)}>
              取消
            </Button>
            <Button type="submit" variant="primary" size="sm" disabled={submitting || !name.trim()}>
              {submitting ? "保存中…" : mode === "create" ? "创建项目" : "保存修改"}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}

interface ProjectDeleteDialogProps {
  project: ProjectItem | null;
  submitting: boolean;
  onOpenChange: (open: boolean) => void;
  onConfirm: (projectId: string) => void;
}

export function ProjectDeleteDialog({
  project,
  submitting,
  onOpenChange,
  onConfirm,
}: ProjectDeleteDialogProps) {
  return (
    <Dialog open={Boolean(project)} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogTitle>删除项目「{project?.name}」？</DialogTitle>
        <DialogDescription>
          删除项目不会删除已上传的文档与向量索引，文档将自动归回未分类。
        </DialogDescription>
        <div className="mt-4 flex justify-end gap-2">
          <Button variant="secondary" size="sm" disabled={submitting} onClick={() => onOpenChange(false)}>
            取消
          </Button>
          <Button
            variant="danger"
            size="sm"
            disabled={submitting || !project}
            onClick={() => project && onConfirm(project.project_id)}
          >
            {submitting ? "删除中…" : "确认删除"}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
