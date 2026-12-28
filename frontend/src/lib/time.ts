/** Whole minutes between an ISO time and now. Never negative. */
export function minutesSince(iso: string, now: number = Date.now()) {
  return Math.max(0, Math.round((now - new Date(iso).getTime()) / 60000));
}
