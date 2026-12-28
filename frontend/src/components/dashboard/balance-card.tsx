import type { Portfolio, Result } from "@/lib/data";
import { formatUsdt } from "@/lib/format";
import { CryptoLogoStrip } from "@/components/market/crypto-logo-strip";
import { PriceChange } from "@/components/market/price-change";
import { Sparkline } from "@/components/market/sparkline";
import { ErrorState } from "@/components/ui/state";

export function BalanceCard({ portfolio }: { portfolio: Result<Portfolio> }) {
  if (portfolio.status === "error") return <ErrorState message={portfolio.message} />;
  const p = portfolio.data;
  return (
    <div className="rounded-card bg-surface p-5">
      <div className="flex items-center justify-between gap-3">
        <p className="text-muted">Paper balance</p>
        <CryptoLogoStrip symbols={["BTC", "ETH", "USDT"]} />
      </div>
      <p className="text-4xl font-bold tabular-nums">{formatUsdt(p.balanceUsdt)}</p>
      <p>
        <PriceChange value={p.change24hPct} /> <span className="text-sm text-muted">today</span>
      </p>
      <Sparkline values={p.series} positive={p.change24hPct >= 0} width={300} height={70} area className="mt-2 w-full" />
    </div>
  );
}
