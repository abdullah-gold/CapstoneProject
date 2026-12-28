"use client";

import { Area, AreaChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { formatUsdt } from "@/lib/format";
import { CoinIcon } from "./coin-icon";

export function PriceChartPreview({ symbol, values }: { symbol: string; values: number[] }) {
  const data = values.map((v, i) => ({ i, v }));
  return (
    <div role="img" aria-label={`${symbol} price over the last 24 hours`} className="h-64 w-full text-left">
      <p className="mb-1 flex items-center gap-1.5 text-xs text-panel-muted">
        <CoinIcon symbol={symbol} className="size-5" />
        {symbol} · last 24h
      </p>
      <ResponsiveContainer width="100%" height="90%">
        <AreaChart data={data} margin={{ top: 8, right: 4, left: 4, bottom: 0 }}>
          <defs>
            <linearGradient id="pcp-fill" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" style={{ stopColor: "var(--panel-up)", stopOpacity: 0.35 }} />
              <stop offset="100%" style={{ stopColor: "var(--panel-up)", stopOpacity: 0 }} />
            </linearGradient>
          </defs>
          <XAxis dataKey="i" hide />
          <YAxis domain={["dataMin", "dataMax"]} hide />
          <Tooltip
            formatter={(v) => formatUsdt(Number(v))}
            labelFormatter={() => symbol}
            contentStyle={{ background: "var(--panel)", border: "1px solid var(--border)", borderRadius: 12, color: "var(--panel-foreground)" }}
          />
          <Area type="monotone" dataKey="v" stroke="var(--panel-up)" strokeWidth={2} fill="url(#pcp-fill)" />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  );
}
