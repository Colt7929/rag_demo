import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Cpu } from "lucide-react";
import { useNavigate } from "react-router-dom";
import { apiClient } from "@/api/client";
import type { VerifyStreamRequest } from "@/api/types";
import { InputComposer } from "@/components/InputComposer";
import { useUiStore } from "@/stores/uiStore";
import { useVerifyStore } from "@/stores/verifyStore";

export function VerifyPage() {
  const navigate = useNavigate();
  const qc = useQueryClient();
  const startRun = useVerifyStore((s) => s.startRun);
  const status = useVerifyStore((s) => s.status);
  const setModelModalOpen = useUiStore((s) => s.setModelModalOpen);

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
    void startRun(req, (runId) => {
      void qc.invalidateQueries({ queryKey: ["runs"] });
      navigate(`/runs/${runId}`);
    });
  };

  return (
    <div className="flex h-full w-full flex-col overflow-y-auto ev-page-enter">
      <header className="flex h-12 shrink-0 items-center justify-end px-6">
        <button
          type="button"
          onClick={() => setModelModalOpen(true)}
          className="btn-press inline-flex items-center gap-1.5 rounded-[7px] border border-[var(--color-border)] bg-[var(--color-card)] px-2.5 py-1 text-[12px] text-[var(--color-text-secondary)] hover:text-[var(--color-text)] cursor-pointer"
        >
          <Cpu className="h-3.5 w-3.5" />
          模型详情
        </button>
      </header>
      <div className="mx-auto flex w-full max-w-[720px] flex-1 flex-col justify-center px-6 pb-16">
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
