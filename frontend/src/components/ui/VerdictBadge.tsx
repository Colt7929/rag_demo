import {
  CircleCheck,
  CircleDashed,
  CircleDot,
  CircleX,
  GitCompareArrows,
  MessageSquare,
} from "lucide-react";
import { cn } from "@/lib/utils";
import { getVerdictMeta, type VerdictKey } from "@/lib/verdict";

export function VerdictGlyph({
  verdict,
  className = "h-3.5 w-3.5",
}: {
  verdict?: string | null;
  className?: string;
}) {
  switch (verdict as VerdictKey) {
    case "SUPPORTED":
      return <CircleCheck className={className} aria-hidden="true" />;
    case "REFUTED":
      return <CircleX className={className} aria-hidden="true" />;
    case "CONFLICTING":
      return <GitCompareArrows className={className} aria-hidden="true" />;
    case "PARTIALLY_SUPPORTED":
      return <CircleDot className={className} aria-hidden="true" />;
    case "CHITCHAT":
      return <MessageSquare className={className} aria-hidden="true" />;
    default:
      return <CircleDashed className={className} aria-hidden="true" />;
  }
}

export function VerdictBadge({
  verdict,
  compact = false,
  className,
}: {
  verdict?: string | null;
  compact?: boolean;
  className?: string;
}) {
  const meta = getVerdictMeta(verdict);
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 rounded-[6px] border font-medium whitespace-nowrap",
        compact ? "px-1.5 py-0.5 text-[12px] leading-[16px]" : "px-2 py-0.5 text-[13px] leading-[18px]",
        className,
      )}
      style={{
        color: meta.color,
        backgroundColor: meta.bg,
        borderColor: meta.border,
      }}
    >
      <VerdictGlyph verdict={meta.key} className="h-3.5 w-3.5 shrink-0" />
      <span>{compact ? meta.shortLabel : meta.label}</span>
    </span>
  );
}
