import Link from "next/link";
import type { MarketOverview, Result, Story } from "@/lib/data";
import { CryptoLogoStrip } from "@/components/market/crypto-logo-strip";
import { ErrorState } from "@/components/ui/state";

export function MoodCard({ overview, stories }: { overview: Result<MarketOverview>; stories: Result<Story[]> }) {
  return (
    <div className="space-y-4">
      <div className="rounded-card bg-surface p-5">
        <div className="mb-2 flex items-center gap-2">
          <h2 className="text-lg font-semibold">Market mood</h2>
          <CryptoLogoStrip symbols={["BTC", "ETH"]} iconClassName="size-5" />
        </div>
        {overview.status === "ok" ? (
          <>
            <p className="text-2xl font-bold tabular-nums">
              {overview.data.fearGreed.score} <span className="text-base font-semibold">{overview.data.fearGreed.label}</span>
            </p>
            <div
              role="meter"
              aria-label="Fear and Greed index"
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={overview.data.fearGreed.score}
              className="mt-2 h-1.5 overflow-hidden rounded-full bg-down"
            >
              <div className="h-full bg-up" style={{ width: `${overview.data.fearGreed.score}%` }} />
            </div>
          </>
        ) : (
          <ErrorState message={overview.message} />
        )}
      </div>
      <div className="rounded-card bg-surface p-5">
        <div className="mb-2 flex items-center gap-2">
          <h2 className="text-lg font-semibold">From the news</h2>
          <CryptoLogoStrip symbols={["BTC", "SOL"]} iconClassName="size-5" />
        </div>
        {stories.status === "ok" && stories.data[0] ? (
          <>
            <p className="text-sm text-muted">{stories.data[0].title}</p>
            <Link href="/news" className="mt-2 inline-block text-sm font-semibold text-primary hover:underline">See all news →</Link>
          </>
        ) : stories.status === "error" ? (
          <ErrorState message={stories.message} />
        ) : (
          <p className="text-sm text-muted">No stories right now.</p>
        )}
      </div>
    </div>
  );
}
