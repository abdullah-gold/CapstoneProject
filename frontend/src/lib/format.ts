const n0 = new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 });
const n2 = new Intl.NumberFormat("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const usdCompact = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  notation: "compact",
  maximumFractionDigits: 2,
});

const n6 = new Intl.NumberFormat("en-US", { maximumFractionDigits: 6 });

export function formatUsdt(v: number) {
  const s = v >= 1000 ? n0.format(v) : v >= 1 ? n2.format(v) : n6.format(v);
  return `${s} USDT`;
}

export function formatPercent(v: number) {
  return `${v >= 0 ? "+" : ""}${v.toFixed(2)}%`;
}

export function formatUsdCompact(v: number) {
  return usdCompact.format(v);
}

export function formatAgo(minutes: number) {
  if (minutes >= 1440) return `${Math.round(minutes / 1440)}d ago`;
  return minutes < 60 ? `${minutes}m ago` : `${Math.round(minutes / 60)}h ago`;
}

const clock = new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit", timeZone: "UTC" });

export function formatClockUtc(iso: string) {
  return `${clock.format(new Date(iso))} UTC`;
}

export function formatScore(v: number) {
  return `${v >= 0 ? "+" : ""}${v.toFixed(2)}`;
}

/** Coin amounts: up to 6 decimals, trailing zeros removed. */
export function formatAmount(v: number) {
  if (v >= 1000) return n0.format(v);
  return (v >= 1 ? v.toFixed(4) : v.toFixed(6)).replace(/\.?0+$/, "");
}

const dateTime = new Intl.DateTimeFormat("en-GB", {
  day: "2-digit",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
  timeZone: "UTC",
});

export function formatDateTimeUtc(iso: string) {
  return `${dateTime.format(new Date(iso))} UTC`;
}
