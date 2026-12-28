import { getProvider, horizons, type Horizon } from "@/lib/data";
import { formatClockUtc } from "@/lib/format";
import { CoinIcon } from "@/components/market/coin-icon";
import { DemoBadge } from "@/components/demo-badge";
import { ErrorState } from "@/components/ui/state";
import { ForecastChart } from "./forecast-chart-lazy";
import { HorizonTabs } from "./horizon-tabs";
import { MetricTiles } from "./metric-tiles";

export async function ForecastSection({
  symbol,
  name,
  horizon,
  history,
  token,
}: {
  symbol: string;
  name: string;
  horizon: Horizon;
  history: number[];
  token: string;
}) {
  const result = await getProvider().getForecast(symbol, horizon, token);
  const full = horizons.find((h) => h.value === horizon)?.full ?? "";

  return (
    <section aria-labelledby="forecast-title" className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-3">
          <CoinIcon symbol={symbol} className="size-7" />
          <h2 id="forecast-title" className="text-2xl font-semibold">Forecast</h2>
          <DemoBadge />
        </div>
        <HorizonTabs symbol={symbol} active={horizon} />
      </div>
      {result.status === "error" ? (
        <ErrorState message={result.message} />
      ) : (
        <>
          <div className="rounded-card bg-surface p-5">
            <p className="mb-3 text-sm text-muted">
              {result.data.model.name} v{result.data.model.version} · Last update {formatClockUtc(result.data.updatedAt)} · Next run{" "}
              {formatClockUtc(result.data.nextRunAt)}
            </p>
            <ForecastChart name={name} symbol={symbol} history={history} points={result.data.points} horizonFull={full} />
          </div>
          <MetricTiles metrics={result.data.metrics} />
        </>
      )}
    </section>
  );
}
