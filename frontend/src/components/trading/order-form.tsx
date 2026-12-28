"use client";

import { useActionState, useState } from "react";
import { placeOrderAction, type TradeState } from "@/lib/trading/actions";
import { orderCost } from "@/lib/trading/math";
import type { OrderSide, OrderType } from "@/lib/trading";
import { formatAmount, formatUsdt } from "@/lib/format";
import { CoinIcon } from "@/components/market/coin-icon";
import { SubmitButton, TextField } from "@/components/auth/fields";
import { Segmented } from "@/components/ui/segmented";
import { FormMessage, SelectField } from "./inputs";

const types = [
  { value: "limit", label: "Limit" },
  { value: "market", label: "Market" },
  { value: "stop_limit", label: "Stop-limit" },
];

export function OrderForm({
  symbol,
  marketPrice,
  usdtAvailable,
  coinAvailable,
  feeRate,
}: {
  symbol: string;
  marketPrice: number;
  usdtAvailable: number;
  coinAvailable: number;
  feeRate: number;
}) {
  const [side, setSide] = useState<OrderSide>("buy");
  const [type, setType] = useState<OrderType>("limit");
  const [price, setPrice] = useState("");
  const [stop, setStop] = useState("");
  const [amount, setAmount] = useState("");
  const [state, action] = useActionState(async (prev: TradeState, fd: FormData) => {
    const res = await placeOrderAction(prev, fd);
    if (res?.ok) {
      setAmount("");
      setPrice("");
      setStop("");
    }
    return res;
  }, undefined);

  const unitPrice = type === "market" ? marketPrice : Number(price);
  const qty = Number(amount);
  const estimate = qty > 0 && unitPrice > 0 ? orderCost(side, qty, unitPrice, feeRate) : null;

  return (
    <form action={action} noValidate className="space-y-4 rounded-card bg-surface p-5">
      <input type="hidden" name="symbol" value={symbol} />
      <input type="hidden" name="side" value={side} />
      <div className="flex items-center gap-2 font-semibold">
        <CoinIcon symbol={symbol} className="size-6" />
        {symbol}/USDT
      </div>
      <Segmented
        label="Order side"
        value={side}
        onChange={setSide}
        options={[
          { value: "buy", label: "Buy" },
          { value: "sell", label: "Sell" },
        ]}
      />
      <SelectField name="type" label="Order type" value={type} onChange={(v) => setType(v as OrderType)} options={types} />
      {type === "stop_limit" && (
        <TextField name="stopPrice" label="Stop price (USDT)" inputMode="decimal" value={stop} onChange={setStop} error={state?.errors?.stopPrice} />
      )}
      {type !== "market" && (
        <TextField name="price" label="Limit price (USDT)" inputMode="decimal" value={price} onChange={setPrice} error={state?.errors?.price} />
      )}
      {type === "market" && (
        <p className="text-sm text-muted">Market price: <b className="text-foreground">{formatUsdt(marketPrice)}</b></p>
      )}
      <TextField name="amount" label={`Amount (${symbol})`} inputMode="decimal" value={amount} onChange={setAmount} error={state?.errors?.amount} />

      <dl className="space-y-1 text-sm">
        <div className="flex justify-between">
          <dt className="text-muted">Available</dt>
          <dd className="tabular-nums">{side === "buy" ? formatUsdt(usdtAvailable) : `${formatAmount(coinAvailable)} ${symbol}`}</dd>
        </div>
        <div className="flex justify-between" aria-live="polite">
          <dt className="text-muted">{side === "buy" ? "Estimated cost" : "Estimated proceeds"}</dt>
          <dd className="tabular-nums">{estimate ? `${formatUsdt(estimate.total)} (fee ${formatUsdt(estimate.fee)})` : "—"}</dd>
        </div>
      </dl>

      <FormMessage ok={state?.ok} message={state?.message} error={state?.errors?.form} />
      <SubmitButton>{`${side === "buy" ? "Buy" : "Sell"} ${symbol}`}</SubmitButton>
      <p className="text-xs text-muted">Paper trading: no real money is used.</p>
    </form>
  );
}
