import Link from "next/link";
import type { Asset, Forecast, SentimentSummary } from "@/lib/data";
import { formatUsdt } from "@/lib/format";
import { sentimentFromScore } from "@/lib/sentiment";
import { toggleWatchlistAction } from "@/lib/watchlist/actions";
import { CoinIcon } from "@/components/market/coin-icon";
import { PriceChange } from "@/components/market/price-change";
import { SentimentLabel } from "@/components/market/sentiment-label";
import { EmptyState } from "@/components/ui/state";

export type WatchRow = { asset: Asset; forecast?: Forecast; sentiment?: SentimentSummary };

export function WatchlistTable({ rows }: { rows: WatchRow[] }) {
  if (rows.length === 0) {
    return (
      <EmptyState message="Your watchlist is empty. Open a coin on the Markets page and choose Add to watchlist." />
    );
  }
  return (
    <div className="relative overflow-x-auto">
      <table className="w-full border-collapse text-left">
        <caption className="sr-only">Watchlist with 4 hour forecast range and sentiment</caption>
        <thead>
          <tr className="text-sm text-muted">
            <th scope="col" className="px-2 py-3 font-semibold">Coin</th>
            <th scope="col" className="px-2 py-3 font-semibold">Price</th>
            <th scope="col" className="px-2 py-3 font-semibold">24h</th>
            <th scope="col" className="px-2 py-3 font-semibold">4h range</th>
            <th scope="col" className="px-2 py-3 font-semibold">Mood</th>
            <th scope="col" className="px-2 py-3"><span className="sr-only">Remove</span></th>
          </tr>
        </thead>
        <tbody>
          {rows.map(({ asset, forecast, sentiment }) => {
            const last = forecast?.points[forecast.points.length - 1];
            return (
              <tr key={asset.symbol} className="border-t border-border">
                <td className="px-2 py-3">
                  <div className="flex items-center gap-2.5 font-semibold whitespace-nowrap">
                    <CoinIcon symbol={asset.symbol} className="size-8" />
                    <Link href={`/price/${asset.symbol.toLowerCase()}`} className="hover:underline">{asset.name}</Link>
                  </div>
                </td>
                <td className="px-2 py-3 whitespace-nowrap tabular-nums">{formatUsdt(asset.priceUsdt)}</td>
                <td className="px-2 py-3"><PriceChange value={asset.change24h} /></td>
                <td className="px-2 py-3 whitespace-nowrap tabular-nums text-muted">
                  {last ? `${formatUsdt(last.low)} – ${formatUsdt(last.high)}` : "Unavailable"}
                </td>
                <td className="px-2 py-3">
                  {sentiment ? <SentimentLabel value={sentimentFromScore(sentiment.score)} /> : <span className="text-muted">Unavailable</span>}
                </td>
                <td className="px-2 py-3 text-right">
                  <form action={toggleWatchlistAction}>
                    <input type="hidden" name="symbol" value={asset.symbol} />
                    <button
                      type="submit"
                      aria-label={`Remove ${asset.name} from watchlist`}
                      className="rounded-full px-3 py-1.5 text-sm font-semibold text-muted hover:bg-surface hover:text-foreground focus-visible:outline-2 focus-visible:outline-primary"
                    >
                      Remove
                    </button>
                  </form>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
