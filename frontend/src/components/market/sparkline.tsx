import { cn } from "@/lib/utils";

export function Sparkline({
  values,
  positive,
  width = 100,
  height = 30,
  area = false,
  className,
}: {
  values: number[];
  positive: boolean;
  width?: number;
  height?: number;
  area?: boolean;
  className?: string;
}) {
  if (values.length < 2) return null;
  const min = Math.min(...values);
  const span = Math.max(...values) - min || 1;
  const pts = values
    .map((v, i) => {
      const x = (i / (values.length - 1)) * width;
      const y = height - 2 - ((v - min) / span) * (height - 4);
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
  const color = positive ? "var(--up)" : "var(--down)";
  return (
    <svg
      aria-hidden="true"
      focusable="false"
      width={width}
      height={height}
      viewBox={`0 0 ${width} ${height}`}
      preserveAspectRatio="none"
      className={cn("max-w-full", className)}
    >
      {area && <polygon points={`0,${height} ${pts} ${width},${height}`} fill={color} opacity="0.12" />}
      <polyline fill="none" stroke={color} strokeWidth="2" points={pts} />
    </svg>
  );
}
