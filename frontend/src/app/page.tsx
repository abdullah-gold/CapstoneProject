import Link from "next/link";
import { getProvider, type Asset } from "@/lib/data";
import { learnArticles } from "@/lib/content/learn";
import { AssetSnapshot, type AssetGroup } from "@/components/market/asset-snapshot";
import { CoinIcon } from "@/components/market/coin-icon";
import { CryptoLogoStrip } from "@/components/market/crypto-logo-strip";
import { ExploreCard } from "@/components/market/explore-card";
import { OverviewGrid } from "@/components/market/overview-grid";
import { PriceChartPreview } from "@/components/market/price-chart";
import { TopStories } from "@/components/market/top-stories";
import { FeatureSection } from "@/components/home/feature-section";
import { LearnCarousel } from "@/components/home/learn-carousel";
import { CtaSignup } from "@/components/home/cta-signup";
import { buttonVariants } from "@/components/ui/button";
import { Container } from "@/components/ui/container";
import { ErrorState } from "@/components/ui/state";

const popular = ["BTC", "ETH", "BNB", "SOL", "XRP"];

function buildGroups(assets: Asset[]): AssetGroup[] {
  const crypto = assets.filter((a) => a.category === "crypto");
  const groups: AssetGroup[] = [
    {
      id: "popular",
      label: "Popular",
      assets: popular.map((s) => crypto.find((a) => a.symbol === s)).filter((a): a is Asset => Boolean(a)),
    },
    { id: "new", label: "New Listing", assets: crypto.filter((a) => a.isNew) },
    { id: "stocks", label: "Stocks", assets: assets.filter((a) => a.category === "stock") },
    { id: "commodities", label: "Commodities", assets: assets.filter((a) => a.category === "commodity") },
  ];
  return groups.filter((g) => g.assets.length > 0);
}

const chip = "inline-block rounded-lg border border-border bg-background px-3 py-1 text-xs tracking-wider";
const h2 = "mb-3.5 text-[clamp(1.75rem,4vw,2.75rem)] leading-[1.1] font-medium tracking-tight";

export default async function HomePage() {
  const provider = getProvider();
  const [assets, overview, stories] = await Promise.all([
    provider.getAssets(),
    provider.getOverview(),
    provider.getStories(),
  ]);

  const crypto = assets.status === "ok" ? assets.data.filter((a) => a.category === "crypto") : [];
  const btc = crypto.find((a) => a.symbol === "BTC");

  return (
    <>
      <h1 className="sr-only">CryptoVerse, the future of finance is here</h1>

      <Container className="grid grid-cols-1 gap-10 py-9 lg:grid-cols-2 lg:gap-12">
        {assets.status === "ok" ? <AssetSnapshot groups={buildGroups(assets.data)} /> : <ErrorState message={assets.message} />}
        {stories.status === "ok" ? <TopStories stories={stories.data} /> : <ErrorState message={stories.message} />}
      </Container>

      <section id="overview" aria-labelledby="overview-title" className="py-10 md:py-16">
        <Container>
          <div className="mb-3.5 flex flex-wrap items-center gap-3">
            <span className={chip}>MARKET OVERVIEW</span>
            <CryptoLogoStrip symbols={["BTC", "ETH", "SOL"]} />
          </div>
          <h2 id="overview-title" className={h2}>The crypto market at a glance.</h2>
          {overview.status === "ok" ? <OverviewGrid overview={overview.data} /> : <ErrorState message={overview.message} />}
        </Container>
      </section>

      <section id="explore" aria-labelledby="explore-title" className="bg-surface py-10 md:py-16">
        <Container className="grid grid-cols-1 items-center gap-8 md:grid-cols-2 md:gap-12">
          <div>
            <CryptoLogoStrip symbols={["BTC", "ETH", "DOGE", "SOL"]} className="mb-3.5" />
            <h2 id="explore-title" className={h2}>Explore crypto like Bitcoin, Ethereum, and Dogecoin.</h2>
            <p className="mb-5 text-lg text-muted">Simply and securely buy, sell, and manage hundreds of cryptocurrencies.</p>
            <Link href="/markets" className={buttonVariants({ variant: "inverse" })}>See more assets</Link>
          </div>
          {assets.status === "ok" ? <ExploreCard crypto={crypto} /> : <ErrorState message={assets.message} />}
        </Container>
      </section>

      <FeatureSection
        title="Powerful tools, designed for the advanced trader."
        body="Real-time charts, deep liquidity and sentiment overlays across hundreds of markets."
        cta="Start trading"
        href="/signup"
        logos={["BTC", "ETH", "SOL"]}
        panelClassName="bg-panel text-panel-foreground"
        panel={
          btc ? <PriceChartPreview symbol={btc.symbol} values={btc.spark} /> : <ErrorState message="Chart data is unavailable." />
        }
      />

      <FeatureSection
        chip="CRYPTOVERSE ONE"
        title="Zero trading fees, more rewards."
        body="One membership: zero trading fees, boosted rewards, priority support and more."
        cta="See pricing"
        href="/pricing"
        logos={["BTC", "ETH"]}
        panelRight
        panelStyle={{ background: "linear-gradient(135deg,#e8ecf2,#cfd8e6)" }}
        panel={
          <div aria-hidden="true" className="w-full max-w-[310px] rounded-[22px] bg-white p-4 text-left text-sm text-[#0a0b0d] shadow-lg">
            <p className="mb-2 font-semibold">Convert</p>
            <div className="mb-1.5 flex items-center gap-2 rounded-xl bg-[#f2f4f8] px-3 py-2.5 font-bold">
              <CoinIcon symbol="BTC" className="size-7" />
              From · BTC
            </div>
            <div className="mb-1.5 flex items-center gap-2 rounded-xl bg-[#f2f4f8] px-3 py-2.5 font-bold">
              <CoinIcon symbol="ETH" className="size-7" />
              To · ETH
            </div>
            <div className="flex justify-between py-1 text-xs text-[#5b616e]">
              <span>Fee</span>
              <span>0% with CryptoVerse One</span>
            </div>
          </div>
        }
      />

      <FeatureSection
        chip="CRYPTOVERSE WALLET"
        title="Trade to win, onchain."
        body="Our self-custody wallet built for speed. Trade millions of onchain assets and earn rewards."
        cta="Learn more"
        href="/learn"
        logos={["ETH", "SOL", "BTC"]}
        panelStyle={{ background: "linear-gradient(135deg,#031d2b,#0aa5c0)" }}
        panelClassName="text-white"
        panel={
          <div className="flex flex-col items-center gap-4">
            <CryptoLogoStrip symbols={["BTC", "ETH", "SOL"]} iconClassName="size-12" />
            <p className="text-2xl font-bold">Your keys. Your coins.</p>
          </div>
        }
      />

      <section id="learn" aria-labelledby="learn-title-home" className="py-10 md:py-16">
        <Container>
          <div className="mb-6 grid gap-4 md:grid-cols-2 md:gap-12">
            <div>
              <CryptoLogoStrip symbols={["BTC", "ETH", "USDT"]} className="mb-3.5" />
              <h2 id="learn-title-home" className="text-[clamp(1.75rem,4vw,2.75rem)] leading-[1.1] font-medium tracking-tight">
                New to crypto? Learn some crypto basics
              </h2>
            </div>
            <div>
              <p className="mb-5 text-lg text-muted">
                Beginner guides, practical tips, and market updates for first-timers and experienced investors.
              </p>
              <Link href="/learn" className={buttonVariants({ variant: "inverse" })}>Read more</Link>
            </div>
          </div>
          <LearnCarousel articles={learnArticles} />
        </Container>
      </section>

      <CtaSignup />

      <Container>
        <p className="mx-auto max-w-2xl pb-4 text-center text-[11px] text-muted">
          Products and features may not be available in all regions. Information is for informational purposes only and is not an offer or solicitation, or intended to provide accounting, legal, or tax advice, or investment recommendations. Trading cryptocurrency comes with risk.
        </p>
      </Container>
    </>
  );
}
