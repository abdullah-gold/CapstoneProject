import { apiBaseUrl } from "@/lib/config";
import type { Result } from "@/lib/data";
import type { CommunityProvider, Poll, Post } from "./types";

// Paths are a proposal for the FastAPI contract (backend phase B1). Change them here only.
const PATHS = {
  posts: "/v1/community/posts",
  like: (id: string) => `/v1/community/posts/${encodeURIComponent(id)}/like`,
  polls: "/v1/community/polls",
  vote: (id: string) => `/v1/community/polls/${encodeURIComponent(id)}/vote`,
} as const;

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
      return { status: "error", message: detail || `The community service answered with ${res.status}.` };
    }
    return { status: "ok", data: (await res.json()) as T };
  } catch {
    return { status: "error", message: "Could not reach the community service." };
  }
}

export const liveCommunity: CommunityProvider = {
  getFeed: (token) => request<Post[]>("GET", PATHS.posts, token),
  createPost: (token, input) => request<Post>("POST", PATHS.posts, token, input),
  toggleLike: (token, id) => request<Post>("POST", PATHS.like(id), token),
  getPolls: (token) => request<Poll[]>("GET", PATHS.polls, token),
  vote: (token, pollId, optionId) => request<Poll>("POST", PATHS.vote(pollId), token, { optionId }),
};
