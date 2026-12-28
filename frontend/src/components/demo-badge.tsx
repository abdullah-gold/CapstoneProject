import { showDemoBadge } from "@/lib/config";

/** Rendered wherever simulated numbers can appear. Hidden when the data is real. */
export function DemoBadge({ className = "" }: { className?: string }) {
  if (!showDemoBadge) return null;
  return (
    <span
      className={`inline-block rounded-full border border-border px-2.5 py-0.5 text-xs font-semibold text-muted ${className}`}
    >
      Demo data
    </span>
  );
}
