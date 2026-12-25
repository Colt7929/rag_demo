import { FolderPlus, Pencil, Trash2 } from "lucide-react";
import type { ProjectItem } from "@/api/types";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";

interface ProjectBarProps {
  projects: ProjectItem[];
  selectedProject: string;
  totalDocCount: number;
  unassignedCount: number;
  onSelectProject: (val: string) => void;
  onCreateProject: () => void;
  onRenameProject: (project: ProjectItem) => void;
  onDeleteProject: (project: ProjectItem) => void;
}

export function ProjectBar({
  projects,
  selectedProject,
  totalDocCount,
  unassignedCount,
  onSelectProject,
  onCreateProject,
  onRenameProject,
  onDeleteProject,
}: ProjectBarProps) {
  const activeCustom = projects.find((p) => p.project_id === selectedProject) ?? null;

  const chipClass = (active: boolean) =>
    cn(
      "btn-press inline-flex h-7 shrink-0 items-center gap-1.5 rounded-full border px-2.5 text-[12px] cursor-pointer whitespace-nowrap",
      active
        ? "border-[var(--color-accent)] bg-[var(--color-accent-soft)] font-medium text-[var(--color-accent)]"
        : "border-[var(--color-border)] bg-[var(--color-card)] text-[var(--color-text-secondary)] hover:border-[var(--color-border-strong)] hover:text-[var(--color-text)]",
    );

  return (
    <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--color-border)] bg-[var(--color-card)] px-6 py-2">
      <div className="flex flex-wrap items-center gap-1.5">
        <button type="button" onClick={() => onSelectProject("")} className={chipClass(selectedProject === "")}>
          <span>全部</span>
          <span className="font-mono text-[11px] tabular-nums opacity-75">{totalDocCount}</span>
        </button>
        <button
          type="button"
          onClick={() => onSelectProject("unassigned")}
          className={chipClass(selectedProject === "unassigned")}
        >
          <span>未分类</span>
          <span className="font-mono text-[11px] tabular-nums opacity-75">{unassignedCount}</span>
        </button>
        {projects.map((p) => (
          <button
            key={p.project_id}
            type="button"
            onClick={() => onSelectProject(p.project_id)}
            className={chipClass(selectedProject === p.project_id)}
          >
            <span>{p.name}</span>
            <span className="font-mono text-[11px] tabular-nums opacity-75">{p.doc_count}</span>
          </button>
        ))}
      </div>

      <div className="flex shrink-0 items-center gap-1.5">
        {activeCustom && (
          <>
            <Button
              variant="ghost"
              size="sm"
              aria-label={`重命名项目：${activeCustom.name}`}
              onClick={() => onRenameProject(activeCustom)}
            >
              <Pencil className="h-3.5 w-3.5" />
              <span>重命名</span>
            </Button>
            <Button
              variant="ghost"
              size="sm"
              aria-label={`删除项目：${activeCustom.name}`}
              onClick={() => onDeleteProject(activeCustom)}
              className="hover:text-[#be123c]"
            >
              <Trash2 className="h-3.5 w-3.5" />
              <span>删除项目</span>
            </Button>
          </>
        )}
        <Button variant="secondary" size="sm" onClick={onCreateProject}>
          <FolderPlus className="h-3.5 w-3.5" />
          <span>新建项目</span>
        </Button>
      </div>
    </div>
  );
}
