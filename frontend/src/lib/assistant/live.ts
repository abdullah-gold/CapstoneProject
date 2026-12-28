import { apiBaseUrl } from "@/lib/config";
import type { AssistantProvider, AssistantReply } from "./types";

// Proposal for the FastAPI contract (phase B1): POST /v1/assistant/chat with a bearer token.
// Streaming (server-sent events) can replace this single request later.
const PATH = "/v1/assistant/chat";

export const liveAssistant: AssistantProvider = {
  async chat(token, input) {
    if (!apiBaseUrl) return { status: "error", message: "The API address is not configured." };
    try {
      const res = await fetch(`${apiBaseUrl}${PATH}`, {
        method: "POST",
        cache: "no-store",
        headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
        body: JSON.stringify(input),
      });
      if (!res.ok) return { status: "error", message: `The assistant service answered with ${res.status}.` };
      return { status: "ok", data: (await res.json()) as AssistantReply };
    } catch {
      return { status: "error", message: "Could not reach the assistant service." };
    }
  },
};
