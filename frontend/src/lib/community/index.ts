import { dataMode } from "@/lib/config";
import { demoCommunity } from "./demo";
import { liveCommunity } from "./live";
import type { CommunityProvider } from "./types";

export function getCommunity(): CommunityProvider {
  return dataMode === "live" ? liveCommunity : demoCommunity;
}

export * from "./types";
