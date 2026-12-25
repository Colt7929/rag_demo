export type VerdictKey =
  | "SUPPORTED"
  | "REFUTED"
  | "CONFLICTING"
  | "INSUFFICIENT"
  | "PARTIALLY_SUPPORTED"
  | "CHITCHAT";

export interface VerdictMeta {
  key: VerdictKey;
  label: string;
  shortLabel: string;
  color: string;
  bg: string;
  border: string;
  description?: string;
}

export const VERDICT_META: Record<VerdictKey, VerdictMeta> = {
  SUPPORTED: {
    key: "SUPPORTED",
    label: "证据支持",
    shortLabel: "支持",
    color: "var(--color-supported)",
    bg: "var(--color-supported-bg)",
    border: "var(--color-supported-border)",
  },
  REFUTED: {
    key: "REFUTED",
    label: "证据反驳",
    shortLabel: "反驳",
    color: "var(--color-refuted)",
    bg: "var(--color-refuted-bg)",
    border: "var(--color-refuted-border)",
  },
  CONFLICTING: {
    key: "CONFLICTING",
    label: "存在冲突",
    shortLabel: "冲突",
    color: "var(--color-conflicting)",
    bg: "var(--color-conflicting-bg)",
    border: "var(--color-conflicting-border)",
  },
  INSUFFICIENT: {
    key: "INSUFFICIENT",
    label: "证据不足",
    shortLabel: "不足",
    color: "var(--color-insufficient)",
    bg: "var(--color-insufficient-bg)",
    border: "var(--color-insufficient-border)",
  },
  PARTIALLY_SUPPORTED: {
    key: "PARTIALLY_SUPPORTED",
    label: "部分支持",
    shortLabel: "部分支持",
    color: "var(--color-partial)",
    bg: "var(--color-partial-bg)",
    border: "var(--color-partial-border)",
    description: "部分支持，存在证据不足项",
  },
  CHITCHAT: {
    key: "CHITCHAT",
    label: "日常对话 · 未检索",
    shortLabel: "日常对话",
    color: "var(--color-text-secondary)",
    bg: "var(--color-subtle)",
    border: "var(--color-border)",
  },
};

export function getVerdictMeta(v?: string | null): VerdictMeta {
  if (v && v in VERDICT_META) {
    return VERDICT_META[v as VerdictKey];
  }
  return VERDICT_META.INSUFFICIENT;
}

export const CONFLICT_TYPE_LABEL: Record<string, string> = {
  temporal_version: "版本演进",
  numeric_scope: "数值/范围差异",
  factual_opposite: "事实对立",
  version_evolution: "版本演进",
  scope_difference: "适用范围差异",
  direct_contradiction: "直接矛盾",
  numeric_discrepancy: "数值差异",
  temporal_conflict: "时间冲突",
  terminology_conflict: "口径差异",
};

export const PIPELINE_MODE_LABEL: Record<string, string> = {
  b0_direct: "B0 直接作答（无检索）",
  b1_naive: "B1 朴素检索",
  b2_hybrid: "B2 混合检索精排",
  b3_decompose: "B3 拆解核查（无补检）",
  full: "Full 完整核查流",
};

export const STANCE_LABEL: Record<string, string> = {
  SUPPORTS: "支持",
  REFUTES: "反驳",
  NEUTRAL: "中立",
};

export const INTENT_LABEL: Record<string, string> = {
  QUESTION_VERIFY: "提问核查",
  CLAIM_VERIFY: "声明核查",
  CHITCHAT: "日常对话",
};

export function getIntentLabel(intent?: string | null): string {
  if (!intent) return "";
  return INTENT_LABEL[intent] ?? intent;
}
