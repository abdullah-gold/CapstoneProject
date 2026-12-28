import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { getSession, getSessionToken } from "@/lib/auth/session";
import { getProvider, parseHorizon } from "@/lib/data";
import { formatUsdt } from "@/lib/format";
import { first } from "@/lib/search-params";
import { getWatchlist } from "@/lib/watchlist";
import { ForecastSection } from "@/components/forecast/forecast-section";
import { SentimentSection } from "@/components/forecast/sentiment-section";
import { CoinIcon } from "@/components/market/coin-icon";
import { LockedPanel } from "@/components/market/locked-panel";
import { PriceChange } from "@/components/market/price-change";
import { PriceChartPreview } from "@/components/market/price-chart";
import { StoryList } from "@/components/market/story-list";
import { WatchlistButton } from "@/components/market/watchlist-button";
import { DemoBadge } from "@/components/demo-badge";
import { buttonVariants } from "@/components/ui/button";
import { Container } from "@/components/ui/container";
import { ErrorState } from "@/components/ui/state";

type Props = {
  params: Promise<{ symbol: string }>;
  searchParams: Promise<{ h?: string | string[] }>;
};

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { symbol } = await params;
  const res = await getProvider().getAssets();
  const asset = res.status === "ok" ? res.data.find((a) => a.symbol.toLowerCase() === symbol.toLowerCase()) : undefined;
  return { title: asset ? `${asset.name} price` : "Coin not found" };
}

function Stat({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="rounded-[20px] bg-surface p-5">
      <p className="text-muted">{title}</p>
      <p className="mt-1 text-2xl font-bold tabular-nums">{children}</p>
    </div>
  );
}

export default async function CoinPage({ params, searchParams }: Props) {
  const { symbol } = await params;
  const horizon = parseHorizon(first((await searchParams).h));
  const user = await getSession();
  const provider = getProvider();
  const [assets, stories] = await Promise.all([provider.getAssets(), provider.getStories()]);

  if (assets.status === "error") {
    return (
      <Container className="py-10">
        <ErrorState message={assets.message} />
      </Container>
    );
  }

  const asset = assets.data.find((a) => a.symbol.toLowerCase() === symbol.toLowerCase());
  if (!asset) return notFound();

  const token = user ? ((await getSessionToken()) ?? "") : "";
  const inList = user ? (await getWatchlist()).includes(asset.symbol) : false;
  const low = Math.min(...asset.spark);
  const high = Math.max(...asset.spark);
  const related = stories.status === "ok" ? stories.data.filter((s) => s.coin === asset.symbol) : [];

  return (
    <Container className="py-10">
      <Link href="/markets" className="text-sm font-semibold text-primary hover:underline">
        ← All markets
      </Link>

      <div className="mt-4 mb-8 flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-4">
          <CoinIcon symbol={asset.symbol} className="size-14 text-base" />
          <div>
            <div className="flex flex-wrap items-center gap-3">
              <h1 className="text-[clamp(1.75rem,4vw,2.5rem)] leading-tight font-medium tracking-tight">
                {asset.name} <span className="text-muted">{asset.symbol}</span>
              </h1>
              <DemoBadge />
            </div>
            <p className="text-3xl font-bold tabular-nums">
              {formatUsdt(asset.priceUsdt)} <PriceChange value={asset.change24h} className="text-lg" />
            </p>
          </div>
        </div>
        <div className="flex gap-3">
          {user ? (
            <>
              <Link href={`/trade?symbol=${asset.symbol}`} className={buttonVariants()}>Trade</Link>
              <WatchlistButton symbol={asset.symbol} name={asset.name} inList={inList} />
            </>
          ) : (
            <>
              <Link href="/signup" className={buttonVariants()}>Buy</Link>
              <Link href="/signup" className={buttonVariants({ variant: "secondary" })}>Add to watchlist</Link>
            </>
          )}
        </div>
      </div>

      <div className="space-y-8">
        {user ? (
          <ForecastSection symbol={asset.symbol} name={asset.name} horizon={horizon} history={asset.spark} token={token} />
        ) : (
          <div className="rounded-[28px] bg-panel p-5 text-panel-foreground">
            <PriceChartPreview symbol={asset.symbol} values={asset.spark} />
          </div>
        )}

        <div className="grid gap-4 sm:grid-cols-3">
          <Stat title="24h change">{asset.change24h >= 0 ? "+" : ""}{asset.change24h.toFixed(2)}%</Stat>
          <Stat title="24h low">{formatUsdt(low)}</Stat>
          <Stat title="24h high">{formatUsdt(high)}</Stat>
        </div>

        {user ? (
          <SentimentSection symbol={asset.symbol} token={token} />
        ) : (
          <div className="grid gap-4 md:grid-cols-2">
            <LockedPanel
              title="Forecast and range"
              body="Sign up to see the 4h, 1d and 7d forecast with its 80% range and error metrics."
            />
            <LockedPanel
              title="Sentiment trend"
              body="Sign up to see how sentiment for this coin changed across platforms."
            />
          </div>
        )}

        {related.length > 0 && (
          <section aria-labelledby="related">
            <h2 id="related" className="mb-3 flex items-center gap-2 text-2xl font-semibold">
              <CoinIcon symbol={asset.symbol} className="size-7" />
              Latest on {asset.name}
            </h2>
            <StoryList stories={related} />
          </section>
        )}
      </div>
    </Container>
  );
}
