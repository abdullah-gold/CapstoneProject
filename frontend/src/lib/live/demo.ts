import type { Result } from "@/lib/data";
import type { LiveProvider, Stream } from "./types";
import { parseStreamUrl, platforms } from "./url";

// DEMO ONLY. Sample cards show the layout and make no claim about being live.
// Links a user adds have unknown status, because the demo cannot check a platform.
const samples: Stream[] = platforms.slice(0, 3).map((platform, i) => ({
  id: `sample-${i}`,
  platform,
  title: ["Sample: market watch", "Sample: weekly recap", "Sample: coin deep dive"][i],
  channel: "Demo channel",
  live: false,
  coin: ["BTC", "ETH", "SOL"][i],
  sample: true,
}));

const g = globalThis as unknown as { __cvLive?: Map<string, Stream[]>; __cvLiveSeq?: number };
const store = (g.__cvLive ??= new Map<string, Stream[]>());
const err = <T>(message: string): Result<T> => ({ status: "error", message });

export const demoLive: LiveProvider = {
  async getStreams(token) {
    if (!token) return err("Please sign in again.");
    return { status: "ok", data: [...(store.get(token) ?? []), ...samples] };
  },

  async addStream(token, { url, title }) {
    if (!token) return err("Please sign in again.");
    const parsed = parseStreamUrl(url);
    if (!parsed) return err("Use an https link from YouTube, Facebook, Instagram, Telegram or X.");
    const list = store.get(token) ?? [];
    if (list.length >= 20) return err("You can keep up to 20 stream links.");
    g.__cvLiveSeq = (g.__cvLiveSeq ?? 0) + 1;
    const stream: Stream = {
      id: `s${g.__cvLiveSeq}`,
      platform: parsed.platform,
      title: title?.trim() || `${parsed.platform} stream`,
      url: parsed.url,
      live: null,
      mine: true,
    };
    store.set(token, [stream, ...list]);
    return { status: "ok", data: stream };
  },

  async removeStream(token, id) {
    if (!token) return err("Please sign in again.");
    const list = store.get(token) ?? [];
    if (!list.some((s) => s.id === id)) return err("This stream link does not exist.");
    store.set(token, list.filter((s) => s.id !== id));
    return { status: "ok", data: { id } };
  },
};
