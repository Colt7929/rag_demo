import { Upload } from "lucide-react";
import type { ProjectItem } from "@/api/types";
import { Button } from "@/components/ui/button";

interface CompactUploadBarProps {
  projects: ProjectItem[];
  defaultProjectId: string;
  defaultVersion: string;
  defaultEffectiveDate: string;
  onChangeProject: (val: string) => void;
  onChangeVersion: (val: string) => void;
  onChangeEffectiveDate: (val: string) => void;
  onTriggerUpload: () => void;
}

export function CompactUploadBar({
  projects,
  defaultProjectId,
  defaultVersion,
  defaultEffectiveDate,
  onChangeProject,
  onChangeVersion,
  onChangeEffectiveDate,
  onTriggerUpload,
}: CompactUploadBarProps) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-2.5 border-b border-dashed border-[var(--color-border-strong)] bg-[var(--color-subtle)]/60 px-6 py-2.5 text-[12px]">
      <div className="flex items-center gap-2 text-[var(--color-text-secondary)]">
        <Upload className="h-4 w-4 shrink-0 text-[var(--color-accent)]" />
        <span>
          拖拽文件至此或点击上传，支持 <span className="font-mono">.pdf / .md / .txt</span>（单文件 ≤ 20 MB）
        </span>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <select
          aria-label="上传预设项目"
          value={defaultProjectId}
          onChange={(e) => onChangeProject(e.target.value)}
          className="h-7 rounded-[6px] border border-[var(--color-border)] bg-white px-2 text-[12px]"
        >
          <option value="">归入：未分类</option>
          {projects.map((p) => (
            <option key={p.project_id} value={p.project_id}>
              归入：{p.name}
            </option>
          ))}
        </select>
        <input
          aria-label="上传预设版本"
          value={defaultVersion}
          maxLength={64}
          onChange={(e) => onChangeVersion(e.target.value)}
          placeholder="版本如 v2025"
          className="h-7 w-[116px] min-w-[112px] rounded-[6px] border border-[var(--color-border)] bg-white px-2 text-[12px] focus:border-[var(--color-border-strong)]"
        />
        <input
          aria-label="上传预设生效日期"
          value={defaultEffectiveDate}
          maxLength={32}
          onChange={(e) => onChangeEffectiveDate(e.target.value)}
          placeholder="生效日 2025-09-01"
          className="h-7 w-[152px] min-w-[144px] rounded-[6px] border border-[var(--color-border)] bg-white px-2 text-[12px] focus:border-[var(--color-border-strong)]"
        />
        <Button variant="primary" size="sm" onClick={onTriggerUpload}>
          <Upload className="h-3.5 w-3.5" /> 选择文件
        </Button>
      </div>
    </div>
  );
}
