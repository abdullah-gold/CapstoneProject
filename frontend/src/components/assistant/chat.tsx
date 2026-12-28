"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { askAssistantAction } from "@/lib/assistant/actions";
import { assistantModes, MAX_MESSAGE, type AssistantMode, type ChatMessage, type ToolCall } from "@/lib/assistant/types";
import { CoinIcon } from "@/components/market/coin-icon";
import { CryptoLogoStrip } from "@/components/market/crypto-logo-strip";
import { Button } from "@/components/ui/button";
import { Segmented } from "@/components/ui/segmented";
import { cn } from "@/lib/utils";

type Msg = ChatMessage & { toolCalls?: ToolCall[] };

const prompts = [
  { text: "How is Bitcoin doing?", symbol: "BTC" },
  { text: "Risk audit for SOL", symbol: "SOL" },
  { text: "What is the feed saying about ETH?", symbol: "ETH" },
];

export function AssistantChat() {
  const [messages, setMessages] = useState<Msg[]>([]);
  const [mode, setMode] = useState<AssistantMode>("strategy");
  const [input, setInput] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const listRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = listRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [messages, pending]);

  async function send(raw: string) {
    const text = raw.trim();
    if (pending) return;
    if (text.length < 1 || text.length > MAX_MESSAGE) {
      setError(`Write a message between 1 and ${MAX_MESSAGE} characters.`);
      return;
    }
    setError(null);
    const next: Msg[] = [...messages, { role: "user", content: text }];
    setMessages(next);
    setInput("");
    setPending(true);
    const res = await askAssistantAction({ messages: next.map(({ role, content }) => ({ role, content })), mode });
    setPending(false);
    if (res.ok) setMessages([...next, { role: "assistant", content: res.reply.text, toolCalls: res.reply.toolCalls }]);
    else setError(res.error);
  }

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    void send(input);
  };

  const tools = [...messages].reverse().find((m) => m.role === "assistant")?.toolCalls ?? [];

  return (
    <div className="grid min-w-0 gap-4 lg:grid-cols-[2fr_1fr]">
      <section aria-label="Chat" className="flex min-w-0 flex-col rounded-card bg-surface p-5">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
          <Segmented label="Assistant mode" value={mode} onChange={setMode} options={assistantModes} />
          <CryptoLogoStrip symbols={["BTC", "ETH", "SOL"]} iconClassName="size-5" />
        </div>

        <div ref={listRef} role="log" aria-live="polite" aria-label="Conversation" className="h-[420px] space-y-3 overflow-y-auto pr-1">
          {messages.length === 0 && (
            <p className="text-sm text-muted">Ask about a coin or the market. Try one of the questions below.</p>
          )}
          {messages.map((m, i) => (
            <div
              key={i}
              className={cn(
                "max-w-[85%] rounded-2xl px-4 py-2.5 text-sm leading-relaxed whitespace-pre-wrap",
                m.role === "user" ? "ml-auto bg-primary text-primary-foreground" : "bg-background",
              )}
            >
              <span className="sr-only">{m.role === "user" ? "You: " : "Assistant: "}</span>
              {m.content}
            </div>
          ))}
          {pending && <p className="text-sm text-muted">Thinking…</p>}
        </div>

        <div className="my-3 flex flex-wrap gap-2">
          {prompts.map((p) => (
            <button
              key={p.text}
              type="button"
              disabled={pending}
              onClick={() => void send(p.text)}
              className="inline-flex items-center gap-1.5 rounded-full border border-border bg-background py-1.5 pr-3 pl-1.5 text-sm hover:bg-border disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-primary"
            >
              <CoinIcon symbol={p.symbol} className="size-5" />
              {p.text}
            </button>
          ))}
        </div>

        <form onSubmit={onSubmit} className="space-y-2" noValidate>
          <label htmlFor="assistant-input" className="block text-sm font-semibold">Message</label>
          <div className="flex gap-2">
            <input
              id="assistant-input"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              maxLength={MAX_MESSAGE}
              placeholder="Ask about any coin"
              className="h-12 min-w-0 flex-1 rounded-xl border border-border bg-background px-4 focus-visible:outline-2 focus-visible:outline-primary"
            />
            <Button type="submit" size="lg" disabled={pending}>Send</Button>
          </div>
          {error && <p role="alert" className="text-sm text-down">{error}</p>}
        </form>
      </section>

      <aside aria-labelledby="activity-title" className="min-w-0 rounded-card bg-surface p-5">
        <div className="mb-2 flex items-center gap-2">
          <h2 id="activity-title" className="text-lg font-semibold">Agent activity</h2>
          <CryptoLogoStrip symbols={["BTC", "ETH", "SOL"]} iconClassName="size-5" />
        </div>
        {tools.length === 0 ? (
          <p className="text-sm text-muted">The tools the assistant uses will be listed here.</p>
        ) : (
          <ul className="divide-y divide-border">
            {tools.map((t, i) => (
              <li key={`${t.name}-${i}`} className="py-3">
                <p><b className="font-mono text-sm">{t.name}</b>{t.args && <span className="font-mono text-sm">({t.args})</span>}</p>
                <p className="text-sm text-muted">{t.summary}</p>
              </li>
            ))}
          </ul>
        )}
        <p className="mt-3 text-xs text-muted">
          Read-only. The assistant cannot place orders or move funds. Answers are analysis, not financial advice.
        </p>
      </aside>
    </div>
  );
}
