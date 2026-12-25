import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { apiClient } from "@/api/client";
import type { VerifyStreamRequest } from "@/api/types";
import { InputComposer } from "@/components/InputComposer";
import { useVerifyStore } from "@/stores/verifyStore";

export function VerifyPage() {
  const navigate = useNavigate();
  const qc = useQueryClient();
  const startRun = useVerifyStore((s) => s.startRun);
  const status = useVerifyStore((s) => s.status);

  const { data: health, isError } = useQuery({
    queryKey: ["health"],
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/health");
      if (error || !data) throw new Error("offline");
      return data;
    },
    refetchInterval: 30_000,
    retry: 1,
  });

  const offline = isError || (health != null && health.pg !== "ok");

  const handleSubmit = (req: VerifyStreamRequest) => {
    void startRun(req, (runId, sessionId) => {
      void qc.invalidateQueries({ queryKey: ["runs"] });
      void qc.invalidateQueries({ queryKey: ["sessions"] });
      navigate(sessionId ? `/sessions/${sessionId}` : `/runs/${runId}`);
    });
  };

  return (
    <div className="flex h-full w-full flex-col overflow-y-auto ev-page-enter">
      <div className="mx-auto flex w-full max-w-[720px] flex-1 flex-col justify-center px-6 py-12">
        <div className="mb-7 text-center">
          <h1 className="text-[22px] leading-[30px] font-semibold tracking-tight text-[var(--color-text)]">
            多文档证据核查工作台
          </h1>
          <p className="mt-2 text-[14px] text-[var(--color-text-secondary)]">
            逐句拆解、混合检索精排、跨文档冲突四分类与句级溯源审阅
          </p>
        </div>
        <InputComposer
          disabled={offline}
          submitting={status === "STARTING"}
          onSubmit={handleSubmit}
        />
      </div>
    </div>
  );
}
