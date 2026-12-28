import Link from "next/link";
import type { Stream } from "@/lib/live";
import { parseStreamUrl } from "@/lib/live";
import { removeStreamAction } from "@/lib/live/actions";
import { CoinIcon } from "@/components/market/coin-icon";
import { cn } from "@/lib/utils";

const badge = "rounded-full border border-border px-2 py-0.5 text-xs font-semibold";

export function StreamCard({ stream }: { stream: Stream }) {
  // The backend could send any URL, so it is checked again before it becomes a link.
  const safe = stream.url ? parseStreamUrl(stream.url) : null;
  const status = stream.sample ? "Sample" : stream.live === true ? "Live" : stream.live === false ? "Offline" : "Status unknown";
  return (
    <article className="flex flex-col gap-2 rounded-card bg-surface p-5">
      <div className="flex flex-wrap items-center gap-2">
        <span className={badge}>{stream.platform}</span>
        <span className={cn(badge, stream.live === true && "border-up text-up")}>{status}</span>
        {stream.viewers !== undefined && stream.live === true && (
          <span className="text-sm text-muted tabular-nums">{stream.viewers.toLocaleString("en-US")} watching</span>
        )}
      </div>
      <h3 className="font-semibold break-words">{stream.title}</h3>
      {stream.channel && <p className="text-sm text-muted">{stream.channel}</p>}
      <div className="mt-auto flex flex-wrap items-center gap-3 pt-2 text-sm">
        {stream.coin && (
          <Link
            href={`/price/${stream.coin.toLowerCase()}`}
            className="inline-flex items-center gap-1.5 font-semibold text-primary hover:underline"
          >
            <CoinIcon symbol={stream.coin} className="size-5" />
            {stream.coin}
          </Link>
        )}
        {safe && (
          <a href={safe.url} target="_blank" rel="noopener noreferrer" className="font-semibold text-primary hover:underline">
            Open stream<span className="sr-only"> ({stream.title}) in a new tab</span>
          </a>
        )}
        {stream.mine && (
          <form action={removeStreamAction} className="ml-auto">
            <input type="hidden" name="id" value={stream.id} />
            <button
              type="submit"
              aria-label={`Remove stream ${stream.title}`}
              className="rounded-full px-3 py-1.5 font-semibold text-muted hover:bg-background hover:text-foreground focus-visible:outline-2 focus-visible:outline-primary"
            >
              Remove
            </button>
          </form>
        )}
      </div>
    </article>
  );
}
