import { apiBaseUrl } from "@/lib/config";
import type {
  Asset,
  Forecast,
  MarketDataProvider,
  MarketOverview,
  Result,
  SentimentSummary,
  Story,
} from "./types";

// Paths are a proposal for the FastAPI contract (backend phase B1). Change them here only.
const PATHS = {
  assets: "/v1/markets/assets",
  overview: "/v1/markets/overview",
  stories: "/v1/news/top",
  forecast: (symbol: string, horizon: string) => `/v1/forecast/${encodeURIComponent(symbol)}?horizon=${horizon}`,
  sentiment: (symbol: string) => `/v1/sentiment/${encodeURIComponent(symbol)}`,
} as const;

async function get<T>(path: string, token?: string): Promise<Result<T>> {
  if (!apiBaseUrl) return { status: "error", message: "The API address is not configured." };
  try {
    // Signed-in calls are per user, so they are never cached. Public calls refresh every 30s.
    const init: RequestInit & { next?: { revalidate: number } } = token
      ? { cache: "no-store", headers: { Authorization: `Bearer ${token}` } }
      : { next: { revalidate: 30 } };
    const res = await fetch(`${apiBaseUrl}${path}`, init);
    if (!res.ok) return { status: "error", message: `The data service answered with ${res.status}.` };
    return { status: "ok", data: (await res.json()) as T };
  } catch {
    return { status: "error", message: "Could not reach the data service." };
  }
}

export const liveProvider: MarketDataProvider = {
  getAssets: () => get<Asset[]>(PATHS.assets),
  getOverview: () => get<MarketOverview>(PATHS.overview),
  getStories: () => get<Story[]>(PATHS.stories),
  getForecast: (symbol, horizon, token) => get<Forecast>(PATHS.forecast(symbol, horizon), token),
  getSentiment: (symbol, token) => get<SentimentSummary>(PATHS.sentiment(symbol), token),
};
