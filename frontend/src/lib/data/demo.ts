import type { Asset, AssetCategory, Cycle, Forecast, Horizon, MarketDataProvider, MarketOverview, SentimentSummary, Story } from "./types";

// Deterministic generator: the same demo data on server and client, no Math.random.
function hash(s: string) {
  let h = 2166136261;
  for (const ch of s) {
    h ^= ch.charCodeAt(0);
    h = Math.imul(h, 16777619);
  }
  return h >>> 0;
}

function rng(seed: number) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/** 30 points that start at the price 24h ago and end exactly at the current price. */
function series(price: number, change: number, vol: number, seed: string) {
  const r = rng(hash(seed));
  const n = 30;
  const start = price / (1 + change / 100);
  return Array.from({ length: n }, (_, i) => {
    const t = i / (n - 1);
    const base = start + (price - start) * t;
    return base * (1 + (r() - 0.5) * vol * 6 * Math.sin(t * Math.PI));
  });
}

type Row = [string, string, number, number, number, AssetCategory, boolean?];

const rows: Row[] = [
  ["BTC", "Bitcoin", 76056, 0.58, 0.004, "crypto"],
  ["ETH", "Ethereum", 2245.83, 0.88, 0.004, "crypto"],
  ["USDT", "Tether", 1, 0.01, 0.0002, "crypto"],
  ["BNB", "BNB", 694.99, 0.95, 0.004, "crypto"],
  ["XRP", "XRP", 1.17, -2.66, 0.005, "crypto"],
  ["SOL", "Solana", 172.05, 4.2, 0.005, "crypto"],
  ["DOGE", "Dogecoin", 0.1576, -2.1, 0.006, "crypto"],
  ["ADA", "Cardano", 0.4695, 1.1, 0.005, "crypto"],
  ["NEWX", "NewX", 0.03377, 12.5, 0.01, "crypto", true],
  ["PEPE2", "Pepe 2.0", 0.000884, -7.3, 0.012, "crypto", true],
  ["NOVA", "Nova", 0.2935, 9.4, 0.01, "crypto", true],
  ["ORBX", "OrbX", 0.1037, -3.2, 0.01, "crypto", true],
  ["NVDAB", "NVIDIA", 184.11, 1.11, 0.002, "stock"],
  ["AAPLB", "Apple", 213.06, 0.42, 0.0015, "stock"],
  ["MSFTB", "Microsoft", 411.64, -0.3, 0.0015, "stock"],
  ["TSLAB", "Tesla", 242, 2.1, 0.003, "stock"],
  ["AMZNB", "Amazon", 183.31, 0.7, 0.002, "stock"],
  ["GOLD", "Gold (oz)", 2331.56, 0.35, 0.001, "commodity"],
  ["SILV", "Silver (oz)", 28.94, 0.8, 0.002, "commodity"],
  ["OIL", "Crude oil", 71.55, -0.9, 0.003, "commodity"],
  ["NGAS", "Natural gas", 2.65, 1.6, 0.004, "commodity"],
  ["COPR", "Copper (lb)", 4.18, 0.2, 0.002, "commodity"],
];

const assets: Asset[] = rows.map(([symbol, name, priceUsdt, change24h, vol, category, isNew]) => ({
  symbol,
  name,
  priceUsdt,
  change24h,
  category,
  isNew,
  spark: series(priceUsdt, change24h, vol, symbol),
}));

const round = (n: number, d: number) => Math.round(n * 10 ** d) / 10 ** d;
const clamp = (n: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, n));

// Demo only: the 4-hour cycle is derived from the clock so the page looks alive.
function cycle(): Cycle {
  const H = 4 * 3600 * 1000;
  const last = Math.floor(Date.now() / H) * H;
  return { updatedAt: new Date(last).toISOString(), nextRunAt: new Date(last + H).toISOString() };
}

function overview(): MarketOverview {
  return {
    marketCapUsd: 2.74e12,
    volume24hUsd: 98.2e9,
    btcDominancePct: 54.2,
    change24hPct: 1.2,
    fearGreed: { score: 62, label: "Greed" },
    cycle: cycle(),
  };
}

const stories: Story[] = [
  { id: "s1", title: "Regulators in several countries publish new guidance on token listings", source: "Global news", minutesAgo: 180, coin: "BTC", sentiment: "negative" },
  { id: "s2", title: "Exchange report: spot volume on SOL climbs while BTC inflows stay flat", source: "Exchange report", minutesAgo: 60, coin: "SOL", sentiment: "positive" },
  { id: "s3", title: "Analysts split on ETH outlook as funding rates cool", source: "Analyst desk", minutesAgo: 120, coin: "ETH", sentiment: "neutral" },
  { id: "s4", title: "New listing NOVA draws heavy early trading volume", source: "Market watch", minutesAgo: 30, coin: "NOVA", sentiment: "positive" },
];

const HORIZON_CFG: Record<Horizon, { steps: number; vol: number }> = {
  "4h": { steps: 12, vol: 0.012 },
  "1d": { steps: 12, vol: 0.03 },
  "7d": { steps: 14, vol: 0.075 },
};

// Simulated numbers, not model output. Pages show them with the Demo data badge.
function makeForecast(asset: Asset, horizon: Horizon): Forecast {
  const r = rng(hash(`${asset.symbol}:${horizon}`));
  const { steps, vol } = HORIZON_CFG[horizon];
  const drift = (r() - 0.5) * vol;
  const points = Array.from({ length: steps }, (_, i) => {
    const t = (i + 1) / steps;
    const median = asset.priceUsdt * (1 + drift * t);
    const w = vol * Math.sqrt(t) * 1.28;
    return { median, low: median * (1 - w), high: median * (1 + w) };
  });
  const c = cycle();
  return {
    symbol: asset.symbol,
    horizon,
    points,
    metrics: {
      smapePct: round(1 + r() * 3.5, 2),
      directionalAccuracyPct: round(52 + r() * 12, 1),
      intervalCoveragePct: round(74 + r() * 12, 1),
      backtestNetReturnPct: round(-3 + r() * 9, 1),
    },
    model: { name: "Demo model", version: "0" },
    updatedAt: c.updatedAt,
    nextRunAt: c.nextRunAt,
  };
}

function makeSentiment(asset: Asset): SentimentSummary {
  const r = rng(hash(`sent:${asset.symbol}`));
  const score = clamp(asset.change24h / 12 + (r() - 0.5) * 0.5, -1, 1);
  return {
    score: round(score, 2),
    shift3d: round((r() - 0.5) * 0.4, 2),
    flaggedPosts: Math.floor(r() * 12),
    platforms: ["X", "Reddit", "YouTube", "Telegram", "News"].map((platform) => ({
      platform,
      score: round(clamp(score + (r() - 0.5) * 0.5, -1, 1), 2),
    })),
    topSources: ["Exchange reports", "Analyst desks", "News outlets"],
  };
}

const find = (symbol: string) => assets.find((a) => a.symbol.toLowerCase() === symbol.toLowerCase());

export const demoProvider: MarketDataProvider = {
  async getAssets() {
    return { status: "ok", data: assets };
  },
  async getOverview() {
    return { status: "ok", data: overview() };
  },
  async getStories() {
    return { status: "ok", data: stories };
  },
  async getForecast(symbol, horizon) {
    const a = find(symbol);
    return a ? { status: "ok", data: makeForecast(a, horizon) } : { status: "error", message: "Unknown asset." };
  },
  async getSentiment(symbol) {
    const a = find(symbol);
    return a ? { status: "ok", data: makeSentiment(a) } : { status: "error", message: "Unknown asset." };
  },
};
