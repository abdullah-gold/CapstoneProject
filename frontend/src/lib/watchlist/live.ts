import { apiBaseUrl } from "@/lib/config";

// Proposal for the FastAPI contract (phase B1): GET and PUT /v1/watchlist with a bearer token.
const PATH = "/v1/watchlist";

export async function liveGet(token: string): Promise<string[]> {
  if (!apiBaseUrl) return [];
  try {
    const res = await fetch(`${apiBaseUrl}${PATH}`, { cache: "no-store", headers: { Authorization: `Bearer ${token}` } });
    if (!res.ok) return [];
    const json = (await res.json()) as { symbols?: unknown };
    return Array.isArray(json.symbols) ? json.symbols.filter((s): s is string => typeof s === "string") : [];
  } catch {
    return [];
  }
}

export async function liveSet(token: string, symbols: string[]): Promise<boolean> {
  if (!apiBaseUrl) return false;
  try {
    const res = await fetch(`${apiBaseUrl}${PATH}`, {
      method: "PUT",
      cache: "no-store",
      headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
      body: JSON.stringify({ symbols }),
    });
    return res.ok;
  } catch {
    return false;
  }
}
