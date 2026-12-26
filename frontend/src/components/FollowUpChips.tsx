import { ArrowUpRight } from "lucide-react";

interface FollowUpChipsProps {
  questions: string[];
  disabled?: boolean;
  onSelect: (question: string) => void;
}

export function FollowUpChips({ questions, disabled = false, onSelect }: FollowUpChipsProps) {
  const items = questions
    .map((q) => q.trim())
    .filter(Boolean)
    .slice(0, 3);
  if (items.length === 0) return null;

  return (
    <div
      className="flex flex-wrap gap-2 pt-1"
      aria-label="追问建议"
      data-testid="follow-up-chips"
    >
      {items.map((q, idx) => (
        <button
          key={`${idx}-${q}`}
          type="button"
          disabled={disabled}
          onClick={() => onSelect(q)}
          className="btn-press inline-flex max-w-full items-center gap-1 rounded-full border border-[var(--color-border)] bg-[var(--color-card)] px-3 py-1.5 text-left text-[12.5px] leading-[18px] text-[var(--color-text-secondary)] hover:border-[var(--color-accent)] hover:bg-[var(--color-accent-soft)]/50 hover:text-[var(--color-text)] cursor-pointer disabled:cursor-not-allowed disabled:opacity-50 transition-colors"
        >
          <span className="truncate">{q}</span>
          <ArrowUpRight className="h-3.5 w-3.5 shrink-0 text-[var(--color-text-muted)]" aria-hidden="true" />
        </button>
      ))}
    </div>
  );
}
