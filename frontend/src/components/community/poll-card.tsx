import type { Poll } from "@/lib/community/types";
import { voteAction } from "@/lib/community/actions";
import { CryptoLogoStrip } from "@/components/market/crypto-logo-strip";

export function PollCard({ poll }: { poll: Poll }) {
  const total = poll.options.reduce((sum, o) => sum + o.votes, 0);
  const voted = Boolean(poll.myVote);
  return (
    <section aria-labelledby={`poll-${poll.id}`} className="rounded-card bg-surface p-5">
      <div className="mb-3 flex items-start justify-between gap-3">
        <h3 id={`poll-${poll.id}`} className="font-semibold">{poll.question}</h3>
        <CryptoLogoStrip symbols={["BTC", "ETH"]} iconClassName="size-5" />
      </div>
      {voted ? (
        <ul className="space-y-3">
          {poll.options.map((o) => {
            const pct = total ? Math.round((o.votes / total) * 100) : 0;
            return (
              <li key={o.id}>
                <div className="flex justify-between text-sm">
                  <span>
                    {o.label}
                    {poll.myVote === o.id && <b className="text-primary"> · Your vote</b>}
                  </span>
                  <span className="font-semibold tabular-nums">{pct}%</span>
                </div>
                <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-border">
                  <div className="h-full bg-primary" style={{ width: `${pct}%` }} />
                </div>
              </li>
            );
          })}
        </ul>
      ) : (
        <ul className="space-y-2">
          {poll.options.map((o) => (
            <li key={o.id}>
              <form action={voteAction}>
                <input type="hidden" name="pollId" value={poll.id} />
                <input type="hidden" name="optionId" value={o.id} />
                <button
                  type="submit"
                  className="w-full rounded-xl border border-border bg-background px-4 py-2.5 text-left font-semibold hover:bg-border focus-visible:outline-2 focus-visible:outline-primary"
                >
                  {o.label}
                </button>
              </form>
            </li>
          ))}
        </ul>
      )}
      <p className="mt-3 text-xs text-muted">{total} votes</p>
    </section>
  );
}
