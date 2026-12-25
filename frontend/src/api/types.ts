import type { components } from "./schema";

export type DocumentItem = components["schemas"]["DocumentItem"];
export type ChunkItem = components["schemas"]["ChunkItem"];
export type ChunkListResponse = components["schemas"]["ChunkListResponse"];
export type EvidenceContextResponse = components["schemas"]["EvidenceContextResponse"];
export type VerifyStreamRequest = components["schemas"]["VerifyStreamRequest"];
export type RunSummaryItem = components["schemas"]["RunSummaryItem"];
export type RunDetailResponse = components["schemas"]["RunDetailResponse"];
export type CitationSnapshot = components["schemas"]["CitationSnapshot"];
export type DocStanceItem = components["schemas"]["DocStanceItem"];
export type VerdictDetailItem = components["schemas"]["VerdictDetailItem"];
export type TraceDetailItem = components["schemas"]["TraceDetailItem"];
export type ModelsResponse = components["schemas"]["ModelsResponse"];
export type ModelInfoItem = components["schemas"]["ModelInfoItem"];
export type HealthResponse = components["schemas"]["HealthResponse"];
export type ProjectItem = components["schemas"]["ProjectItem"];
export type ProjectCreateRequest = components["schemas"]["ProjectCreateRequest"];
export type ProjectUpdateRequest = components["schemas"]["ProjectUpdateRequest"];
export type DocumentUpdateRequest = components["schemas"]["DocumentUpdateRequest"];
export type SessionSummaryItem = components["schemas"]["SessionSummaryItem"];
export type SessionDetailResponse = components["schemas"]["SessionDetailResponse"];

export type UnitStage =
  | "pending"
  | "retrieving_r1"
  | "rewriting_r2"
  | "verifying"
  | "done";

export interface LiveUnitState {
  item_id: string;
  seq_no: number;
  item_text: string;
  item_type: string;
  stage: UnitStage;
  original_query?: string | null;
  rewritten_query?: string | null;
  rerank_top_score?: number | null;
  verdict?: string | null;
  conflict_type?: string | null;
  conflict_point?: string | null;
  doc_stances?: DocStanceItem[];
  rationale?: string;
  duration_ms?: number | null;
}

export interface SkippedSentence {
  text: string;
  reason?: string;
}

export interface SseEnvelope<T = Record<string, unknown>> {
  seq: number;
  run_id: string;
  ts_offset_ms: number;
  payload: T;
}
