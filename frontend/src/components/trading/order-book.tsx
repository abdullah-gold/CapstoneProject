import type { BookLevel } from "@/lib/trading";
import { formatAmount, formatUsdt } from "@/lib/format";
import { CoinIcon } from "@/components/market/coin-icon";

function Side({ title, levels, tone }: { title: string; levels: BookLevel[]; tone: "up" | "down" }) {
  const max = Math.max(...levels.map((l) => l.amount), 1);
  return (
    <table className="w-full border-collapse text-sm">
      <caption className="sr-only">{title}</caption>
      <thead>
        <tr className="text-muted">
          <th scope="col" className="px-2 py-1.5 text-left font-semibold">Price (USDT)</th>
          <th scope="col" className="px-2 py-1.5 text-right font-semibold">Amount</th>
        </tr>
      </thead>
      <tbody>
        {levels.map((l) => (
          <tr key={l.price} className="relative">
            <td
              className={`px-2 py-1 tabular-nums ${tone === "up" ? "text-up" : "text-down"}`}
              style={{ backgroundImage: `linear-gradient(to left, color-mix(in srgb, var(--${tone}) 14%, transparent) ${(l.amount / max) * 100}%, transparent 0)` }}
            >
              {formatUsdt(l.price)}
            </td>
            <td className="px-2 py-1 text-right tabular-nums">{formatAmount(l.amount)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function OrderBookView({ symbol, bids, asks, last }: { symbol: string; bids: BookLevel[]; asks: BookLevel[]; last: number }) {
  return (
    <section aria-labelledby="book-title" className="rounded-card bg-surface p-5">
      <h2 id="book-title" className="mb-3 flex items-center gap-2 text-lg font-semibold">
        <CoinIcon symbol={symbol} className="size-6" />
        Order book · {symbol}
      </h2>
      <Side title="Sell orders (asks)" levels={[...asks].reverse()} tone="down" />
      <p className="my-2 border-y border-border py-2 text-center text-lg font-bold tabular-nums">{formatUsdt(last)}</p>
      <Side title="Buy orders (bids)" levels={bids} tone="up" />
    </section>
  );
}
