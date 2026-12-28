"use client";

import { useActionState } from "react";
import { addStreamAction } from "@/lib/live/actions";
import { SubmitButton, TextField } from "@/components/auth/fields";
import { CryptoLogoStrip } from "@/components/market/crypto-logo-strip";
import { FormMessage } from "@/components/trading/inputs";

export function AddStreamForm() {
  const [state, action] = useActionState(addStreamAction, undefined);
  return (
    <form action={action} noValidate className="space-y-4 rounded-card bg-surface p-5">
      <div className="flex items-center gap-2">
        <h2 className="text-lg font-semibold">Add a stream link</h2>
        <CryptoLogoStrip symbols={["BTC", "ETH", "SOL"]} iconClassName="size-5" />
      </div>
      <TextField name="url" label="Stream link" type="url" inputMode="text" hint="An https link from YouTube, Facebook, Instagram, Telegram or X." error={state?.errors?.url} />
      <TextField name="title" label="Title (optional)" />
      <FormMessage ok={state?.ok} message={state?.message} error={state?.errors?.form} />
      <SubmitButton>Add stream</SubmitButton>
    </form>
  );
}
