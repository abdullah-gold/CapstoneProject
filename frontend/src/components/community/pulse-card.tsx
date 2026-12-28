import type { Post } from "@/lib/community/types";
import { CryptoLogoStrip } from "@/components/market/crypto-logo-strip";

export function PulseCard({ posts }: { posts: Post[] }) {
  const counted = posts.filter((p) => !p.flagged);
  const rows = [
    { label: "Positive", n: counted.filter((p) => p.sentiment === "positive").length, bar: "bg-up" },
    { label: "Neutral", n: counted.filter((p) => p.sentiment === "neutral").length, bar: "bg-muted" },
    { label: "Negative", n: counted.filter((p) => p.sentiment === "negative").length, bar: "bg-down" },
  ];
  const total = counted.length;
  return (
    <section aria-labelledby="pulse-title" className="rounded-card bg-surface p-5">
      <div className="mb-3 flex items-center gap-2">
        <h2 id="pulse-title" className="text-lg font-semibold">Community pulse</h2>
        <CryptoLogoStrip symbols={["BTC", "ETH", "SOL"]} iconClassName="size-5" />
      </div>
      {total === 0 ? (
        <p className="text-sm text-muted">No posts to measure yet.</p>
      ) : (
        <ul className="space-y-3">
          {rows.map((r) => (
            <li key={r.label}>
              <div className="flex justify-between text-sm">
                <span>{r.label}</span>
                <span className="font-semibold tabular-nums">{r.n} · {Math.round((r.n / total) * 100)}%</span>
              </div>
              <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-border">
                <div className={`h-full ${r.bar}`} style={{ width: `${(r.n / total) * 100}%` }} />
              </div>
            </li>
          ))}
        </ul>
      )}
      <p className="mt-3 text-xs text-muted">Based on {total} posts in this feed. Flagged posts are not counted.</p>
    </section>
  );
}
