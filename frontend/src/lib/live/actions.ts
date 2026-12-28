"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { getSessionToken } from "@/lib/auth/session";
import { getLive } from "./index";
import { parseStreamUrl } from "./url";

export type LiveState = { ok?: boolean; message?: string; errors?: { url?: string; form?: string } } | undefined;

const text = (fd: FormData, k: string) => String(fd.get(k) ?? "");

async function token(): Promise<string> {
  const t = await getSessionToken();
  if (!t) return redirect("/login");
  return t;
}

export async function addStreamAction(_prev: LiveState, fd: FormData): Promise<LiveState> {
  const t = await token();
  const url = text(fd, "url").trim();
  const title = text(fd, "title").trim().slice(0, 80);
  if (!parseStreamUrl(url)) {
    return { errors: { url: "Use an https link from YouTube, Facebook, Instagram, Telegram or X." } };
  }
  const res = await getLive().addStream(t, { url, title: title || undefined });
  if (res.status === "error") return { errors: { form: res.message } };
  revalidatePath("/live");
  return { ok: true, message: "Stream link added. Its live status is not checked in demo mode." };
}

export async function removeStreamAction(fd: FormData) {
  const t = await token();
  await getLive().removeStream(t, text(fd, "id"));
  revalidatePath("/live");
}
