import { apiBaseUrl } from "@/lib/config";
import type { Portfolio, Result } from "@/lib/data";
import type { Account, ConvertResult, Order, OrderBook, TradingProvider } from "./types";

// Paths are a proposal for the FastAPI contract (backend phase B1). Change them here only.
const PATHS = {
  account: "/v1/trading/account",
  portfolio: "/v1/portfolio",
  orders: "/v1/trading/orders",
  order: (id: string) => `/v1/trading/orders/${encodeURIComponent(id)}`,
  book: (symbol: string) => `/v1/trading/orderbook/${encodeURIComponent(symbol)}`,
  deposit: "/v1/wallet/deposit",
  transfer: "/v1/wallet/transfer",
  convert: "/v1/wallet/convert",
} as const;

async function request<T>(method: string, path: string, token?: string, body?: unknown): Promise<Result<T>> {
  if (!apiBaseUrl) return { status: "error", message: "The API address is not configured." };
  try {
    const res = await fetch(`${apiBaseUrl}${path}`, {
      method,
      cache: "no-store",
      headers: {
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
        ...(body ? { "Content-Type": "application/json" } : {}),
      },
      body: body ? JSON.stringify(body) : undefined,
    });
    if (!res.ok) {
      let detail = "";
      try {
        const json = (await res.json()) as { detail?: unknown };
        if (typeof json.detail === "string") detail = json.detail;
      } catch {
        /* no JSON body */
      }
      return { status: "error", message: detail || `The trading service answered with ${res.status}.` };
    }
    return { status: "ok", data: (await res.json()) as T };
  } catch {
    return { status: "error", message: "Could not reach the trading service." };
  }
}

export const liveTrading: TradingProvider = {
  getAccount: (token) => request<Account>("GET", PATHS.account, token),
  getPortfolio: (token) => request<Portfolio>("GET", PATHS.portfolio, token),
  getOrders: (token) => request<Order[]>("GET", PATHS.orders, token),
  getOrderBook: (symbol) => request<OrderBook>("GET", PATHS.book(symbol)),
  placeOrder: (token, input) => request<Order>("POST", PATHS.orders, token, input),
  cancelOrder: (token, id) => request<Order>("DELETE", PATHS.order(id), token),
  deposit: (token, amountUsdt) => request<Account>("POST", PATHS.deposit, token, { amountUsdt }),
  transfer: (token, input) => request<Account>("POST", PATHS.transfer, token, input),
  convert: (token, input) => request<ConvertResult>("POST", PATHS.convert, token, input),
};
