import type { Asset, Portfolio, Result } from "@/lib/data";
import { demoProvider } from "@/lib/data/demo";
import { formatUsdt } from "@/lib/format";
import { convertQuote, DEMO_FEE_RATE, MAX_DEPOSIT_USDT, orderCost } from "./math";
import type {
  Account,
  BookLevel,
  Holding,
  Order,
  OrderBook,
  OrderInput,
  TradingProvider,
  WalletId,
} from "./types";

// DEMO ONLY: paper accounts live in server memory, keyed by the session token.
// They reset when the server restarts. Live mode keeps them in the backend.
type Internal = { order: Order; reserve?: { asset: string; amount: number } };
type State = { wallets: Record<WalletId, Record<string, number>>; orders: Internal[]; seq: number };

const g = globalThis as unknown as { __cvTrading?: Map<string, State> };
const store = (g.__cvTrading ??= new Map<string, State>());

const R = (n: number) => Math.round(n * 1e8) / 1e8;
const EPS = 1e-9;
const err = <T>(message: string): Result<T> => ({ status: "error", message });
const ok = <T>(data: T): Result<T> => ({ status: "ok", data });

function stateOf(token: string): State {
  let s = store.get(token);
  if (!s) {
    s = { wallets: { spot: { USDT: 1_000_000, BTC: 0.02, ETH: 0.2 }, funding: {}, earn: {} }, orders: [], seq: 0 };
    store.set(token, s);
  }
  return s;
}

async function assetList(): Promise<Asset[]> {
  const res = await demoProvider.getAssets();
  return res.status === "ok" ? res.data : [];
}

const priceOf = (list: Asset[], asset: string) =>
  asset === "USDT" ? 1 : (list.find((a) => a.symbol === asset)?.priceUsdt ?? 0);

function snapshot(s: State): Account {
  const toHoldings = (w: Record<string, number>): Holding[] =>
    Object.entries(w)
      .filter(([, amount]) => amount > EPS)
      .map(([asset, amount]) => ({ asset, amount }))
      .sort((a, b) => (a.asset === "USDT" ? -1 : b.asset === "USDT" ? 1 : a.asset.localeCompare(b.asset)));
  return {
    feeRate: DEMO_FEE_RATE,
    wallets: { spot: toHoldings(s.wallets.spot), funding: toHoldings(s.wallets.funding), earn: toHoldings(s.wallets.earn) },
  };
}

function book(asset: Asset): OrderBook {
  const levels = (dir: 1 | -1): BookLevel[] =>
    Array.from({ length: 8 }, (_, i) => {
      const x = Math.sin((asset.symbol.charCodeAt(0) + 1) * (i + 3) * (dir === 1 ? 7 : 13)) * 0.5 + 0.5;
      const notional = 50_000 + x * 400_000;
      const price = asset.priceUsdt * (1 + dir * (0.0005 + i * 0.0004));
      return { price, amount: notional / asset.priceUsdt };
    });
  return { symbol: asset.symbol, asks: levels(1), bids: levels(-1) };
}

const NEED_SIGN_IN = "Please sign in again.";

export const demoTrading: TradingProvider = {
  async getAccount(token) {
    if (!token) return err(NEED_SIGN_IN);
    return ok(snapshot(stateOf(token)));
  },

  async getPortfolio(token): Promise<Result<Portfolio>> {
    if (!token) return err(NEED_SIGN_IN);
    const s = stateOf(token);
    const list = await assetList();
    const totals: Record<string, number> = {};
    for (const w of Object.values(s.wallets)) {
      for (const [asset, amount] of Object.entries(w)) totals[asset] = (totals[asset] ?? 0) + amount;
    }
    // Funds reserved by open orders still belong to the user.
    for (const { order, reserve } of s.orders) {
      if (order.status === "open" && reserve) totals[reserve.asset] = (totals[reserve.asset] ?? 0) + reserve.amount;
    }
    const n = list[0]?.spark.length ?? 0;
    const series = Array.from({ length: n }, (_, t) =>
      Object.entries(totals).reduce((sum, [asset, amount]) => {
        if (asset === "USDT") return sum + amount;
        const a = list.find((x) => x.symbol === asset);
        return sum + (a ? amount * (a.spark[t] ?? a.priceUsdt) : 0);
      }, 0),
    );
    const balance = Object.entries(totals).reduce((sum, [asset, amount]) => sum + amount * priceOf(list, asset), 0);
    const previous = Object.entries(totals).reduce((sum, [asset, amount]) => {
      const a = list.find((x) => x.symbol === asset);
      return sum + (asset === "USDT" || !a ? amount : (amount * a.priceUsdt) / (1 + a.change24h / 100));
    }, 0);
    return ok({ balanceUsdt: balance, change24hPct: previous > 0 ? (balance / previous - 1) * 100 : 0, series });
  },

  async getOrders(token) {
    if (!token) return err(NEED_SIGN_IN);
    return ok(
      stateOf(token)
        .orders.map((o) => o.order)
        .reverse()
        .slice(0, 50),
    );
  },

  async getOrderBook(symbol) {
    const a = (await assetList()).find((x) => x.symbol === symbol && x.category === "crypto");
    return a ? ok(book(a)) : err("Unknown asset.");
  },

  async placeOrder(token, input: OrderInput) {
    if (!token) return err(NEED_SIGN_IN);
    const asset = (await assetList()).find((x) => x.symbol === input.symbol && x.category === "crypto");
    if (!asset) return err("This asset cannot be traded.");
    const { side, type, amount } = input;
    if (!(amount > 0)) return err("Enter an amount greater than 0.");
    if (type !== "market" && !(input.price && input.price > 0)) return err("Enter a price greater than 0.");
    if (type === "stop_limit" && !(input.stopPrice && input.stopPrice > 0)) return err("Enter a stop price greater than 0.");

    const s = stateOf(token);
    const spot = s.wallets.spot;
    const cur = asset.priceUsdt;
    const limit = input.price ?? cur;

    let marketable = type === "market";
    if (type === "limit") marketable = side === "buy" ? limit >= cur : limit <= cur;
    if (type === "stop_limit") {
      const stop = input.stopPrice ?? 0;
      const triggered = side === "buy" ? cur >= stop : cur <= stop;
      marketable = triggered && (side === "buy" ? limit >= cur : limit <= cur);
    }

    s.seq += 1;
    const base: Order = {
      id: `ORD-${String(s.seq).padStart(4, "0")}`,
      symbol: asset.symbol,
      side,
      type,
      status: "open",
      amount,
      price: type === "market" ? undefined : limit,
      stopPrice: input.stopPrice,
      createdAt: new Date().toISOString(),
    };

    if (marketable) {
      const { fee, total } = orderCost(side, amount, cur, DEMO_FEE_RATE);
      if (side === "buy") {
        if ((spot.USDT ?? 0) + EPS < total) {
          s.seq -= 1;
          return err(`Not enough USDT. This order needs ${formatUsdt(total)}.`);
        }
        spot.USDT = R((spot.USDT ?? 0) - total);
        spot[asset.symbol] = R((spot[asset.symbol] ?? 0) + amount);
      } else {
        if ((spot[asset.symbol] ?? 0) + EPS < amount) {
          s.seq -= 1;
          return err(`Not enough ${asset.symbol}.`);
        }
        spot[asset.symbol] = R((spot[asset.symbol] ?? 0) - amount);
        spot.USDT = R((spot.USDT ?? 0) + total);
      }
      const order: Order = { ...base, status: "filled", filledPrice: cur, feeUsdt: fee };
      s.orders.push({ order });
      return ok(order);
    }

    // Waiting order: reserve the funds until it fills or is cancelled.
    const reserve =
      side === "buy"
        ? { asset: "USDT", amount: R(amount * limit * (1 + DEMO_FEE_RATE)) }
        : { asset: asset.symbol, amount };
    if ((spot[reserve.asset] ?? 0) + EPS < reserve.amount) {
      s.seq -= 1;
      return err(
        reserve.asset === "USDT" ? `Not enough USDT. This order needs ${formatUsdt(reserve.amount)}.` : `Not enough ${reserve.asset}.`,
      );
    }
    spot[reserve.asset] = R((spot[reserve.asset] ?? 0) - reserve.amount);
    s.orders.push({ order: base, reserve });
    return ok(base);
  },

  async cancelOrder(token, id) {
    if (!token) return err(NEED_SIGN_IN);
    const s = stateOf(token);
    const item = s.orders.find((o) => o.order.id === id);
    if (!item || item.order.status !== "open") return err("This order cannot be cancelled.");
    if (item.reserve) s.wallets.spot[item.reserve.asset] = R((s.wallets.spot[item.reserve.asset] ?? 0) + item.reserve.amount);
    item.order = { ...item.order, status: "cancelled" };
    item.reserve = undefined;
    return ok(item.order);
  },

  async deposit(token, amountUsdt) {
    if (!token) return err(NEED_SIGN_IN);
    if (!(amountUsdt > 0)) return err("Enter an amount greater than 0.");
    if (amountUsdt > MAX_DEPOSIT_USDT) return err(`Paper deposits are limited to ${formatUsdt(MAX_DEPOSIT_USDT)} each.`);
    const s = stateOf(token);
    s.wallets.funding.USDT = R((s.wallets.funding.USDT ?? 0) + amountUsdt);
    return ok(snapshot(s));
  },

  async transfer(token, { asset, amount, from, to }) {
    if (!token) return err(NEED_SIGN_IN);
    if (from === to) return err("Choose two different wallets.");
    if (!(amount > 0)) return err("Enter an amount greater than 0.");
    const s = stateOf(token);
    if ((s.wallets[from][asset] ?? 0) + EPS < amount) return err(`Not enough ${asset} in your ${from} wallet.`);
    s.wallets[from][asset] = R((s.wallets[from][asset] ?? 0) - amount);
    s.wallets[to][asset] = R((s.wallets[to][asset] ?? 0) + amount);
    return ok(snapshot(s));
  },

  async convert(token, { from, to, amount }) {
    if (!token) return err(NEED_SIGN_IN);
    if (from === to) return err("Choose two different assets.");
    if (!(amount > 0)) return err("Enter an amount greater than 0.");
    const list = await assetList();
    const fromPrice = priceOf(list, from);
    const toPrice = priceOf(list, to);
    if (!(fromPrice > 0) || !(toPrice > 0)) return err("This pair cannot be converted.");
    const spot = stateOf(token).wallets.spot;
    if ((spot[from] ?? 0) + EPS < amount) return err(`Not enough ${from} in your spot wallet.`);
    const q = convertQuote(fromPrice, toPrice, amount, DEMO_FEE_RATE);
    spot[from] = R((spot[from] ?? 0) - amount);
    spot[to] = R((spot[to] ?? 0) + q.received);
    return ok({ received: q.received, feeUsdt: q.fee });
  },
};
