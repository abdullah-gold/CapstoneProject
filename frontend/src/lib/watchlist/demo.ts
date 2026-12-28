import { cookies } from "next/headers";

// DEMO ONLY: the list lives in a cookie. Live mode stores it in the backend.
const KEY = "cv_watchlist";
const DEFAULT = ["BTC", "ETH", "SOL", "NEWX"];

export async function demoGet(): Promise<string[]> {
  const raw = (await cookies()).get(KEY)?.value;
  if (!raw) return DEFAULT;
  try {
    const parsed: unknown = JSON.parse(raw);
    if (Array.isArray(parsed)) {
      return parsed.filter((s): s is string => typeof s === "string" && /^[A-Z0-9]{1,10}$/.test(s)).slice(0, 20);
    }
  } catch {
    /* fall through */
  }
  return DEFAULT;
}

export async function demoSet(symbols: string[]): Promise<boolean> {
  (await cookies()).set(KEY, JSON.stringify(symbols), {
    httpOnly: true,
    sameSite: "lax",
    secure: process.env.NODE_ENV === "production",
    path: "/",
    maxAge: 60 * 60 * 24 * 30,
  });
  return true;
}
