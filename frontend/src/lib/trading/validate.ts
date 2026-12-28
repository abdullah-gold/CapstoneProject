/** Positive decimal with at most 8 decimals, no signs or exponents. */
export function parsePositive(input: string): number | null {
  const s = input.trim();
  if (!/^\d+(\.\d{1,8})?$/.test(s)) return null;
  const n = Number(s);
  return Number.isFinite(n) && n > 0 ? n : null;
}
