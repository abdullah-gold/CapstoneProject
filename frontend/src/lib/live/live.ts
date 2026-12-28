import { apiBaseUrl } from "@/lib/config";
import type { Result } from "@/lib/data";
import type { LiveProvider, Stream } from "./types";

// Paths are a proposal for the FastAPI contract (backend phase B1). Change them here only.
const PATHS = { streams: "/v1/live/streams", stream: (id: string) => `/v1/live/streams/${encodeURIComponent(id)}` } as const;

async function request<T>(method: string, path: string, token: string, body?: unknown): Promise<Result<T>> {
  if (!apiBaseUrl) return { status: "error", message: "The API address is not configured." };
  try {
    const res = await fetch(`${apiBaseUrl}${path}`, {
      method,
      cache: "no-store",
      headers: { Authorization: `Bearer ${token}`, ...(body ? { "Content-Type": "application/json" } : {}) },
      body: body ? JSON.stringify(body) : undefined,
    });
    if (!res.ok) {
      let detail = "";
      try {
        const json = (await res.json()) as { detail?: unknown };
        if (typeof json.detail === "string") detail = json.detail;
      } catch {
        /* no JSON body */
      }
      return { status: "error", message: detail || `The live service answered with ${res.status}.` };
    }
    return { status: "ok", data: (await res.json()) as T };
  } catch {
    return { status: "error", message: "Could not reach the live service." };
  }
}

export const liveLive: LiveProvider = {
  getStreams: (token) => request<Stream[]>("GET", PATHS.streams, token),
  addStream: (token, input) => request<Stream>("POST", PATHS.streams, token, input),
  removeStream: (token, id) => request<{ id: string }>("DELETE", PATHS.stream(id), token),
};
