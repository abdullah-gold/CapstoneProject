import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";
import { getSession, getSessionToken } from "@/lib/auth/session";
import { getProvider } from "@/lib/data";
import { getTrading } from "@/lib/trading";
import { formatClockUtc } from "@/lib/format";
import { getWatchlist } from "@/lib/watchlist";
import { BalanceCard } from "@/components/dashboard/balance-card";
import { MoodCard } from "@/components/dashboard/mood-card";
import { WatchlistTable, type WatchRow } from "@/components/dashboard/watchlist-table";
import { CryptoLogoStrip } from "@/components/market/crypto-logo-strip";
import { DemoBadge } from "@/components/demo-badge";
import { buttonVariants } from "@/components/ui/button";
import { Container } from "@/components/ui/container";
import { ErrorState } from "@/components/ui/state";

export const metadata: Metadata = { title: "Dashboard" };

export default async function DashboardPage() {
  const user = await getSession();
  if (!user) redirect("/login?next=/dashboard");
  const token = (await getSessionToken()) ?? "";

  const provider = getProvider();
  const [portfolio, assets, overview, stories, symbols] = await Promise.all([
    getTrading().getPortfolio(token),
    provider.getAssets(),
    provider.getOverview(),
    provider.getStories(),
    getWatchlist(),
  ]);

  let rows: WatchRow[] = [];
  if (assets.status === "ok") {
    const watched = symbols.flatMap((s) => assets.data.filter((a) => a.symbol === s));
    rows = await Promise.all(
      watched.map(async (asset) => {
        const [f, s] = await Promise.all([
          provider.getForecast(asset.symbol, "4h", token),
          provider.getSentiment(asset.symbol, token),
        ]);
        return { asset, forecast: f.status === "ok" ? f.data : undefined, sentiment: s.status === "ok" ? s.data : undefined };
      }),
    );
  }

  const cycle = overview.status === "ok" ? overview.data.cycle : undefined;

  return (
    <Container className="py-9">
      <div className="mb-6 flex flex-wrap items-center justify-between gap-3">
        <div>
          <CryptoLogoStrip symbols={["BTC", "ETH", "SOL", "USDT"]} className="mb-3" />
          <h1 className="text-[clamp(1.75rem,4vw,2.5rem)] leading-tight font-medium tracking-tight">
            Welcome back, {user.name.split(" ")[0]}
          </h1>
          <p className="flex flex-wrap items-center gap-2 text-muted">
            Paper-trading account <DemoBadge />
          </p>
        </div>
        {cycle && (
          <p className="rounded-full border border-border px-3 py-1 text-sm">
            Last update {formatClockUtc(cycle.updatedAt)} · Next run {formatClockUtc(cycle.nextRunAt)}
          </p>
        )}
      </div>

      <div className="grid min-w-0 gap-4 lg:grid-cols-[2fr_1fr]">
        <BalanceCard portfolio={portfolio} />
        <div className="rounded-card bg-surface p-5">
          <div className="flex items-center gap-2">
            <h2 className="text-lg font-semibold">Vision Agent</h2>
            <CryptoLogoStrip symbols={["BTC", "ETH", "SOL"]} iconClassName="size-5" />
          </div>
          <p className="mt-1 text-sm text-muted">
            Ask for a briefing, risk audit or sentiment check. It reads data and never trades.
          </p>
          <Link href="/assistant" className={`${buttonVariants({ size: "sm" })} mt-4`}>Open assistant</Link>
        </div>
      </div>

      <div className="mt-4 grid min-w-0 gap-4 lg:grid-cols-[2fr_1fr]">
        <section aria-labelledby="watchlist-title" className="min-w-0 rounded-card bg-surface p-5">
          <h2 id="watchlist-title" className="mb-2 text-lg font-semibold">Watchlist and 4h forecast</h2>
          {assets.status === "ok" ? <WatchlistTable rows={rows} /> : <ErrorState message={assets.message} />}
        </section>
        <div className="min-w-0">
          <MoodCard overview={overview} stories={stories} />
        </div>
      </div>
    </Container>
  );
}
