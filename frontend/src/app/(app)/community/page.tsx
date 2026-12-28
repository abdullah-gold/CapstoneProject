import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";
import { getSession, getSessionToken } from "@/lib/auth/session";
import { getCommunity } from "@/lib/community";
import { getProvider } from "@/lib/data";
import { first } from "@/lib/search-params";
import { cn } from "@/lib/utils";
import { Composer } from "@/components/community/composer";
import { PollCard } from "@/components/community/poll-card";
import { PostCard } from "@/components/community/post-card";
import { PulseCard } from "@/components/community/pulse-card";
import { CoinIcon } from "@/components/market/coin-icon";
import { DemoBadge } from "@/components/demo-badge";
import { Container } from "@/components/ui/container";
import { PageHeader } from "@/components/ui/page-header";
import { EmptyState, ErrorState } from "@/components/ui/state";

export const metadata: Metadata = { title: "Community" };

type Props = { searchParams: Promise<{ coin?: string | string[]; flagged?: string | string[] }> };

const pill =
  "inline-flex items-center gap-1.5 rounded-full px-4 py-2 text-sm font-semibold whitespace-nowrap focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary";

export default async function CommunityPage({ searchParams }: Props) {
  const user = await getSession();
  if (!user) redirect("/login?next=/community");
  const token = (await getSessionToken()) ?? "";

  const community = getCommunity();
  const [feed, polls, assets] = await Promise.all([
    community.getFeed(token),
    community.getPolls(token),
    getProvider().getAssets(),
  ]);

  const coins = assets.status === "ok" ? assets.data.filter((a) => a.category === "crypto").map((a) => a.symbol) : [];
  const sp = await searchParams;
  const wanted = (first(sp.coin) ?? "").toUpperCase();
  const coin = coins.includes(wanted) ? wanted : "";
  const showFlagged = first(sp.flagged) === "1";

  const href = (c: string, f: boolean) => {
    const q = new URLSearchParams();
    if (c) q.set("coin", c);
    if (f) q.set("flagged", "1");
    const s = q.toString();
    return s ? `/community?${s}` : "/community";
  };

  const all = feed.status === "ok" ? feed.data : [];
  const flaggedCount = all.filter((p) => p.flagged).length;
  const visible = all.filter((p) => (!coin || p.coin === coin) && (showFlagged || !p.flagged));

  return (
    <Container className="py-9">
      <PageHeader title="Community" badge={<DemoBadge />} />

      <div className="grid min-w-0 gap-4 lg:grid-cols-[2fr_1fr]">
        <div className="min-w-0 space-y-4">
          <Composer coins={coins} />

          <nav aria-label="Filter by coin" className="flex gap-2 overflow-x-auto pb-1 [scrollbar-width:none]">
            {["", ...coins.slice(0, 7)].map((c) => (
              <Link
                key={c || "all"}
                href={href(c, showFlagged)}
                aria-current={c === coin ? "page" : undefined}
                className={cn(pill, c === coin ? "bg-inverse text-inverse-foreground" : "bg-surface hover:bg-border")}
              >
                {c && <CoinIcon symbol={c} className="size-5" />}
                {c || "All"}
              </Link>
            ))}
          </nav>

          {flaggedCount > 0 && (
            <Link href={href(coin, !showFlagged)} className="inline-block text-sm font-semibold text-primary hover:underline">
              {showFlagged ? "Hide flagged posts" : `Show flagged posts (${flaggedCount})`}
            </Link>
          )}

          {feed.status === "error" ? (
            <ErrorState message={feed.message} />
          ) : visible.length === 0 ? (
            <EmptyState message="No posts match this filter." />
          ) : (
            <div className="space-y-3">
              {visible.map((p) => (
                <PostCard key={p.id} post={p} />
              ))}
            </div>
          )}
        </div>

        <div className="min-w-0 space-y-4">
          <PulseCard posts={all} />
          {polls.status === "ok" ? (
            polls.data.map((p) => <PollCard key={p.id} poll={p} />)
          ) : (
            <ErrorState message={polls.message} />
          )}
        </div>
      </div>
    </Container>
  );
}
