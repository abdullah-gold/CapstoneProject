import { dataMode } from "@/lib/config";
import { getSessionToken } from "@/lib/auth/session";
import { demoGet, demoSet } from "./demo";
import { liveGet, liveSet } from "./live";

export const MAX_WATCHLIST = 20;

/** Symbols on the signed-in user's watchlist. Empty when signed out. */
export async function getWatchlist(): Promise<string[]> {
  const token = await getSessionToken();
  if (!token) return [];
  return dataMode === "live" ? liveGet(token) : demoGet();
}

export async function saveWatchlist(symbols: string[]): Promise<boolean> {
  const token = await getSessionToken();
  if (!token) return false;
  return dataMode === "live" ? liveSet(token, symbols) : demoSet(symbols);
}
