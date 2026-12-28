"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { getSessionToken } from "@/lib/auth/session";
import { getProvider } from "@/lib/data";
import { getWatchlist, MAX_WATCHLIST, saveWatchlist } from "./index";

export async function toggleWatchlistAction(formData: FormData) {
  const symbol = String(formData.get("symbol") ?? "").toUpperCase();
  if (!(await getSessionToken())) redirect("/login");

  const assets = await getProvider().getAssets();
  if (assets.status !== "ok" || !assets.data.some((a) => a.symbol === symbol)) return;

  const current = await getWatchlist();
  const next = current.includes(symbol)
    ? current.filter((s) => s !== symbol)
    : [...current, symbol].slice(0, MAX_WATCHLIST);
  await saveWatchlist(next);

  revalidatePath("/dashboard");
  revalidatePath(`/price/${symbol.toLowerCase()}`);
}
