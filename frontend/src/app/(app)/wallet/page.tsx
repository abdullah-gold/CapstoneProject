import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";
import { getSession, getSessionToken } from "@/lib/auth/session";
import { getProvider } from "@/lib/data";
import { formatAmount, formatUsdt } from "@/lib/format";
import { first } from "@/lib/search-params";
import { getTrading, walletIds, walletLabels, type Holding, type WalletId } from "@/lib/trading";
import { MAX_DEPOSIT_USDT } from "@/lib/trading/math";
import { ConvertForm, DepositForm, TransferForm } from "@/components/trading/money-forms";
import { CoinIcon } from "@/components/market/coin-icon";
import { CryptoLogoStrip } from "@/components/market/crypto-logo-strip";
import { DemoBadge } from "@/components/demo-badge";
import { Container } from "@/components/ui/container";
import { PageHeader } from "@/components/ui/page-header";
import { EmptyState, ErrorState } from "@/components/ui/state";
import { cn } from "@/lib/utils";

export const metadata: Metadata = { title: "Wallet" };

type Props = { searchParams: Promise<{ w?: string | string[] }> };

export default async function WalletPage({ searchParams }: Props) {
  const user = await getSession();
  if (!user) redirect("/login?next=/wallet");
  const token = (await getSessionToken()) ?? "";

  const [assets, account] = await Promise.all([getProvider().getAssets(), getTrading().getAccount(token)]);
  if (assets.status === "error" || account.status === "error") {
    return (
      <Container className="py-10">
        <ErrorState message={assets.status === "error" ? assets.message : account.status === "error" ? account.message : ""} />
      </Container>
    );
  }

  const crypto = assets.data.filter((a) => a.category === "crypto");
  const prices: Record<string, number> = { USDT: 1, ...Object.fromEntries(crypto.map((a) => [a.symbol, a.priceUsdt])) };
  const assetOptions = ["USDT", ...crypto.map((a) => a.symbol)];
  const valueOf = (h: Holding) => h.amount * (prices[h.asset] ?? 0);
  const totalOf = (w: WalletId) => account.data.wallets[w].reduce((sum, h) => sum + valueOf(h), 0);
  const grand = walletIds.reduce((sum, w) => sum + totalOf(w), 0);

  const requested = first((await searchParams).w);
  const active: WalletId = walletIds.includes(requested as WalletId) ? (requested as WalletId) : "spot";
  const holdings = account.data.wallets[active];

  return (
    <Container className="py-9">
      <PageHeader title="Wallet" badge={<DemoBadge />} />

      <div className="rounded-card bg-surface p-5">
        <div className="flex items-center justify-between gap-3">
          <p className="text-muted">Total balance (paper)</p>
          <CryptoLogoStrip symbols={["BTC", "ETH", "SOL", "USDT"]} />
        </div>
        <p className="text-4xl font-bold tabular-nums">{formatUsdt(grand)}</p>
        <p className="text-sm text-muted">Funds reserved by open orders are not included until the order is cancelled or filled.</p>
      </div>

      <nav aria-label="Wallets" className="mt-5 flex gap-2">
        {walletIds.map((w) => (
          <Link
            key={w}
            href={`/wallet?w=${w}`}
            aria-current={w === active ? "page" : undefined}
            className={cn(
              "rounded-full px-4 py-2 text-sm font-semibold focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary",
              w === active ? "bg-inverse text-inverse-foreground" : "bg-surface hover:bg-border",
            )}
          >
            {walletLabels[w]} · {formatUsdt(totalOf(w))}
          </Link>
        ))}
      </nav>

      <section aria-labelledby="holdings-title" className="mt-4 rounded-card bg-surface p-5">
        <h2 id="holdings-title" className="mb-2 text-lg font-semibold">{walletLabels[active]} wallet</h2>
        {holdings.length === 0 ? (
          <EmptyState message="This wallet is empty. Use Deposit or Transfer below." />
        ) : (
          <div className="relative overflow-x-auto">
            <table className="w-full border-collapse text-left">
              <caption className="sr-only">{walletLabels[active]} wallet holdings</caption>
              <thead>
                <tr className="text-sm text-muted">
                  <th scope="col" className="px-2 py-2 font-semibold">Asset</th>
                  <th scope="col" className="px-2 py-2 font-semibold">Amount</th>
                  <th scope="col" className="px-2 py-2 text-right font-semibold">Value (USDT)</th>
                </tr>
              </thead>
              <tbody>
                {holdings.map((h) => (
                  <tr key={h.asset} className="border-t border-border">
                    <td className="px-2 py-3 font-semibold">
                      <span className="inline-flex items-center gap-2">
                        <CoinIcon symbol={h.asset} className="size-6" />
                        {h.asset}
                      </span>
                    </td>
                    <td className="px-2 py-3 tabular-nums">{formatAmount(h.amount)}</td>
                    <td className="px-2 py-3 text-right tabular-nums">{formatUsdt(valueOf(h))}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <div className="mt-8 mb-3 flex flex-wrap items-center gap-3">
        <h2 className="text-2xl font-semibold">Move money</h2>
        <CryptoLogoStrip symbols={["BTC", "ETH", "USDT"]} />
      </div>
      <div className="grid gap-4 lg:grid-cols-3">
        <DepositForm max={MAX_DEPOSIT_USDT} />
        <TransferForm assets={assetOptions} />
        <ConvertForm assets={assetOptions} prices={prices} feeRate={account.data.feeRate} />
      </div>
    </Container>
  );
}
