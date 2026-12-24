import createClient from "openapi-fetch";
import type { paths } from "./schema";

export const apiClient = createClient<paths>({
  baseUrl: "",
});

export interface ApiErrorBody {
  error_code?: string;
  message?: string;
  detail?: Record<string, unknown>;
}

export function extractApiError(err: unknown, fallback = "请求失败，请稍后重试。"): string {
  if (err && typeof err === "object") {
    const body = err as ApiErrorBody;
    if (typeof body.message === "string" && body.message.trim()) {
      return body.message;
    }
  }
  if (err instanceof Error && err.message) {
    return err.message;
  }
  return fallback;
}
