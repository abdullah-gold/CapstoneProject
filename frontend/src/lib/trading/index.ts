import { dataMode } from "@/lib/config";
import { demoTrading } from "./demo";
import { liveTrading } from "./live";
import type { TradingProvider } from "./types";

export function getTrading(): TradingProvider {
  return dataMode === "live" ? liveTrading : demoTrading;
}

export * from "./types";
