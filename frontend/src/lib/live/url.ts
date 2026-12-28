export type Platform = "YouTube" | "Facebook" | "Instagram" | "Telegram" | "X";
export const platforms: Platform[] = ["YouTube", "Facebook", "Instagram", "Telegram", "X"];

const HOSTS: [string, Platform][] = [
  ["youtube.com", "YouTube"],
  ["youtu.be", "YouTube"],
  ["facebook.com", "Facebook"],
  ["fb.watch", "Facebook"],
  ["instagram.com", "Instagram"],
  ["t.me", "Telegram"],
  ["telegram.me", "Telegram"],
  ["x.com", "X"],
  ["twitter.com", "X"],
];

/** Only https links on known platforms. Used when adding a link and again before rendering one. */
export function parseStreamUrl(input: string): { platform: Platform; url: string } | null {
  let u: URL;
  try {
    u = new URL(input.trim());
  } catch {
    return null;
  }
  if (u.protocol !== "https:" || u.username || u.password) return null;
  const host = u.hostname.toLowerCase();
  const hit = HOSTS.find(([d]) => host === d || host.endsWith(`.${d}`));
  return hit ? { platform: hit[1], url: u.toString() } : null;
}
