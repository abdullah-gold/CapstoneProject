import { dataMode } from "@/lib/config";
import { demoLive } from "./demo";
import { liveLive } from "./live";
import type { LiveProvider } from "./types";

export function getLive(): LiveProvider {
  return dataMode === "live" ? liveLive : demoLive;
}

export * from "./types";
export { parseStreamUrl, platforms, type Platform } from "./url";
