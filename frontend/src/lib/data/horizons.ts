import type { Horizon } from "./types";

export const horizons: { value: Horizon; label: string; full: string }[] = [
  { value: "4h", label: "4h", full: "next 4 hours" },
  { value: "1d", label: "1d", full: "next day" },
  { value: "7d", label: "7d", full: "next 7 days" },
];

export function parseHorizon(v: string | undefined): Horizon {
  return horizons.some((h) => h.value === v) ? (v as Horizon) : "1d";
}
