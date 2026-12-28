import Link from "next/link";
import { horizons, type Horizon } from "@/lib/data";
import { cn } from "@/lib/utils";

export function HorizonTabs({ symbol, active }: { symbol: string; active: Horizon }) {
  return (
    <nav aria-label="Forecast horizon" className="flex gap-2">
      {horizons.map((h) => (
        <Link
          key={h.value}
          href={`/price/${symbol.toLowerCase()}?h=${h.value}`}
          scroll={false}
          aria-current={h.value === active ? "page" : undefined}
          className={cn(
            "rounded-full px-4 py-2 text-sm font-semibold transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary",
            h.value === active ? "bg-inverse text-inverse-foreground" : "bg-background text-foreground hover:bg-border",
          )}
        >
          {h.label}
        </Link>
      ))}
    </nav>
  );
}
