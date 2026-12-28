import { getProvider } from "@/lib/data";
import { formatScore } from "@/lib/format";
import { sentimentFromScore } from "@/lib/sentiment";
import { CoinIcon } from "@/components/market/coin-icon";
import { SentimentLabel } from "@/components/market/sentiment-label";
import { DemoBadge } from "@/components/demo-badge";
import { ErrorState } from "@/components/ui/state";

export async function SentimentSection({ symbol, token }: { symbol: string; token: string }) {
  const result = await getProvider().getSentiment(symbol, token);

  return (
    <section aria-labelledby="sentiment-title" className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <CoinIcon symbol={symbol} className="size-7" />
        <h2 id="sentiment-title" className="text-2xl font-semibold">Sentiment</h2>
        <DemoBadge />
      </div>
      {result.status === "error" ? (
        <ErrorState message={result.message} />
      ) : (
        <>
          <div className="grid gap-4 md:grid-cols-3">
            <div className="rounded-[20px] bg-surface p-5">
              <p className="text-muted">Sentiment score</p>
              <p className="mt-1 text-3xl font-bold tabular-nums">{formatScore(result.data.score)}</p>
              <p className="text-sm">
                <SentimentLabel value={sentimentFromScore(result.data.score)} /> · 3-day shift {formatScore(result.data.shift3d)}
              </p>
            </div>
            <div className="rounded-[20px] bg-surface p-5">
              <p className="text-muted">Flagged posts</p>
              <p className="mt-1 text-3xl font-bold tabular-nums">{result.data.flaggedPosts}</p>
              <p className="text-sm text-muted">Given almost no weight.</p>
            </div>
            <div className="rounded-[20px] bg-surface p-5">
              <p className="text-muted">Top sources</p>
              <ul className="mt-2 flex flex-wrap gap-2">
                {result.data.topSources.map((s) => (
                  <li key={s} className="rounded-full border border-border bg-background px-3 py-1 text-sm">{s}</li>
                ))}
              </ul>
            </div>
          </div>
          <div className="rounded-card bg-surface p-5">
            <h3 className="mb-3 font-semibold">By platform</h3>
            <ul className="space-y-3">
              {result.data.platforms.map((p) => (
                <li key={p.platform}>
                  <div className="flex justify-between text-sm">
                    <span>{p.platform}</span>
                    <span className="font-semibold tabular-nums">{formatScore(p.score)}</span>
                  </div>
                  <div
                    role="meter"
                    aria-label={`${p.platform} sentiment`}
                    aria-valuemin={-1}
                    aria-valuemax={1}
                    aria-valuenow={p.score}
                    className="mt-1 h-1.5 overflow-hidden rounded-full bg-border"
                  >
                    <div className="h-full bg-primary" style={{ width: `${((p.score + 1) / 2) * 100}%` }} />
                  </div>
                </li>
              ))}
            </ul>
          </div>
        </>
      )}
    </section>
  );
}
