export type AssetCategory = "crypto" | "stock" | "commodity";

export type Asset = {
  symbol: string;
  name: string;
  priceUsdt: number;
  /** 24h change in percent, e.g. 0.58 means +0.58% */
  change24h: number;
  /** Recent prices, oldest first */
  spark: number[];
  category: AssetCategory;
  isNew?: boolean;
};

export type Sentiment = "positive" | "neutral" | "negative";

export type Story = {
  id: string;
  title: string;
  source: string;
  minutesAgo: number;
  coin?: string;
  sentiment: Sentiment;
};

export type Cycle = { updatedAt: string; nextRunAt: string };

export type MarketOverview = {
  /** Time of the last 4-hour forecast and sentiment run, and the next one */
  cycle?: Cycle;
  marketCapUsd: number;
  volume24hUsd: number;
  btcDominancePct: number;
  change24hPct: number;
  fearGreed: { score: number; label: string };
};

export type Horizon = "4h" | "1d" | "7d";

export type ForecastPoint = { median: number; low: number; high: number };

export type ForecastMetrics = {
  smapePct: number;
  directionalAccuracyPct: number;
  /** Share of real prices that landed inside the 80% range */
  intervalCoveragePct: number;
  backtestNetReturnPct: number;
};

export type Forecast = {
  symbol: string;
  horizon: Horizon;
  points: ForecastPoint[];
  metrics: ForecastMetrics;
  model: { name: string; version: string };
  updatedAt: string;
  nextRunAt: string;
};

export type PlatformSentiment = { platform: string; score: number };

export type SentimentSummary = {
  /** -1 to +1 */
  score: number;
  shift3d: number;
  flaggedPosts: number;
  platforms: PlatformSentiment[];
  topSources: string[];
};

export type Portfolio = { balanceUsdt: number; change24hPct: number; series: number[] };

export type Result<T> = { status: "ok"; data: T } | { status: "error"; message: string };

/** The only thing UI code knows about market data. Demo and live implement it. */
export interface MarketDataProvider {
  getAssets(): Promise<Result<Asset[]>>;
  getOverview(): Promise<Result<MarketOverview>>;
  getStories(): Promise<Result<Story[]>>;
  // The two below need a signed-in user. The backend must enforce this too.
  getForecast(symbol: string, horizon: Horizon, token: string): Promise<Result<Forecast>>;
  getSentiment(symbol: string, token: string): Promise<Result<SentimentSummary>>;
}
