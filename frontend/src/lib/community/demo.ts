import { demoAuth } from "@/lib/auth/demo";
import type { Result, Sentiment } from "@/lib/data";
import { demoProvider } from "@/lib/data/demo";
import { MAX_POST_LENGTH, type CommunityProvider, type Poll, type Post, type SourceTier } from "./types";

// DEMO ONLY: one shared community in server memory. Spam and sentiment rules here are
// simple keyword checks, not the real models. Live mode uses the backend for all of it.
type DemoPost = {
  id: string;
  handle: string;
  tier: SourceTier;
  isBot: boolean;
  body: string;
  coin?: string;
  sentiment: Sentiment;
  flagged: boolean;
  baseLikes: number;
  likedBy: Set<string>;
  createdAt: number;
  owner?: string;
};
type DemoPoll = { id: string; question: string; options: { id: string; label: string; votes: number }[]; voters: Map<string, string> };
type Store = { posts: DemoPost[]; polls: DemoPoll[]; seq: number; recent: Map<string, number[]> };

const err = <T>(message: string): Result<T> => ({ status: "error", message });
const ok = <T>(data: T): Result<T> => ({ status: "ok", data });
const NEED_SIGN_IN = "Please sign in again.";
const min = (m: number) => Date.now() - m * 60_000;

function seed(): Store {
  const p = (
    id: string, handle: string, tier: SourceTier, isBot: boolean, body: string, coin: string | undefined,
    sentiment: Sentiment, flagged: boolean, baseLikes: number, minutesAgo: number,
  ): DemoPost => ({ id, handle, tier, isBot, body, coin, sentiment, flagged, baseLikes, likedBy: new Set(), createdAt: min(minutesAgo) });
  return {
    seq: 100,
    recent: new Map(),
    posts: [
      p("p1", "@ExchangeReports", 1, true, "Weekly exchange report: spot volume on SOL rose while BTC inflows stayed flat.", "SOL", "positive", false, 3, 60),
      p("p2", "@MacroAnalystDesk", 2, false, "ETH looks range-bound this week. Watching funding rates before changing the view.", "ETH", "neutral", false, 1, 120),
      p("p3", "@coin_notes", 3, false, "Bullish on BTC after the latest dip, but I will wait for confirmation.", "BTC", "positive", false, 5, 45),
      p("p4", "@moon_signals_99", 3, false, "Guaranteed 100x returns, message me now!!!", undefined, "positive", true, 0, 20),
      p("p5", "@NewListingsBot", 1, true, "New listing NOVA draws heavy early trading volume.", "NOVA", "positive", false, 2, 30),
    ],
    polls: [
      { id: "poll1", question: "Where will Bitcoin close this week?", voters: new Map(), options: [{ id: "up", label: "Higher", votes: 12 }, { id: "down", label: "Lower", votes: 7 }, { id: "flat", label: "About the same", votes: 5 }] },
      { id: "poll2", question: "What should we cover next?", voters: new Map(), options: [{ id: "sent", label: "Reading sentiment", votes: 9 }, { id: "stable", label: "Stablecoins", votes: 6 }, { id: "wallet", label: "Wallet safety", votes: 11 }] },
    ],
  };
}

const g = globalThis as unknown as { __cvCommunity?: Store };
const store = (g.__cvCommunity ??= seed());

const SPAM = /guaranteed|risk[- ]?free|\b\d+x\b|dm me|message me|send (btc|eth|usdt)|whatsapp|t\.me\//i;
const POS = /bullish|rally|strong|gain|green|moon|buy/i;
const NEG = /bearish|dump|crash|weak|loss|red|sell/i;

function isSpam(body: string) {
  return SPAM.test(body) || (body.match(/https?:\/\//g)?.length ?? 0) >= 2;
}
function sentimentOf(body: string): Sentiment {
  const score = (POS.test(body) ? 1 : 0) - (NEG.test(body) ? 1 : 0);
  return score > 0 ? "positive" : score < 0 ? "negative" : "neutral";
}

const toPost = (d: DemoPost, token: string): Post => ({
  id: d.id,
  handle: d.handle,
  tier: d.tier,
  isBot: d.isBot,
  body: d.body,
  coin: d.coin,
  sentiment: d.sentiment,
  flagged: d.flagged,
  likes: d.baseLikes + d.likedBy.size,
  likedByMe: d.likedBy.has(token),
  mine: d.owner === token,
  createdAt: new Date(d.createdAt).toISOString(),
});

const toPoll = (d: DemoPoll, token: string): Poll => ({
  id: d.id,
  question: d.question,
  options: d.options.map((o) => ({ ...o })),
  myVote: d.voters.get(token),
});

export const demoCommunity: CommunityProvider = {
  async getFeed(token) {
    if (!token) return err(NEED_SIGN_IN);
    return ok([...store.posts].sort((a, b) => b.createdAt - a.createdAt).map((d) => toPost(d, token)));
  },

  async createPost(token, { body, coin }) {
    const user = token ? await demoAuth.getUser(token) : null;
    if (!user) return err(NEED_SIGN_IN);
    const text = body.trim();
    if (text.length < 1 || text.length > MAX_POST_LENGTH) return err(`Write a message between 1 and ${MAX_POST_LENGTH} characters.`);

    if (coin) {
      const assets = await demoProvider.getAssets();
      if (assets.status !== "ok" || !assets.data.some((a) => a.symbol === coin && a.category === "crypto")) return err("Unknown coin.");
    }

    const now = Date.now();
    const recent = (store.recent.get(token) ?? []).filter((t) => now - t < 60_000);
    if (recent.length >= 5) return err("You are posting too fast. Please wait a minute.");
    store.recent.set(token, [...recent, now]);

    store.seq += 1;
    const handle = "@" + (user.name.toLowerCase().replace(/[^a-z0-9]+/g, "") || "member");
    const post: DemoPost = {
      id: `p${store.seq}`,
      handle,
      tier: 3,
      isBot: false,
      body: text,
      coin,
      sentiment: sentimentOf(text),
      flagged: isSpam(text),
      baseLikes: 0,
      likedBy: new Set(),
      createdAt: now,
      owner: token,
    };
    store.posts.unshift(post);
    store.posts.length = Math.min(store.posts.length, 200);
    return ok(toPost(post, token));
  },

  async toggleLike(token, postId) {
    if (!token) return err(NEED_SIGN_IN);
    const d = store.posts.find((x) => x.id === postId);
    if (!d) return err("This post no longer exists.");
    if (d.likedBy.has(token)) d.likedBy.delete(token);
    else d.likedBy.add(token);
    return ok(toPost(d, token));
  },

  async getPolls(token) {
    if (!token) return err(NEED_SIGN_IN);
    return ok(store.polls.map((p) => toPoll(p, token)));
  },

  async vote(token, pollId, optionId) {
    if (!token) return err(NEED_SIGN_IN);
    const poll = store.polls.find((p) => p.id === pollId);
    const option = poll?.options.find((o) => o.id === optionId);
    if (!poll || !option) return err("This poll option does not exist.");
    if (poll.voters.has(token)) return err("You already voted in this poll.");
    option.votes += 1;
    poll.voters.set(token, optionId);
    return ok(toPoll(poll, token));
  },
};
