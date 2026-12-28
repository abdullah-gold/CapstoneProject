import type { ForecastMetrics } from "@/lib/data";
import { formatPercent } from "@/lib/format";

function Tile({ title, value, caption }: { title: string; value: string; caption: string }) {
  return (
    <div className="rounded-[20px] bg-surface p-5">
      <p className="text-muted">{title}</p>
      <p className="mt-1 text-2xl font-bold tabular-nums">{value}</p>
      <p className="mt-1 text-sm text-muted">{caption}</p>
    </div>
  );
}

export function MetricTiles({ metrics }: { metrics: ForecastMetrics }) {
  return (
    <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
      <Tile title="SMAPE" value={`${metrics.smapePct.toFixed(2)}%`} caption="Average forecast error. Lower is better." />
      <Tile title="Direction accuracy" value={`${metrics.directionalAccuracyPct.toFixed(1)}%`} caption="How often up or down was right." />
      <Tile title="80% range coverage" value={`${metrics.intervalCoveragePct.toFixed(1)}%`} caption="Target is 80%. Prices inside the range." />
      <Tile title="Backtest net return" value={formatPercent(metrics.backtestNetReturnPct)} caption="After fees and slippage." />
    </div>
  );
}
