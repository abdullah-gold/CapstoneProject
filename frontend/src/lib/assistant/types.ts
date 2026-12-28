import type { Result } from "@/lib/data";

export type AssistantMode = "strategy" | "risk" | "sentiment";
export const assistantModes: { value: AssistantMode; label: string }[] = [
  { value: "strategy", label: "Strategy" },
  { value: "risk", label: "Risk" },
  { value: "sentiment", label: "Sentiment" },
];

export type ChatMessage = { role: "user" | "assistant"; content: string };
export type ToolCall = { name: string; args: string; summary: string };
export type AssistantReply = { text: string; toolCalls: ToolCall[] };

export const MAX_MESSAGE = 500;
export const MAX_HISTORY = 20;

/**
 * The assistant only reads data through tools. The interface has no way to place orders or
 * move funds, and the backend must keep it that way.
 */
export interface AssistantProvider {
  chat(token: string, input: { messages: ChatMessage[]; mode: AssistantMode }): Promise<Result<AssistantReply>>;
}
