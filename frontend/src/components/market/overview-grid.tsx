import type { MarketOverview } from "@/lib/data";
import { formatUsdCompact } from "@/lib/format";
import { CoinIcon } from "./coin-icon";
import { PriceChange } from "./price-change";

function Tile({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="rounded-[20px] bg-surface p-5">
      <p className="text-muted">{title}</p>
      {children}
    </div>
  );
}

export function OverviewGrid({ overview }: { overview: MarketOverview }) {
  const { fearGreed } = overview;
  return (
    <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
      <Tile title="Total market cap">
        <p className="text-4xl font-bold tabular-nums">{formatUsdCompact(overview.marketCapUsd)}</p>
        <PriceChange value={overview.change24hPct} />
      </Tile>
      <Tile title="24h trading volume">
        <p className="text-4xl font-bold tabular-nums">{formatUsdCompact(overview.volume24hUsd)}</p>
      </Tile>
      <Tile title="Bitcoin dominance">
        <div className="flex items-center gap-2.5">
          <CoinIcon symbol="BTC" className="size-8" />
          <p className="text-4xl font-bold tabular-nums">{overview.btcDominancePct.toFixed(1)}%</p>
        </div>
        <p className="text-muted">of total market</p>
      </Tile>
      <Tile title="Fear and Greed index">
        <p className="text-4xl font-bold tabular-nums">
          {fearGreed.score} <span className="text-lg font-semibold">{fearGreed.label}</span>
        </p>
        <div
          role="meter"
          aria-label="Fear and Greed index"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={fearGreed.score}
          className="mt-2 h-1.5 overflow-hidden rounded-full bg-down"
        >
          <div className="h-full bg-up" style={{ width: `${fearGreed.score}%` }} />
        </div>
      </Tile>
    </div>
  );
}
