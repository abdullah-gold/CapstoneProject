"use client";

import { useState } from "react";
import type { Asset } from "@/lib/data";
import { formatUsdt } from "@/lib/format";
import { Segmented } from "@/components/ui/segmented";
import { EmptyState } from "@/components/ui/state";
import { CoinIcon } from "./coin-icon";
import { PriceChange } from "./price-change";

export type AssetGroup = { id: string; label: string; assets: Asset[] };

export function AssetSnapshot({ groups }: { groups: AssetGroup[] }) {
  const [id, setId] = useState(groups[0]?.id ?? "");
  const group = groups.find((g) => g.id === id) ?? groups[0];
  if (!group) return <EmptyState message="No assets to show yet." />;

  return (
    <div className="rounded-card bg-surface p-5">
      <Segmented
        variant="underline"
        label="Asset group"
        value={group.id}
        onChange={setId}
        options={groups.map((g) => ({ value: g.id, label: g.label }))}
        className="mb-2"
      />
      <ul>
        {group.assets.map((a) => (
          <li key={a.symbol} className="flex items-center gap-3 py-3">
            <CoinIcon symbol={a.symbol} />
            <div className="min-w-0 truncate">
              <span className="font-bold">{a.symbol}</span> <span className="text-muted">{a.name}</span>
            </div>
            <span className="ml-auto font-bold whitespace-nowrap tabular-nums">{formatUsdt(a.priceUsdt)}</span>
            <PriceChange value={a.change24h} className="min-w-[4.5rem] text-right" />
          </li>
        ))}
      </ul>
    </div>
  );
}
