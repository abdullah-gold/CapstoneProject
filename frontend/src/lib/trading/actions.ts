"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { getSessionToken } from "@/lib/auth/session";
import { formatAmount, formatUsdt } from "@/lib/format";
import { MAX_DEPOSIT_USDT } from "./math";
import { getTrading } from "./index";
import { walletIds, type OrderSide, type OrderType, type WalletId } from "./types";
import { parsePositive } from "./validate";

export type TradeState =
  | {
      ok?: boolean;
      message?: string;
      errors?: Partial<Record<"amount" | "price" | "stopPrice" | "asset" | "form", string>>;
    }
  | undefined;

const text = (fd: FormData, k: string) => String(fd.get(k) ?? "");
const BAD_AMOUNT = "Enter an amount greater than 0 (up to 8 decimals).";
const BAD_PRICE = "Enter a price greater than 0.";

async function token(): Promise<string> {
  const t = await getSessionToken();
  if (!t) return redirect("/login");
  return t;
}

function refresh() {
  revalidatePath("/trade");
  revalidatePath("/wallet");
  revalidatePath("/dashboard");
}

export async function placeOrderAction(_prev: TradeState, fd: FormData): Promise<TradeState> {
  const t = await token();
  const symbol = text(fd, "symbol").toUpperCase();
  const side = text(fd, "side") as OrderSide;
  const type = text(fd, "type") as OrderType;
  if (!["buy", "sell"].includes(side) || !["limit", "market", "stop_limit"].includes(type)) {
    return { errors: { form: "This order is not valid." } };
  }

  const errors: NonNullable<TradeState>["errors"] = {};
  const amount = parsePositive(text(fd, "amount"));
  if (amount === null) errors.amount = BAD_AMOUNT;
  const price = type === "market" ? undefined : parsePositive(text(fd, "price"));
  if (type !== "market" && price === null) errors.price = BAD_PRICE;
  const stopPrice = type === "stop_limit" ? parsePositive(text(fd, "stopPrice")) : undefined;
  if (type === "stop_limit" && stopPrice === null) errors.stopPrice = "Enter a stop price greater than 0.";
  if (Object.keys(errors).length > 0 || amount === null) return { errors };

  const res = await getTrading().placeOrder(t, {
    symbol,
    side,
    type,
    amount,
    price: price ?? undefined,
    stopPrice: stopPrice ?? undefined,
  });
  if (res.status === "error") return { errors: { form: res.message } };

  refresh();
  const o = res.data;
  if (o.status === "filled") {
    return {
      ok: true,
      message: `${side === "buy" ? "Bought" : "Sold"} ${formatAmount(o.amount)} ${o.symbol} at ${formatUsdt(o.filledPrice ?? 0)}. Fee ${formatUsdt(o.feeUsdt ?? 0)}.`,
    };
  }
  return { ok: true, message: "Order placed. It waits until the price reaches your limit, and the funds stay reserved." };
}

export async function cancelOrderAction(fd: FormData) {
  const t = await token();
  await getTrading().cancelOrder(t, text(fd, "id"));
  refresh();
}

export async function depositAction(_prev: TradeState, fd: FormData): Promise<TradeState> {
  const t = await token();
  const amount = parsePositive(text(fd, "amount"));
  if (amount === null) return { errors: { amount: BAD_AMOUNT } };
  if (amount > MAX_DEPOSIT_USDT) return { errors: { amount: `Paper deposits are limited to ${formatUsdt(MAX_DEPOSIT_USDT)} each.` } };
  const res = await getTrading().deposit(t, amount);
  if (res.status === "error") return { errors: { form: res.message } };
  refresh();
  return { ok: true, message: `${formatUsdt(amount)} added to your funding wallet (paper money).` };
}

export async function transferAction(_prev: TradeState, fd: FormData): Promise<TradeState> {
  const t = await token();
  const asset = text(fd, "asset").toUpperCase();
  const from = text(fd, "from") as WalletId;
  const to = text(fd, "to") as WalletId;
  const amount = parsePositive(text(fd, "amount"));
  if (!walletIds.includes(from) || !walletIds.includes(to)) return { errors: { form: "Choose two wallets." } };
  if (amount === null) return { errors: { amount: BAD_AMOUNT } };
  const res = await getTrading().transfer(t, { asset, amount, from, to });
  if (res.status === "error") return { errors: { form: res.message } };
  refresh();
  return { ok: true, message: `Moved ${formatAmount(amount)} ${asset} from ${from} to ${to}.` };
}

export async function convertAction(_prev: TradeState, fd: FormData): Promise<TradeState> {
  const t = await token();
  const from = text(fd, "from").toUpperCase();
  const to = text(fd, "to").toUpperCase();
  const amount = parsePositive(text(fd, "amount"));
  if (amount === null) return { errors: { amount: BAD_AMOUNT } };
  const res = await getTrading().convert(t, { from, to, amount });
  if (res.status === "error") return { errors: { form: res.message } };
  refresh();
  return {
    ok: true,
    message: `Converted ${formatAmount(amount)} ${from} to ${formatAmount(res.data.received)} ${to}. Fee ${formatUsdt(res.data.feeUsdt)}.`,
  };
}
