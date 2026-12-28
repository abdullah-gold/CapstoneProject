import { formatPercent } from "@/lib/format";
import { cn } from "@/lib/utils";

export function PriceChange({
  value,
  onPanel = false,
  className,
}: {
  value: number;
  onPanel?: boolean;
  className?: string;
}) {
  const up = value >= 0;
  const color = onPanel ? (up ? "text-panel-up" : "text-panel-down") : up ? "text-up" : "text-down";
  return <span className={cn("font-semibold tabular-nums", color, className)}>{formatPercent(value)}</span>;
}
