"use client";

import { useMemo, useState } from "react";
import type { Asset } from "@/lib/data";
import { formatUsdt } from "@/lib/format";
import { Segmented } from "@/components/ui/segmented";
import { EmptyState } from "@/components/ui/state";
import { CoinIcon } from "./coin-icon";
import { PriceChange } from "./price-change";

type Tab = "tradable" | "gainers" | "new";

const options: { value: Tab; label: string }[] = [
  { value: "tradable", label: "Tradable" },
  { value: "gainers", label: "Top gainers" },
  { value: "new", label: "New on CryptoVerse" },
];

export function ExploreCard({ crypto }: { crypto: Asset[] }) {
  const [tab, setTab] = useState<Tab>("tradable");
  const list = useMemo(() => {
    if (tab === "gainers") return [...crypto].sort((a, b) => b.change24h - a.change24h).slice(0, 6);
    if (tab === "new") return crypto.filter((a) => a.isNew);
    return crypto.slice(0, 6);
  }, [crypto, tab]);

  return (
    <div className="rounded-[36px] bg-panel p-7 text-panel-foreground">
      <Segmented variant="pill-on-dark" label="Explore list" value={tab} onChange={setTab} options={options} className="mb-3" />
      {list.length === 0 ? (
        <EmptyState message="Nothing in this list yet." />
      ) : (
        <ul>
          {list.map((a) => (
            <li key={a.symbol} className="flex items-center gap-3.5 py-3 text-xl">
              <CoinIcon symbol={a.symbol} />
              <span className="min-w-0 truncate">{a.name}</span>
              <span className="ml-auto text-right text-lg leading-tight whitespace-nowrap">
                <span className="tabular-nums">{formatUsdt(a.priceUsdt)}</span>
                <PriceChange value={a.change24h} onPanel className="block text-sm" />
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
