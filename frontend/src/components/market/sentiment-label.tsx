import type { Sentiment } from "@/lib/data";
import { cn } from "@/lib/utils";

export const sentimentMeta: Record<Sentiment, { text: string; cls: string }> = {
  positive: { text: "Positive", cls: "text-up" },
  neutral: { text: "Neutral", cls: "text-muted" },
  negative: { text: "Negative", cls: "text-down" },
};

export function SentimentLabel({ value, className }: { value: Sentiment; className?: string }) {
  return <span className={cn("font-semibold", sentimentMeta[value].cls, className)}>{sentimentMeta[value].text}</span>;
}
