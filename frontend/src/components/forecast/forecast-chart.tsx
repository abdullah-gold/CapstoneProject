"use client";

import { Area, ComposedChart, Line, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import type { ForecastPoint } from "@/lib/data";
import { formatUsdt } from "@/lib/format";

type Row = { i: number; actual?: number; median?: number; band?: [number, number] };

export function ForecastChart({
  name,
  symbol,
  history,
  points,
  horizonFull,
}: {
  name: string;
  symbol: string;
  history: number[];
  points: ForecastPoint[];
  horizonFull: string;
}) {
  if (history.length === 0 || points.length === 0) return null;

  const rows: Row[] = [
    ...history.map((v, i): Row =>
      i === history.length - 1 ? { i, actual: v, median: v, band: [v, v] } : { i, actual: v },
    ),
    ...points.map((p, k): Row => ({ i: history.length + k, median: p.median, band: [p.low, p.high] })),
  ];
  const all = [...history, ...points.flatMap((p) => [p.low, p.high])];
  const min = Math.min(...all);
  const max = Math.max(...all);
  const pad = (max - min) * 0.05 || 1;
  const last = points[points.length - 1];
  const summary = `${symbol} forecast ends near ${formatUsdt(last.median)}, with an 80% range of ${formatUsdt(last.low)} to ${formatUsdt(last.high)}.`;

  return (
    <figure>
      <div
        role="img"
        aria-label={`${name} price: last 24 hours and forecast for the ${horizonFull} with an 80% range. ${summary}`}
        className="h-72 w-full"
      >
        <ResponsiveContainer width="100%" height="100%">
          <ComposedChart data={rows} margin={{ top: 8, right: 8, left: 8, bottom: 0 }}>
            <XAxis dataKey="i" hide />
            <YAxis domain={[min - pad, max + pad]} hide />
            <Tooltip
              formatter={(value, label) => {
                if (Array.isArray(value)) {
                  const [lo, hi] = value as number[];
                  return [`${formatUsdt(lo)} – ${formatUsdt(hi)}`, label];
                }
                return [formatUsdt(Number(value)), label];
              }}
              labelFormatter={() => symbol}
              contentStyle={{
                background: "var(--background)",
                border: "1px solid var(--border)",
                borderRadius: 12,
                color: "var(--foreground)",
              }}
            />
            <Area
              name="80% range"
              dataKey="band"
              stroke="none"
              fill="var(--primary)"
              fillOpacity={0.18}
              isAnimationActive={false}
            />
            <Line name="Actual" dataKey="actual" stroke="var(--foreground)" strokeWidth={2.5} dot={false} isAnimationActive={false} />
            <Line
              name="Forecast (median)"
              dataKey="median"
              stroke="var(--primary)"
              strokeWidth={2.5}
              strokeDasharray="7 5"
              dot={false}
              isAnimationActive={false}
            />
            <ReferenceLine
              x={history.length - 1}
              stroke="var(--muted)"
              strokeDasharray="3 4"
              label={{ value: "now", position: "insideTopRight", fill: "var(--muted)", fontSize: 12 }}
            />
          </ComposedChart>
        </ResponsiveContainer>
      </div>
      <figcaption className="mt-2 text-sm text-muted">
        Solid: actual · Dashed: median forecast · Shaded: 80% range. {summary}
      </figcaption>
    </figure>
  );
}
