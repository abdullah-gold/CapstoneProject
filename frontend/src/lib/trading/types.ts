import type { Result } from "@/lib/data";
import type { Portfolio } from "@/lib/data";

export type WalletId = "spot" | "funding" | "earn";
export const walletIds: WalletId[] = ["spot", "funding", "earn"];
export const walletLabels: Record<WalletId, string> = { spot: "Spot", funding: "Funding", earn: "Earn" };

export type Holding = { asset: string; amount: number };
export type Account = { feeRate: number; wallets: Record<WalletId, Holding[]> };

export type OrderSide = "buy" | "sell";
export type OrderType = "limit" | "market" | "stop_limit";
export type OrderStatus = "open" | "filled" | "cancelled";

export type Order = {
  id: string;
  symbol: string;
  side: OrderSide;
  type: OrderType;
  status: OrderStatus;
  amount: number;
  price?: number;
  stopPrice?: number;
  filledPrice?: number;
  feeUsdt?: number;
  createdAt: string;
};

export type OrderInput = {
  symbol: string;
  side: OrderSide;
  type: OrderType;
  amount: number;
  price?: number;
  stopPrice?: number;
};

export type BookLevel = { price: number; amount: number };
export type OrderBook = { symbol: string; bids: BookLevel[]; asks: BookLevel[] };

export type TransferInput = { asset: string; amount: number; from: WalletId; to: WalletId };
export type ConvertInput = { from: string; to: string; amount: number };
export type ConvertResult = { received: number; feeUsdt: number };

/** Demo and live implement this. All of it is paper trading, no real funds. */
export interface TradingProvider {
  getAccount(token: string): Promise<Result<Account>>;
  getPortfolio(token: string): Promise<Result<Portfolio>>;
  getOrders(token: string): Promise<Result<Order[]>>;
  getOrderBook(symbol: string): Promise<Result<OrderBook>>;
  placeOrder(token: string, input: OrderInput): Promise<Result<Order>>;
  cancelOrder(token: string, id: string): Promise<Result<Order>>;
  deposit(token: string, amountUsdt: number): Promise<Result<Account>>;
  transfer(token: string, input: TransferInput): Promise<Result<Account>>;
  convert(token: string, input: ConvertInput): Promise<Result<ConvertResult>>;
}
