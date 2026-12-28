import Link from "next/link";
import { tierLabels, type Post } from "@/lib/community/types";
import { toggleLikeAction } from "@/lib/community/actions";
import { formatAgo } from "@/lib/format";
import { minutesSince } from "@/lib/time";
import { CoinIcon } from "@/components/market/coin-icon";
import { SentimentLabel } from "@/components/market/sentiment-label";
import { cn } from "@/lib/utils";

const badge = "rounded-full border border-border px-2 py-0.5 text-xs font-semibold";

export function PostCard({ post }: { post: Post }) {
  return (
    <article className={cn("rounded-2xl border-l-4 bg-surface px-5 py-4", post.flagged ? "border-down opacity-75" : "border-primary")}>
      <header className="flex flex-wrap items-center gap-2">
        <b>{post.handle}</b>
        {post.mine && <span className={badge}>You</span>}
        {post.isBot && <span className={badge}>BOT</span>}
        {post.flagged ? (
          <span className={cn(badge, "border-down text-down")}>Tier 4 · Flagged · Possible spam · weight 0</span>
        ) : (
          <span className={badge}>Tier {post.tier} · {tierLabels[post.tier]}</span>
        )}
        <span className="text-sm text-muted">{formatAgo(minutesSince(post.createdAt))}</span>
      </header>
      <p className="mt-2 leading-relaxed break-words whitespace-pre-wrap">{post.body}</p>
      <footer className="mt-3 flex flex-wrap items-center gap-3 text-sm">
        {post.coin && (
          <Link
            href={`/price/${post.coin.toLowerCase()}`}
            className="inline-flex items-center gap-1.5 font-semibold text-primary hover:underline"
          >
            <CoinIcon symbol={post.coin} className="size-5" />
            {post.coin}
          </Link>
        )}
        {!post.flagged && <SentimentLabel value={post.sentiment} />}
        <form action={toggleLikeAction} className="ml-auto">
          <input type="hidden" name="id" value={post.id} />
          <button
            type="submit"
            aria-pressed={post.likedByMe}
            aria-label={`Like post by ${post.handle}, ${post.likes} likes`}
            className={cn(
              "rounded-full px-3 py-1.5 font-semibold tabular-nums focus-visible:outline-2 focus-visible:outline-primary",
              post.likedByMe ? "bg-primary text-primary-foreground" : "bg-background hover:bg-border",
            )}
          >
            <span aria-hidden="true">♥ </span>
            {post.likes}
          </button>
        </form>
      </footer>
    </article>
  );
}
