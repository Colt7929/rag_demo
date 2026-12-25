import { Cpu } from "lucide-react";
import type { HealthResponse } from "@/api/types";
import { Tooltip, TooltipContent, TooltipTrigger } from "./ui/tooltip";

function dotColor(val?: string) {
  if (val === "ok") return "#059669";
  if (val === "lazy" || val === "cpu" || val === "uninitialized") return "#d97706";
  return "#be123c";
}

interface SidebarHealthFooterProps {
  health?: HealthResponse;
  healthErr: boolean;
  onOpenModels: () => void;
}

export function SidebarHealthFooter({
  health,
  healthErr,
  onOpenModels,
}: SidebarHealthFooterProps) {
  return (
    <div className="flex shrink-0 items-center justify-between gap-2 border-t border-[var(--color-border)] px-3 py-2.5">
      <button
        type="button"
        onClick={onOpenModels}
        aria-label="模型与路由"
        className="btn-press inline-flex h-8 flex-1 items-center gap-1.5 rounded-[7px] px-2 text-[12px] font-medium text-[var(--color-text-secondary)] hover:bg-[var(--color-subtle)] hover:text-[var(--color-text)] cursor-pointer"
      >
        <Cpu className="h-3.5 w-3.5 shrink-0" />
        <span className="truncate">模型与路由</span>
      </button>

      <Tooltip>
        <TooltipTrigger asChild>
          <div
            className="flex shrink-0 items-center gap-1.5 rounded-[6px] px-1.5 py-1 hover:bg-[var(--color-subtle)]"
            aria-label="系统健康状态"
          >
            <span
              className="h-2 w-2 rounded-full"
              style={{ backgroundColor: healthErr ? "#be123c" : dotColor(health?.pg) }}
            />
            <span
              className="h-2 w-2 rounded-full"
              style={{ backgroundColor: healthErr ? "#be123c" : dotColor(health?.bm25) }}
            />
            <span
              className="h-2 w-2 rounded-full"
              style={{ backgroundColor: healthErr ? "#be123c" : dotColor(health?.gpu) }}
            />
          </div>
        </TooltipTrigger>
        <TooltipContent side="top" align="end">
          {healthErr ? (
            <p className="text-[#be123c]">无法连接后端服务</p>
          ) : (
            <div className="space-y-0.5 font-mono text-[11px]">
              <p>PG: {health?.pg ?? "检查中"}</p>
              <p>Chroma: {health?.chroma ?? "—"}</p>
              <p>BM25: {health?.bm25 ?? "—"}</p>
              <p>GPU: {health?.gpu ?? "—"}</p>
              <p>Embed: {health?.embed_model ?? "—"}</p>
              <p>Rerank: {health?.reranker_model ?? "—"}</p>
            </div>
          )}
        </TooltipContent>
      </Tooltip>
    </div>
  );
}
