import type { OrderSide } from "./types";

export const DEMO_FEE_RATE = 0.001; // 0.1%
export const MAX_DEPOSIT_USDT = 1_000_000;

export function orderCost(side: OrderSide, amount: number, price: number, feeRate: number) {
  const gross = amount * price;
  const fee = gross * feeRate;
  return { gross, fee, total: side === "buy" ? gross + fee : gross - fee };
}

export function convertQuote(fromPrice: number, toPrice: number, amount: number, feeRate: number) {
  const valueUsdt = amount * fromPrice;
  const fee = valueUsdt * feeRate;
  return { valueUsdt, fee, received: toPrice > 0 ? (valueUsdt - fee) / toPrice : 0 };
}
