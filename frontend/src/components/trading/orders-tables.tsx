import type { Order } from "@/lib/trading";
import { cancelOrderAction } from "@/lib/trading/actions";
import { formatAmount, formatUsdt, formatDateTimeUtc } from "@/lib/format";
import { CoinIcon } from "@/components/market/coin-icon";
import { EmptyState } from "@/components/ui/state";

const typeLabel = { limit: "Limit", market: "Market", stop_limit: "Stop-limit" } as const;
const statusLabel = { open: "Open", filled: "Filled", cancelled: "Cancelled" } as const;

function Head({ cols }: { cols: string[] }) {
  return (
    <thead>
      <tr className="text-sm text-muted">
        {cols.map((c) => (
          <th key={c || "x"} scope="col" className="px-2 py-2 font-semibold">
            {c || <span className="sr-only">Action</span>}
          </th>
        ))}
      </tr>
    </thead>
  );
}

export function OpenOrders({ orders }: { orders: Order[] }) {
  const open = orders.filter((o) => o.status === "open");
  return (
    <section aria-labelledby="open-title" className="rounded-card bg-surface p-5">
      <h2 id="open-title" className="mb-2 text-lg font-semibold">Open orders</h2>
      {open.length === 0 ? (
        <EmptyState message="No open orders." />
      ) : (
        <div className="relative overflow-x-auto">
          <table className="w-full border-collapse text-left text-sm">
            <caption className="sr-only">Open orders</caption>
            <Head cols={["Time", "Pair", "Side", "Type", "Price", "Amount", ""]} />
            <tbody>
              {open.map((o) => (
                <tr key={o.id} className="border-t border-border">
                  <td className="px-2 py-2 whitespace-nowrap">{formatDateTimeUtc(o.createdAt)}</td>
                  <td className="px-2 py-2 font-semibold whitespace-nowrap">
                    <span className="inline-flex items-center gap-1.5">
                      <CoinIcon symbol={o.symbol} className="size-5" />
                      {o.symbol}/USDT
                    </span>
                  </td>
                  <td className={`px-2 py-2 font-semibold ${o.side === "buy" ? "text-up" : "text-down"}`}>{o.side === "buy" ? "Buy" : "Sell"}</td>
                  <td className="px-2 py-2 whitespace-nowrap">{typeLabel[o.type]}</td>
                  <td className="px-2 py-2 whitespace-nowrap tabular-nums">{o.price ? formatUsdt(o.price) : "Market"}</td>
                  <td className="px-2 py-2 tabular-nums">{formatAmount(o.amount)}</td>
                  <td className="px-2 py-2 text-right">
                    <form action={cancelOrderAction}>
                      <input type="hidden" name="id" value={o.id} />
                      <button
                        type="submit"
                        aria-label={`Cancel ${o.side} order ${o.id}`}
                        className="rounded-full px-3 py-1.5 font-semibold text-primary hover:bg-background focus-visible:outline-2 focus-visible:outline-primary"
                      >
                        Cancel
                      </button>
                    </form>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

export function OrderHistory({ orders }: { orders: Order[] }) {
  const done = orders.filter((o) => o.status !== "open");
  return (
    <section aria-labelledby="history-title" className="rounded-card bg-surface p-5">
      <h2 id="history-title" className="mb-2 text-lg font-semibold">Order history</h2>
      {done.length === 0 ? (
        <EmptyState message="No finished orders yet." />
      ) : (
        <div className="relative overflow-x-auto">
          <table className="w-full border-collapse text-left text-sm">
            <caption className="sr-only">Order history</caption>
            <Head cols={["Time", "Pair", "Side", "Type", "Price", "Amount", "Fee", "Status"]} />
            <tbody>
              {done.map((o) => (
                <tr key={o.id} className="border-t border-border">
                  <td className="px-2 py-2 whitespace-nowrap">{formatDateTimeUtc(o.createdAt)}</td>
                  <td className="px-2 py-2 font-semibold whitespace-nowrap">
                    <span className="inline-flex items-center gap-1.5">
                      <CoinIcon symbol={o.symbol} className="size-5" />
                      {o.symbol}/USDT
                    </span>
                  </td>
                  <td className={`px-2 py-2 font-semibold ${o.side === "buy" ? "text-up" : "text-down"}`}>{o.side === "buy" ? "Buy" : "Sell"}</td>
                  <td className="px-2 py-2 whitespace-nowrap">{typeLabel[o.type]}</td>
                  <td className="px-2 py-2 whitespace-nowrap tabular-nums">{formatUsdt(o.filledPrice ?? o.price ?? 0)}</td>
                  <td className="px-2 py-2 tabular-nums">{formatAmount(o.amount)}</td>
                  <td className="px-2 py-2 whitespace-nowrap tabular-nums">{o.feeUsdt !== undefined ? formatUsdt(o.feeUsdt) : "—"}</td>
                  <td className="px-2 py-2">{statusLabel[o.status]}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
