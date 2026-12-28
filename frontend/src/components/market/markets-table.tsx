"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import type { Asset } from "@/lib/data";
import { formatUsdt } from "@/lib/format";
import { buttonVariants } from "@/components/ui/button";
import { Segmented } from "@/components/ui/segmented";
import { EmptyState } from "@/components/ui/state";
import { CoinIcon } from "./coin-icon";
import { PriceChange } from "./price-change";
import { Sparkline } from "./sparkline";

type Filter = "all" | "gainers" | "losers" | "new";

const options: { value: Filter; label: string }[] = [
  { value: "all", label: "All" },
  { value: "gainers", label: "Gainers" },
  { value: "losers", label: "Losers" },
  { value: "new", label: "New listings" },
];

export function MarketsTable({ assets, signedIn = false }: { assets: Asset[]; signedIn?: boolean }) {
  const [filter, setFilter] = useState<Filter>("all");
  const [query, setQuery] = useState("");

  const rows = useMemo(() => {
    const q = query.trim().toLowerCase();
    const list = assets.filter((a) => {
      const inFilter =
        filter === "all" ||
        (filter === "gainers" && a.change24h > 0) ||
        (filter === "losers" && a.change24h < 0) ||
        (filter === "new" && a.isNew);
      const inQuery = !q || a.symbol.toLowerCase().includes(q) || a.name.toLowerCase().includes(q);
      return inFilter && inQuery;
    });
    if (filter === "gainers") list.sort((a, b) => b.change24h - a.change24h);
    if (filter === "losers") list.sort((a, b) => a.change24h - b.change24h);
    return list;
  }, [assets, filter, query]);

  return (
    <div>
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <Segmented label="Filter markets" value={filter} onChange={setFilter} options={options} />
        <input
          type="search"
          aria-label="Search coins"
          placeholder="Search coins"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          className="ml-auto h-11 w-full rounded-xl border border-border bg-background px-4 sm:w-64"
        />
      </div>
      {rows.length === 0 ? (
        <EmptyState message="No coins match your search." />
      ) : (
        <div className="relative overflow-x-auto">
          <table className="w-full border-collapse text-left">
            <caption className="sr-only">Crypto prices in USDT</caption>
            <thead>
              <tr className="text-sm text-muted">
                <th scope="col" className="px-2 py-3 font-semibold">Name</th>
                <th scope="col" className="px-2 py-3 font-semibold">Price (USDT)</th>
                <th scope="col" className="px-2 py-3 font-semibold">24h</th>
                <th scope="col" className="px-2 py-3 font-semibold">Trend</th>
                <th scope="col" className="px-2 py-3"><span className="sr-only">Action</span></th>
              </tr>
            </thead>
            <tbody>
              {rows.map((a) => (
                <tr key={a.symbol} className="border-t border-border">
                  <td className="px-2 py-3">
                    <div className="flex items-center gap-2.5 font-semibold whitespace-nowrap">
                      <CoinIcon symbol={a.symbol} className="size-8" />
                      <Link href={`/price/${a.symbol.toLowerCase()}`} className="hover:underline">{a.name}</Link>{" "}
                      <span className="font-normal text-muted">{a.symbol}</span>
                    </div>
                  </td>
                  <td className="px-2 py-3 whitespace-nowrap tabular-nums">{formatUsdt(a.priceUsdt)}</td>
                  <td className="px-2 py-3"><PriceChange value={a.change24h} /></td>
                  <td className="px-2 py-3"><Sparkline values={a.spark} positive={a.change24h >= 0} /></td>
                  <td className="px-2 py-3 text-right">
                    <Link href={signedIn ? `/trade?symbol=${a.symbol}` : "/signup"} className={buttonVariants({ size: "sm" })}>
                      Buy<span className="sr-only"> {a.name}</span>
                    </Link>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
