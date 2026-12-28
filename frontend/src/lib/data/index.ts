import { dataMode } from "@/lib/config";
import { demoProvider } from "./demo";
import { liveProvider } from "./live";
import type { MarketDataProvider } from "./types";

export function getProvider(): MarketDataProvider {
  return dataMode === "live" ? liveProvider : demoProvider;
}

export * from "./types";
export * from "./horizons";
