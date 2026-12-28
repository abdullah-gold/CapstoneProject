import type { Asset, Result } from "@/lib/data";
import { demoProvider } from "@/lib/data/demo";
import { formatUsdt, formatClockUtc, formatPercent, formatScore } from "@/lib/format";
import { sentimentFromScore } from "@/lib/sentiment";
import type { AssistantProvider, AssistantReply, AssistantMode, ToolCall } from "./types";

// DEMO ONLY: a scripted assistant that reads the demo tools and fills a template.
// It is not a language model. Live mode sends the chat to the backend model.
const esc = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
const modeLabel: Record<AssistantMode, string> = { strategy: "Strategy", risk: "Risk", sentiment: "Sentiment" };
const err = (message: string): Result<AssistantReply> => ({ status: "error", message });

function findCoin(text: string, coins: Asset[]) {
  return coins.find((a) => new RegExp(`\\b${esc(a.symbol)}\\b|\\b${esc(a.name)}\\b`, "i").test(text));
}

async function coinReply(asset: Asset, mode: AssistantMode, token: string): Promise<Result<AssistantReply>> {
  const [f, s] = await Promise.all([
    demoProvider.getForecast(asset.symbol, "1d", token),
    demoProvider.getSentiment(asset.symbol, token),
  ]);
  if (f.status !== "ok" || s.status !== "ok") return err("The data tools are unavailable right now.");

  const last = f.data.points[f.data.points.length - 1];
  const medianPct = (last.median / asset.priceUsdt - 1) * 100;
  const halfRangePct = ((last.high - last.low) / 2 / last.median) * 100;
  const mood = sentimentFromScore(s.data.score);
  const platforms = [...s.data.platforms].sort((a, b) => b.score - a.score);
  const riskLevel = halfRangePct < 2 ? "Low" : halfRangePct < 5 ? "Medium" : "High";

  const verdict =
    mode === "risk"
      ? `Risk level ${riskLevel}. The 1-day 80% range is about ±${halfRangePct.toFixed(1)}%.`
      : mode === "sentiment"
        ? `Sentiment is ${mood} (${formatScore(s.data.score)}). Strongest on ${platforms[0].platform}, weakest on ${platforms[platforms.length - 1].platform}.`
        : mood === "positive" && medianPct > 0
          ? "Cautiously positive. Sentiment and the median forecast point the same way."
          : mood === "negative" && medianPct < 0
            ? "Cautiously negative. Sentiment and the median forecast point the same way."
            : "Mixed signals. Sentiment and the forecast do not agree.";

  const findings = [
    `Price ${formatUsdt(asset.priceUsdt)}, ${formatPercent(asset.change24h)} in the last 24h.`,
    `1-day forecast median ${formatPercent(medianPct)}, 80% range ${formatUsdt(last.low)} to ${formatUsdt(last.high)}.`,
    `Sentiment ${formatScore(s.data.score)} (${mood}), 3-day shift ${formatScore(s.data.shift3d)}. ${s.data.flaggedPosts} flagged posts were ignored.`,
    `Forecast error (SMAPE) ${f.data.metrics.smapePct.toFixed(2)}% and range coverage ${f.data.metrics.intervalCoveragePct.toFixed(1)}% (demo values).`,
  ];
  if (mode === "risk") findings.unshift(findings.splice(1, 1)[0]);
  if (mode === "sentiment") findings.unshift(findings.splice(2, 1)[0]);

  const risks = [
    `The real move can be larger than the median. The range is about ±${halfRangePct.toFixed(1)}%.`,
    `Forecast data was last updated at ${formatClockUtc(f.data.updatedAt)} and refreshes every 4 hours.`,
    "Demo mode: these numbers are simulated, not model output.",
  ];

  const toolCalls: ToolCall[] = [
    { name: "get_market", args: asset.symbol, summary: "price and 24h change" },
    { name: "get_forecast", args: `${asset.symbol}, 1d`, summary: "median, 80% range, metrics" },
    { name: "get_sentiment", args: asset.symbol, summary: "score, shift, flagged posts, platforms" },
  ];
  return {
    status: "ok",
    data: {
      text: `Verdict (${modeLabel[mode]}): ${verdict}\n\nFindings:\n${findings.map((x) => `- ${x}`).join("\n")}\n\nRisks:\n${risks.map((x) => `- ${x}`).join("\n")}\n\nThis is analysis, not financial advice.`,
      toolCalls,
    },
  };
}

async function marketReply(coins: Asset[], mode: AssistantMode): Promise<Result<AssistantReply>> {
  const o = await demoProvider.getOverview();
  if (o.status !== "ok") return err("The data tools are unavailable right now.");
  const sorted = [...coins].sort((a, b) => b.change24h - a.change24h);
  const up = sorted[0];
  const down = sorted[sorted.length - 1];
  const text = [
    `Verdict (${modeLabel[mode]}): Market mood is ${o.data.fearGreed.label.toLowerCase()} (${o.data.fearGreed.score}/100).`,
    "",
    "Findings:",
    `- Fear and Greed index ${o.data.fearGreed.score} (${o.data.fearGreed.label}). Bitcoin dominance ${o.data.btcDominancePct.toFixed(1)}%.`,
    `- Top gainer in 24h: ${up.name} ${formatPercent(up.change24h)}. Top loser: ${down.name} ${formatPercent(down.change24h)}.`,
    "",
    "Risks:",
    "- Demo mode: these numbers are simulated.",
    "- Name a coin for a forecast and sentiment check, for example “How is Bitcoin doing?”.",
    "",
    "This is analysis, not financial advice.",
  ].join("\n");
  return {
    status: "ok",
    data: {
      text,
      toolCalls: [
        { name: "get_market_overview", args: "", summary: "Fear and Greed, dominance" },
        { name: "get_top_movers", args: "24h", summary: "biggest gainer and loser" },
      ],
    },
  };
}

export const demoAssistant: AssistantProvider = {
  async chat(token, { messages, mode }) {
    const last = messages[messages.length - 1];
    if (!token || !last || last.role !== "user") return err("Please send a message.");
    const assets = await demoProvider.getAssets();
    if (assets.status !== "ok") return err("The data tools are unavailable right now.");
    const coins = assets.data.filter((a) => a.category === "crypto");
    const coin = findCoin(last.content, coins);
    return coin ? coinReply(coin, mode, token) : marketReply(coins, mode);
  },
};
