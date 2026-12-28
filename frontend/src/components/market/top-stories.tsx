import Link from "next/link";
import type { Story } from "@/lib/data";
import { formatAgo } from "@/lib/format";
import { EmptyState } from "@/components/ui/state";
import { CoinIcon } from "./coin-icon";
import { SentimentLabel, sentimentMeta } from "./sentiment-label";

export function TopStories({ stories }: { stories: Story[] }) {
  const [lead, ...rest] = stories;
  if (!lead) return <EmptyState message="No stories right now." />;

  return (
    <section aria-labelledby="top-stories" className="flex flex-col gap-3">
      <h2 id="top-stories" className="text-[17px] font-bold">
        Top stories
      </h2>
      <article
        className="rounded-3xl p-6 text-white shadow-lg"
        style={{ background: "linear-gradient(135deg,#0a1f8f,#0052ff 60%,#7a4bd6)" }}
      >
        {lead.coin && (
          <span className="inline-flex items-center gap-1.5 rounded-full bg-white/20 py-1 pr-2.5 pl-1 text-[11px] font-bold tracking-widest">
            <CoinIcon symbol={lead.coin} className="size-5" />
            TRENDING · {lead.coin}
          </span>
        )}
        <h3 className="mt-2.5 mb-3.5 text-[clamp(1.25rem,2.4vw,1.75rem)] leading-tight font-semibold">
          {lead.title}
        </h3>
        <p className="text-sm text-white/85">
          {lead.source} · {formatAgo(lead.minutesAgo)} · <b>{sentimentMeta[lead.sentiment].text} sentiment</b>
        </p>
      </article>
      {rest.map((s, i) => (
        <article key={s.id} className="flex items-start gap-3.5 rounded-2xl border-l-4 border-primary bg-surface px-4 py-4">
          <span className="text-lg font-extrabold text-primary">0{i + 2}</span>
          <div>
            <h3 className="leading-snug font-semibold">{s.title}</h3>
            <p className="mt-1 flex flex-wrap items-center gap-1 text-[13px] text-muted">
              {s.coin && (
                <>
                  <CoinIcon symbol={s.coin} className="size-4" />
                  <span>{s.coin} ·</span>
                </>
              )}
              <span>{s.source} · {formatAgo(s.minutesAgo)} ·</span> <SentimentLabel value={s.sentiment} />
            </p>
          </div>
        </article>
      ))}
      <Link href="/news" className="text-sm font-semibold text-primary hover:underline">
        View all news ›
      </Link>
    </section>
  );
}
