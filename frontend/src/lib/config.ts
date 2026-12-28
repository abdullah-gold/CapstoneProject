/**
 * demo: simulated data, always labelled with a visible badge.
 * live: real backend data only. No simulated numbers are rendered.
 */
export type DataMode = "demo" | "live";

export const dataMode: DataMode =
  process.env.NEXT_PUBLIC_DATA_MODE === "live" ? "live" : "demo";

/** Show the "Demo data" badge. Set NEXT_PUBLIC_SHOW_DEMO_BADGE=true while the backend serves simulated data. */
export const showDemoBadge = dataMode === "demo" || process.env.NEXT_PUBLIC_SHOW_DEMO_BADGE === "true";

export const apiBaseUrl = process.env.NEXT_PUBLIC_API_BASE_URL ?? "";
