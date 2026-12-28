"use server";

import { redirect } from "next/navigation";
import { getSessionToken } from "@/lib/auth/session";
import { getAssistant } from "./index";
import { assistantModes, MAX_HISTORY, MAX_MESSAGE, type AssistantMode, type AssistantReply, type ChatMessage } from "./types";

export type AssistantResult = { ok: true; reply: AssistantReply } | { ok: false; error: string };

// Server action arguments come from the browser, so the shape is checked again here.
export async function askAssistantAction(input: { messages: ChatMessage[]; mode: AssistantMode }): Promise<AssistantResult> {
  const token = await getSessionToken();
  if (!token) return redirect("/login");

  const { messages, mode } = input ?? {};
  const validMode = assistantModes.some((m) => m.value === mode);
  const validMessages =
    Array.isArray(messages) &&
    messages.length >= 1 &&
    messages.length <= MAX_HISTORY &&
    messages.every(
      (m) =>
        m &&
        (m.role === "user" || m.role === "assistant") &&
        typeof m.content === "string" &&
        m.content.length >= 1 &&
        m.content.length <= 4000,
    );
  if (!validMode || !validMessages) return { ok: false, error: "This message could not be sent." };

  const last = messages[messages.length - 1];
  if (last.role !== "user" || last.content.trim().length < 1 || last.content.length > MAX_MESSAGE) {
    return { ok: false, error: `Write a message between 1 and ${MAX_MESSAGE} characters.` };
  }

  const res = await getAssistant().chat(token, { messages, mode });
  return res.status === "ok" ? { ok: true, reply: res.data } : { ok: false, error: res.message };
}
