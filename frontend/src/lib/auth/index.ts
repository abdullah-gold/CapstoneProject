import { dataMode } from "@/lib/config";
import { demoAuth } from "./demo";
import { liveAuth } from "./live";
import type { AuthProvider } from "./types";

export function getAuthProvider(): AuthProvider {
  return dataMode === "live" ? liveAuth : demoAuth;
}

export type { User } from "./types";
