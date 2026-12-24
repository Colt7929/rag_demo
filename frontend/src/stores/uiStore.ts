import { create } from "zustand";
import type { CitationSnapshot } from "@/api/types";
import { getViewportTier } from "@/lib/utils";

export interface InspectorTarget {
  docId: string;
  evId: string;
  citeIndex: number | null;
  fallback?: CitationSnapshot | null;
  docDeleted?: boolean;
  flashKey: number;
}

interface UiState {
  viewportTier: "wide" | "medium" | "narrow";
  historyOpen: boolean;
  historyOpenBeforeInspector: boolean | null;
  inspectorOpen: boolean;
  inspectorTab: "source" | "trace";
  inspectorTarget: InspectorTarget | null;
  modelModalOpen: boolean;
  setViewportWidth: (width: number) => void;
  toggleHistory: () => void;
  setHistoryOpen: (open: boolean) => void;
  openCitation: (target: Omit<InspectorTarget, "flashKey">) => void;
  openTraceTab: () => void;
  setInspectorTab: (tab: "source" | "trace") => void;
  closeInspector: () => void;
  setModelModalOpen: (open: boolean) => void;
}

let flashCounter = 0;

const initialTier =
  typeof window !== "undefined" ? getViewportTier(window.innerWidth) : "wide";

export const useUiStore = create<UiState>((set, get) => ({
  viewportTier: initialTier,
  historyOpen: initialTier !== "narrow",
  historyOpenBeforeInspector: null,
  inspectorOpen: false,
  inspectorTab: "source",
  inspectorTarget: null,
  modelModalOpen: false,
  setViewportWidth: (width) => {
    const tier = getViewportTier(width);
    set({ viewportTier: tier });
  },
  toggleHistory: () => set((s) => ({ historyOpen: !s.historyOpen })),
  setHistoryOpen: (open) => set({ historyOpen: open }),
  openCitation: (target) => {
    const { viewportTier, historyOpen, inspectorOpen } = get();
    const shouldAutoCollapse = viewportTier === "medium" && !inspectorOpen && historyOpen;
    set({
      inspectorOpen: true,
      inspectorTab: "source",
      inspectorTarget: { ...target, flashKey: ++flashCounter },
      ...(shouldAutoCollapse
        ? { historyOpen: false, historyOpenBeforeInspector: true }
        : {}),
    });
  },
  openTraceTab: () => {
    const { viewportTier, historyOpen, inspectorOpen } = get();
    const shouldAutoCollapse = viewportTier === "medium" && !inspectorOpen && historyOpen;
    set({
      inspectorOpen: true,
      inspectorTab: "trace",
      ...(shouldAutoCollapse
        ? { historyOpen: false, historyOpenBeforeInspector: true }
        : {}),
    });
  },
  setInspectorTab: (tab) => set({ inspectorTab: tab }),
  closeInspector: () => {
    const { historyOpenBeforeInspector } = get();
    set({
      inspectorOpen: false,
      ...(historyOpenBeforeInspector !== null
        ? { historyOpen: historyOpenBeforeInspector, historyOpenBeforeInspector: null }
        : {}),
    });
  },
  setModelModalOpen: (open) => set({ modelModalOpen: open }),
}));
