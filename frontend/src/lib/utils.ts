import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

export function getViewportTier(width: number): "wide" | "medium" | "narrow" {
  if (width >= 1536) return "wide";
  if (width >= 1280) return "medium";
  return "narrow";
}
