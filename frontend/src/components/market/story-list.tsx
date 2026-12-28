import Link from "next/link";
import type { Story } from "@/lib/data";
import { formatAgo } from "@/lib/format";
import { EmptyState } from "@/components/ui/state";
import { CoinIcon } from "./coin-icon";
import { SentimentLabel } from "./sentiment-label";

export function StoryList({ stories }: { stories: Story[] }) {
  if (stories.length === 0) return <EmptyState message="No stories to show." />;
  return (
    <ul className="space-y-3">
      {stories.map((s) => (
        <li key={s.id} className="rounded-2xl border-l-4 border-primary bg-surface px-5 py-4">
          <h3 className="leading-snug font-semibold">{s.title}</h3>
          <p className="mt-1 flex flex-wrap items-center gap-1 text-sm text-muted">
            <span>{s.source} · {formatAgo(s.minutesAgo)} ·</span> <SentimentLabel value={s.sentiment} />
            {s.coin && (
              <>
                <span aria-hidden="true">·</span>
                <Link
                  href={`/price/${s.coin.toLowerCase()}`}
                  className="inline-flex items-center gap-1 font-semibold text-primary hover:underline"
                >
                  <CoinIcon symbol={s.coin} className="size-4" />
                  {s.coin}
                </Link>
              </>
            )}
          </p>
        </li>
      ))}
    </ul>
  );
}
