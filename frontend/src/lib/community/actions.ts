"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { getSessionToken } from "@/lib/auth/session";
import { getCommunity } from "./index";
import { MAX_POST_LENGTH } from "./types";

export type CommunityState =
  | { ok?: boolean; message?: string; errors?: { body?: string; form?: string } }
  | undefined;

const text = (fd: FormData, k: string) => String(fd.get(k) ?? "");

async function token(): Promise<string> {
  const t = await getSessionToken();
  if (!t) return redirect("/login");
  return t;
}

export async function createPostAction(_prev: CommunityState, fd: FormData): Promise<CommunityState> {
  const t = await token();
  const body = text(fd, "body").trim();
  const coin = text(fd, "coin").toUpperCase() || undefined;
  if (body.length < 1 || body.length > MAX_POST_LENGTH) {
    return { errors: { body: `Write a message between 1 and ${MAX_POST_LENGTH} characters.` } };
  }
  const res = await getCommunity().createPost(t, { body, coin });
  if (res.status === "error") return { errors: { form: res.message } };
  revalidatePath("/community");
  return {
    ok: true,
    message: res.data.flagged
      ? "Your post was flagged as possible spam. It is hidden and has no weight in sentiment."
      : "Your post is live.",
  };
}

export async function toggleLikeAction(fd: FormData) {
  const t = await token();
  await getCommunity().toggleLike(t, text(fd, "id"));
  revalidatePath("/community");
}

export async function voteAction(fd: FormData) {
  const t = await token();
  await getCommunity().vote(t, text(fd, "pollId"), text(fd, "optionId"));
  revalidatePath("/community");
}
