"use client";

import { useActionState, useState } from "react";
import { convertAction, depositAction, transferAction, type TradeState } from "@/lib/trading/actions";
import { convertQuote } from "@/lib/trading/math";
import { walletIds, walletLabels } from "@/lib/trading";
import { formatAmount, formatUsdt } from "@/lib/format";
import { CoinIcon } from "@/components/market/coin-icon";
import { CryptoLogoStrip } from "@/components/market/crypto-logo-strip";
import { SubmitButton, TextField } from "@/components/auth/fields";
import { FormMessage, SelectField } from "./inputs";

const card = "space-y-4 rounded-card bg-surface p-5";

export function DepositForm({ max }: { max: number }) {
  const [state, action] = useActionState(depositAction, undefined);
  return (
    <section aria-labelledby="dep-title" className={card}>
      <div className="flex items-center gap-2">
        <h3 id="dep-title" className="text-lg font-semibold">Deposit</h3>
        <CryptoLogoStrip symbols={["BTC", "ETH", "USDT"]} iconClassName="size-5" />
      </div>
      <form action={action} noValidate className="space-y-4">
        <TextField name="amount" label="Amount (USDT)" inputMode="decimal" hint={`Paper money, up to ${formatUsdt(max)} each time.`} error={state?.errors?.amount} />
        <FormMessage ok={state?.ok} message={state?.message} error={state?.errors?.form} />
        <SubmitButton>Add paper money</SubmitButton>
      </form>
    </section>
  );
}

export function TransferForm({ assets }: { assets: string[] }) {
  const [state, action] = useActionState(transferAction, undefined);
  const [asset, setAsset] = useState(assets[0] ?? "USDT");
  const [from, setFrom] = useState("spot");
  const [to, setTo] = useState("earn");
  const wallets = walletIds.map((w) => ({ value: w, label: walletLabels[w] }));
  return (
    <section aria-labelledby="tr-title" className={card}>
      <div className="flex items-center gap-2">
        <h3 id="tr-title" className="text-lg font-semibold">Transfer</h3>
        <CoinIcon symbol={asset} className="size-6" />
      </div>
      <form action={action} noValidate className="space-y-4">
        <SelectField name="asset" label="Asset" value={asset} onChange={setAsset} options={assets.map((a) => ({ value: a, label: a }))} />
        <div className="grid grid-cols-2 gap-3">
          <SelectField name="from" label="From" value={from} onChange={setFrom} options={wallets} />
          <SelectField name="to" label="To" value={to} onChange={setTo} options={wallets} />
        </div>
        <TextField name="amount" label="Amount" inputMode="decimal" error={state?.errors?.amount} />
        <FormMessage ok={state?.ok} message={state?.message} error={state?.errors?.form} />
        <SubmitButton>Transfer</SubmitButton>
      </form>
    </section>
  );
}

export function ConvertForm({ assets, prices, feeRate }: { assets: string[]; prices: Record<string, number>; feeRate: number }) {
  const [from, setFrom] = useState("USDT");
  const [to, setTo] = useState(assets.find((a) => a !== "USDT") ?? "BTC");
  const [amount, setAmount] = useState("");
  const [state, action] = useActionState(async (prev: TradeState, fd: FormData) => {
    const res = await convertAction(prev, fd);
    if (res?.ok) setAmount("");
    return res;
  }, undefined);

  const qty = Number(amount);
  const quote = qty > 0 && prices[from] && prices[to] ? convertQuote(prices[from], prices[to], qty, feeRate) : null;
  const options = assets.map((a) => ({ value: a, label: a }));

  return (
    <section aria-labelledby="cv-title" className={card}>
      <div className="flex items-center gap-2">
        <h3 id="cv-title" className="text-lg font-semibold">Convert</h3>
        <CoinIcon symbol={from} className="size-6" />
        <span aria-hidden="true" className="text-sm text-muted">→</span>
        <CoinIcon symbol={to} className="size-6" />
      </div>
      <form action={action} noValidate className="space-y-4">
        <div className="grid grid-cols-2 gap-3">
          <SelectField name="from" label="From" value={from} onChange={setFrom} options={options} />
          <SelectField name="to" label="To" value={to} onChange={setTo} options={options} />
        </div>
        <TextField name="amount" label={`Amount (${from})`} inputMode="decimal" value={amount} onChange={setAmount} error={state?.errors?.amount} />
        <p className="text-sm" aria-live="polite">
          <span className="text-muted">You receive about </span>
          <b className="tabular-nums">{quote ? `${formatAmount(quote.received)} ${to}` : "—"}</b>
          {quote && <span className="text-muted"> (fee {formatUsdt(quote.fee)})</span>}
        </p>
        <FormMessage ok={state?.ok} message={state?.message} error={state?.errors?.form} />
        <SubmitButton>Convert</SubmitButton>
      </form>
    </section>
  );
}
