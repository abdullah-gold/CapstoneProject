import { toggleWatchlistAction } from "@/lib/watchlist/actions";
import { buttonVariants } from "@/components/ui/button";

export function WatchlistButton({ symbol, name, inList }: { symbol: string; name: string; inList: boolean }) {
  return (
    <form action={toggleWatchlistAction}>
      <input type="hidden" name="symbol" value={symbol} />
      <button type="submit" className={buttonVariants({ variant: "secondary" })}>
        {inList ? "Remove from watchlist" : "Add to watchlist"}
        <span className="sr-only"> {name}</span>
      </button>
    </form>
  );
}
