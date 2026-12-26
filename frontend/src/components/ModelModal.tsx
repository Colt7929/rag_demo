import { useQuery } from "@tanstack/react-query";
import { apiClient } from "@/api/client";
import { useUiStore } from "@/stores/uiStore";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "./ui/dialog";

const ROLE_LABEL: Record<string, string> = {
  intent_router: "意图门控",
  query_rewriter: "CRAG 改写",
  decomposer: "任务拆解",
  verifier: "逐项核查",
  synthesizer: "结论整合",
  faithfulness_auditor: "忠实度复核",
  ablation_direct: "B0 直接作答",
};

export function ModelModal() {
  const { modelModalOpen, setModelModalOpen } = useUiStore();
  const { data, isLoading } = useQuery({
    queryKey: ["models"],
    enabled: modelModalOpen,
    queryFn: async () => {
      const { data: res } = await apiClient.GET("/api/models");
      return res ?? null;
    },
  });

  return (
    <Dialog open={modelModalOpen} onOpenChange={setModelModalOpen}>
      <DialogContent className="max-w-2xl">
        <DialogTitle>模型目录与角色路由</DialogTitle>
        <DialogDescription>
          以下为当前启用的模型目录与角色路由配置，以及估算单价（CNY / 1M Token）。
        </DialogDescription>
        {isLoading ? (
          <div className="mt-4 space-y-2">
            <div className="skeleton h-8 w-full" />
            <div className="skeleton h-20 w-full" />
          </div>
        ) : !data ? (
          <p className="mt-4 text-[13px] text-[var(--color-text-muted)]">无法加载模型清单。</p>
        ) : (
          <div className="mt-4 space-y-4 max-h-[65vh] overflow-y-auto pr-1">
            <div className="overflow-x-auto rounded-[8px] border border-[var(--color-border)]">
              <table className="w-full text-left text-[12px]">
                <thead className="bg-[var(--color-subtle)] text-[var(--color-text-secondary)]">
                  <tr>
                    <th className="whitespace-nowrap px-3 py-2 font-medium">模型 ID</th>
                    <th className="whitespace-nowrap px-3 py-2 font-medium">平台</th>
                    <th className="whitespace-nowrap px-3 py-2 font-medium">输入单价</th>
                    <th className="whitespace-nowrap px-3 py-2 font-medium">输出单价</th>
                    <th className="whitespace-nowrap px-3 py-2 font-medium">思考能力</th>
                    <th className="whitespace-nowrap px-3 py-2 font-medium">JSON</th>
                  </tr>
                </thead>
                <tbody>
                  {data.models.map((m) => (
                    <tr key={m.id} className="border-t border-[var(--color-border)]">
                      <td className="px-3 py-2">
                        <div className="font-mono font-medium text-[var(--color-text)]">{m.id}</div>
                        {m.description && (
                          <div className="text-[11px] text-[var(--color-text-muted)]">{m.description}</div>
                        )}
                      </td>
                      <td className="whitespace-nowrap px-3 py-2 text-[var(--color-text-secondary)]">{m.provider}</td>
                      <td className="whitespace-nowrap px-3 py-2 font-mono tabular-nums">¥{m.input_price_per_1m.toFixed(2)}</td>
                      <td className="whitespace-nowrap px-3 py-2 font-mono tabular-nums">¥{m.output_price_per_1m.toFixed(2)}</td>
                      <td className="whitespace-nowrap px-3 py-2 text-[11px] text-[var(--color-text-secondary)]">
                        {m.reasoning_capable ? `可控（默认 ${m.default_thinking_level || "off"}）` : "无思考"}
                      </td>
                      <td className="whitespace-nowrap px-3 py-2">{m.supports_json_mode ? "支持" : "兼容解析"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {Object.entries(data.presets || {}).map(([presetName, roles]) => {
              const details = (data.preset_details || {})[presetName] || {};
              return (
                <div key={presetName}>
                  <h4 className="mb-1.5 text-[13px] font-semibold text-[var(--color-text)]">
                    预设路由：{presetName}
                  </h4>
                  <div className="grid gap-1.5 sm:grid-cols-2">
                    {Object.entries(roles).map(([role, modelId]) => {
                      const rt = details[role];
                      const thinkBadge = rt?.thinking_level
                        ? rt.thinking_level === "off"
                          ? "off"
                          : rt.thinking_budget
                            ? `${rt.thinking_level}·${rt.thinking_budget}`
                            : rt.thinking_level
                        : null;
                      return (
                        <div
                          key={role}
                          className="flex items-center justify-between gap-2 rounded-[6px] border border-[var(--color-border)] bg-[var(--color-subtle)]/70 px-2.5 py-1.5 text-[12px]"
                        >
                          <span className="text-[var(--color-text-secondary)]">{ROLE_LABEL[role] || role}</span>
                          <span className="flex items-center gap-1.5 font-mono text-[var(--color-text)]">
                            <span>{modelId}</span>
                            {thinkBadge && (
                              <span className="rounded bg-[var(--color-card)] px-1 py-0.5 text-[10px] text-[var(--color-text-muted)] border border-[var(--color-border)]">
                                {thinkBadge}
                              </span>
                            )}
                          </span>
                        </div>
                      );
                    })}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}
