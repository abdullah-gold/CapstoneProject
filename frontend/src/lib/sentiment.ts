import type { Sentiment } from "@/lib/data";

/** Score runs from -1 (very negative) to +1 (very positive). */
export function sentimentFromScore(score: number): Sentiment {
  if (score > 0.15) return "positive";
  if (score < -0.15) return "negative";
  return "neutral";
}
