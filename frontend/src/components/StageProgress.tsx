import { Check, Loader2 } from "lucide-react";
import { m } from "motion/react";
import { cn } from "@/lib/utils";
import type { LiveUnitState } from "@/api/types";
import type { AuditStage, RunStatus } from "@/stores/verifyStore";

const STAGES = [
  { key: "gate", label: "门控" },
  { key: "decompose", label: "拆解" },
  { key: "retrieve", label: "检索" },
  { key: "verify", label: "核查" },
  { key: "audit", label: "确认" },
];

export function computeStageIndex(
  status: RunStatus,
  routedIntent: string | null,
  units: LiveUnitState[],
  auditStage: AuditStage,
): number {
  if (status === "COMPLETED") return 5;
  if (auditStage) return 4;
  if (units.some((u) => u.stage === "verifying" || u.stage === "done")) return 3;
  if (units.some((u) => u.stage === "retrieving_r1" || u.stage === "rewriting_r2")) return 2;
  if (units.length > 0) return 2;
  if (routedIntent) return 1;
  return 0;
}

export function StageProgress({
  status,
  routedIntent,
  units,
  auditStage,
}: {
  status: RunStatus;
  routedIntent: string | null;
  units: LiveUnitState[];
  auditStage: AuditStage;
}) {
  const isChitchat = routedIntent === "CHITCHAT";
  const activeIdx = computeStageIndex(status, routedIntent, units, auditStage);

  return (
    <m.div
      aria-live="polite"
      animate={{
        opacity: isChitchat ? 0 : 1,
        scaleY: isChitchat ? 0 : 1,
      }}
      transition={{ duration: 0.2, ease: [0.23, 1, 0.32, 1] }}
      className={cn(
        "origin-top overflow-hidden rounded-[10px] border border-[var(--color-border)] bg-[var(--color-card)] px-4 py-3",
        isChitchat && "pointer-events-none h-0 border-0 py-0",
      )}
    >
      <div className="flex items-center">
        {STAGES.map((st, i) => {
          const done = i < activeIdx || status === "COMPLETED";
          const current = !done && i === activeIdx && (status === "RUNNING" || status === "STARTING");
          return (
            <div key={st.key} className={cn("flex items-center", i < STAGES.length - 1 && "flex-1")}>
              <div className="flex flex-col items-center gap-1">
                <span
                  className={cn(
                    "flex h-6 w-6 items-center justify-center rounded-full border text-[11px]",
                    done
                      ? "border-[var(--color-supported-border)] bg-[var(--color-supported-bg)] text-[#047857]"
                      : current
                        ? "border-[var(--color-accent)] bg-[var(--color-accent-soft)] text-[var(--color-accent)]"
                        : "border-[var(--color-border)] bg-[var(--color-subtle)] text-[var(--color-text-muted)]",
                  )}
                >
                  {done ? (
                    <Check className="h-3.5 w-3.5" />
                  ) : current ? (
                    <Loader2 className="h-3.5 w-3.5 ev-spin" />
                  ) : (
                    <span className="h-1.5 w-1.5 rounded-full bg-current" />
                  )}
                </span>
                <span
                  className={cn(
                    "text-[12px] whitespace-nowrap",
                    done || current ? "font-medium text-[var(--color-text)]" : "text-[var(--color-text-muted)]",
                  )}
                >
                  {st.label}
                </span>
              </div>
              {i < STAGES.length - 1 && (
                <div className="mx-2 mb-5 h-[2px] flex-1 overflow-hidden rounded-full bg-[var(--color-border)]">
                  <m.div
                    className="h-full origin-left bg-[var(--color-accent)]"
                    initial={{ scaleX: 0 }}
                    animate={{ scaleX: i < activeIdx ? 1 : 0 }}
                    transition={{ duration: 0.24, ease: [0.65, 0, 0.35, 1] }}
                  />
                </div>
              )}
            </div>
          );
        })}
      </div>
    </m.div>
  );
}
