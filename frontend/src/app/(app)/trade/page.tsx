import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";
import { getSession, getSessionToken } from "@/lib/auth/session";
import { getProvider } from "@/lib/data";
import { formatUsdt } from "@/lib/format";
import { first } from "@/lib/search-params";
import { getTrading } from "@/lib/trading";
import { CoinIcon } from "@/components/market/coin-icon";
import { PriceChange } from "@/components/market/price-change";
import { PriceChartPreview } from "@/components/market/price-chart";
import { OrderBookView } from "@/components/trading/order-book";
import { OrderForm } from "@/components/trading/order-form";
import { OpenOrders, OrderHistory } from "@/components/trading/orders-tables";
import { DemoBadge } from "@/components/demo-badge";
import { Container } from "@/components/ui/container";
import { PageHeader } from "@/components/ui/page-header";
import { ErrorState } from "@/components/ui/state";
import { cn } from "@/lib/utils";

export const metadata: Metadata = { title: "Trade" };

type Props = { searchParams: Promise<{ symbol?: string | string[] }> };

export default async function TradePage({ searchParams }: Props) {
  const user = await getSession();
  if (!user) redirect("/login?next=/trade");
  const token = (await getSessionToken()) ?? "";

  const provider = getProvider();
  const trading = getTrading();
  const assets = await provider.getAssets();
  if (assets.status === "error") {
    return (
      <Container className="py-10">
        <ErrorState message={assets.message} />
      </Container>
    );
  }

  const crypto = assets.data.filter((a) => a.category === "crypto");
  const wanted = (first((await searchParams).symbol) ?? "BTC").toUpperCase();
  const asset = crypto.find((a) => a.symbol === wanted) ?? crypto[0];
  if (!asset) {
    return (
      <Container className="py-10">
        <ErrorState message="No tradable assets are available." />
      </Container>
    );
  }

  const [account, orders, book] = await Promise.all([
    trading.getAccount(token),
    trading.getOrders(token),
    trading.getOrderBook(asset.symbol),
  ]);

  const spot = account.status === "ok" ? account.data.wallets.spot : [];
  const usdt = spot.find((h) => h.asset === "USDT")?.amount ?? 0;
  const coin = spot.find((h) => h.asset === asset.symbol)?.amount ?? 0;

  return (
    <Container className="py-9">
      <PageHeader title="Trade" badge={<DemoBadge />} intro="Paper trading, no real money." />

      <nav aria-label="Choose a coin" className="mb-5 flex gap-2 overflow-x-auto pb-1 [scrollbar-width:none]">
        {crypto.map((a) => (
          <Link
            key={a.symbol}
            href={`/trade?symbol=${a.symbol}`}
            aria-current={a.symbol === asset.symbol ? "page" : undefined}
            className={cn(
              "inline-flex items-center gap-2 rounded-full py-2 pr-4 pl-2 text-sm font-semibold whitespace-nowrap focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary",
              a.symbol === asset.symbol ? "bg-inverse text-inverse-foreground" : "bg-surface hover:bg-border",
            )}
          >
            <CoinIcon symbol={a.symbol} className="size-6" />
            {a.symbol}
          </Link>
        ))}
      </nav>

      <div className="grid gap-4 lg:grid-cols-[1.5fr_1fr]">
        <div className="space-y-4">
          <div className="rounded-card bg-surface p-5">
            <div className="mb-3 flex items-center gap-3">
              <CoinIcon symbol={asset.symbol} className="size-11" />
              <div>
                <p className="font-semibold">{asset.name} <span className="text-muted">{asset.symbol}/USDT</span></p>
                <p className="text-2xl font-bold tabular-nums">
                  {formatUsdt(asset.priceUsdt)} <PriceChange value={asset.change24h} className="text-base" />
                </p>
              </div>
            </div>
            <div className="rounded-3xl bg-panel p-4 text-panel-foreground">
              <PriceChartPreview symbol={asset.symbol} values={asset.spark} />
            </div>
          </div>
          {book.status === "ok" ? (
            <OrderBookView symbol={asset.symbol} bids={book.data.bids} asks={book.data.asks} last={asset.priceUsdt} />
          ) : (
            <ErrorState message={book.message} />
          )}
        </div>

        <div>
          {account.status === "ok" ? (
            <OrderForm
              key={asset.symbol}
              symbol={asset.symbol}
              marketPrice={asset.priceUsdt}
              usdtAvailable={usdt}
              coinAvailable={coin}
              feeRate={account.data.feeRate}
            />
          ) : (
            <ErrorState message={account.message} />
          )}
        </div>
      </div>

      <div className="mt-4 space-y-4">
        {orders.status === "ok" ? (
          <>
            <OpenOrders orders={orders.data} />
            <OrderHistory orders={orders.data} />
          </>
        ) : (
          <ErrorState message={orders.message} />
        )}
      </div>
    </Container>
  );
}
