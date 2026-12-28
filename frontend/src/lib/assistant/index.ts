import { dataMode } from "@/lib/config";
import { demoAssistant } from "./demo";
import { liveAssistant } from "./live";
import type { AssistantProvider } from "./types";

export function getAssistant(): AssistantProvider {
  return dataMode === "live" ? liveAssistant : demoAssistant;
}

export * from "./types";
