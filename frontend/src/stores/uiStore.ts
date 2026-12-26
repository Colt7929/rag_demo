import { create } from "zustand";
import type { CitationSnapshot } from "@/api/types";
import { getViewportTier } from "@/lib/utils";

export interface InspectorTarget {
  runId?: string | null;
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
  inspectorRunId: string | null;
  inspectorTarget: InspectorTarget | null;
  modelModalOpen: boolean;
  setViewportWidth: (width: number) => void;
  toggleHistory: () => void;
  setHistoryOpen: (open: boolean) => void;
  openCitation: (target: Omit<InspectorTarget, "flashKey">) => void;
  openTraceTab: (runId?: string | null) => void;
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
  inspectorRunId: null,
  inspectorTarget: null,
  modelModalOpen: false,
  setViewportWidth: (width) => {
    const prevTier = get().viewportTier;
    const tier = getViewportTier(width);
    if (prevTier === tier) return;
    const { historyOpen, inspectorOpen, historyOpenBeforeInspector } = get();
    if (tier === "narrow") {
      set({
        viewportTier: tier,
        historyOpen: false,
        historyOpenBeforeInspector: null,
      });
    } else if (tier === "medium") {
      if (inspectorOpen && historyOpen) {
        set({
          viewportTier: tier,
          historyOpen: false,
          historyOpenBeforeInspector: true,
        });
      } else {
        set({
          viewportTier: tier,
          ...(prevTier === "narrow" ? { historyOpen: !inspectorOpen } : {}),
        });
      }
    } else {
      set({
        viewportTier: tier,
        ...(historyOpenBeforeInspector !== null
          ? { historyOpen: historyOpenBeforeInspector, historyOpenBeforeInspector: null }
          : prevTier === "narrow"
            ? { historyOpen: true }
            : {}),
      });
    }
  },
  toggleHistory: () => {
    const { historyOpen, viewportTier } = get();
    const next = !historyOpen;
    set({
      historyOpen: next,
      ...(next && viewportTier === "narrow" ? { inspectorOpen: false } : {}),
    });
  },
  setHistoryOpen: (open) => {
    const { viewportTier } = get();
    set({
      historyOpen: open,
      ...(open && viewportTier === "narrow" ? { inspectorOpen: false } : {}),
    });
  },
  openCitation: (target) => {
    const { viewportTier, historyOpen, inspectorOpen } = get();
    const shouldAutoCollapse = viewportTier === "medium" && !inspectorOpen && historyOpen;
    set({
      inspectorOpen: true,
      inspectorTab: "source",
      inspectorRunId: target.runId ?? null,
      inspectorTarget: { ...target, flashKey: ++flashCounter },
      ...(shouldAutoCollapse
        ? { historyOpen: false, historyOpenBeforeInspector: true }
        : viewportTier === "narrow" && historyOpen
          ? { historyOpen: false }
          : {}),
    });
  },
  openTraceTab: (runId) => {
    const { viewportTier, historyOpen, inspectorOpen, inspectorTarget } = get();
    const shouldAutoCollapse = viewportTier === "medium" && !inspectorOpen && historyOpen;
    const clearStaleTarget =
      runId !== undefined && inspectorTarget !== null && inspectorTarget.runId !== runId;
    set({
      inspectorOpen: true,
      inspectorTab: "trace",
      ...(runId !== undefined ? { inspectorRunId: runId } : {}),
      ...(clearStaleTarget ? { inspectorTarget: null } : {}),
      ...(shouldAutoCollapse
        ? { historyOpen: false, historyOpenBeforeInspector: true }
        : viewportTier === "narrow" && historyOpen
          ? { historyOpen: false }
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
