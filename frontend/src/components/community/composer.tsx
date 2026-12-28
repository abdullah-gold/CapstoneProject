"use client";

import { useActionState, useId, useState } from "react";
import { createPostAction, type CommunityState } from "@/lib/community/actions";
import { MAX_POST_LENGTH } from "@/lib/community/types";
import { SubmitButton } from "@/components/auth/fields";
import { CoinIcon } from "@/components/market/coin-icon";
import { CryptoLogoStrip } from "@/components/market/crypto-logo-strip";
import { FormMessage, SelectField } from "@/components/trading/inputs";

export function Composer({ coins }: { coins: string[] }) {
  const id = useId();
  const [body, setBody] = useState("");
  const [coin, setCoin] = useState("");
  const [state, action] = useActionState(async (prev: CommunityState, fd: FormData) => {
    const res = await createPostAction(prev, fd);
    if (res?.ok) setBody("");
    return res;
  }, undefined);

  return (
    <form action={action} noValidate className="space-y-4 rounded-card bg-surface p-5">
      <div>
        <div className="mb-1.5 flex items-center justify-between gap-3">
          <label htmlFor={id} className="block text-sm font-semibold">Share your view</label>
          <CryptoLogoStrip symbols={["BTC", "ETH", "SOL"]} iconClassName="size-5" />
        </div>
        <textarea
          id={id}
          name="body"
          value={body}
          onChange={(e) => setBody(e.target.value)}
          maxLength={MAX_POST_LENGTH}
          rows={3}
          aria-invalid={state?.errors?.body ? true : undefined}
          aria-describedby={`${id}-help`}
          placeholder="What do you think about the market?"
          className="min-h-24 w-full rounded-xl border border-border bg-background p-3 focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-primary"
        />
        <p id={`${id}-help`} className={`mt-1 text-sm ${state?.errors?.body ? "text-down" : "text-muted"}`}>
          {state?.errors?.body ?? `${body.length}/${MAX_POST_LENGTH}`}
        </p>
      </div>
      <SelectField
        name="coin"
        label="Coin (optional)"
        value={coin}
        onChange={setCoin}
        options={[{ value: "", label: "No coin" }, ...coins.map((c) => ({ value: c, label: c }))]}
      />
      {coin && (
        <p className="-mt-2 flex items-center gap-1.5 text-sm text-muted">
          <CoinIcon symbol={coin} className="size-5" />
          Tagging {coin}
        </p>
      )}
      <FormMessage ok={state?.ok} message={state?.message} error={state?.errors?.form} />
      <SubmitButton>Post</SubmitButton>
      <p className="text-xs text-muted">Posts that look like spam or pump schemes are hidden and get no weight in sentiment.</p>
    </form>
  );
}
